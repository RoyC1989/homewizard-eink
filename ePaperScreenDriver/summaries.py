"""Hourly summaries of every reading, kept on the SD card for the web dashboard's history.

Each finished hour becomes one JSON line, appended to a file per month
(`<YYYY-MM>.jsonl`): one small write per hour. Per device:
- "c": running totals (kWh, m3, cycles) as [start, end]; start is the previous hour's
  end, so the difference is exact even when polls were missed;
- "v": every other number as [lowest, average, highest];
- "x": text values, only when they changed (and once per day as a baseline);
- "off": seconds the device did not answer.
"pi" holds the Pi's own health the same way. Tokens are never part of a reading.

A power cut can leave the last line half written: readers skip lines that are not
valid JSON, and the next append starts on a new line.
"""
import json
import os
import shutil
import time
from datetime import date, datetime
from pathlib import Path
from typing import Callable, Dict, Iterable, Iterator, List, Optional

COUNTER_SUFFIXES = ("_kwh", "_m3")
COUNTER_FIELDS = {"cycles"}
SKIPPED_FIELDS = {"unique_id", "timestamp", "protocol_version"}
HOUR_S = 3600


def flatten(reading: dict) -> dict:
    """One flat dict per device; the P1 meter's external meters become e.g. "gas_m3"."""
    flat = {key: value for key, value in reading.items() if key != "external" and key not in SKIPPED_FIELDS}
    for external in reading.get("external") or []:
        kind, unit = external.get("type"), external.get("unit")
        if kind and unit and isinstance(external.get("value"), (int, float)):
            flat[f"{kind.replace('_meter', '')}_{unit.lower()}"] = external["value"]
    return flat


def is_counter(field: str) -> bool:
    return field.endswith(COUNTER_SUFFIXES) or field in COUNTER_FIELDS


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class _Stats:
    __slots__ = ("low", "high", "total", "count")

    def __init__(self):
        self.low, self.high, self.total, self.count = float("inf"), float("-inf"), 0.0, 0

    def add(self, value: float) -> None:
        self.low, self.high = min(self.low, value), max(self.high, value)
        self.total += value
        self.count += 1

    def summary(self) -> List[float]:
        return [round(self.low, 3), round(self.total / self.count, 3), round(self.high, 3)]


class _Device:
    def __init__(self, carry: Dict[str, float]):
        self.counters: Dict[str, List[float]] = {field: [value, value] for field, value in carry.items()}
        self.values: Dict[str, _Stats] = {}
        self.texts: Dict[str, str] = {}
        self.offline_s = 0.0

    def add(self, flat: dict) -> None:
        for field, value in flat.items():
            if _number(value) and is_counter(field):
                self.counters.setdefault(field, [value, value])[1] = value
            elif _number(value):
                self.values.setdefault(field, _Stats()).add(value)
            elif isinstance(value, str):
                self.texts[field] = value

    def ends(self) -> Dict[str, float]:
        return {field: pair[1] for field, pair in self.counters.items()}


class Hours:
    """Collects the readings of the running hour; writes the hour to `log` once it is over."""

    def __init__(self, log: Optional["MonthlyLog"], clock: Callable[[], float] = time.time):
        self._log = log
        self._clock = clock
        self._hour: Optional[int] = None
        self._devices: Dict[str, _Device] = {}
        self._pi: Dict[str, _Stats] = {}
        self._samples = 0
        self._last_t: Optional[float] = None
        self._carry: Dict[str, Dict[str, float]] = {}
        self._written_texts: Dict[str, Dict[str, str]] = {}
        self._written_day: Optional[date] = None

    def add(self, readings: Dict[str, dict], offline: Iterable[str], pi: Dict[str, float]) -> None:
        """`readings`: latest reading per device; `offline`: devices whose last read failed."""
        now = self._clock()
        hour = int(now // HOUR_S)
        if self._hour is not None and hour != self._hour:
            self._finish()
        if self._hour != hour:
            self._start(hour)
        offline = set(offline)
        step = now - self._last_t if self._last_t is not None else 0.0
        for name, reading in readings.items():
            device = self._devices.get(name) or self._devices.setdefault(name, _Device(self._carry.get(name, {})))
            if name in offline:
                device.offline_s += step
            else:
                device.add(flatten(reading))
        for field, value in pi.items():
            if _number(value):
                self._pi.setdefault(field, _Stats()).add(value)
        self._samples += 1
        self._last_t = now

    def _start(self, hour: int) -> None:
        self._hour, self._devices, self._pi, self._samples = hour, {}, {}, 0

    def current(self) -> Optional[dict]:
        """The running hour so far, in the same shape as a written line."""
        return self._record(texts_always=True) if self._samples else None

    def _record(self, texts_always: bool) -> dict:
        day = datetime.fromtimestamp(self._hour * HOUR_S).date()
        baseline = texts_always or day != self._written_day
        devices = {}
        for name, device in sorted(self._devices.items()):
            written = self._written_texts.get(name, {})
            texts = {field: text for field, text in device.texts.items() if baseline or written.get(field) != text}
            entry = {"c": {field: [round(a, 3), round(b, 3)] for field, (a, b) in device.counters.items()},
                     "v": {field: stats.summary() for field, stats in device.values.items()},
                     "off": round(device.offline_s)}
            if texts:
                entry["x"] = texts
            devices[name] = entry
        return {"t": self._hour * HOUR_S, "n": self._samples, "dev": devices,
                "pi": {field: stats.summary() for field, stats in self._pi.items()}}

    def _finish(self) -> None:
        record = self._record(texts_always=False)
        self._carry = {name: device.ends() for name, device in self._devices.items()}
        if self._log:
            self._log.append(record)
        for name, device in self._devices.items():
            self._written_texts.setdefault(name, {}).update(device.texts)
        self._written_day = datetime.fromtimestamp(self._hour * HOUR_S).date()


def month_of(t: float) -> str:
    return datetime.fromtimestamp(t).strftime("%Y-%m")


def _month_index(month: str) -> int:
    year, number = month.split("-")
    return int(year) * 12 + int(number) - 1


class MonthlyLog:
    """Appends hour lines to `<YYYY-MM>.jsonl` in `directory`; keeps `keep_months`,
    and deletes the oldest months while the disk has less than `min_free_bytes` free."""

    def __init__(self, directory: Path, keep_months: int = 48, min_free_bytes: int = 500_000_000,
                 free_bytes: Callable[[Path], int] = lambda path: shutil.disk_usage(path).free):
        self._directory = directory
        self._keep_months = keep_months
        self._min_free_bytes = min_free_bytes
        self._free_bytes = free_bytes

    def months(self) -> List[str]:
        if not self._directory.is_dir():
            return []
        return sorted(path.stem for path in self._directory.glob("????-??.jsonl"))

    def path(self, month: str) -> Path:
        return self._directory / f"{month}.jsonl"

    def append(self, record: dict) -> None:
        month = month_of(record["t"])
        path = self.path(month)
        line = json.dumps(record, separators=(",", ":")) + "\n"
        try:
            self._directory.mkdir(parents=True, exist_ok=True)
            with open(path, "ab") as file:
                if file.tell() and not _ends_with_newline(path):
                    line = "\n" + line  # the previous line was cut off (power loss)
                file.write(line.encode())
                file.flush()
                os.fsync(file.fileno())
        except OSError as error:
            print(f"hour summary not saved: {error}")
            return
        self.clean(month)

    def clean(self, current: str) -> None:
        months = [month for month in self.months() if month != current]
        oldest_kept = _month_index(current) - self._keep_months + 1
        for month in [month for month in months if _month_index(month) < oldest_kept]:
            self._remove(month, "older than the retention")
            months.remove(month)
        while months and self._free_bytes(self._directory) < self._min_free_bytes:
            self._remove(months.pop(0), "disk almost full")

    def _remove(self, month: str, reason: str) -> None:
        try:
            self.path(month).unlink()
            print(f"removed hour summaries of {month}: {reason}")
        except OSError as error:
            print(f"could not remove hour summaries of {month}: {error}")

    def read(self, since: float = 0) -> Iterator[dict]:
        """Hour lines from `since` on, oldest first; broken lines are skipped."""
        first = month_of(since) if since else ""
        for month in self.months():
            if month < first:
                continue
            try:
                lines = self.path(month).read_text().splitlines()
            except OSError:
                continue
            for line in lines:
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if isinstance(record, dict) and record.get("t", 0) >= since:
                    yield record


def _ends_with_newline(path: Path) -> bool:
    with open(path, "rb") as file:
        file.seek(-1, os.SEEK_END)
        return file.read(1) == b"\n"


class DayCounters:
    """Every running total of every device at the first reading of the day, so the web
    can show today's energy per counter (day/night, per battery). Written once a day,
    and when a new device first answers.

    `seed`: start totals of the P1 meter that are already known for today (the panel's
    day start), used when this file is created in the middle of a day.
    """

    METER_SEED_FIELDS = ("energy_import_kwh", "energy_export_kwh", "gas_m3")

    def __init__(self, path: Path, today: Callable[[], date] = date.today):
        self._path = path
        self._today = today
        self._date, self._counters = self._load()

    def _load(self):
        try:
            data = json.loads(self._path.read_text())
            return data["date"], {name: dict(values) for name, values in data["counters"].items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None, {}

    def start(self, readings: Dict[str, dict], seed: Optional[Dict[str, float]] = None) -> Dict[str, Dict[str, float]]:
        today = self._today().isoformat()
        changed = False
        if self._date != today:
            first_run = self._date is None
            self._date, self._counters, changed = today, {}, True
        else:
            first_run = False
        for name, reading in readings.items():
            if name not in self._counters:
                counters = {field: value for field, value in flatten(reading).items() if _number(value) and is_counter(field)}
                if first_run and seed and name.startswith("p1meter-"):
                    counters = {field: value for field, value in counters.items() if not field.endswith(("_t1_kwh", "_t2_kwh"))}
                    counters.update({field: value for field, value in seed.items() if value is not None})
                self._counters[name], changed = counters, True
        if changed:
            self._save()
        return self._counters

    def _save(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self._path.with_name(self._path.name + ".tmp")
            temporary.write_text(json.dumps({"date": self._date, "counters": self._counters}))
            os.replace(temporary, self._path)
        except OSError as error:
            print(f"day counters not saved: {error}")
