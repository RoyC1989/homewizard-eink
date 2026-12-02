import json
import stat
import tempfile
import unittest
from pathlib import Path

from devices import Device, Found, NameFile, TokenStore, label_of, own_name, parse_avahi, parse_names, short_name

# `avahi-browse -rtp _homewizard._tcp` lines as a Pi prints them (made-up IDs), plus an IPv6 and an unsupported device.
AVAHI_OUTPUT = """\
+;wlan0;IPv4;battery-D4E5F6;_homewizard._tcp;local
=;wlan0;IPv4;battery-D4E5F6;_homewizard._tcp;local;battery-D4E5F6.local;192.168.1.21;443;"api_version=2.0.1" "id=appliance/battery/5c2faf41e5f6" "product_name=Plug-In Battery" "product_type=HWE-BAT" "serial=5c2faf41e5f6"
=;wlan0;IPv6;battery-D4E5F6;_homewizard._tcp;local;battery-D4E5F6.local;fe80::1;443;"product_type=HWE-BAT"
=;wlan0;IPv4;p1meter-0A1B2C;_homewizard._tcp;local;p1meter-0A1B2C.local;192.168.1.20;443;"api_version=2.3.0" "id=appliance/p1dongle/3c39e70a1b2c" "product_name=P1 Meter" "product_type=HWE-P1" "serial=3c39e70a1b2c"
=;wlan0;IPv4;socket-AAAAAA;_homewizard._tcp;local;socket-AAAAAA.local;192.168.1.9;443;"product_type=HWE-SKT"
"""


class ParseAvahiTest(unittest.TestCase):
    def test_keeps_resolved_ipv4_meters_and_batteries_only(self):
        # Given avahi output with a battery (IPv4 and IPv6), a meter and an energy socket
        # When it is parsed
        found = parse_avahi(AVAHI_OUTPUT)

        # Then the battery and the meter are found once each, with their IPv4 address
        self.assertEqual(sorted(found, key=lambda device: device.name), [
            Found("battery-D4E5F6", "192.168.1.21", "HWE-BAT"),
            Found("p1meter-0A1B2C", "192.168.1.20", "HWE-P1"),
        ])


class LabelTest(unittest.TestCase):
    def test_names_a_battery_by_its_serial_suffix(self):
        # Given a battery device name
        # When it is turned into a label
        # Then it reads as a Dutch label with the suffix
        self.assertEqual(label_of("battery-D4E5F6"), "Battery D4E5F6")


class OwnNamesTest(unittest.TestCase):
    def test_parses_name_endings_from_the_setting(self):
        # Given the setting as the owner writes it
        # When it is parsed
        names = parse_names("B2C3=Garage, e5f6=Living")

        # Then each ending maps to its name, case-insensitively
        self.assertEqual(names, {"B2C3": "Garage", "E5F6": "Living"})

    def test_a_named_battery_is_shown_by_its_own_name(self):
        # Given a name for the battery ending in B2C3
        # When its short name is asked
        # Then it is the owner's name
        self.assertEqual(short_name("battery-A1B2C3", {"B2C3": "Garage"}), "Garage")

    def test_an_unnamed_battery_falls_back_to_its_last_four_characters(self):
        # Given no name for a new battery
        # When its short name is asked
        # Then it is the end of its device name
        self.assertEqual(short_name("battery-ABC123", {"B2C3": "Garage"}), "C123")

    def test_the_checklist_label_uses_the_own_name(self):
        # Given a name for the battery ending in E5F6
        # When its checklist label is made
        # Then it reads as role plus name
        self.assertEqual(label_of("battery-D4E5F6", {"E5F6": "Living"}), "Battery Living")


class NameFileTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "settings.json"
        self.names = NameFile(self.path, {"B2C3": "Garage"})

    def tearDown(self):
        self.directory.cleanup()

    def test_without_a_file_the_configured_names_apply(self):
        # Given no names file
        # Then the battery keeps its configured name
        self.assertEqual(own_name("battery-A1B2C3", self.names.current()), "Garage")

    def test_a_name_from_the_web_wins_over_the_configured_one(self):
        # Given the web renamed the battery
        self.path.write_text(json.dumps({"names": {"battery-A1B2C3": "Schuur"}}))

        # Then the new name is used
        self.assertEqual(own_name("battery-A1B2C3", self.names.current()), "Schuur")

    def test_a_name_cleared_on_the_web_falls_back_to_the_short_id(self):
        # Given the web cleared the battery's name
        self.path.write_text(json.dumps({"names": {"battery-A1B2C3": ""}}))

        # Then the short id is shown, not the configured name
        self.assertEqual(short_name("battery-A1B2C3", self.names.current()), "B2C3")

    def test_a_broken_file_keeps_the_configured_names(self):
        # Given a names file that is not JSON
        self.path.write_text("{")

        # Then the configured name still applies
        self.assertEqual(own_name("battery-A1B2C3", self.names.current()), "Garage")


class TokenStoreTest(unittest.TestCase):
    def test_loads_the_existing_token_file_format(self):
        # Given a token file in the format the device already uses
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "tokenMeter").write_text(
                json.dumps({"name": "local/einkdisplay", "token": "t", "mdns": "p1meter-0A1B2C"}))

            # When the store is opened
            store = TokenStore(Path(directory))

            # Then the meter is a paired device
            self.assertEqual(store.devices(), [Device("p1meter-0A1B2C", "t")])

    def test_ignores_an_unreadable_token_file(self):
        # Given a broken token file
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "broken.json").write_text("{not json")

            # When the store is opened
            store = TokenStore(Path(directory))

            # Then it holds no devices
            self.assertEqual(store.devices(), [])

    def test_an_added_token_survives_a_restart(self):
        # Given a store that receives a new token
        with tempfile.TemporaryDirectory() as directory:
            TokenStore(Path(directory)).add("battery-D4E5F6", "secret", "local/einkdisplay")

            # When the store is opened again
            reopened = TokenStore(Path(directory))

            # Then the device is paired
            self.assertTrue(reopened.is_paired("battery-D4E5F6"))

    def test_a_token_file_is_readable_by_its_owner_only(self):
        # Given a store that receives a new token
        with tempfile.TemporaryDirectory() as directory:
            TokenStore(Path(directory)).add("battery-D4E5F6", "secret", "local/einkdisplay")

            # When the file permissions are checked
            mode = stat.S_IMODE(Path(directory, "battery-D4E5F6.json").stat().st_mode)

            # Then only the owner can read and write it
            self.assertEqual(mode, 0o600)


if __name__ == "__main__":
    unittest.main()
