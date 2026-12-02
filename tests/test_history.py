import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from energy import Totals
from history import KEEP_S, SLOT_COUNT, SLOT_S, DayBook, Health, History, Quarters, RollingAverage


class Clock:
    def __init__(self, now=0.0):
        self.now = now

    def __call__(self):
        return self.now


class HistoryTest(unittest.TestCase):
    def test_a_slot_becomes_one_averaged_point_when_it_ends(self):
        # Given two readings in the first slot
        clock = Clock(0)
        history = History(clock=clock)
        history.add(100, 50)
        history.add(300, 70)

        # When a reading arrives in the next slot
        clock.now = SLOT_S
        history.add(0, None)

        # Then the first slot is one point with the averages
        point = history.points()[0]
        self.assertEqual((point.t, point.grid_w, point.soc), (0, 200, 60))

    def test_the_energy_counters_set_the_slot_average(self):
        # Given a slot whose polls all saw 0 W, while the counter rose 10 Wh (a spike between polls)
        clock = Clock(SLOT_S - 10)
        history = History(clock=clock)
        history.add(0, None, net_kwh=100.000)
        clock.now = SLOT_S + 150
        history.add(0, None, net_kwh=100.010)

        # When the slot ends
        clock.now = 2 * SLOT_S
        history.add(0, None, net_kwh=100.010)

        # Then its point is the counter average: 10 Wh in 160 s = 225 W
        self.assertEqual(round(history.points()[-1].grid_w), 225)

    def test_without_an_earlier_counter_the_polls_are_averaged(self):
        # Given the first slot after a start, with counters
        clock = Clock(0)
        history = History(clock=clock)
        history.add(100, None, net_kwh=100.000)
        history.add(300, None, net_kwh=100.050)

        # When the slot ends
        clock.now = SLOT_S
        history.add(0, None, net_kwh=100.050)

        # Then the polled power is averaged (no reading marks the slot start)
        self.assertEqual(history.points()[0].grid_w, 200)

    def test_points_older_than_a_day_are_dropped(self):
        # Given a point from the first slot
        clock = Clock(0)
        history = History(clock=clock)
        history.add(100, None)
        clock.now = SLOT_S
        history.add(100, None)

        # When more than 24 hours pass
        clock.now = KEEP_S + 2 * SLOT_S

        # Then it is gone
        self.assertEqual(history.points(), [])

    def test_a_shorter_window_leaves_out_older_points(self):
        # Given a point from the first slot
        clock = Clock(0)
        history = History(clock=clock)
        history.add(100, None)
        clock.now = SLOT_S
        history.add(100, None)

        # When 13 hours pass
        clock.now = SLOT_S * (SLOT_COUNT + 20)

        # Then the panel's 12-hour window no longer has it, the full day still does
        self.assertEqual((len(history.points(SLOT_S * SLOT_COUNT)), len(history.points())), (0, 1))

    def test_survives_a_restart_through_its_file(self):
        # Given a history that saved a finished slot
        with tempfile.TemporaryDirectory() as directory:
            path, clock = Path(directory) / "history.json", Clock(0)
            history = History(path, clock)
            history.add(100, 50)
            clock.now = SLOT_S
            history.add(0, 50)

            # When a new history is loaded from the same file
            reloaded = History(path, clock)

            # Then it has the same points
            self.assertEqual(reloaded.points(), history.points())


class RollingAverageTest(unittest.TestCase):
    def test_forgets_values_older_than_the_window(self):
        # Given a value at t=0 and one at t=100, with a 60 s window
        clock = Clock(0)
        average = RollingAverage(window_s=60, clock=clock)
        average.add(1000)
        clock.now = 100

        # When the second value is added
        average.add(-200)

        # Then only the recent value counts
        self.assertEqual(average.value(), -200)


class DayBookTest(unittest.TestCase):
    def test_usage_is_counted_from_the_first_reading_of_the_day(self):
        # Given a day book that saw 100 kWh at the start of the day
        with tempfile.TemporaryDirectory() as directory:
            book = DayBook(Path(directory) / "day.json", today=lambda: date(2026, 11, 30))
            book.usage(Totals(100, 50, 10))

            # When later readings arrive
            usage = book.usage(Totals(103.5, 51, 10.5))

            # Then usage is the difference
            self.assertEqual(usage, Totals(3.5, 1, 0.5))

    def test_a_new_day_starts_counting_again(self):
        # Given usage counted yesterday
        with tempfile.TemporaryDirectory() as directory:
            day = [date(2026, 11, 30)]
            book = DayBook(Path(directory) / "day.json", today=lambda: day[0])
            book.usage(Totals(100, 50, None))

            # When the date changes
            day[0] = date(2026, 12, 1)
            usage = book.usage(Totals(110, 55, None))

            # Then today starts at zero
            self.assertEqual(usage, Totals(0, 0, None))

    def test_the_day_start_is_kept_across_a_restart(self):
        # Given a saved start of today
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "day.json"
            path.write_text(json.dumps({"date": "2026-11-30", "import_kwh": 100, "export_kwh": 50, "gas_m3": None}))

            # When a new day book reads a later total on the same day
            usage = DayBook(path, today=lambda: date(2026, 11, 30)).usage(Totals(102, 50, None))

            # Then it counts from the saved start
            self.assertEqual(usage.import_kwh, 2)

    def test_writes_only_when_the_day_changes(self):
        # Given a day book that wrote today's start
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "day.json"
            book = DayBook(path, today=lambda: date(2026, 11, 30))
            book.usage(Totals(100, 50, None))
            written = path.stat().st_mtime_ns

            # When more readings arrive the same day
            book.usage(Totals(101, 50, None))

            # Then the file is untouched
            self.assertEqual(path.stat().st_mtime_ns, written)


class HealthTest(unittest.TestCase):
    def test_warns_after_sustained_high_usage(self):
        # Given high CPU since t=0
        clock = Clock(0)
        health = Health(sustain_s=600, clock=clock)
        health.update(cpu=1.0, ram=0.3)

        # When it is still high 10 minutes later
        clock.now = 600

        # Then CPU is flagged
        self.assertEqual(health.update(cpu=1.0, ram=0.3), ["CPU"])

    def test_a_short_spike_is_not_flagged(self):
        # Given high RAM at t=0
        clock = Clock(0)
        health = Health(sustain_s=600, clock=clock)
        health.update(cpu=0.1, ram=0.95)

        # When it drops and rises again before 10 minutes are over
        clock.now = 300
        health.update(cpu=0.1, ram=0.5)
        clock.now = 700

        # Then nothing is flagged
        self.assertEqual(health.update(cpu=0.1, ram=0.95), [])


if __name__ == "__main__":
    unittest.main()


class QuartersTest(unittest.TestCase):
    def test_a_quarter_keeps_its_last_value_before_it_ended(self):
        # Given readings of 200 W and then 800 W in the first quarter
        quarters = Quarters()
        quarters.add(100, 200)
        quarters.add(890, 800)

        # When the next quarter starts at 50 W
        quarters.add(905, 50)

        # Then the first quarter ended at 800 W and the new one runs
        self.assertEqual(quarters.values(), [(0, 800), (900, 50)])

    def test_only_the_last_eight_finished_quarters_are_kept(self):
        # Given readings in 12 quarters
        quarters = Quarters()
        for index in range(12):
            quarters.add(index * 900, index)

        # Then 8 finished and the running one remain
        self.assertEqual(len(quarters.values()), 9)
