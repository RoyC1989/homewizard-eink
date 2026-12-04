"""Runtime settings, read from environment variables.

On the device the systemd unit loads them from /etc/default/einkdisplay (optional).
"""
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Mapping, Optional

import texts
from country import DEFAULT_COUNTRY, country
from devices import parse_names
from panels import DEFAULT_PANEL, info


@dataclass(frozen=True)
class Settings:
    panel: str  # EINK_PANEL, a key of panels.PANELS
    language: str  # EINK_LANGUAGE: lang/<language>.json
    country: str  # EINK_COUNTRY: BE, NL or none (country.COUNTRIES)
    poll_interval_s: float
    full_refresh_every: int  # partial updates between two full (flashing) refreshes
    frame_path: Optional[Path]  # copy of the last displayed frame; None disables it
    token_dir: Path
    pairing_window_s: float  # how long the pairing checklist stays up
    battery_kwh: float  # usable capacity of one battery
    history_path: Optional[Path]  # 12-hour graph data (RAM disk); None keeps it in memory only
    state_dir: Path  # small persistent state: the day's starting totals (one write a day)
    token_max_age_days: int  # forget a device that has not answered for this long
    token_grace_s: float  # ... but never within this long after start-up
    device_names: Dict[str, str]  # own names, by device-name ending: {"B2C3": "Garage"}
    names_path: Optional[Path]  # own names set from the web dashboard; they win over device_names
    state_path: Optional[Path]  # live state for the web dashboard (RAM disk); None disables it
    summary_dir: Optional[Path]  # hour summaries, one file per month (SD card); None disables them
    summary_keep_months: int
    min_free_mb: int  # below this much free disk space the oldest months are removed
    debug: bool

    @property
    def pair_request_path(self) -> Optional[Path]:
        """Written by the web dashboard to open the pairing window again; next to the names file."""
        return self.names_path.with_name("pair-request") if self.names_path else None


def _path(value: str) -> Optional[Path]:
    return Path(value) if value else None


def load(env: Mapping[str, str] = os.environ) -> Settings:
    frame_path = env.get("EINK_FRAME_PATH", "/dev/shm/einkdisplay/frame.png")
    history_path = env.get("EINK_HISTORY_PATH", "/dev/shm/einkdisplay/history.json")
    panel = info(env.get("EINK_PANEL", DEFAULT_PANEL))
    language = env.get("EINK_LANGUAGE", texts.DEFAULT_LANGUAGE)
    texts.load(language)  # an unknown language stops the start with a clear message
    return Settings(
        panel=panel.key,
        language=language,
        country=country(env.get("EINK_COUNTRY", DEFAULT_COUNTRY)).code,
        poll_interval_s=max(panel.min_refresh_s, float(env.get("EINK_POLL_INTERVAL", "10"))),
        full_refresh_every=int(env.get("EINK_FULL_REFRESH_EVERY", "180")),
        frame_path=Path(frame_path) if frame_path else None,
        token_dir=Path(env.get("EINK_TOKEN_DIR", "/var/lib/einkdisplay")),
        pairing_window_s=float(env.get("EINK_PAIRING_WINDOW", "600")),
        battery_kwh=float(env.get("EINK_BATTERY_KWH", "2.7")),
        history_path=Path(history_path) if history_path else None,
        state_dir=Path(env.get("EINK_STATE_DIR", "/var/lib/einkdisplay/state")),
        token_max_age_days=int(env.get("EINK_TOKEN_MAX_AGE_DAYS", "7")),
        token_grace_s=float(env.get("EINK_TOKEN_GRACE", "1800")),
        device_names=parse_names(env.get("EINK_DEVICE_NAMES", "")),
        names_path=_path(env.get("EINK_NAMES_PATH", "/var/lib/einkweb/settings.json")),
        state_path=_path(env.get("EINK_STATE_PATH", "/dev/shm/einkdisplay/state.json")),
        summary_dir=_path(env.get("EINK_SUMMARY_DIR", "/var/lib/einkdisplay/history")),
        summary_keep_months=int(env.get("EINK_SUMMARY_KEEP_MONTHS", "48")),
        min_free_mb=int(env.get("EINK_MIN_FREE_MB", "500")),
        debug=env.get("DEBUG") == "1",
    )
