"""Short-term memory: 24 hours of graph points, a rolling average, today's starting totals."""
import json
import os
import time
from collections import deque
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from energy import Totals

SLOT_S = 160  # one graph column per 160 s ...
SLOT_COUNT = 270  # ... 270 columns = 12 hours on the panel
KEEP_S = 24 * 3600  # the web dashboard shows 24 hours


@dataclass(frozen=True)
class Point:
    t: float  # slot start, epoch seconds
    grid_w: float  # average over the slot
    soc: Optional[float]


def _write_atomic(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(content)
    os.replace(temporary, path)


class History:
    """One point per slot; finished slots are kept 24 h and saved to `path` (RAM disk).

    The grid power of a slot comes from the meter's energy counters (exact, includes
    spikes between polls). The average of the polled power is the fallback, e.g. for
    the first slot after a start.
    """

    def __init__(self, path: Optional[Path] = None, clock: Callable[[], float] = time.time):
        self._path = path
        self._clock = clock
        self._points: List[Point] = self._load()
        self._slot: Optional[int] = None
        self._grid: List[float] = []
        self._soc: List[float] = []
        self._start: Optional[Tuple[float, float]] = None  # (time, kWh) of the last reading before the slot
        self._last: Optional[Tuple[float, float]] = None  # (time, kWh) of the latest reading

    def _load(self) -> List[Point]:
        if not self._path or not self._path.exists():
            return []
        try:
            return self._recent([Point(*item) for item in json.loads(self._path.read_text())])
        except (OSError, ValueError, TypeError) as error:
            print(f"history not loaded: {error}")
            return []

    def _recent(self, points: List[Point], window_s: float = KEEP_S) -> List[Point]:
        oldest = self._clock() - window_s
        return [point for point in points if point.t >= oldest]

    def add(self, grid_w: float, soc: Optional[float], net_kwh: Optional[float] = None) -> None:
        """`net_kwh`: the meter's import minus export counter."""
        now = self._clock()
        slot = int(now // SLOT_S)
        if self._slot is not None and slot != self._slot:
            self._finish()
            self._start = self._last
        if self._slot != slot:
            self._slot, self._grid, self._soc = slot, [], []
        self._grid.append(grid_w)
        if soc is not None:
            self._soc.append(soc)
        self._last = None if net_kwh is None else (now, net_kwh)

    def _grid_average(self) -> float:
        start, last = self._start, self._last
        if start and last and 0 < last[0] - start[0] <= 2 * SLOT_S:
            return (last[1] - start[1]) * 3_600_000 / (last[0] - start[0])
        return sum(self._grid) / len(self._grid)

    def _finish(self) -> None:
        soc = sum(self._soc) / len(self._soc) if self._soc else None
        self._points = self._recent(self._points + [Point(self._slot * SLOT_S, self._grid_average(), soc)])
        if self._path:
            try:
                _write_atomic(self._path, json.dumps([[p.t, p.grid_w, p.soc] for p in self._points]))
            except OSError as error:
                print(f"history not saved: {error}")

    def points(self, window_s: float = KEEP_S) -> List[Point]:
        """Finished points of the last `window_s` seconds (default: all 24 hours)."""
        return self._recent(self._points, window_s)


class Quarters:
    """The meter's quarter-hour average, one value per quarter: its last reading before
    the quarter ended (the meter's value grows to the quarter's final average)."""

    def __init__(self, keep: int = 8, quarter_s: int = 900):
        self._quarter_s = quarter_s
        self._finished: deque = deque(maxlen=keep)
        self._current: Optional[List[float]] = None  # [quarter start, latest value]

    def add(self, now: float, quarter_w: Optional[float]) -> None:
        if quarter_w is None:
            return
        start = now // self._quarter_s * self._quarter_s
        if self._current and self._current[0] != start:
            self._finished.append(tuple(self._current))
        if not self._current or self._current[0] != start:
            self._current = [start, quarter_w]
        self._current[1] = quarter_w

    def values(self) -> List[Tuple[float, float]]:
        """(quarter start, average W), oldest first; the last one is still running."""
        return list(self._finished) + ([tuple(self._current)] if self._current else [])


class RollingAverage:
    """Average of the values added during the last `window_s` seconds."""

    def __init__(self, window_s: float = 1200, clock: Callable[[], float] = time.monotonic):
        self._window_s = window_s
        self._clock = clock
        self._values: deque = deque()

    def add(self, value: float) -> None:
        now = self._clock()
        self._values.append((now, value))
        while self._values and self._values[0][0] < now - self._window_s:
            self._values.popleft()

    def value(self) -> Optional[float]:
        return sum(value for _, value in self._values) / len(self._values) if self._values else None


class DayBook:
    """Totals at the first reading of the day; written to disk once a day."""

    def __init__(self, path: Path, today: Callable[[], date] = date.today):
        self._path = path
        self._today = today
        self._date, self._start = self._load()

    def _load(self):
        try:
            data = json.loads(self._path.read_text())
            return data["date"], Totals(data["import_kwh"], data["export_kwh"], data["gas_m3"])
        except (OSError, ValueError, KeyError, TypeError):
            return None, None

    def usage(self, totals: Totals) -> Totals:
        today = self._today().isoformat()
        if self._date != today:
            self._date, self._start = today, totals
            try:
                _write_atomic(self._path, json.dumps({"date": today, **asdict(totals)}))
            except OSError as error:
                print(f"day start not saved: {error}")
        return totals.minus(self._start)

    def start_of_today(self) -> Optional[Totals]:
        return self._start if self._date == self._today().isoformat() else None


class Health:
    """Names the resources ("CPU", "RAM") that have been overloaded for `sustain_s` seconds."""

    def __init__(self, sustain_s: float = 600, cpu_limit: float = 0.9, ram_limit: float = 0.85,
                 clock: Callable[[], float] = time.monotonic):
        self._sustain_s = sustain_s
        self._limits = {"CPU": cpu_limit, "RAM": ram_limit}
        self._clock = clock
        self._high_since = {}

    def update(self, cpu: float, ram: float) -> List[str]:
        now = self._clock()
        warnings = []
        for name, value in (("CPU", cpu), ("RAM", ram)):
            if value < self._limits[name]:
                self._high_since.pop(name, None)
                continue
            since = self._high_since.setdefault(name, now)
            if now - since >= self._sustain_s:
                warnings.append(name)
        return warnings
