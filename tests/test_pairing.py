import unittest

from devices import Found
from pairing import Item, Pairing

METER = Found("p1meter-0A1B2C", "10.0.0.1", "HWE-P1")
BATTERY_A = Found("battery-A1B2C3", "10.0.0.2", "HWE-BAT")
BATTERY_B = Found("battery-D4E5F6", "10.0.0.3", "HWE-BAT")


class FakeStore:
    def __init__(self, *paired):
        self.tokens = {name: "token" for name in paired}

    def devices(self):
        from devices import Device
        return [Device(name, token) for name, token in self.tokens.items()]

    def is_paired(self, name):
        return name in self.tokens

    def add(self, name, token, client_name):
        self.tokens[name] = token


class Buttons:
    """Fake device API: a device returns a token once its button was pressed."""

    def __init__(self):
        self.pressed = set()
        self.asked = []

    def __call__(self, address):
        self.asked.append(address)
        return f"token-{address}" if address in self.pressed else None


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def pairing(store, found, buttons=None, clock=None):
    return Pairing(store, discover=lambda: list(found), request=buttons or Buttons(),
                   clock=clock or Clock(), window_s=600, linger_s=30)


class PairingTest(unittest.TestCase):
    def test_lists_every_unpaired_device_at_once(self):
        # Given a first boot with three devices and no tokens
        session = pairing(FakeStore(), [METER, BATTERY_A, BATTERY_B])

        # When the first tick runs
        session.tick()

        # Then all three are on the checklist, unchecked, and the window is open
        self.assertTrue(session.active)
        self.assertEqual(session.items(), [Item(BATTERY_A.name, False), Item(BATTERY_B.name, False),
                                           Item(METER.name, False)])

    def test_pressing_a_button_checks_that_device_off(self):
        # Given an open checklist with two unpaired batteries
        buttons = Buttons()
        session = pairing(FakeStore(), [BATTERY_A, BATTERY_B], buttons)
        session.tick()

        # When the button of the second battery is pressed
        buttons.pressed.add(BATTERY_B.address)
        session.tick()

        # Then only that battery is checked off
        self.assertEqual(session.items(), [Item(BATTERY_A.name, False), Item(BATTERY_B.name, True)])

    def test_every_unpaired_device_is_asked_each_tick(self):
        # Given an open checklist with two unpaired batteries
        buttons = Buttons()
        session = pairing(FakeStore(), [BATTERY_A, BATTERY_B], buttons)

        # When one tick runs
        session.tick()

        # Then both were asked for a token
        self.assertEqual(sorted(buttons.asked), [BATTERY_A.address, BATTERY_B.address])

    def test_no_window_opens_when_everything_is_paired(self):
        # Given all discovered devices already have a token
        session = pairing(FakeStore(METER.name, BATTERY_A.name), [METER, BATTERY_A])

        # When a tick runs
        session.tick()

        # Then the normal screen stays
        self.assertFalse(session.active)

    def test_the_finished_checklist_stays_up_briefly(self):
        # Given the last unpaired battery is paired at t=100
        buttons, clock = Buttons(), Clock()
        session = pairing(FakeStore(), [BATTERY_A], buttons, clock)
        session.tick()
        clock.now = 100
        buttons.pressed.add(BATTERY_A.address)
        session.tick()

        # When 31 seconds pass
        clock.now = 131

        # Then the checklist is closed
        self.assertFalse(session.active)

    def test_the_window_closes_after_its_time_with_devices_left(self):
        # Given an unpaired battery whose button is never pressed
        clock = Clock()
        session = pairing(FakeStore(), [BATTERY_A], clock=clock)
        session.tick()

        # When the 10-minute window has passed
        clock.now = 601

        # Then the checklist is closed and the battery is still unpaired
        self.assertEqual((session.active, session.unpaired()), (False, [BATTERY_A.name]))

    def test_a_newly_found_device_reopens_the_window(self):
        # Given a window that timed out for battery A
        clock, found = Clock(), [BATTERY_A]
        session = pairing(FakeStore(), found, clock=clock)
        session.tick()
        clock.now = 700
        session.tick()

        # When battery B shows up at the next discovery
        found.append(BATTERY_B)
        clock.now = 1000
        session.tick()

        # Then the checklist is open again
        self.assertTrue(session.active)

    def test_a_failed_discovery_keeps_the_known_devices(self):
        # Given a discovery that found battery A, then one that finds nothing
        clock, found = Clock(), [BATTERY_A]
        session = pairing(FakeStore(), found, clock=clock)
        session.tick()
        found.clear()

        # When the next discovery runs
        clock.now = 61
        session.tick()

        # Then battery A is still listed as unpaired
        self.assertEqual(session.unpaired(), [BATTERY_A.name])


if __name__ == "__main__":
    unittest.main()
