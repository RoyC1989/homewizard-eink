"""Read measurements from HomeWizard devices over their local v2 API."""
import http.client
import json
import socket
import ssl
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, Optional, Set

from devices import TokenStore

REQUEST_TIMEOUT_S = 5
HOST_CACHE_TTL_S = 600
GROUP_INTERVAL_S = 60  # the battery mode rarely changes

# HomeWizard devices use self-signed certificates.
_TLS = ssl.create_default_context()
_TLS.check_hostname = False
_TLS.verify_mode = ssl.CERT_NONE


@dataclass
class Snapshot:
    """Latest good reading per device name, and which devices failed their last read."""
    values: Dict[str, dict] = field(default_factory=dict)
    offline: Set[str] = field(default_factory=set)
    offline_since: Dict[str, float] = field(default_factory=dict)  # epoch seconds of the first failed read
    battery_group: Optional[dict] = None  # the P1 meter's /api/batteries (mode, target power)


class Connections:
    """Keeps one HTTPS connection open per host: a TLS handshake costs a Pi Zero ~50 ms CPU."""

    def __init__(self, connect: Callable[[str], http.client.HTTPConnection] = None):
        self._connect = connect or (lambda host: http.client.HTTPSConnection(host, context=_TLS, timeout=REQUEST_TIMEOUT_S))
        self._open: Dict[str, http.client.HTTPConnection] = {}

    def get_json(self, host: str, headers: dict, path: str) -> dict:
        reused = host in self._open
        try:
            return self._get(host, headers, path)
        except (OSError, http.client.HTTPException):
            self.close(host)
            if not reused:
                raise
        return self._get(host, headers, path)  # the device may have closed an idle connection

    def _get(self, host: str, headers: dict, path: str) -> dict:
        connection = self._open.get(host) or self._open.setdefault(host, self._connect(host))
        connection.request("GET", path, headers=headers)
        response = connection.getresponse()
        body = response.read()
        if response.status != 200:
            raise OSError(f"HTTP {response.status} from {path}")
        return json.loads(body)

    def close(self, host: str) -> None:
        connection = self._open.pop(host, None)
        if connection:
            connection.close()


_CONNECTIONS = Connections()


def fetch_json(host: str, token: str, path: str) -> dict:
    """GET a v2 API path; raises OSError (network, HTTP status) or ValueError (bad JSON)."""
    try:
        return _CONNECTIONS.get_json(host, {"Authorization": f"Bearer {token}", "X-Api-Version": "2"}, path)
    except http.client.HTTPException as error:  # protocol trouble counts as a network error
        raise OSError(str(error)) from error


def fetch_measurement(host: str, token: str) -> dict:
    return fetch_json(host, token, "/api/measurement")


def fetch_battery_group(host: str, token: str) -> dict:
    return fetch_json(host, token, "/api/batteries")


class HostResolver:
    """Resolves mDNS names, caching the address in memory for a while."""

    def __init__(self, resolve: Callable[[str], str] = socket.gethostbyname,
                 clock: Callable[[], float] = time.monotonic):
        self._resolve = resolve
        self._clock = clock
        self._cache: Dict[str, tuple] = {}

    def __call__(self, name: str) -> str:
        hostname = name if name.endswith(".local") else name.rstrip(".") + ".local"
        cached = self._cache.get(hostname)
        if cached and self._clock() - cached[1] < HOST_CACHE_TTL_S:
            return cached[0]
        address = self._resolve(hostname)
        self._cache[hostname] = (address, self._clock())
        return address

    def forget(self, name: str) -> None:
        hostname = name if name.endswith(".local") else name.rstrip(".") + ".local"
        self._cache.pop(hostname, None)


class Reader:
    """Polls every paired device and keeps the last good reading of one that is unreachable."""

    def __init__(self, store: TokenStore,
                 fetch: Callable[[str, str], dict] = fetch_measurement,
                 resolve: HostResolver = None,
                 fetch_group: Optional[Callable[[str, str], dict]] = None,
                 clock: Callable[[], float] = time.time):
        self._store = store
        self._fetch = fetch
        self._fetch_group = fetch_group
        self._resolve = resolve or HostResolver()
        self._clock = clock
        self._snapshot = Snapshot()
        self._group_read_at: Optional[float] = None

    def read(self) -> Snapshot:
        devices = self._store.devices()
        names = {device.name for device in devices}
        for name in set(self._snapshot.values) - names:  # forgotten devices disappear
            self._snapshot.values.pop(name)
        self._snapshot.offline &= names
        self._snapshot.offline_since = {name: since for name, since in self._snapshot.offline_since.items() if name in names}
        for device in devices:
            try:
                self._snapshot.values[device.name] = self._fetch(self._resolve(device.name), device.token)
            except (OSError, ValueError) as error:  # network, HTTP, DNS, timeout, bad JSON
                self._resolve.forget(device.name)  # the address may have changed
                if device.name not in self._snapshot.offline:
                    print(f"{device.name} unreachable: {error}")
                self._snapshot.offline.add(device.name)
                self._snapshot.offline_since.setdefault(device.name, self._clock())
            else:
                if device.name in self._snapshot.offline:
                    print(f"{device.name} back online")
                self._snapshot.offline.discard(device.name)
                self._snapshot.offline_since.pop(device.name, None)
                if device.role == "meter" and self._fetch_group:
                    self._read_group(device)
        return Snapshot(dict(self._snapshot.values), set(self._snapshot.offline),
                        dict(self._snapshot.offline_since), self._snapshot.battery_group)

    def _read_group(self, meter) -> None:
        now = self._clock()
        if self._group_read_at is not None and now - self._group_read_at < GROUP_INTERVAL_S:
            return
        self._group_read_at = now
        try:
            self._snapshot.battery_group = self._fetch_group(self._resolve(meter.name), meter.token)
        except (OSError, ValueError):
            pass  # optional extra; the measurement itself already succeeded
