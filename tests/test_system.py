import tempfile
import unittest
from pathlib import Path

from system import read_temp_c, read_throttled, read_uptime_s


class SystemTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "value"

    def tearDown(self):
        self.directory.cleanup()

    def test_the_temperature_is_read_in_degrees(self):
        # Given the kernel reports millidegrees
        self.path.write_text("39008\n")

        # Then it reads as 39.0 degrees
        self.assertEqual(read_temp_c(self.path), 39.0)

    def test_throttle_flags_are_hexadecimal(self):
        # Given under-voltage since boot (bit 16)
        self.path.write_text("50000\n")

        # Then the flags read as a number with that bit set
        self.assertTrue(read_throttled(self.path) & 0x10000)

    def test_uptime_is_the_first_number(self):
        # Given /proc/uptime
        self.path.write_text("73505.44 70672.07\n")

        # Then the uptime is 73505 s
        self.assertEqual(read_uptime_s(self.path), 73505)

    def test_a_missing_file_gives_no_value(self):
        # Given no file
        # Then nothing is reported
        self.assertIsNone(read_temp_c(self.path))


if __name__ == "__main__":
    unittest.main()
