import json
import tempfile
import unittest
from pathlib import Path

from auth import Auth, Throttle, new_auth, password_matches

FAST = {"n": 16, "r": 8, "p": 1}


class PasswordTest(unittest.TestCase):
    def test_the_stored_hash_accepts_only_the_password(self):
        # Given a stored password
        stored = new_auth("zonnepaneel", FAST)

        # Then only that password matches
        self.assertEqual((password_matches("zonnepaneel", stored), password_matches("Zonnepaneel", stored)), (True, False))

    def test_the_password_itself_is_not_stored(self):
        # Then the file content does not contain the password
        self.assertNotIn("zonnepaneel", json.dumps(new_auth("zonnepaneel", FAST)))


class CookieTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "auth.json"
        self.path.write_text(json.dumps(new_auth("zonnepaneel", FAST)))
        self.now = 1_800_000_000.0
        self.auth = Auth(self.path, clock=lambda: self.now)

    def tearDown(self):
        self.directory.cleanup()

    def test_a_new_cookie_is_valid(self):
        # Then a freshly signed cookie opens the dashboard
        self.assertTrue(self.auth.cookie_valid(self.auth.new_cookie()))

    def test_a_cookie_expires_after_a_year(self):
        # Given a cookie
        cookie = self.auth.new_cookie()

        # When a year and a day have passed
        self.now += 366 * 86400

        # Then it no longer works
        self.assertFalse(self.auth.cookie_valid(cookie))

    def test_a_changed_expiry_breaks_the_signature(self):
        # Given a cookie whose expiry was pushed back by hand
        expiry, signature = self.auth.new_cookie().split(".")

        # Then it is refused
        self.assertFalse(self.auth.cookie_valid(f"{int(expiry) + 1}.{signature}"))


class ThrottleTest(unittest.TestCase):
    def test_each_wrong_attempt_makes_the_next_wait_longer(self):
        # Given three wrong attempts and a right one
        waits = []
        throttle = Throttle(sleep=waits.append)
        for _ in range(3):
            throttle.attempt(lambda: False)
        throttle.attempt(lambda: True)

        # Then the waits double, and a right password resets them
        throttle.attempt(lambda: True)
        self.assertEqual(waits, [1.0, 2.0, 4.0])

    def test_an_attempt_during_another_is_refused(self):
        # Given an attempt that is still running
        throttle = Throttle(sleep=lambda s: None)
        inner = []
        throttle.attempt(lambda: inner.append(throttle.attempt(lambda: True)) or True)

        # Then the second one was told to try again
        self.assertEqual(inner, [None])


if __name__ == "__main__":
    unittest.main()
