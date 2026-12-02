import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from devices import TokenStore
from homewizard import Reader
from retention import TokenRetention

TODAY = date(2026, 12, 11)
GONE = "battery-A1B2C3"
STAYS = "battery-D4E5F6"


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class RetentionTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.tokens = Path(self.directory.name)
        self.seen_file = self.tokens / "state" / "seen.json"
        self.clock = Clock()
        for name in (GONE, STAYS):
            TokenStore(self.tokens).add(name, "token", "local/einkdisplay")

    def tearDown(self):
        self.directory.cleanup()

    def last_seen(self, **dates):
        self.seen_file.parent.mkdir(exist_ok=True)
        self.seen_file.write_text(json.dumps({name: day.isoformat() for name, day in dates.items()}))

    def retention(self, store):
        return TokenRetention(store, self.seen_file, max_age_days=7, grace_s=1800,
                              today=lambda: TODAY, clock=self.clock)

    def test_forgets_a_device_unseen_for_more_than_seven_days(self):
        # Given a battery last seen 8 days ago, while the other one answers
        self.last_seen(**{GONE: TODAY - timedelta(days=8), STAYS: TODAY})
        store = TokenStore(self.tokens)
        retention = self.retention(store)
        retention.seen([STAYS])

        # When the sweep runs after the grace period
        self.clock.now = 1800
        retention.sweep()

        # Then its token is gone, also from disk
        self.assertEqual((store.is_paired(GONE), TokenStore(self.tokens).is_paired(GONE)), (False, False))

    def test_keeps_a_device_seen_within_seven_days(self):
        # Given a battery last seen 6 days ago
        self.last_seen(**{GONE: TODAY - timedelta(days=6), STAYS: TODAY})
        store = TokenStore(self.tokens)
        retention = self.retention(store)
        retention.seen([STAYS])

        # When the sweep runs after the grace period
        self.clock.now = 1800
        retention.sweep()

        # Then it is still paired
        self.assertTrue(store.is_paired(GONE))

    def test_removes_nothing_during_the_grace_period_after_start(self):
        # Given an expired battery right after start-up
        self.last_seen(**{GONE: TODAY - timedelta(days=30), STAYS: TODAY})
        store = TokenStore(self.tokens)
        retention = self.retention(store)
        retention.seen([STAYS])

        # When the sweep runs 10 minutes after start
        self.clock.now = 600
        retention.sweep()

        # Then it is still paired
        self.assertTrue(store.is_paired(GONE))

    def test_removes_nothing_when_no_other_device_answered(self):
        # Given both batteries unseen for weeks (e.g. the network is down)
        self.last_seen(**{GONE: TODAY - timedelta(days=30), STAYS: TODAY - timedelta(days=30)})
        store = TokenStore(self.tokens)
        retention = self.retention(store)

        # When the sweep runs after the grace period
        self.clock.now = 1800
        retention.sweep()

        # Then both are still paired
        self.assertEqual(len(store.devices()), 2)

    def test_a_device_answering_after_boot_is_kept(self):
        # Given a Pi that was off for 10 days, so every date is old
        self.last_seen(**{GONE: TODAY - timedelta(days=10), STAYS: TODAY - timedelta(days=10)})
        store = TokenStore(self.tokens)
        retention = self.retention(store)

        # When both answer within the grace period and the sweep runs
        retention.seen([GONE, STAYS])
        self.clock.now = 1800
        retention.sweep()

        # Then both are still paired
        self.assertEqual(len(store.devices()), 2)

    def test_tokens_without_a_date_start_counting_today(self):
        # Given tokens and no last-seen file (first run)
        store = TokenStore(self.tokens)

        # When retention starts
        self.retention(store)

        # Then every token is dated today
        self.assertEqual(json.loads(self.seen_file.read_text()), {GONE: TODAY.isoformat(), STAYS: TODAY.isoformat()})

    def test_the_date_file_is_not_rewritten_on_the_same_day(self):
        # Given dates recorded today
        store = TokenStore(self.tokens)
        retention = self.retention(store)
        written = self.seen_file.stat().st_mtime_ns

        # When the devices answer again the same day
        retention.seen([GONE, STAYS])

        # Then the file is untouched
        self.assertEqual(self.seen_file.stat().st_mtime_ns, written)


class ReaderForgetsTest(unittest.TestCase):
    def test_a_forgotten_device_disappears_from_the_readings(self):
        # Given a reader that has a reading of a battery
        with tempfile.TemporaryDirectory() as directory:
            store = TokenStore(Path(directory))
            store.add(GONE, "token", "local/einkdisplay")
            reader = Reader(store, fetch=lambda host, token: {"power_w": 1}, resolve=lambda name: name)
            reader.read()

            # When its token is removed
            store.remove(GONE)
            snapshot = reader.read()

            # Then it is neither a reading nor offline
            self.assertEqual((snapshot.values, snapshot.offline), ({}, set()))


if __name__ == "__main__":
    unittest.main()
