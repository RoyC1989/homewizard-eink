"""The live state for the web dashboard: one JSON file in RAM, rewritten every poll.

The web service only reads this file (and the hour summaries); it never talks to the
devices and never sees a token.
"""
import json
import os
from pathlib import Path
from typing import Iterable, Mapping, Optional, Sequence, Tuple

from devices import ROLE_LABELS, label_of, own_name, role_of, short_name
from energy import Summary, Totals, quarter_room_w
from homewizard import Snapshot
from pairing import Item
from summaries import flatten

VERSION = 1


def _summary(summary: Optional[Summary], now: float, note: str) -> Optional[dict]:
    if summary is None:
        return None
    return {
        "grid_w": summary.grid_w, "battery_w": summary.battery_w, "demand_w": summary.demand_w,
        "soc": summary.soc, "kwh_left": summary.kwh_left, "capacity_kwh": summary.capacity_kwh,
        "mode": summary.mode, "target_w": summary.target_w, "tariff": summary.tariff,
        "quarter_w": summary.quarter_w, "peak_w": summary.peak_w,
        "room_w": quarter_room_w(summary, now), "note": note,
        "meter_offline_since": summary.meter_offline_since,
    }


def _devices(snapshot: Optional[Snapshot], names: Mapping[str, str], roles: Mapping[str, str]) -> list:
    if snapshot is None:
        return []
    return [{
        "name": name, "role": role_of(name), "label": label_of(name, names, roles), "short": short_name(name, names),
        "own": own_name(name, names) or "", "online": name not in snapshot.offline,
        "offline_since": snapshot.offline_since.get(name), "reading": flatten(snapshot.values[name]),
    } for name in sorted(snapshot.values)]


def build(now: float, poll_s: float, snapshot: Optional[Snapshot], summary: Optional[Summary],
          today: Optional[Totals], note: str, names: Mapping[str, str],
          quarters: Sequence[Tuple[float, float]], pairing_active: bool, pairing_remaining_s: float,
          pairing_items: Iterable[Item], warnings: Sequence[str], pi: dict, hour: Optional[dict],
          day_start: Optional[dict] = None, roles: Mapping[str, str] = ROLE_LABELS) -> dict:
    return {
        "v": VERSION, "t": now, "poll_s": poll_s,
        "summary": _summary(summary, now, note),
        "today": None if today is None else {"import_kwh": today.import_kwh, "export_kwh": today.export_kwh,
                                             "gas_m3": today.gas_m3},
        "devices": _devices(snapshot, names, roles),
        "quarters": [[start, value] for start, value in quarters],
        "pairing": {"active": pairing_active, "remaining_s": round(pairing_remaining_s),
                    "items": [{"name": item.name, "label": label_of(item.name, names, roles), "paired": item.paired,
                               "own": own_name(item.name, names) or ""} for item in pairing_items]},
        "warnings": list(warnings),
        "pi": pi,
        "hour": hour,
        "day_start": day_start,
    }


class StateFile:
    """Writes atomically, so the web service never reads half a file; a failure is logged once."""

    def __init__(self, path: Path):
        self._path = path
        self._failing = False

    def write(self, state: dict) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self._path.with_name(self._path.name + ".tmp")
            temporary.write_text(json.dumps(state, separators=(",", ":")))
            os.replace(temporary, self._path)
            self._failing = False
        except OSError as error:
            if not self._failing:
                print(f"state not saved: {error}")
            self._failing = True
