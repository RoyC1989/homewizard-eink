import unittest

from wifi import bars, parse_dbm

PROC = """Inter-| sta-|   Quality        |   Discarded packets               | Missed | WE
 face | tus | link level noise |  nwid  crypt   frag  retry   misc | beacon | 22
 wlan0: 0000   43.  -67.  -256        0      0      0     46      0        0
"""


class WifiTest(unittest.TestCase):
    def test_reads_the_signal_level_of_wlan0(self):
        # Given the kernel's wireless table
        # When it is parsed
        # Then the signal level is found
        self.assertEqual(parse_dbm(PROC), -67)

    def test_no_wifi_interface_gives_no_level(self):
        # Given a table without wlan0 (header only)
        # When it is parsed
        # Then there is no level
        self.assertIsNone(parse_dbm(PROC.splitlines()[0]))

    def test_a_stronger_signal_gives_more_bars(self):
        # Given a weak, a fair and an excellent signal
        # When they are turned into bars
        # Then the bars rise with the signal
        self.assertEqual([bars(-90), bars(-67), bars(-45)], [0, 2, 4])


if __name__ == "__main__":
    unittest.main()
