"""Sample readings, shaped like the real v2 API responses."""
from homewizard import Snapshot

METER_NAME = "p1meter-0A1B2C"
BATTERY_NAME = "battery-A1B2C3"
METER = {
    "energy_import_kwh": 8223.198,
    "energy_export_kwh": 7732.501,
    "power_w": 401,
    "voltage_l1_v": 228.2,
    "monthly_power_peak_w": 3121,
    "external": [{"type": "gas_meter", "value": 2850.478, "unit": "m3"}],
}
BATTERY = {"power_w": -350, "state_of_charge_pct": 64}


def snapshot(meter=None, battery=None, offline=(), extra_batteries=None, group=None, offline_since=None):
    values = {METER_NAME: dict(METER if meter is None else meter),
              BATTERY_NAME: dict(BATTERY if battery is None else battery)}
    values.update(extra_batteries or {})
    return Snapshot(values, set(offline), dict(offline_since or {}), battery_group=group)
