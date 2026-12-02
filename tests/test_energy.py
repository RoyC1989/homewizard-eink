import unittest

from energy import QUARTER_S, Totals, battery_note, quarter_room_w, summarize
import texts
from homewizard import Snapshot
from tests.fixtures import BATTERY_NAME, snapshot

NL = texts.load("nl")

SECOND = "battery-D4E5F6"


class SummarizeTest(unittest.TestCase):
    def test_demand_is_grid_import_plus_battery_discharge(self):
        # Given 401 W import while the battery discharges 350 W
        # When the snapshot is summarized
        summary = summarize(snapshot(meter={"power_w": 401}, battery={"power_w": -350}), 2.7)

        # Then the house (minus solar) asks 751 W
        self.assertEqual(summary.demand_w, 751)

    def test_the_capacity_tariff_readings_are_passed_on(self):
        # Given a Belgian meter reporting the quarter-hour, the monthly peak and the tariff
        meter = {"power_w": 2308, "tariff": 2, "average_power_15m_w": 2523, "monthly_power_peak_w": 3121}

        # When the snapshot is summarized
        summary = summarize(snapshot(meter=meter), 2.7)

        # Then they are part of the summary
        self.assertEqual((summary.tariff, summary.quarter_w, summary.peak_w), (2, 2523, 3121))

    def test_an_offline_battery_is_left_out_of_the_totals(self):
        # Given two batteries, one offline with a stale reading
        data = snapshot(battery={"power_w": -300, "state_of_charge_pct": 80},
                        extra_batteries={SECOND: {"power_w": -200, "state_of_charge_pct": 40}},
                        offline={BATTERY_NAME})

        # When the snapshot is summarized
        summary = summarize(data, 2.7)

        # Then only the online battery counts
        self.assertEqual((summary.battery_w, summary.soc, summary.capacity_kwh), (-200, 40, 2.7))

    def test_energy_left_is_the_charge_of_each_battery_times_its_capacity(self):
        # Given two batteries at 50 % and 100 %
        data = snapshot(battery={"state_of_charge_pct": 50}, extra_batteries={SECOND: {"state_of_charge_pct": 100}})

        # When the snapshot is summarized
        summary = summarize(data, 2.7)

        # Then 1.35 + 2.7 kWh is left
        self.assertAlmostEqual(summary.kwh_left, 4.05)

    def test_reads_gas_from_the_external_meter(self):
        # Given a meter with a gas meter attached
        # When the snapshot is summarized
        summary = summarize(snapshot(), 2.7)

        # Then the gas total is part of the totals
        self.assertEqual(summary.totals.gas_m3, 2850.478)

    def test_nothing_to_summarize_without_a_meter_reading(self):
        # Given only a battery reading
        # When the snapshot is summarized
        # Then there is no summary
        self.assertIsNone(summarize(Snapshot({BATTERY_NAME: {"power_w": 0}}), 2.7))


class BatteryNoteTest(unittest.TestCase):
    def test_estimates_time_until_empty_from_the_average_discharge(self):
        # Given 2.7 kWh left (one battery at 100 %)
        summary = summarize(snapshot(battery={"state_of_charge_pct": 100}), 2.7)

        # When the batteries discharge 600 W on average
        note = battery_note(summary, -600, NL)

        # Then 4.5 hours remain
        self.assertEqual(note, "leeg ±4u30")

    def test_estimates_time_until_full_from_the_average_charge(self):
        # Given one battery at 50 % (1.35 kWh to go)
        summary = summarize(snapshot(battery={"state_of_charge_pct": 50}), 2.7)

        # When the batteries charge 800 W on average
        note = battery_note(summary, 800, NL)

        # Then it is full in about 1 h 40 (rounded to 10 minutes)
        self.assertEqual(note, "vol ±1u40")

    def test_explains_an_empty_battery_that_cannot_meet_the_target(self):
        # Given empty batteries asked to deliver 710 W
        summary = summarize(snapshot(battery={"power_w": 0, "state_of_charge_pct": 0},
                                     group={"mode": "zero", "target_power_w": -710}), 2.7)

        # When they are idle
        note = battery_note(summary, 0, NL)

        # Then the shortfall is named
        self.assertEqual(note, "leeg, 710 W tekort")


class TotalsTest(unittest.TestCase):
    def test_subtracting_keeps_gas_unknown_when_one_side_lacks_it(self):
        # Given totals with and without gas
        # When they are subtracted
        difference = Totals(10, 5, 3.0).minus(Totals(4, 1, None))

        # Then energy is subtracted and gas stays unknown
        self.assertEqual(difference, Totals(6, 4, None))



class QuarterRoomTest(unittest.TestCase):
    def test_the_unused_budget_is_spread_over_the_time_left(self):
        # Given a 3 kW peak, 1.5 kW used so far this quarter and 5 minutes left
        summary = summarize(snapshot(meter={"average_power_15m_w": 1500, "monthly_power_peak_w": 3000}), 2.7)

        # When the room is computed
        room = quarter_room_w(summary, now=10 * QUARTER_S + 600)

        # Then the remaining 1.5 kW of budget fits 4.5 kW for the last third
        self.assertEqual(room, 4500)

    def test_a_peak_below_the_billed_minimum_counts_as_the_minimum(self):
        # Given a quiet month with a 1 kW peak, at the start of a quarter
        summary = summarize(snapshot(meter={"average_power_15m_w": 0, "monthly_power_peak_w": 1000}), 2.7)

        # When the room is computed
        room = quarter_room_w(summary, now=10 * QUARTER_S)

        # Then the 2.5 kW that is billed anyway is free to use
        self.assertEqual(room, 2500)


if __name__ == "__main__":
    unittest.main()
