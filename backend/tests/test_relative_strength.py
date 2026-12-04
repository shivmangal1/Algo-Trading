import math
import unittest
from datetime import datetime, timedelta

from indicator.relative_strength import (
    _rising, _sma, align_closes, relative_strength, summarize, to_weekly,
)


def series(values, start=datetime(2026, 1, 1)):
    return [(start + timedelta(days=index), float(value)) for index, value in enumerate(values)]


class RelativeStrengthTests(unittest.TestCase):
    def test_formula_matches_the_indicator(self):
        # Stock 100 -> 120 (+20%), benchmark 1000 -> 1100 (+10%): RS = 1.2 / 1.1 - 1.
        rows = relative_strength(series([100, 110, 120]), series([1000, 1050, 1100]), period=2,
                                 rs_ma_period=1, price_ma_period=1)
        self.assertIsNone(rows[0].rs)
        self.assertIsNone(rows[1].rs)
        self.assertAlmostEqual(rows[2].rs, 1.2 / 1.1 - 1)
        self.assertTrue(rows[2].outperforming)
        self.assertEqual(rows[2].reference_time, datetime(2026, 1, 1))

    def test_stock_falling_less_than_the_market_is_still_outperforming(self):
        rows = relative_strength(series([100, 95]), series([100, 80]), period=1, rs_ma_period=1, price_ma_period=1)
        self.assertAlmostEqual(rows[1].rs, 0.95 / 0.8 - 1)
        self.assertGreater(rows[1].rs, 0)

    def test_same_move_gives_zero(self):
        rows = relative_strength(series([50, 60, 75]), series([200, 240, 300]), period=2, rs_ma_period=1, price_ma_period=1)
        self.assertAlmostEqual(rows[2].rs, 0.0)

    def test_benchmark_gaps_use_the_last_known_close(self):
        stock = series([10, 11, 12, 13])
        bench = [series([100, 101, 102, 103])[i] for i in (0, 1, 3)]  # day 3 missing
        aligned = align_closes(stock, bench)
        self.assertEqual([row[2] for row in aligned], [100, 101, 101, 103])

    def test_stock_candles_before_any_benchmark_are_dropped(self):
        aligned = align_closes(series([1, 2, 3]), series([10, 20], start=datetime(2026, 1, 2)))
        self.assertEqual([row[1] for row in aligned], [2, 3])

    def test_trend_angle_and_rs_mean(self):
        # A stock that keeps beating a flat benchmark: RS rises every day.
        stock = [100 * 1.01 ** day for day in range(20)]
        rows = relative_strength(series(stock), series([1000] * 20), period=5, trend_range=3, rs_ma_period=3, price_ma_period=3)
        last = rows[-1]
        expected_rs = 1.01 ** 5 - 1
        self.assertAlmostEqual(last.rs, expected_rs)
        self.assertAlmostEqual(last.rs_trend_angle, math.atan(0.0))  # constant RS once period is filled
        self.assertAlmostEqual(last.rs_ma, expected_rs)

    def test_rs_mean_rising_and_price_confirmation(self):
        stock = [100 * 1.001 ** (day * day) for day in range(30)]  # % gains grow daily: RS and its mean keep rising
        rows = relative_strength(series(stock), series([1000] * 30), period=5, trend_range=3, rs_ma_period=3, price_ma_period=3)
        last = rows[-1]
        self.assertGreater(last.rs_trend_angle, 0)
        self.assertTrue(last.rs_ma_rising)
        self.assertFalse(last.rs_ma_falling)
        self.assertTrue(last.price_bullish)
        self.assertFalse(last.price_bearish)
        summary = summarize("NSE:TEST", rows, "NSE:NIFTY 50", 5)
        self.assertEqual((summary["status"], summary["rs_trend"], summary["strength"], summary["price"]),
                         ("Outperforming", "Rising", "Rising strength", "Bullish"))

    def test_falling_price_gives_bearish_confirmation(self):
        stock = [1000 * 0.999 ** (day * day) for day in range(30)]
        rows = relative_strength(series(stock), series([1000] * 30), period=5, rs_ma_period=3, price_ma_period=3)
        self.assertTrue(rows[-1].price_bearish)
        self.assertTrue(rows[-1].rs_ma_falling)
        self.assertEqual(summarize("X", rows, "B", 5)["status"], "Underperforming")

    def test_not_enough_history(self):
        rows = relative_strength(series([1, 2]), series([1, 2]), period=123)
        self.assertIn("error", summarize("X", rows, "B", 123))

    def test_pine_helpers(self):
        self.assertEqual(_sma([1, 2, 3, None, 5, 6, 7], 3), [None, None, 2, None, None, None, 6])
        self.assertTrue(_rising([1, 2, 3, 4], 3, 3))
        self.assertFalse(_rising([1, 5, 3, 4], 3, 3))
        self.assertFalse(_rising([None, 2, 3, 4], 3, 3))

    def test_weekly_uses_last_close_of_each_week(self):
        # 2026-01-05 is a Monday.
        daily = series([1, 2, 3, 4, 5, 6, 7, 8], start=datetime(2026, 1, 5))
        self.assertEqual(to_weekly(daily), [(datetime(2026, 1, 5), 7.0), (datetime(2026, 1, 12), 8.0)])

    def test_invalid_period(self):
        with self.assertRaises(ValueError):
            relative_strength(series([1]), series([1]), period=0)


if __name__ == "__main__":
    unittest.main()
