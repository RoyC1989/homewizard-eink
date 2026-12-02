"""The dashboard password: one shared password, no user names.

The password is stored as a scrypt hash in a small JSON file that only root can write
(set with `sudo einkweb-password` on the Pi). A browser that logged in gets a cookie
`<expiry>.<signature>`, signed with a random key from the same file; setting a new
password makes a new key, which logs every browser out. Nothing is written per login.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Callable, Optional

SCRYPT = {"n": 2 ** 14, "r": 8, "p": 1}  # about 0.8 s and 16 MB per check on a Pi Zero
SCRYPT_MAXMEM = 64 * 1024 * 1024
COOKIE_NAME = "einkweb"
COOKIE_DAYS = 365
MIN_LENGTH = 8


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=SCRYPT_MAXMEM, dklen=32)


def new_auth(password: str, params: Optional[dict] = None) -> dict:
    """The content of the password file for `password` (a fresh salt and cookie key)."""
    params = params or SCRYPT
    salt = secrets.token_bytes(16)
    return {"v": 1, "scrypt": {**params, "salt": _b64(salt), "hash": _b64(_scrypt(password, salt, **params))},
            "cookie_key": _b64(secrets.token_bytes(32))}


def password_matches(password: str, stored: dict) -> bool:
    try:
        params = stored["scrypt"]
        salt, expected = base64.b64decode(params["salt"]), base64.b64decode(params["hash"])
        actual = _scrypt(password, salt, int(params["n"]), int(params["r"]), int(params["p"]))
    except (KeyError, TypeError, ValueError):
        return False
    return hmac.compare_digest(actual, expected)


class Auth:
    """Reads the password file (again only when it changed) and signs/checks cookies."""

    def __init__(self, path: Path, clock: Callable[[], float] = time.time):
        self._path = path
        self._clock = clock
        self._cache = (None, None)  # (mtime, content)
        self._lock = threading.Lock()

    def _stored(self) -> Optional[dict]:
        try:
            stamp = self._path.stat().st_mtime_ns
        except OSError:
            return None
        with self._lock:
            if self._cache[0] != stamp:
                try:
                    content = json.loads(self._path.read_text())
                    content = content if isinstance(content, dict) and "scrypt" in content else None
                except (OSError, ValueError):
                    content = None
                self._cache = (stamp, content)
            return self._cache[1]

    @property
    def configured(self) -> bool:
        return self._stored() is not None

    def check(self, password: str) -> bool:
        stored = self._stored()
        return stored is not None and password_matches(password, stored)

    def _signature(self, stored: dict, expiry: int) -> Optional[str]:
        try:
            key = base64.b64decode(stored["cookie_key"])
        except (KeyError, TypeError, ValueError):
            return None
        return hmac.new(key, f"v1.{expiry}".encode(), hashlib.sha256).hexdigest()

    def new_cookie(self) -> Optional[str]:
        stored = self._stored()
        expiry = int(self._clock()) + COOKIE_DAYS * 86400
        signature = stored and self._signature(stored, expiry)
        return f"{expiry}.{signature}" if signature else None

    def cookie_valid(self, value: Optional[str]) -> bool:
        stored = self._stored()
        if not stored or not value or value.count(".") != 1:
            return False
        expiry, signature = value.split(".")
        if not expiry.isdigit() or int(expiry) < self._clock():
            return False
        expected = self._signature(stored, int(expiry))
        return expected is not None and hmac.compare_digest(expected, signature)


class Throttle:
    """One password check at a time; after wrong attempts each next check waits longer
    (1, 2, 4 ... 30 s). A check that arrives while another runs is refused, so a flood
    of guesses cannot queue up threads or lock the owner out for long."""

    MAX_WAIT_S = 30.0
    FORGET_AFTER_S = 3600.0

    def __init__(self, sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic):
        self._lock = threading.Lock()
        self._sleep = sleep
        self._clock = clock
        self._failures = 0
        self._last_failure = 0.0

    def attempt(self, check: Callable[[], bool]) -> Optional[bool]:
        """True/False: the check's answer; None: busy with another attempt, try again."""
        if not self._lock.acquire(blocking=False):
            return None
        try:
            if self._failures and self._clock() - self._last_failure > self.FORGET_AFTER_S:
                self._failures = 0
            if self._failures:
                self._sleep(min(2.0 ** (self._failures - 1), self.MAX_WAIT_S))
            ok = check()
            if ok:
                self._failures = 0
            else:
                self._failures += 1
                self._last_failure = self._clock()
            return ok
        finally:
            self._lock.release()


def write_auth(path: Path, password: str, group_id: Optional[int] = None) -> None:
    """Saves a new password file atomically: readable by root and `group_id` only."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as file:
        json.dump(new_auth(password), file)
    if group_id is not None:
        os.chown(temporary, 0, group_id)
        os.chmod(temporary, 0o640)
    os.replace(temporary, path)
