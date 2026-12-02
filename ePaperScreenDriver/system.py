"""The Pi's own health: CPU, memory, temperature, power supply, uptime."""
from pathlib import Path
from typing import Callable, Dict, Optional

import psutil

TEMP_PATH = Path("/sys/class/thermal/thermal_zone0/temp")
THROTTLED_PATH = Path("/sys/devices/platform/soc/soc:firmware/get_throttled")
UPTIME_PATH = Path("/proc/uptime")


def _read(path: Path) -> Optional[str]:
    try:
        return path.read_text().strip()
    except OSError:
        return None


def read_temp_c(path: Path = TEMP_PATH) -> Optional[float]:
    text = _read(path)
    try:
        return round(int(text) / 1000, 1) if text else None
    except ValueError:
        return None


def read_throttled(path: Path = THROTTLED_PATH) -> Optional[int]:
    """Firmware flags: bit 0 under-voltage now, bit 16 under-voltage since boot, etc."""
    text = _read(path)
    try:
        return int(text, 16) if text else None
    except ValueError:
        return None


def read_uptime_s(path: Path = UPTIME_PATH) -> Optional[float]:
    text = _read(path)
    try:
        return round(float(text.split()[0])) if text else None
    except (ValueError, IndexError):
        return None


def read_pi(wifi_dbm: Optional[float], cpu_percent: Callable[[], float] = lambda: psutil.cpu_percent(None)) -> Dict[str, float]:
    """Only the values that could be read; `cpu_percent` is the use since the previous call."""
    memory = psutil.virtual_memory()
    values = {
        "cpu_pct": round(cpu_percent(), 1),
        "ram_used_mb": round((memory.total - memory.available) / 2**20),
        "ram_total_mb": round(memory.total / 2**20),
        "temp_c": read_temp_c(),
        "throttled": read_throttled(),
        "uptime_s": read_uptime_s(),
        "wifi_dbm": None if wifi_dbm is None else round(wifi_dbm),
    }
    return {key: value for key, value in values.items() if value is not None}
