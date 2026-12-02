"""Forget the token of a device that has not answered for a week.

Safeguards against removing tokens by mistake:
- nothing is removed during the first `grace_s` seconds after start-up, so a
  slow network after boot (or a Pi that was off for a week) has time to recover;
- nothing is removed unless some other device answered during this run, so a
  network outage never empties the token store.
Last-seen dates live in a small file that is rewritten only when a date changes
(normally once a day).
"""
import json
import os
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Callable, Dict, Iterable, List

from devices import TokenStore


class TokenRetention:
    def __init__(self, store: TokenStore, path: Path, max_age_days: int = 7, grace_s: float = 1800,
                 today: Callable[[], date] = date.today, clock: Callable[[], float] = time.monotonic):
        self._store = store
        self._path = path
        self._max_age = timedelta(days=max_age_days)
        self._grace_s = grace_s
        self._today = today
        self._clock = clock
        self._started = clock()
        self._seen_this_run: set = set()
        self._last_seen: Dict[str, str] = self._load()
        # Tokens without a date (first run, or a fresh pairing) start counting today.
        self._record(device.name for device in store.devices() if device.name not in self._last_seen)

    def _load(self) -> Dict[str, str]:
        try:
            return dict(json.loads(self._path.read_text()))
        except (OSError, ValueError, TypeError):
            return {}

    def _record(self, names: Iterable[str]) -> None:
        today = self._today().isoformat()
        changed = False
        for name in names:
            if self._last_seen.get(name) != today:
                self._last_seen[name] = today
                changed = True
        if changed:
            self._save()

    def _save(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self._path.with_name(self._path.name + ".tmp")
            temporary.write_text(json.dumps(self._last_seen, sort_keys=True))
            os.replace(temporary, self._path)
        except OSError as error:
            print(f"last-seen dates not saved: {error}")

    def seen(self, names: Iterable[str]) -> None:
        """Call with the devices that answered in this cycle."""
        names = list(names)
        self._seen_this_run.update(names)
        self._record(names)

    def sweep(self) -> List[str]:
        """Remove expired tokens; returns the names that were removed."""
        if self._clock() - self._started < self._grace_s:
            return []
        oldest = self._today() - self._max_age
        removed = []
        for device in self._store.devices():
            last_seen = date.fromisoformat(self._last_seen.get(device.name, self._today().isoformat()))
            others_answered = bool(self._seen_this_run - {device.name})
            if last_seen < oldest and others_answered:
                self._store.remove(device.name)
                self._last_seen.pop(device.name, None)
                removed.append(device.name)
                print(f"forgot {device.name}: not seen since {last_seen}")
        if removed:
            self._save()
        return removed
