import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from datetime import date

from summaries import HOUR_S, DayCounters, Hours, MonthlyLog, flatten, month_of

METER = "p1meter-0A1B2C"
T0 = datetime(2026, 12, 1, 14, 0).timestamp()


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


class FakeLog:
    def __init__(self):
        self.records = []

    def append(self, record):
        self.records.append(record)


def meter(import_kwh, power_w, model="Fluvius"):
    return {"energy_import_kwh": import_kwh, "power_w": power_w, "meter_model": model, "unique_id": "secret"}


class HoursTest(unittest.TestCase):
    def setUp(self):
        self.clock, self.log = Clock(T0), FakeLog()
        self.hours = Hours(self.log, self.clock)

    def poll(self, at, reading, offline=(), pi=None):
        self.clock.now = at
        self.hours.add({METER: reading}, offline, pi or {})

    def test_nothing_is_written_while_the_hour_runs(self):
        # Given readings within one hour
        self.poll(T0 + 10, meter(100.0, 300))
        self.poll(T0 + 3000, meter(100.5, 500))

        # Then no line is written yet
        self.assertEqual(self.log.records, [])

    def test_a_finished_hour_holds_low_average_and_high_of_a_value(self):
        # Given 300 W and 500 W during an hour
        self.poll(T0 + 10, meter(100.0, 300))
        self.poll(T0 + 3000, meter(100.5, 500))

        # When the next hour starts
        self.poll(T0 + HOUR_S + 5, meter(100.6, 400))

        # Then the hour shows 300 / 400 / 500 W
        self.assertEqual(self.log.records[0]["dev"][METER]["v"]["power_w"], [300, 400, 500])

    def test_a_running_total_continues_from_the_previous_hour(self):
        # Given a first hour ending at 100.5 kWh
        self.poll(T0 + 10, meter(100.0, 300))
        self.poll(T0 + 3000, meter(100.5, 300))
        self.poll(T0 + HOUR_S + 5, meter(100.6, 300))

        # When the second hour (last reading 100.6 kWh) ends
        self.poll(T0 + 2 * HOUR_S + 5, meter(101.1, 300))

        # Then the second hour starts where the first one ended, so no energy is lost
        self.assertEqual(self.log.records[1]["dev"][METER]["c"]["energy_import_kwh"], [100.5, 100.6])

    def test_text_is_repeated_only_when_it_changes(self):
        # Given two hours with the same meter model
        self.poll(T0 + 10, meter(100.0, 300))
        self.poll(T0 + HOUR_S + 10, meter(100.1, 300))

        # When a third hour starts
        self.poll(T0 + 2 * HOUR_S + 10, meter(100.2, 300))

        # Then the model is in the first line only
        self.assertEqual(["x" in record["dev"][METER] for record in self.log.records], [True, False])

    def test_offline_time_is_counted(self):
        # Given the meter answers, then fails for 50 seconds
        self.poll(T0 + 10, meter(100.0, 300))
        self.poll(T0 + 30, meter(100.0, 300), offline={METER})
        self.poll(T0 + 60, meter(100.0, 300), offline={METER})

        # When the hour ends
        self.poll(T0 + HOUR_S + 5, meter(100.1, 300))

        # Then 50 seconds offline are recorded
        self.assertEqual(self.log.records[0]["dev"][METER]["off"], 50)

    def test_the_pi_health_is_summarized_too(self):
        # Given two temperatures
        self.poll(T0 + 10, meter(100.0, 300), pi={"temp_c": 36})
        self.poll(T0 + 20, meter(100.0, 300), pi={"temp_c": 38})

        # When the hour ends
        self.poll(T0 + HOUR_S + 5, meter(100.1, 300))

        # Then the Pi's values are kept
        self.assertEqual(self.log.records[0]["pi"]["temp_c"], [36, 37, 38])

    def test_the_running_hour_can_be_read_before_it_is_written(self):
        # Given one reading
        self.poll(T0 + 10, meter(100.0, 300))

        # When the running hour is asked for
        current = self.hours.current()

        # Then it has the reading
        self.assertEqual(current["dev"][METER]["v"]["power_w"], [300, 300, 300])


class FlattenTest(unittest.TestCase):
    def test_the_gas_meter_becomes_a_field_and_ids_are_left_out(self):
        # Given a P1 reading with a gas meter and an id
        reading = {"power_w": 1, "unique_id": "x",
                   "external": [{"type": "gas_meter", "unit": "m3", "value": 2853.8, "unique_id": "y"}]}

        # When it is flattened
        flat = flatten(reading)

        # Then gas is a plain field and no id remains
        self.assertEqual(flat, {"power_w": 1, "gas_m3": 2853.8})


class MonthlyLogTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name)
        self.free = 10**12
        self.log = MonthlyLog(self.path, keep_months=48, min_free_bytes=500, free_bytes=lambda _: self.free)

    def tearDown(self):
        self.directory.cleanup()

    def test_an_hour_goes_into_its_month_file(self):
        # When an hour of December is appended
        self.log.append({"t": T0, "n": 1})

        # Then it is the one line of 2026-12.jsonl
        self.assertEqual(len((self.path / "2026-12.jsonl").read_text().splitlines()), 1)

    def test_a_line_cut_off_by_a_power_loss_is_skipped_and_the_next_one_still_reads(self):
        # Given a month file whose last line was cut off
        self.log.append({"t": T0, "n": 1})
        with open(self.path / "2026-12.jsonl", "a") as file:
            file.write('{"t": 17')

        # When the next hour is appended
        self.log.append({"t": T0 + 2 * HOUR_S, "n": 2})

        # Then both good lines read back
        self.assertEqual([record["n"] for record in self.log.read()], [1, 2])

    def test_reading_from_a_time_leaves_out_older_hours(self):
        # Given two hours
        self.log.append({"t": T0, "n": 1})
        self.log.append({"t": T0 + HOUR_S, "n": 2})

        # When reading from the second
        records = list(self.log.read(T0 + HOUR_S))

        # Then only that one comes back
        self.assertEqual([record["n"] for record in records], [2])

    def test_months_beyond_the_retention_are_removed(self):
        # Given a file from more than 48 months ago
        (self.path / "2022-11.jsonl").write_text("{}\n")

        # When an hour of December 2026 is appended
        self.log.append({"t": T0, "n": 1})

        # Then the old month is gone
        self.assertEqual(self.log.months(), ["2026-12"])

    def test_a_nearly_full_disk_removes_the_oldest_month_but_never_the_current_one(self):
        # Given two older months and a disk that stays nearly full
        (self.path / "2026-10.jsonl").write_text("{}\n")
        (self.path / "2026-11.jsonl").write_text("{}\n")
        self.free = 100

        # When an hour is appended
        self.log.append({"t": T0, "n": 1})

        # Then only the current month remains
        self.assertEqual(self.log.months(), [month_of(T0)])


class DayCountersTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "day_counters.json"
        self.day = date(2026, 12, 1)
        self.counters = DayCounters(self.path, lambda: self.day)

    def tearDown(self):
        self.directory.cleanup()

    def test_the_first_reading_of_a_day_is_kept_all_day(self):
        # Given the first reading of the day at 100 kWh
        self.counters.start({METER: meter(100.0, 0)})

        # When later readings come in
        start = self.counters.start({METER: meter(103.0, 0)})

        # Then the day still starts at 100 kWh
        self.assertEqual(start[METER]["energy_import_kwh"], 100.0)

    def test_a_new_day_starts_over(self):
        # Given yesterday started at 100 kWh
        self.counters.start({METER: meter(100.0, 0)})

        # When the first reading of the next day arrives
        self.day = date(2026, 12, 2)
        start = self.counters.start({METER: meter(110.0, 0)})

        # Then today starts at 110 kWh
        self.assertEqual(start[METER]["energy_import_kwh"], 110.0)

    def test_a_start_mid_day_uses_the_known_meter_start_and_drops_the_unknown_split(self):
        # Given the panel already knew today started at 95 kWh
        reading = dict(meter(100.0, 0), energy_import_t1_kwh=40.0)

        # When the file is created mid-day
        start = self.counters.start({METER: reading}, seed={"energy_import_kwh": 95.0})

        # Then the meter starts at 95 kWh and the day/night split is left out
        self.assertEqual((start[METER]["energy_import_kwh"], "energy_import_t1_kwh" in start[METER]), (95.0, False))

    def test_it_survives_a_restart(self):
        # Given a day start saved to disk
        self.counters.start({METER: meter(100.0, 0)})

        # When the display restarts and reads it back
        start = DayCounters(self.path, lambda: self.day).start({METER: meter(104.0, 0)})

        # Then it still starts at 100 kWh
        self.assertEqual(start[METER]["energy_import_kwh"], 100.0)


if __name__ == "__main__":
    unittest.main()
