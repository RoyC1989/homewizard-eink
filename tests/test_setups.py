"""Other homes than the owner's: every demo setup in every language and country."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

import texts
from country import COUNTRIES
from panel_test import test_image
from panels import PANELS
from render import HEIGHT, WIDTH, render

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import demo  # noqa: E402


class SetupsTest(unittest.TestCase):
    def test_every_setup_renders_in_every_language_and_country(self):
        for setup in demo.SETUPS:
            for language in texts.languages():
                for country in COUNTRIES:
                    with self.subTest(setup=setup, language=language, country=country):
                        image = render(demo.view(setup, language, country))
                        self.assertEqual(image.size, (WIDTH, HEIGHT))

    def test_a_home_without_batteries_says_so(self):
        # Given only a P1 meter, When the summary is made, Then it has no battery rows
        summary = demo.summarize(demo.snapshot("meter-only"), demo.BATTERY_KWH)
        self.assertEqual((summary.rows, summary.soc), ((), None))

    def test_a_home_without_gas_has_no_gas_total(self):
        self.assertIsNone(demo.view("no-gas", "en", "none").today.gas_m3)

    def test_the_web_state_carries_all_three_phases(self):
        # Given a three-phase meter, When the display writes its state for the web
        with tempfile.TemporaryDirectory() as folder:
            demo.write_state("three-phase", "en", "none", Path(folder))
            payload = json.loads((Path(folder) / "state.json").read_text())

        # Then the meter's reading has a voltage per phase
        meter = next(device for device in payload["devices"] if device["name"].startswith("p1meter"))
        self.assertEqual(sorted(key for key in meter["reading"] if key.startswith("voltage_")),
                         ["voltage_l1_v", "voltage_l2_v", "voltage_l3_v"])

    def test_the_web_state_of_every_setup_is_valid_json(self):
        for setup in demo.SETUPS:
            with self.subTest(setup), tempfile.TemporaryDirectory() as folder:
                demo.write_state(setup, "nl", "BE", Path(folder))
                json.loads((Path(folder) / "state.json").read_text())


class PanelTestImageTest(unittest.TestCase):
    def test_every_panel_has_a_test_image_of_its_size(self):
        for key, panel in PANELS.items():
            with self.subTest(key):
                self.assertEqual(test_image(key, "full refresh").size, panel.size)
