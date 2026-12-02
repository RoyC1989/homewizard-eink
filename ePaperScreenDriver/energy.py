"""Values derived from one snapshot of readings. Pure functions, no I/O.

Sign convention (HomeWizard): power_w > 0 means taking power in, i.e. grid
import for the meter and charging for a battery.
"""
from dataclasses import dataclass
from typing import Optional, Tuple

from devices import role_of
from homewizard import Snapshot
from texts import Texts

ACTIVE_W = 30  # below this the batteries count as idle


@dataclass(frozen=True)
class BatteryRow:
    name: str
    soc: Optional[float]  # None while the battery is offline


@dataclass(frozen=True)
class Totals:
    import_kwh: float
    export_kwh: float
    gas_m3: Optional[float]

    def minus(self, other: "Totals") -> "Totals":
        gas = None if self.gas_m3 is None or other.gas_m3 is None else self.gas_m3 - other.gas_m3
        return Totals(self.import_kwh - other.import_kwh, self.export_kwh - other.export_kwh, gas)


@dataclass(frozen=True)
class Summary:
    grid_w: float
    battery_w: float  # online batteries together
    soc: Optional[float]  # average charge of the online batteries
    kwh_left: Optional[float]
    capacity_kwh: float  # of the online batteries
    rows: Tuple[BatteryRow, ...]
    totals: Totals
    mode: Optional[str]
    target_w: Optional[float]
    tariff: Optional[int] = None  # 1 or 2; what they mean depends on the country (country.py)
    quarter_w: Optional[float] = None  # average of the running quarter-hour
    peak_w: Optional[float] = None  # highest quarter-hour this month
    meter_offline_since: Optional[float] = None  # epoch seconds; the readings are the last good ones

    @property
    def demand_w(self) -> float:
        """House usage minus solar output: > 0 demand, < 0 surplus."""
        return self.grid_w - self.battery_w


def gas_m3(meter: dict) -> Optional[float]:
    for external in meter.get("external", []):
        if external.get("type") == "gas_meter":
            return external.get("value")
    return None


def summarize(snapshot: Snapshot, capacity_kwh: float) -> Optional[Summary]:
    """None until the P1 meter has answered at least once."""
    meters = [name for name in sorted(snapshot.values) if role_of(name) == "meter"]
    if not meters:
        return None
    meter = snapshot.values[meters[0]]
    batteries = [name for name in sorted(snapshot.values) if role_of(name) == "battery"]
    online = [snapshot.values[name] for name in batteries if name not in snapshot.offline]
    rows = tuple(BatteryRow(name, None if name in snapshot.offline else snapshot.values[name].get("state_of_charge_pct"))
                 for name in batteries)
    charges = [battery["state_of_charge_pct"] for battery in online if "state_of_charge_pct" in battery]
    soc = sum(charges) / len(charges) if charges else None
    group = snapshot.battery_group or {}
    return Summary(
        grid_w=meter.get("power_w", 0),
        battery_w=sum(battery.get("power_w", 0) for battery in online),
        soc=soc,
        kwh_left=None if soc is None else soc / 100 * capacity_kwh * len(charges),
        capacity_kwh=capacity_kwh * len(charges),
        rows=rows,
        totals=Totals(meter.get("energy_import_kwh", 0), meter.get("energy_export_kwh", 0), gas_m3(meter)),
        mode=group.get("mode"),
        target_w=group.get("target_power_w"),
        tariff=meter.get("tariff"),
        quarter_w=meter.get("average_power_15m_w"),
        peak_w=meter.get("monthly_power_peak_w"),
        meter_offline_since=snapshot.offline_since.get(meters[0]),
    )


QUARTER_S = 900  # the capacity tariff counts per quarter-hour (:00, :15, :30, :45)
BILLED_MINIMUM_W = 2500  # the capacity tariff bills at least 2.5 kW


def quarter_room_w(summary: Summary, now: float) -> Optional[float]:
    """Average import still allowed for the rest of this quarter-hour without a new monthly peak.

    The meter's quarter-hour value is the energy so far divided by the whole quarter
    (it starts at 0 at every quarter), so the unused part of the budget can be spread
    over the time that is left.
    """
    if summary.quarter_w is None or summary.peak_w is None:
        return None
    limit = max(summary.peak_w, BILLED_MINIMUM_W)
    left_s = QUARTER_S - now % QUARTER_S
    return max(0.0, (limit - summary.quarter_w) * QUARTER_S / left_s)


def _duration(hours: float, text: Texts) -> str:
    if hours >= 24:
        return text("duration_long")
    minutes = round(hours * 60 / 10) * 10  # 10-minute steps: fewer screen changes
    return text("duration", hours=minutes // 60, minutes=minutes % 60)


def battery_note(summary: Summary, average_battery_w: Optional[float], text: Texts) -> str:
    """'empty ±3h20', 'full ±1h10', or why the batteries are idle."""
    if summary.soc is None:
        return ""
    average = average_battery_w or 0
    if average < -ACTIVE_W:
        return text("empty_in", duration=_duration(summary.kwh_left / (-average / 1000), text))
    if average > ACTIVE_W:
        return text("full_in", duration=_duration((summary.capacity_kwh - summary.kwh_left) / (average / 1000), text))
    target = summary.target_w or 0
    if summary.soc <= 1 and target < -ACTIVE_W:
        return text("empty_short_of", watts=-target)
    if summary.soc >= 99 and target > ACTIVE_W:
        return text("full_left_over", watts=target)
    return ""
    average = average_battery_w or 0
    if average < -ACTIVE_W:
        return "leeg " + _duration(summary.kwh_left / (-average / 1000))
    if average > ACTIVE_W:
        return "vol " + _duration((summary.capacity_kwh - summary.kwh_left) / (average / 1000))
    target = summary.target_w or 0
    if summary.soc <= 1 and target < -ACTIVE_W:
        return f"leeg, {-target:.0f} W tekort"
    if summary.soc >= 99 and target > ACTIVE_W:
        return f"vol, {target:.0f} W over"
    return ""
