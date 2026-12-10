"""OM paper bot (strategies/om/paper_bot.py): trend, strikes, credit, size, exits."""

import unittest
from datetime import date

from strategies.om import paper_bot as om
from strategies.om.backtest import ema_series


class TrendTests(unittest.TestCase):
    def test_bull_needs_price_and_20_ema_above_50_ema(self):
        self.assertEqual(om.trend_signal(om.trend_checks(25000, 24800, 24500)), "BULL")
        self.assertIsNone(om.trend_signal(om.trend_checks(25000, 24400, 24500)))    # 20 EMA below 50: mixed
        self.assertIsNone(om.trend_signal(om.trend_checks(24400, 24800, 24500)))    # price below 50 EMA: mixed

    def test_bear_mirror(self):
        self.assertEqual(om.trend_signal(om.trend_checks(24000, 24200, 24500)), "BEAR")

    def test_every_condition_is_listed(self):
        checks = om.trend_checks(25000, 24800, 24500)
        self.assertEqual([ok for _, ok in checks["BULL"]], [True, True])
        self.assertEqual([ok for _, ok in checks["BEAR"]], [False, False])


class SpreadTests(unittest.TestCase):
    STRIKES = [float(s) for s in range(23000, 27001, 50)]

    def test_bull_put_spread_1_5_percent_otm(self):
        self.assertEqual(om.option_kind("BULL"), "PE")
        self.assertEqual(om.spread_strikes("BULL", 25000, self.STRIKES), (24600.0, 24400.0))   # 24625: tie -> further OTM
        self.assertEqual(om.spread_strikes("BULL", 25100, self.STRIKES), (24700.0, 24500.0))   # 24723.5

    def test_bear_call_spread_1_5_percent_otm(self):
        self.assertEqual(om.option_kind("BEAR"), "CE")
        self.assertEqual(om.spread_strikes("BEAR", 25000, self.STRIKES), (25400.0, 25600.0))   # 25000 x 1.015 = 25375

    def test_strikes_by_credit_nearest_40_at_least_1_percent_otm(self):
        puts = {24900.0: 120.0, 24800.0: 95.0, 24700.0: 70.0, 24600.0: 52.0, 24500.0: 38.0, 24400.0: 27.0,
                24300.0: 19.0, 24200.0: 12.0, 24100.0: 8.0}
        # 24800 (0.8% OTM) is too close; 24700 - 24500 = 32, 24600 - 24400 = 25, 24500 - 24300 = 19 -> 35+ needed:
        self.assertIsNone(om.spread_by_credit("BULL", 25000, puts))
        puts[24500.0] = 60.0                                           # 24700 - 24500 = 10, 24500 - 24300 = 41
        self.assertEqual(om.spread_by_credit("BULL", 25000, puts), (24500.0, 24300.0, 41.0))

    def test_credit_between_35_and_80(self):
        ok = lambda credit: all(passed for _, passed in om.credit_checks(credit))
        self.assertEqual([ok(34.95), ok(35), ok(80), ok(80.05)], [False, True, True, False])

    def test_size_risks_2_percent(self):
        self.assertEqual(om.lots_for(50, 65, 1_000_000), 6)        # Rs 20,000 / (50 x 65 = 3,250) = 6.15
        self.assertEqual(om.lots_for(35, 65, 1_000_000), 8)
        self.assertEqual(om.lots_for(10, 65, 1_000_000), 10)       # capped at MAX_LOTS
        self.assertEqual(om.lots_for(80, 65, 100_000), 1)          # never below 1


class ExitTests(unittest.TestCase):
    def test_target_half_the_credit_stop_twice(self):
        self.assertIsNone(om.exit_reason(25.05, 50))
        self.assertEqual(om.exit_reason(25, 50), "TARGET")
        self.assertIsNone(om.exit_reason(99.95, 50))
        self.assertEqual(om.exit_reason(100, 50), "STOP_LOSS")

    def test_trend_break_on_the_20_ema(self):
        self.assertTrue(om.trend_broken("BULL", 24790, 24800))
        self.assertFalse(om.trend_broken("BULL", 24810, 24800))
        self.assertTrue(om.trend_broken("BEAR", 24810, 24800))

    def test_time_exit_day_before_expiry(self):
        self.assertFalse(om.time_exit_due(date(2026, 12, 11), date(2026, 12, 15)))
        self.assertTrue(om.time_exit_due(date(2026, 12, 14), date(2026, 12, 15)))

    def test_expiry_8_days_out_on_monday(self):
        expiries = [date(2026, 12, 8), date(2026, 12, 15), date(2026, 12, 22)]
        self.assertEqual(om.pick_expiry(expiries, date(2026, 12, 7)), date(2026, 12, 15))


class EmaTests(unittest.TestCase):
    def test_live_ema_matches_the_series(self):
        closes = [100.0 + i for i in range(60)]
        self.assertAlmostEqual(om.ema_with_price(closes[:-1], closes[-1], 20), ema_series(closes, 20)[-1])


if __name__ == "__main__":
    unittest.main()
