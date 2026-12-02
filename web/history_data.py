"""Turns the display's hour summaries into what the dashboard draws.

The summaries are read once and kept as small rows in memory; afterwards only lines
appended since the last read are parsed (one per hour), so the Pi Zero never
re-parses months of data per request.
"""
import json
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

BILLED_MINIMUM_W = 2500  # the capacity tariff bills every month at least 2.5 kW
GRID_FREE_W = 50  # a graph slot that took at most this much from the grid counts as "zonder net"
SLOT_S = 160  # length of one graph point (the display's history slot)
MONTHS_KEPT_IN_MEMORY = 13


def _delta(device: dict, field_name: str) -> float:
    pair = (device.get("c") or {}).get(field_name)
    return round(pair[1] - pair[0], 4) if pair and len(pair) == 2 else 0.0


def _high(device: dict, field_name: str) -> Optional[float]:
    values = (device.get("v") or {}).get(field_name)
    return values[2] if values and len(values) == 3 else None


def _volts(device: dict) -> Dict[str, Tuple[float, float]]:
    return {field_name: (values[0], values[2]) for field_name, values in (device.get("v") or {}).items()
            if field_name.startswith("voltage_") and len(values) == 3}


@dataclass
class Row:
    """One hour, reduced to what the dashboard uses."""
    t: float
    import_kwh: float = 0.0
    export_kwh: float = 0.0
    gas_m3: float = 0.0
    peak_w: Optional[float] = None  # the meter's monthly peak as reported during this hour
    peak_at: Optional[str] = None  # its timestamp, when it changed this hour
    batteries: Dict[str, Tuple[float, float]] = field(default_factory=dict)  # name: (in kWh, out kWh)
    starts: Optional[Dict[str, Dict[str, float]]] = None  # running totals at the start; first hour of a day only
    volts: Dict[str, Tuple[float, float]] = field(default_factory=dict)  # meter voltage per phase: (low, high)


def starts_of(record: dict) -> Dict[str, Dict[str, float]]:
    return {name: {field_name: pair[0] for field_name, pair in (device.get("c") or {}).items()}
            for name, device in (record.get("dev") or {}).items()}


def row_of(record: dict) -> Row:
    row = Row(record.get("t", 0))
    for name, device in (record.get("dev") or {}).items():
        if name.startswith("p1meter-"):
            row.import_kwh = _delta(device, "energy_import_kwh")
            row.export_kwh = _delta(device, "energy_export_kwh")
            row.gas_m3 = _delta(device, "gas_m3")
            row.peak_w = _high(device, "monthly_power_peak_w")
            row.peak_at = (device.get("x") or {}).get("monthly_power_peak_timestamp")
            row.volts = _volts(device)
        elif name.startswith("battery-"):
            row.batteries[name] = (_delta(device, "energy_import_kwh"), _delta(device, "energy_export_kwh"))
    return row


class RowCache:
    """Rows of the recent month files in `directory`, refreshed incrementally."""

    def __init__(self, directory: Path):
        self._directory = directory
        self._files: Dict[str, Tuple[int, List[Row]]] = {}  # month: (bytes read, rows)

    def refresh(self) -> None:
        if not self._directory.is_dir():
            return
        months = sorted(path.stem for path in self._directory.glob("????-??.jsonl"))[-MONTHS_KEPT_IN_MEMORY:]
        self._files = {month: self._files[month] for month in months if month in self._files}
        for month in months:
            self._read_new(month)

    def _read_new(self, month: str) -> None:
        path = self._directory / f"{month}.jsonl"
        done, rows = self._files.get(month, (0, []))
        try:
            size = path.stat().st_size
            if size < done:  # replaced: start over
                done, rows = 0, []
            if size == done:
                self._files[month] = (done, rows)
                return
            with open(path, "rb") as file:
                file.seek(done)
                chunk = file.read(size - done)
        except OSError:
            return
        complete = chunk[:chunk.rfind(b"\n") + 1]  # a line still being written waits for the next refresh
        for line in complete.splitlines():
            try:
                record = json.loads(line)
            except ValueError:
                continue  # cut off by a power loss
            if isinstance(record, dict):
                row = row_of(record)
                if not rows or local_day(rows[-1].t) != local_day(row.t):
                    row.starts = starts_of(record)  # kept for "today" only
                rows.append(row)
        self._files[month] = (done + len(complete), rows)

    def rows(self, since: float = 0) -> List[Row]:
        return [row for month in sorted(self._files) for row in self._files[month][1] if row.t >= since]


def local_day(t: float) -> date:
    return datetime.fromtimestamp(t).date()


def hourly(rows: List[Row]) -> List[list]:
    """[[hour start, import kWh, export kWh], ...]"""
    return [[row.t, round(row.import_kwh, 3), round(row.export_kwh, 3)] for row in rows]


def daily(rows: List[Row]) -> List[list]:
    """[[YYYY-MM-DD, import kWh, export kWh, gas m3], ...] in day order."""
    days: Dict[date, List[float]] = {}
    for row in rows:
        totals = days.setdefault(local_day(row.t), [0.0, 0.0, 0.0])
        totals[0] += row.import_kwh
        totals[1] += row.export_kwh
        totals[2] += row.gas_m3
    return [[day.isoformat(), round(a, 3), round(b, 3), round(c, 3)] for day, (a, b, c) in sorted(days.items())]


def monthly_peaks(rows: List[Row], live_peak_w: Optional[float], now: float, live_peak_at: Optional[str] = None) -> dict:
    """The last 12 monthly peaks (the running month from the live reading) and their
    average as billed: each month counts for at least 2.5 kW."""
    months: Dict[str, List] = {}
    for row in rows:
        if row.peak_w is None:
            continue
        month = datetime.fromtimestamp(row.t).strftime("%Y-%m")
        entry = months.setdefault(month, [0.0, None])
        if row.peak_w >= entry[0]:
            entry[0] = row.peak_w
            entry[1] = row.peak_at or entry[1]
    current = datetime.fromtimestamp(now).strftime("%Y-%m")
    if live_peak_w is not None:
        entry = months.setdefault(current, [0.0, None])
        if live_peak_w >= entry[0]:
            entry[0], entry[1] = live_peak_w, live_peak_at or entry[1]
    recent = sorted(months.items())[-12:]
    billed = [max(peak, BILLED_MINIMUM_W) for _, (peak, _) in recent]
    return {
        "months": [{"month": month, "peak_w": peak, "at": at} for month, (peak, at) in recent],
        "billed_average_w": round(sum(billed) / len(billed)) if billed else None,
    }


def today(state: dict, rows: List[Row]) -> Dict[str, Dict[str, float]]:
    """Today's energy per device and running total: the live reading minus the total at
    the first reading of today (kept by the display; else the start of today's first
    hour line, else of the running hour)."""
    now = state.get("t", 0)
    starts = state.get("day_start")  # the display's running totals at the first reading of today
    if not starts:
        first = next((row for row in rows if local_day(row.t) == local_day(now) and row.starts), None)
        starts = first.starts if first else starts_of(state.get("hour") or {})
    result = {}
    for device in state.get("devices") or []:
        name, reading = device.get("name"), device.get("reading") or {}
        result[name] = {field_name: round(reading[field_name] - begin, 4)
                        for field_name, begin in (starts.get(name) or {}).items()
                        if isinstance(reading.get(field_name), (int, float))}
    return result


def grid_free(points: list, now: float) -> Optional[Dict[str, float]]:
    """How long the house ran without the grid today: graph slots (160 s averages) since
    midnight that took at most GRID_FREE_W, against the slots that were measured at all
    (none are kept across a reboot of the Pi)."""
    midnight = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    today = [point for point in points if isinstance(point, list) and len(point) >= 2
             and isinstance(point[0], (int, float)) and isinstance(point[1], (int, float)) and point[0] >= midnight]
    if not today:
        return None
    return {"free_s": sum(1 for point in today if point[1] <= GRID_FREE_W) * SLOT_S,
            "measured_s": len(today) * SLOT_S, "since": min(point[0] for point in today),
            "threshold_w": GRID_FREE_W}


def voltage_today(state: dict, rows: List[Row]) -> Dict[str, List[float]]:
    """Lowest and highest meter voltage per phase today, the running hour included."""
    now = state.get("t", 0)
    ranges: Dict[str, List[float]] = {}
    sources = [row.volts for row in rows if local_day(row.t) == local_day(now)]
    for name, device in ((state.get("hour") or {}).get("dev") or {}).items():
        if name.startswith("p1meter-"):
            sources.append(_volts(device))
    for volts in sources:
        for field_name, (low, high) in volts.items():
            entry = ranges.setdefault(field_name, [low, high])
            entry[0], entry[1] = min(entry[0], low), max(entry[1], high)
    return ranges
