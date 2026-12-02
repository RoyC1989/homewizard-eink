import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import history_data
from history_data import RowCache, daily, monthly_peaks, row_of, today

METER = "p1meter-0A1B2C"
BATTERY = "battery-A1B2C3"
T0 = datetime(2026, 12, 1, 0, 0).timestamp()


def record(t, import_kwh=(100.0, 101.0), peak=1400.0, battery=(5.0, 5.5)):
    return {"t": t, "n": 360, "dev": {
        METER: {"c": {"energy_import_kwh": list(import_kwh), "energy_export_kwh": [50.0, 50.25]},
                "v": {"monthly_power_peak_w": [peak, peak, peak]}},
        BATTERY: {"c": {"energy_import_kwh": list(battery), "energy_export_kwh": [3.0, 3.0]}}}}


class RowTest(unittest.TestCase):
    def test_an_hour_line_becomes_the_energy_of_that_hour(self):
        # When an hour line is reduced
        row = row_of(record(T0))

        # Then it holds the hour's import, export and battery charge
        self.assertEqual((row.import_kwh, row.export_kwh, row.batteries[BATTERY]), (1.0, 0.25, (0.5, 0.0)))


class RowCacheTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "2026-12.jsonl"
        self.cache = RowCache(Path(self.directory.name))

    def tearDown(self):
        self.directory.cleanup()

    def write(self, *records, tail=""):
        with open(self.path, "a") as file:
            for item in records:
                file.write(json.dumps(item) + "\n")
            file.write(tail)

    def test_lines_appended_later_are_picked_up(self):
        # Given a cache that read one hour
        self.write(record(T0))
        self.cache.refresh()

        # When a second hour is appended
        self.write(record(T0 + 3600))
        self.cache.refresh()

        # Then both hours are there
        self.assertEqual(len(self.cache.rows()), 2)

    def test_a_line_still_being_written_waits(self):
        # Given a file ending in half a line
        self.write(record(T0), tail='{"t": ')

        # When the cache reads it
        self.cache.refresh()

        # Then only the complete line counts
        self.assertEqual(len(self.cache.rows()), 1)


class SummaryTest(unittest.TestCase):
    def test_hours_add_up_per_day(self):
        # Given two hours on one day
        rows = [row_of(record(T0)), row_of(record(T0 + 3600))]

        # Then the day has both hours' energy
        self.assertEqual(daily(rows), [["2026-12-01", 2.0, 0.5, 0.0]])

    def test_the_billed_peak_average_counts_each_month_as_at_least_2_5_kw(self):
        # Given a 1.4 kW peak in November and 3.5 kW live in December
        november = datetime(2026, 11, 10).timestamp()
        peaks = monthly_peaks([row_of(record(november))], 3500, T0)

        # Then the billed average is (2.5 + 3.5) / 2
        self.assertEqual(peaks["billed_average_w"], 3000)

    def test_the_running_month_takes_its_peak_time_from_the_live_reading(self):
        # When the live meter reports a peak with its time
        peaks = monthly_peaks([], 1387, T0, "2026-12-01T00:15:00")

        # Then the running month shows that time
        self.assertEqual(peaks["months"][-1]["at"], "2026-12-01T00:15:00")

    def test_today_counts_from_the_first_hour_of_the_day(self):
        # Given today's first hour started at 100 kWh and the meter now reads 103.5
        first = row_of(record(T0))
        first.starts = history_data.starts_of(record(T0))
        state = {"t": T0 + 5 * 3600, "devices": [{"name": METER, "reading": {"energy_import_kwh": 103.5}}]}

        # When today is computed
        result = today(state, [first])

        # Then 3.5 kWh were imported today
        self.assertEqual(result[METER]["energy_import_kwh"], 3.5)

    def test_the_voltage_range_of_today_includes_the_running_hour(self):
        # Given a finished hour between 226 and 233 V, and a running hour reaching 238 V
        line = record(T0)
        line["dev"][METER]["v"]["voltage_l1_v"] = [226.0, 229.0, 233.0]
        state = {"t": T0 + 7200, "hour": {"dev": {METER: {"v": {"voltage_l1_v": [228.0, 230.0, 238.0]}}}}}

        # When today's range is computed
        ranges = history_data.voltage_today(state, [row_of(line)])

        # Then it spans 226 to 238 V
        self.assertEqual(ranges["voltage_l1_v"], [226.0, 238.0])

class GridFreeTest(unittest.TestCase):
    def test_slots_taking_at_most_50_w_count_as_time_without_the_grid(self):
        # Given three graph slots today (20 W, 50 W, 300 W) and one from yesterday at 0 W
        points = [[T0 - 160, 0, None], [T0, 20, 40], [T0 + 160, 50, 40], [T0 + 320, 300, 40]]

        # When today's time without the grid is computed
        result = history_data.grid_free(points, T0 + 600)

        # Then two of the three measured slots of today count
        self.assertEqual((result["free_s"], result["measured_s"], result["since"]), (320, 480, T0))

    def test_without_points_today_there_is_no_answer(self):
        # Given only a slot from yesterday
        points = [[T0 - 160, 0, None]]

        # When today's time without the grid is computed
        result = history_data.grid_free(points, T0 + 600)

        # Then nothing is claimed
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
