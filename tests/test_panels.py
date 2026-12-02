import tempfile
import unittest
from pathlib import Path

import epdconfig
import settings
from panels import PANELS, BasePanel, LutPanel


class FakeGpio:
    """lgpio with a few chips; `labels` by chip number, missing numbers fail to open."""

    class error(Exception):
        pass

    def __init__(self, labels):
        self.labels = labels
        self.closed = []

    def gpiochip_open(self, number):
        if number not in self.labels:
            raise self.error("no such chip")
        return number

    def gpio_get_chip_info(self, handle):
        return 0, 54, f"gpiochip{handle}", self.labels[handle]

    def gpiochip_close(self, handle):
        self.closed.append(handle)


class OpenChipTest(unittest.TestCase):
    def test_a_pi_zero_to_4_uses_its_bcm_controller(self):
        # Given a Pi whose first chip is the SoC's controller
        gpio = FakeGpio({0: "pinctrl-bcm2835", 1: "raspberrypi-exp-gpio"})

        # When the chip is opened
        handle = epdconfig.open_chip(gpio, [0, 1])

        # Then it is chip 0
        self.assertEqual(handle, 0)

    def test_a_pi_5_skips_chips_that_are_not_the_controller(self):
        # Given a Pi 5 on an older kernel, where the RP1 controller is chip 4
        gpio = FakeGpio({0: "gpio-brcmstb@107d508500", 4: "pinctrl-rp1"})

        # When the chip is opened
        handle = epdconfig.open_chip(gpio, [0, 4])

        # Then it is chip 4, and the other one was closed again
        self.assertEqual((handle, gpio.closed), (4, [0]))

    def test_without_a_pi_controller_it_says_so(self):
        # Given a computer with only other GPIO chips
        gpio = FakeGpio({0: "gpio-mockup"})

        # When the chip is opened, Then the error names the cause
        with self.assertRaisesRegex(RuntimeError, "Raspberry Pi"):
            epdconfig.open_chip(gpio, [0, 1])


class ChipNumbersTest(unittest.TestCase):
    def test_aliases_are_skipped_and_numbers_sorted(self):
        # Given /dev with chips 10 and 0 and Pi OS's gpiochip4 alias
        with tempfile.TemporaryDirectory() as folder:
            dev = Path(folder)
            (dev / "gpiochip10").touch()
            (dev / "gpiochip0").touch()
            (dev / "gpiochip4").symlink_to(dev / "gpiochip0")

            # When the chips are listed
            numbers = epdconfig.chip_numbers(dev)

        # Then only the real chips appear, in order
        self.assertEqual(numbers, [0, 10])


class FakeLutEpd:
    lut_full_update = "full"
    lut_partial_update = "partial"

    def __init__(self):
        self.calls = []

    def init(self, lut):
        self.calls.append(("init", lut))

    def display(self, buffer):
        self.calls.append(("display", buffer))

    def sleep(self):
        self.calls.append(("sleep",))


class LutPanelTest(unittest.TestCase):
    def test_a_partial_update_loads_the_partial_lut_then_sleeps(self):
        # Given a V1 panel
        epd = FakeLutEpd()

        # When a frame is shown with a partial refresh
        LutPanel(epd).show(b"frame", full=False)

        # Then the partial LUT is used and the panel goes to sleep
        self.assertEqual(epd.calls, [("init", "partial"), ("display", b"frame"), ("sleep",)])


class FakeBaseEpd:
    def __init__(self):
        self.calls = []

    def init(self):
        self.calls.append(("init",))

    def display_Base(self, buffer):
        self.calls.append(("base", buffer))

    def display_Partial(self, previous, buffer):
        self.calls.append(("partial", previous, buffer))

    def sleep(self):
        self.calls.append(("sleep",))


class BasePanelTest(unittest.TestCase):
    def test_the_first_frame_is_a_full_refresh_even_when_partial_is_asked(self):
        # Given a V2 panel that has shown nothing yet
        epd = FakeBaseEpd()

        # When the first frame comes as a partial update
        BasePanel(epd).show(b"one", full=False)

        # Then it sets the base with a full refresh
        self.assertIn(("base", b"one"), epd.calls)

    def test_a_partial_refresh_starts_from_the_frame_shown(self):
        # Given a V2 panel showing frame "one"
        epd = FakeBaseEpd()
        panel = BasePanel(epd)
        panel.show(b"one", full=True)

        # When frame "two" comes as a partial update
        panel.show(b"two", full=False)

        # Then the panel moves from "one" to "two"
        self.assertEqual(epd.calls[-2], ("partial", b"one", b"two"))


class PanelSettingTest(unittest.TestCase):
    def test_the_default_is_the_panel_sold_today(self):
        self.assertEqual(settings.load({}).panel, "2in9_v2")

    def test_an_unknown_panel_names_the_supported_ones(self):
        with self.assertRaisesRegex(ValueError, "2in9_v2"):
            settings.load({"EINK_PANEL": "7in5"})

    def test_updates_never_come_faster_than_the_panel_allows(self):
        # Given a poll interval below the panel's minimum
        config = settings.load({"EINK_PANEL": "2in9", "EINK_POLL_INTERVAL": "0.5"})

        # Then the panel's minimum is used
        self.assertEqual(config.poll_interval_s, PANELS["2in9"].min_refresh_s)
