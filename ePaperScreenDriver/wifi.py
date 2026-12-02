"""Wi-Fi signal of the Pi itself, read from /proc/net/wireless (no subprocess)."""
from pathlib import Path
from typing import Optional

PROC_PATH = Path("/proc/net/wireless")
BAR_LIMITS_DBM = (-80, -70, -60, -50)  # at or above each limit: one more bar


def parse_dbm(text: str, interface: str = "wlan0") -> Optional[float]:
    """Signal level in dBm, or None when the interface is not listed."""
    for line in text.splitlines():
        name, _, rest = line.partition(":")
        if name.strip() == interface:
            return float(rest.split()[2].rstrip("."))
    return None


def read_dbm(path: Path = PROC_PATH) -> Optional[float]:
    try:
        return parse_dbm(path.read_text())
    except (OSError, IndexError, ValueError):
        return None


def bars(dbm: Optional[float]) -> Optional[int]:
    """0-4 bars, None without Wi-Fi."""
    if dbm is None:
        return None
    return sum(dbm >= limit for limit in BAR_LIMITS_DBM)
