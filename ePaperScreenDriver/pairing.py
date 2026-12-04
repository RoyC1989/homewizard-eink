"""Pairing: get a token from every discovered device that has none yet.

HomeWizard v2 handshake: POST /api/user answers 403 until someone presses the
device's button, then returns a token. While the pairing window is open, every
unpaired device is asked once per tick, so buttons can be pressed in any order.
A missed window can be opened again from the web dashboard (PairRequest).
"""
import json
import ssl
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional
from urllib.error import HTTPError

from devices import Found, TokenStore

CLIENT_NAME = "local/einkdisplay"
REQUEST_TIMEOUT_S = 5

_TLS = ssl.create_default_context()  # devices use self-signed certificates
_TLS.check_hostname = False
_TLS.verify_mode = ssl.CERT_NONE


def request_token(address: str) -> Optional[str]:
    """The token once the button was pressed; None while the device still waits for it."""
    request = urllib.request.Request(
        f"https://{address}/api/user",
        data=json.dumps({"name": CLIENT_NAME}).encode(),
        headers={"Content-Type": "application/json", "X-Api-Version": "2"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, context=_TLS, timeout=REQUEST_TIMEOUT_S) as response:
            return json.load(response)["token"]
    except HTTPError as error:
        if error.code == 403:  # button not pressed (yet)
            return None
        raise


@dataclass(frozen=True)
class Item:
    name: str
    paired: bool


class Pairing:
    def __init__(self, store: TokenStore,
                 discover: Callable[[], List[Found]],
                 request: Callable[[str], Optional[str]] = request_token,
                 clock: Callable[[], float] = time.monotonic,
                 window_s: float = 600, linger_s: float = 30,
                 rediscover_s: float = 300, rediscover_active_s: float = 60):
        self._store = store
        self._discover = discover
        self._request = request
        self._clock = clock
        self._window_s = window_s
        self._linger_s = linger_s
        self._rediscover_s = rediscover_s
        self._rediscover_active_s = rediscover_active_s
        self._found: Dict[str, Found] = {}
        self._announced: set = set()  # unpaired devices that already opened a window
        self._last_discovery: Optional[float] = None
        self._window_until: Optional[float] = None
        self._failing: set = set()  # devices whose last pairing request errored (logged once)

    @property
    def active(self) -> bool:
        return self._window_until is not None and self._clock() < self._window_until

    def remaining_s(self) -> float:
        return max(0.0, self._window_until - self._clock()) if self.active else 0.0

    def unpaired(self) -> List[str]:
        return sorted(name for name in self._found if not self._store.is_paired(name))

    def items(self) -> List[Item]:
        names = set(self._found) | {device.name for device in self._store.devices()}
        return [Item(name, self._store.is_paired(name)) for name in sorted(names)]

    def tick(self) -> None:
        now = self._clock()
        interval = self._rediscover_active_s if self.active else self._rediscover_s
        if self._last_discovery is None or now - self._last_discovery >= interval:
            self._run_discovery(now)
        if self.active:
            self._try_pairing()
            if not self.unpaired():  # all checked off: show the full list a moment longer
                self._window_until = min(self._window_until, now + self._linger_s)

    def reopen(self) -> bool:
        """Look for devices now and open the window again if any is still unpaired."""
        now = self._clock()
        self._run_discovery(now)
        if not self.unpaired():
            print("pairing asked for again, but no unpaired device was found")
            return False
        print(f"pairing window reopened for: {', '.join(self.unpaired())}")
        self._window_until = now + self._window_s
        return True

    def _run_discovery(self, now: float) -> None:
        self._last_discovery = now
        found = self._discover()
        if not found:
            return  # keep what we knew; discovery may have failed
        self._found = {device.name: device for device in found}
        new = set(self.unpaired()) - self._announced
        if new:
            print(f"pairing window opened for: {', '.join(sorted(new))}")
            self._announced |= new
            self._window_until = now + self._window_s

    def _try_pairing(self) -> None:
        for name in self.unpaired():
            try:
                token = self._request(self._found[name].address)
            except (OSError, ValueError, KeyError) as error:
                if name not in self._failing:
                    print(f"pairing with {name} failed: {error}")
                self._failing.add(name)
                continue
            self._failing.discard(name)
            if token:
                self._store.add(name, token, CLIENT_NAME)
                print(f"paired with {name}")


class PairRequest:
    """The web dashboard asks for a new pairing window by writing this file.

    Checking it costs one stat() per frame. A request from before start-up is not
    taken: start-up opens the window anyway.
    """

    def __init__(self, path: Optional[Path]):
        self._path = path
        self._stamp = self._read()

    def _read(self):
        if self._path is None:
            return None
        try:
            return self._path.stat().st_mtime_ns
        except OSError:
            return None

    def take(self) -> bool:
        """True once for every new request."""
        stamp = self._read()
        new = stamp is not None and stamp != self._stamp
        self._stamp = stamp
        return new
