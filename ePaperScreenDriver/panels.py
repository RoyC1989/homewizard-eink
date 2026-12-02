"""The supported e-paper panels, each behind the same small adapter.

A panel cannot report its model (it has no data line back to the Pi), so it is chosen
with EINK_PANEL. `panel_test.py` shows a test image with a given driver: the driver
that draws it sharply is the right one.
"""
import importlib
from dataclasses import dataclass
from typing import Callable, Dict, Tuple


@dataclass(frozen=True)
class PanelInfo:
    key: str  # the EINK_PANEL value
    name: str
    size: Tuple[int, int]  # landscape, as the layout draws it
    partial_refresh: bool  # can update without the black-white flash
    min_refresh_s: float  # shortest sensible time between two updates
    driver: str  # module with the panel's EPD class
    adapter: Callable  # wraps the EPD into a Panel


class LutPanel:
    """2.9" V1: full and partial refresh differ only in the LUT loaded at init."""

    def __init__(self, epd):
        self._epd = epd

    def show(self, buffer: bytes, full: bool) -> None:
        self._epd.init(self._epd.lut_full_update if full else self._epd.lut_partial_update)
        self._epd.display(buffer)
        self._epd.sleep()


class BasePanel:
    """2.9" V2: a full refresh sets the base; a partial one moves from the frame shown."""

    def __init__(self, epd):
        self._epd = epd
        self._shown = None

    def show(self, buffer: bytes, full: bool) -> None:
        self._epd.init()
        if full or self._shown is None:
            self._epd.display_Base(buffer)
        else:
            self._epd.display_Partial(self._shown, buffer)
        self._epd.sleep()
        self._shown = buffer


PANELS: Dict[str, PanelInfo] = {info.key: info for info in (
    PanelInfo("2in9_v2", '2.9" V2 (sold since 2022)', (296, 128), True, 2, "epd2in9_V2", BasePanel),
    PanelInfo("2in9", '2.9" V1 (older)', (296, 128), True, 2, "epd2in9", LutPanel),
)}
DEFAULT_PANEL = "2in9_v2"


def info(key: str) -> PanelInfo:
    if key not in PANELS:
        raise ValueError(f"unknown panel {key!r}; supported: {', '.join(PANELS)}")
    return PANELS[key]


def open_panel(key: str):
    """The adapter for the real panel (imports the driver, which needs SPI and GPIO)."""
    panel = info(key)
    return panel.adapter(importlib.import_module(panel.driver).EPD())
