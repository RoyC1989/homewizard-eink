import socket
import tempfile
import unittest
from pathlib import Path

from watchdog import notify


class WatchdogTest(unittest.TestCase):
    def test_sends_the_message_to_the_systemd_socket(self):
        # Given a socket standing in for systemd
        with tempfile.TemporaryDirectory() as directory, socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as systemd:
            address = str(Path(directory) / "notify")
            systemd.bind(address)

            # When the app reports a heartbeat
            notify("WATCHDOG=1", address)

            # Then systemd receives it
            self.assertEqual(systemd.recv(64), b"WATCHDOG=1")

    def test_does_nothing_outside_systemd(self):
        # Given no notify socket (e.g. DEBUG runs)
        # When the app reports ready
        # Then nothing is sent
        self.assertFalse(notify("READY=1", address=""))


if __name__ == "__main__":
    unittest.main()
