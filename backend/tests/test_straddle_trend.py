"""Straddle Trend paper bot (strategies/straddle_trend/paper_bot.py): triggers, rolls, hedges, exits, and the rally replay."""

import csv
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from strategies.straddle_trend import paper_bot as st


class RuleTests(unittest.TestCase):
    def test_atm_and_expiry(self):
        self.assertEqual(st.atm(24_324), 24_300)
        self.assertEqual(st.atm(24_326), 24_350)
        expiries = [date(2026, 11, 24), date(2026, 12, 29), date(2027, 1, 26)]
        self.assertEqual(st.pick_expiry(expiries, date(2026, 11, 3)), date(2026, 12, 29))   # Nov is 21 days away
        self.assertEqual(st.pick_expiry(expiries, date(2026, 10, 20)), date(2026, 11, 24))
        with self.assertRaises(ValueError):
            st.pick_expiry(expiries, date(2027, 1, 1))

    def test_decision_times_act_once_and_catch_up_once(self):
        self.assertEqual(st.decision_due(datetime(2026, 12, 16, 9, 19), ""), "")
        self.assertEqual(st.decision_due(datetime(2026, 12, 16, 9, 20), ""), "2026-12-16 09:20")
        self.assertEqual(st.decision_due(datetime(2026, 12, 16, 9, 45), "2026-12-16 09:20"), "")
        self.assertEqual(st.decision_due(datetime(2026, 12, 16, 11, 0), "2026-12-15 15:00"), "2026-12-16 10:00")
        self.assertEqual(st.decision_due(datetime(2026, 12, 16, 15, 29), "2026-12-16 15:00"), "")

    def test_no_trigger_holds(self):
        action, _, checks = st.decide_action(320, -0.23, 23800, 23800, 24100, 0, 0)
        self.assertEqual(action, "HOLD")
        self.assertEqual(len(checks), 6)            # every condition is reported, met or not

    def test_rally_rolls_the_put_and_fall_rolls_the_call(self):
        self.assertEqual(st.decide_action(500, -0.2, 23800, 23800, 24300, 0, 0)[:2], ("ROLL", 1))
        self.assertEqual(st.decide_action(-500, 0.2, 23800, 23800, 23300, 0, 0)[:2], ("ROLL", -1))

    def test_delta_alone_triggers_in_the_losing_direction(self):
        self.assertEqual(st.decide_action(180, -0.31, 23800, 24300, 24500, 1, 0)[:2], ("ROLL", 1))
        self.assertEqual(st.decide_action(-180, 0.31, 23800, 23800, 23600, 1, 0)[:2], ("ROLL", -1))

    def test_hedge_after_the_rolls_or_too_much_inversion(self):
        self.assertEqual(st.decide_action(500, -0.4, 23800, 24500, 25000, 2, 0)[0], "HEDGE")
        self.assertEqual(st.decide_action(500, -0.4, 23800, 24300, 24850, 1, 0)[0], "HEDGE")   # inverts 1050
        self.assertEqual(st.decide_action(500, -0.4, 23800, 24300, 24800, 1, 0)[0], "ROLL")    # inverts 1000

    def test_trigger_after_the_last_hedge_exits(self):
        self.assertEqual(st.decide_action(500, -0.4, 23800, 24500, 25000, 2, 2)[0], "EXIT")

    def test_hedge_stop(self):
        self.assertTrue(st.hedge_stop_hit(24_500, 24_800, 1))
        self.assertFalse(st.hedge_stop_hit(24_501, 24_800, 1))
        self.assertTrue(st.hedge_stop_hit(23_600, 23_300, -1))

    def test_straddle_delta_is_near_zero_at_the_money(self):
        years = st.years_to(date(2026, 12, 29), datetime(2026, 11, 3, 15, 0))
        price = st.option_price(23_800, 23_800, years, 0.14, "CE")
        call = st.option_delta(price, 23_800, 23_800, years, "CE")
        put = st.option_delta(st.option_price(23_800, 23_800, years, 0.14, "PE"), 23_800, 23_800, years, "PE")
        self.assertAlmostEqual(call - put, 1)
        self.assertAlmostEqual(call + put, 0, delta=0.05)


class SimulationTests(unittest.TestCase):
    """The plain straddle of the user's examples (WINGS = 0); the iron fly has its own test."""

    def setUp(self):
        self.wings, st.WINGS = st.WINGS, 0.0

    def tearDown(self):
        st.WINGS = self.wings

    def run_path(self, path):
        with tempfile.TemporaryDirectory() as folder:
            bot = st.simulate(path, out_dir=Path(folder))
            with (Path(folder) / "trades.csv").open(newline="", encoding="utf-8") as handle:
                return bot, list(csv.DictReader(handle))

    def test_the_rally_rolls_twice_hedges_once_and_exits_on_time(self):
        bot, rows = self.run_path(st.SIM_PATH)
        roles = [(r["action"], r["role"], r["symbol"]) for r in rows]
        self.assertEqual(roles[:2], [("OPEN", "SHORT_CE", "NIFTY26DEC23800CE"), ("OPEN", "SHORT_PE", "NIFTY26DEC23800PE")])
        self.assertIn(("OPEN", "SHORT_PE", "NIFTY26DEC24300PE"), roles)
        self.assertIn(("OPEN", "SHORT_PE", "NIFTY26DEC24500PE"), roles)
        self.assertIn(("OPEN", "HEDGE", "NIFTY26DECFUT"), roles)
        self.assertTrue(all(r["role"].endswith("TIME_EXIT") for r in rows[-3:]))
        self.assertFalse(bot.state.legs)
        self.assertEqual(bot.state.last_exit_day, "2026-12-22")
        self.assertAlmostEqual(bot.state.realized, sum(float(r["realized_pnl"]) for r in rows), delta=1)

    def test_a_crash_hits_the_hard_stop(self):
        bot, rows = self.run_path((("2026-11-03 15:00", 23800), ("2026-11-04 09:20", 21800)))
        self.assertTrue(all(r["role"].endswith("HARD_STOP") for r in rows if r["action"] == "CLOSE"))
        self.assertFalse(bot.state.legs)

    def test_hedge_stop_closes_only_the_hedge(self):
        path = st.SIM_PATH[:6] + (("2026-11-25 15:00", 24450),)     # hedged long at 24800, then 350 back
        bot, rows = self.run_path(path)
        self.assertEqual([r["role"] for r in rows if r["action"] == "CLOSE"][-1], "HEDGE:HEDGE_STOP")
        self.assertEqual({leg.role for leg in bot.state.legs}, {"SHORT_CE", "SHORT_PE"})
        self.assertEqual(bot.state.hedges_used, 1)
        self.assertEqual(bot.state.ref_price, 24450)

    def test_iron_fly_buys_the_wings_first_and_keeps_them_when_rolling(self):
        st.WINGS = 1000.0
        bot, rows = self.run_path(st.SIM_PATH[:4])
        self.assertEqual([(r["side"], r["symbol"]) for r in rows[:4]], [
            ("BUY", "NIFTY26DEC24800CE"), ("BUY", "NIFTY26DEC22800PE"),
            ("SELL", "NIFTY26DEC23800CE"), ("SELL", "NIFTY26DEC23800PE")])
        self.assertEqual({leg.symbol for leg in bot.state.legs if leg.role.startswith("WING")},
                         {"NIFTY26DEC24800CE", "NIFTY26DEC22800PE"})
        self.assertGreater(bot.state.net_points, 0)


if __name__ == "__main__":
    unittest.main()
