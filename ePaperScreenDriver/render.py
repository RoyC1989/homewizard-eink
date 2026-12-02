"""Draws one screen frame (296x128, 1-bit).

Pure: no hardware, no network. Same input gives the same image.

Texts come from lang/<language>.json; the monthly peak and the tariff names depend on the country.

Layout:   header  - time, monthly peak (inverted when this quarter-hour heads past it), tariff, unusual battery mode,
                    warnings, offline/unpaired counts, Wi-Fi bars
          now     - demand (house minus solar) | batteries
          today   - import, export, gas since midnight
          graph   - grid power, last 12 h, with battery charge as dotted line; the 0 W line has a
                    white gap on both sides so it stays visible between import and export bars
"""
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache
from typing import Mapping, Optional, Sequence, Tuple

from PIL import Image, ImageDraw, ImageFont

import texts as texts_module
from country import COUNTRIES, DEFAULT_COUNTRY, Country
from devices import label_of, role_labels, short_name
from energy import ACTIVE_W, Summary, Totals, quarter_room_w
from history import SLOT_COUNT, SLOT_S, Point
from pairing import Item
from texts import Texts

WIDTH, HEIGHT = 296, 128
FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
PAIRING_MAX_ROWS = 6
MODES = {"standby": "mode_standby", "to_full": "mode_to_full"}  # default "zero" is not shown
HEADER_INFO_X = 102
BATTERY_DIVIDER_X = 146  # line between "now" and the batteries
STALE_S = 60  # meter silent this long: say so instead of showing old values as current

GRAPH_LEFT, GRAPH_TOP, GRAPH_BOTTOM = 1, 77, 116  # time labels below, y 118-127
GRAPH_RIGHT = GRAPH_LEFT + SLOT_COUNT - 1  # power axis right of it, next to the newest value
AXIS_X = GRAPH_RIGHT + 1
SCALE_STEP_W = 500
ZERO_GAP = 1  # white rows on each side of the 0 W line, so bars never merge into it


@dataclass(frozen=True)
class View:
    now: datetime
    summary: Optional[Summary] = None  # None: no meter reading yet
    today: Optional[Totals] = None
    battery_note: str = ""
    history: Tuple[Point, ...] = ()
    warnings: Tuple[str, ...] = ()  # sustained "CPU" / "RAM" overload
    offline: int = 0
    unpaired: int = 0
    names: Mapping[str, str] = field(default_factory=dict)  # own device names
    wifi_bars: Optional[int] = None  # 0-4, None without Wi-Fi
    texts: Texts = field(default_factory=texts_module.load)  # the screen's language
    country: Country = COUNTRIES[DEFAULT_COUNTRY]


@lru_cache(maxsize=None)
def font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(FONT_PATH, size)


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def render(view: View) -> Image.Image:
    image, draw = _frame(view)
    if view.summary is None:
        draw.text((4, 45), view.texts("waiting_for_meter"), font=font(11))
        return image
    _draw_now(draw, view.summary, view.now, view.texts)
    _draw_batteries(draw, view.summary, view.battery_note, view.names, view.texts)
    draw.line((0, 61, WIDTH - 1, 61))
    if view.today:
        _draw_today(draw, view.today, view.texts)
    draw.line((0, 75, WIDTH - 1, 75))
    _draw_graph(draw, view.history, view.now.timestamp(), view.texts)
    return image


def render_pairing(items: Sequence[Item], remaining_s: float, view: View) -> Image.Image:
    """Checklist of devices; each one is checked off once its button was pressed."""
    image, draw = _frame(view)
    text = view.texts
    draw.text((3, 16), text("pairing_line_1"), font=font(11))
    draw.text((3, 28), text("pairing_line_2"), font=font(11))
    remaining = text("pairing_minutes_left", minutes=max(1, round(remaining_s / 60)))
    draw.text((WIDTH - 3 - draw.textlength(remaining, font=font(11)), 16), remaining, font=font(11))
    for row, item in enumerate(list(items)[:PAIRING_MAX_ROWS]):
        y = 44 + row * 14
        draw.rectangle((6, y + 1, 16, y + 11))
        if item.paired:
            draw.line((8, y + 6, 11, y + 9))
            draw.line((11, y + 9, 15, y + 2))
        draw.text((22, y), label_of(item.name, view.names, role_labels(text)), font=font(12))
        draw.text((190, y + 1), text("pairing_done" if item.paired else "pairing_waiting"), font=font(11))
    if len(items) > PAIRING_MAX_ROWS:
        draw.text((22, 44 + PAIRING_MAX_ROWS * 14), text("pairing_more", count=len(items) - PAIRING_MAX_ROWS), font=font(10))
    return image


def _right_text(draw: ImageDraw.ImageDraw, right: float, y: int, text: str, size: int) -> float:
    """Draw text ending at `right`; returns where it starts."""
    left = right - draw.textlength(text, font=font(size))
    draw.text((left, y), text, font=font(size))
    return left


def _frame(view: View):
    image = Image.new("1", (WIDTH, HEIGHT), 255)
    draw = ImageDraw.Draw(image)
    now = view.now
    draw.text((2, 0), f"{now:%H:%M} {view.texts.items('weekdays')[now.weekday()]} {now:%d/%m}", font=font(11))
    right = WIDTH - 2
    if view.wifi_bars is not None:
        right = _draw_wifi(draw, right, view.wifi_bars) - 5
    status = []
    if view.offline:
        status.append(view.texts("status_offline", count=view.offline))
    if view.unpaired:
        status.append(view.texts("status_unpaired", count=view.unpaired))
    if status:
        right = _right_text(draw, right, 1, "  ".join(status), 10) - 4
    for name in reversed(view.warnings):  # sustained overload, e.g. [CPU]
        right = _draw_tag(draw, right, name) - 3
    if view.summary:  # left to right, each only when it still fits
        left = HEADER_INFO_X
        for text, alert in _header_info(view.summary, view.now.timestamp(), view.texts, view.country):
            width = draw.textlength(text, font=font(10)) + (4 if alert else 0)
            if left + width > right - 4:
                break
            if alert:
                _draw_tag(draw, left + width, text)
            else:
                draw.text((left, 1), text, font=font(10))
            left += width + 6
    draw.line((0, 14, WIDTH - 1, 14))
    return image, draw


def _header_info(summary: Summary, now: float, text: Texts, country: Country):
    """(text, alert) pairs: monthly peak (capacity tariff), tariff, unusual battery mode."""
    if country.capacity_tariff and summary.peak_w is not None:
        room = quarter_room_w(summary, now)  # None without the meter's quarter-hour value
        # alert: going on like this, this quarter-hour sets a new monthly peak
        yield text("peak", kw=summary.peak_w / 1000), room is not None and room <= max(summary.grid_w, 0)
    if summary.tariff in country.tariffs:
        yield text(country.tariffs[summary.tariff]), False
    if summary.mode and summary.mode != "zero":
        yield (text(MODES[summary.mode]) if summary.mode in MODES else summary.mode), False


def _draw_tag(draw: ImageDraw.ImageDraw, right: float, text: str) -> float:
    """Inverted text ending at `right`; returns where it starts."""
    width = draw.textlength(text, font=font(10)) + 4
    draw.rectangle((right - width, 0, right, 13), fill=0)
    draw.text((right - width + 2, 1), text, font=font(10), fill=255)
    return right - width


def _draw_wifi(draw: ImageDraw.ImageDraw, right: int, bars: int) -> int:
    """Four rising signal bars ending at `right`, missing ones as a flat line; returns where they start."""
    left = right - 10
    for index in range(4):
        x = left + index * 3
        top = 10 - 3 * index if index < bars else 12
        draw.rectangle((x, top, x + 1, 12), fill=0)
    return left


def _draw_now(draw: ImageDraw.ImageDraw, summary: Summary, now: datetime, text: Texts) -> None:
    demand = summary.demand_w
    since = summary.meter_offline_since
    if since is not None and now.timestamp() - since >= STALE_S:
        label = text("meter_gone_since", time=f"{datetime.fromtimestamp(since):%H:%M}")
        width = draw.textlength(label, font=font(11)) + 4
        draw.rectangle((1, 15, 1 + width, 27), fill=0)
        draw.text((3, 16), label, font=font(11), fill=255)
    else:
        draw.text((3, 16), text("demand" if demand >= 0 else "surplus"), font=font(11))
    draw.text((3, 28), f"{abs(demand):.0f} W", font=font(20))
    draw.text((3, 49), text("grid_and_battery", grid_w=summary.grid_w, battery_w=summary.battery_w), font=font(10))
    draw.line((BATTERY_DIVIDER_X, 17, BATTERY_DIVIDER_X, 59))


MAX_BATTERIES = 4  # HomeWizard supports up to four Plug-In Batteries


def _draw_batteries(draw: ImageDraw.ImageDraw, summary: Summary, note: str, names: Mapping[str, str],
                    text: Texts) -> None:
    """Up to 2 batteries: one row of bars, state and note on separate lines.
    3-4 batteries: a 2x2 grid of smaller bars, state and note share one line."""
    x, right = 150, WIDTH - 3
    if not summary.rows:
        draw.text((x, 16), text("no_battery"), font=font(11))
        return
    if summary.soc is None:
        draw.text((x, 16), text("battery_offline"), font=font(11))
    else:
        draw.text((x, 16), text("battery_charge", soc=summary.soc), font=font(11))
        _right_text(draw, right, 16, f"{summary.kwh_left:.1f} kWh", 11)
    power = summary.battery_w
    if len(summary.rows) <= 2:
        for column, row in enumerate(summary.rows):
            _draw_battery_bar(draw, x + column * 73, 28, row, names, text, name_chars=6, bar_height=8, size=9)
        state = (text("discharging", watts=-power) if power < -ACTIVE_W
                 else text("charging", watts=power) if power > ACTIVE_W else text("standby"))
        draw.text((x, 39), state, font=font(10))
        draw.text((x, 50), note, font=font(10))
        return
    for index, row in enumerate(summary.rows[:MAX_BATTERIES]):
        _draw_battery_bar(draw, x + index % 2 * 73, 28 + index // 2 * 9, row, names, text,
                          name_chars=6, bar_height=6, size=8)
    state = (text("discharging_short", watts=-power) if power < -ACTIVE_W
             else text("charging", watts=power) if power > ACTIVE_W else "")
    line = "  ".join(part for part in (state, note) if part) or text("standby")
    size = 10 if draw.textlength(line, font=font(10)) <= right - x else 9
    draw.text((x, 48), line, font=font(size))


def _draw_battery_bar(draw: ImageDraw.ImageDraw, left: int, top: int, row, names: Mapping[str, str], text: Texts,
                      name_chars: int, bar_height: int, size: int) -> None:
    """Name, then a charge bar (or "off") in a 70 px wide cell."""
    draw.text((left, top), short_name(row.name, names)[:name_chars], font=font(size))
    bar_left = left + 37
    bar_top = top + 2
    if row.soc is None:
        draw.text((bar_left + 8, top), text("battery_off"), font=font(size))
        return
    draw.rectangle((bar_left, bar_top, bar_left + 32, bar_top + bar_height - 1))
    filled = round(clamp(row.soc, 0, 100) / 100 * 30)
    if filled:
        draw.rectangle((bar_left + 1, bar_top + 1, bar_left + 1 + filled, bar_top + bar_height - 2), fill=0)


def _draw_today(draw: ImageDraw.ImageDraw, today: Totals, text: Texts) -> None:
    line = text("today", import_kwh=today.import_kwh, export_kwh=today.export_kwh)
    if today.gas_m3 is not None:
        line += text("today_gas", gas_m3=today.gas_m3)
    draw.text((3, 62), line, font=font(10))


def _scale(values: Sequence[float]) -> float:
    """Round the largest value up to a multiple of SCALE_STEP_W (0 if none is positive)."""
    largest = max(values, default=0)
    return max(0, -(-largest // SCALE_STEP_W) * SCALE_STEP_W)


def _draw_graph(draw: ImageDraw.ImageDraw, points: Sequence[Point], now: float, text: Texts) -> None:
    up = max(_scale([p.grid_w for p in points]), SCALE_STEP_W)
    down = _scale([-p.grid_w for p in points])
    height = GRAPH_BOTTOM - GRAPH_TOP
    zero_y = GRAPH_TOP + round(height * up / (up + down))

    # axes, power labels right (next to "now"), time labels below
    draw.line((AXIS_X, GRAPH_TOP, AXIS_X, GRAPH_BOTTOM))
    draw.line((GRAPH_LEFT, zero_y, AXIS_X + 1, zero_y))  # pokes through the axis, pointing at the "0"
    label_x = AXIS_X + 3
    draw.text((label_x, clamp(zero_y - 5, GRAPH_TOP - 2, GRAPH_BOTTOM - 8)), "0", font=font(9))
    if zero_y - GRAPH_TOP > 10:
        draw.text((label_x, GRAPH_TOP - 2), f"{up / 1000:g}k", font=font(9))
    if down and GRAPH_BOTTOM - zero_y > 10:
        draw.text((label_x, GRAPH_BOTTOM - 8), f"-{down / 1000:g}k", font=font(9))
    for hours_ago in (12, 9, 6, 3, 0):
        tick_x = GRAPH_RIGHT - hours_ago * 3600 // SLOT_S
        draw.line((tick_x, GRAPH_BOTTOM, tick_x, GRAPH_BOTTOM + 2))
        label = text("hours_ago", hours=hours_ago) if hours_ago else text("now")
        width = draw.textlength(label, font=font(9))
        left = clamp(tick_x - width / 2, 0, WIDTH - 2 - width)
        draw.text((left, GRAPH_BOTTOM + 2), label, font=font(9))
    if not points:
        draw.text((GRAPH_LEFT + 50, GRAPH_TOP + 12), text("graph_fills"), font=font(10))
        return

    now_slot = int(now // SLOT_S)
    for point in points:
        x = GRAPH_RIGHT - (now_slot - int(point.t // SLOT_S)) + 1
        if x < GRAPH_LEFT or x > GRAPH_RIGHT:
            continue
        bar = _bar(point.grid_w, up, down, zero_y)
        if bar:
            draw.line((x, bar[0], x, bar[1]))
        # battery charge 0..100 % over the full height, dotted; white where it crosses a bar
        if point.soc is not None and x % 2 == 0:
            soc_y = GRAPH_BOTTOM - round(clamp(point.soc, 0, 100) / 100 * height)
            inside_bar = bar is not None and bar[0] <= soc_y <= bar[1]
            draw.point((x, soc_y), fill=255 if inside_bar else 0)


def _bar(grid_w: float, up: float, down: float, zero_y: int) -> Optional[Tuple[int, int]]:
    """(top, bottom) rows of one bar, import above and export below the 0 W line,
    leaving ZERO_GAP white rows next to it; None when it rounds to nothing."""
    if grid_w >= 0:
        room = zero_y - ZERO_GAP - 1 - GRAPH_TOP
        length = round(clamp(grid_w / up, 0, 1) * room)
        return (zero_y - ZERO_GAP - length, zero_y - ZERO_GAP - 1) if length else None
    room = GRAPH_BOTTOM - zero_y - ZERO_GAP - 1
    length = round(clamp(-grid_w / down, 0, 1) * room) if down else 0
    return (zero_y + ZERO_GAP + 1, zero_y + ZERO_GAP + length) if length > 0 else None
