import unittest
from datetime import datetime

import texts
from country import COUNTRIES
from energy import summarize
from history import SLOT_S, Point
from pairing import Item
from render import BATTERY_DIVIDER_X, GRAPH_BOTTOM, GRAPH_LEFT, GRAPH_RIGHT, GRAPH_TOP, HEIGHT, WIDTH, View, _header_info, font, render, render_pairing
from tests.fixtures import BATTERY_NAME, METER, METER_NAME, snapshot

NOW = datetime(2026, 11, 30, 20, 15)
NL = texts.load("nl")
BE = COUNTRIES["BE"]
HEADER_RIGHT = (180, 0, WIDTH, 14)
HEADER_INFO = (102, 0, 180, 14)
NOW_LABEL = (0, 15, 146, 27)
GRAPH_AREA = (0, 76, 272, 117)
FIRST_CHECKBOX = (6, 45, 17, 56)
SECOND_BAR_ROW = (260, 38, 293, 44)  # bar of battery 4 in the compact layout


def view(**changes):
    values = dict(now=NOW, summary=summarize(snapshot(), 2.7), texts=NL, country=BE)
    values.update(changes)
    return View(**values)


def blank(image, box):
    return image.crop(box).point(lambda p: 255 - p).getbbox() is None


class RenderTest(unittest.TestCase):
    def test_draws_a_frame_the_size_of_the_panel(self):
        # Given normal readings
        # When a frame is rendered
        image = render(view())

        # Then it is 1-bit and 296x128
        self.assertEqual((image.mode, image.size), ("1", (WIDTH, HEIGHT)))

    def test_a_sustained_overload_shows_a_tag_in_the_header(self):
        # Given a frame without warnings
        calm = render(view())

        # When the CPU has been overloaded for a while
        busy = render(view(warnings=("CPU",)))

        # Then the header changes
        self.assertNotEqual(calm.crop(HEADER_RIGHT).tobytes(), busy.crop(HEADER_RIGHT).tobytes())

    def test_an_offline_device_is_counted_in_the_header(self):
        # Given a frame with everything online
        online = render(view())

        # When the battery is offline
        offline = render(view(summary=summarize(snapshot(offline={BATTERY_NAME}), 2.7), offline=1))

        # Then the header changes
        self.assertNotEqual(online.crop(HEADER_RIGHT).tobytes(), offline.crop(HEADER_RIGHT).tobytes())

    def test_a_quarter_hour_heading_for_a_new_peak_is_tagged(self):
        # Given a quarter-hour start with plenty of room below the 3.1 kW peak
        calm = render(view(summary=summarize(snapshot(meter=dict(METER, average_power_15m_w=0)), 2.7)))

        # When so much was used that the current 401 W import would pass the peak
        near = render(view(summary=summarize(snapshot(meter=dict(METER, average_power_15m_w=3000)), 2.7)))

        # Then the header shows far more black (the inverted tag)
        def black(image):
            return image.crop(HEADER_INFO).histogram()[0]
        self.assertGreater(black(near), 3 * black(calm))

    def test_a_silent_meter_is_announced_after_a_minute(self):
        # Given a meter that went silent 30 s ago
        def frame(seconds_ago):
            data = snapshot(offline={METER_NAME}, offline_since={METER_NAME: NOW.timestamp() - seconds_ago})
            return render(view(summary=summarize(data, 2.7))).crop(NOW_LABEL)
        early = frame(30)

        # When it has been silent for two minutes
        late = frame(120)

        # Then the label changes from the normal one
        self.assertEqual(early.tobytes(), render(view()).crop(NOW_LABEL).tobytes())
        self.assertNotEqual(early.tobytes(), late.tobytes())

    def test_the_default_battery_mode_is_not_shown(self):
        # Given a frame without battery group data
        plain = render(view())

        # When the batteries report the default mode "zero"
        zero = render(view(summary=summarize(snapshot(group={"mode": "zero"}), 2.7)))

        # Then the header is unchanged
        self.assertEqual(plain.crop(HEADER_INFO).tobytes(), zero.crop(HEADER_INFO).tobytes())

    def test_wifi_bars_appear_in_the_header(self):
        # Given a frame without Wi-Fi information
        without = render(view())

        # When the signal has three bars
        with_bars = render(view(wifi_bars=3))

        # Then the header changes
        self.assertNotEqual(without.crop(HEADER_RIGHT).tobytes(), with_bars.crop(HEADER_RIGHT).tobytes())

    def test_history_points_appear_in_the_graph(self):
        # Given a frame without history
        empty = render(view())

        # When an hour of 1 kW import is added
        start = NOW.timestamp() - 3600
        points = tuple(Point(start + i * SLOT_S, 1000, 50) for i in range(3600 // SLOT_S))
        filled = render(view(history=points))

        # Then the graph area changes
        self.assertNotEqual(empty.crop(GRAPH_AREA).tobytes(), filled.crop(GRAPH_AREA).tobytes())

    def test_the_header_shows_only_the_monthly_peak_for_the_capacity_tariff(self):
        # Given a meter reporting a 3.1 kW monthly peak
        summary = summarize(snapshot(), 2.7)

        # When the header info is built
        first, _alert = next(_header_info(summary, NOW.timestamp(), NL, BE))

        # Then it names the peak and nothing else
        self.assertEqual(first, "piek 3.1 kW")

    def test_the_zero_line_stays_visible_between_import_and_export(self):
        # Given an hour of alternating full-scale import and export
        start = NOW.timestamp() - 3600
        points = tuple(Point(start + i * SLOT_S, 1000 if i % 2 else -1000, None)
                       for i in range(3600 // SLOT_S))

        # When the graph is drawn
        image = render(view(history=points))

        # Then one row is black across the whole graph, with white rows right above and below it
        def row(y):
            return [image.getpixel((x, y)) for x in range(GRAPH_LEFT, GRAPH_RIGHT + 1)]
        zero_y = next(y for y in range(GRAPH_TOP + 1, GRAPH_BOTTOM) if not any(row(y)))
        self.assertTrue(all(row(zero_y - 1)) and all(row(zero_y + 1)))

    def test_a_third_and_fourth_battery_get_their_own_bar(self):
        # Given a frame with two batteries
        extra = {"battery-AAAA01": {"power_w": 0, "state_of_charge_pct": 30}}
        two = render(view(summary=summarize(snapshot(extra_batteries=extra), 2.7)))

        # When two more batteries are added
        extra.update({"battery-BBBB02": {"power_w": 0, "state_of_charge_pct": 90},
                      "battery-CCCC03": {"power_w": 0, "state_of_charge_pct": 60}})
        four = render(view(summary=summarize(snapshot(extra_batteries=extra), 2.7)))

        # Then a second row of bars appears
        self.assertTrue(blank(two, SECOND_BAR_ROW))
        self.assertFalse(blank(four, SECOND_BAR_ROW))

    def test_waits_for_the_meter_without_crashing(self):
        # Given no meter reading yet
        # When a frame is rendered
        image = render(View(now=NOW))

        # Then the body is not blank
        self.assertFalse(blank(image, (0, 13, WIDTH, HEIGHT)))

    def test_extreme_values_still_render(self):
        # Given readings far outside every scale
        extreme = summarize(snapshot(meter={"power_w": -20000}, battery={"power_w": 9000, "state_of_charge_pct": 150}), 2.7)
        points = (Point(NOW.timestamp() - SLOT_S, -20000, 150),)

        # When a frame is rendered
        image = render(view(summary=extreme, history=points))

        # Then it is still a full frame
        self.assertEqual(image.size, (WIDTH, HEIGHT))


class RenderPairingTest(unittest.TestCase):
    def test_a_paired_device_shows_a_check_mark(self):
        # Given a checklist with one waiting battery
        waiting = render_pairing([Item("battery-D4E5F6", False)], 600, View(now=NOW))

        # When that battery is paired
        paired = render_pairing([Item("battery-D4E5F6", True)], 600, View(now=NOW))

        # Then its checkbox differs
        self.assertNotEqual(waiting.crop(FIRST_CHECKBOX).tobytes(), paired.crop(FIRST_CHECKBOX).tobytes())


if __name__ == "__main__":
    unittest.main()


class CountryAndLanguageTest(unittest.TestCase):
    def header(self, country, language="nl", tariff=1):
        summary = summarize(snapshot(meter=dict(METER, tariff=tariff)), 2.7)
        return [text for text, _alert in _header_info(summary, NOW.timestamp(), texts.load(language), COUNTRIES[country])]

    def test_without_the_capacity_tariff_no_peak_is_shown(self):
        # Given a Dutch home (no capacity tariff), When the header is built, Then it has no peak
        self.assertFalse(any("piek" in text for text in self.header("NL")))

    def test_a_dutch_meter_calls_tariff_1_low(self):
        # Given a Dutch meter on tariff 1, Then it is the low tariff, not the day tariff
        self.assertIn("dal", self.header("NL"))

    def test_a_belgian_meter_calls_tariff_1_day(self):
        self.assertIn("dag", self.header("BE"))

    def test_an_unknown_country_names_no_tariff(self):
        self.assertEqual(self.header("none"), [])

    def test_the_header_follows_the_language(self):
        # Given a Belgian home, When the header is built in English, Then it says "peak" and "day"
        self.assertEqual(self.header("BE", "en")[:2], ["peak 3.1 kW", "day"])

    def test_every_language_renders_every_screen(self):
        # Given each language file, When the main and pairing screens are drawn, Then no text is missing
        for code in texts.languages():
            with self.subTest(code):
                render(view(texts=texts.load(code)))
                render_pairing([Item("battery-TEST", False)], 300, view(texts=texts.load(code)))

    def test_the_meter_gone_label_fits_left_of_the_battery_column(self):
        # Given each language, When the meter has been silent, Then its inverted label ends before the divider
        for code in texts.languages():
            with self.subTest(code):
                label = texts.load(code)("meter_gone_since", time="23:59")
                self.assertLess(font(11).getlength(label) + 5, BATTERY_DIVIDER_X)
