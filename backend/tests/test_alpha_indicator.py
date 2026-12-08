import unittest
from datetime import datetime, timedelta

from indicator.alpha import (
    AlphaParams, Candle, align_benchmark, compute_alpha, crossover, current_state, dashboard, ema,
    parabolic_sar, pivots, recent_events, rsi, sma, to_weekly, vwap,
)


def candles(closes, start=datetime(2026, 1, 1), step=timedelta(days=1), spread=1.0, volume=1000.0):
    """Candles that open at the previous close and close at `closes`."""
    out, prev = [], closes[0]
    for index, close in enumerate(closes):
        out.append(Candle(start + step * index, prev, max(prev, close) + spread, min(prev, close) - spread, close, volume))
        prev = close
    return out


class PrimitiveTests(unittest.TestCase):
    def test_ema_is_seeded_with_the_sma(self):
        values = [1.0, 2.0, 3.0, 4.0]
        out = ema(values, 3)
        self.assertEqual(out[:2], [None, None])
        self.assertAlmostEqual(out[2], 2.0)                    # SMA of 1, 2, 3
        self.assertAlmostEqual(out[3], 0.5 * 4 + 0.5 * 2.0)    # alpha = 2 / (3 + 1)

    def test_sma_needs_a_full_window_without_gaps(self):
        self.assertEqual(sma([1.0, None, 3.0, 5.0], 2), [None, None, None, 4.0])

    def test_rsi_extremes(self):
        self.assertEqual(rsi([float(x) for x in range(30)], 14)[-1], 100.0)
        self.assertEqual(rsi([float(30 - x) for x in range(30)], 14)[-1], 0.0)
        self.assertIsNone(rsi([float(x) for x in range(30)], 14)[13])

    def test_crossover_needs_the_previous_bar_at_or_below(self):
        self.assertEqual(crossover([1.0, 3.0, 4.0], [2.0, 2.0, 2.0]), [False, True, False])
        self.assertEqual(crossover([None, 3.0], [2.0, 2.0]), [False, False])

    def test_pivot_high_is_placed_on_the_pivot_candle(self):
        highs = [1.0, 2.0, 5.0, 2.0, 1.0]
        self.assertEqual(pivots(highs, 2, 2, high=True), [None, None, 5.0, None, None])

    def test_sar_trails_below_a_rising_market(self):
        bars = candles([100 + i for i in range(20)])
        sar = parabolic_sar([c.high for c in bars], [c.low for c in bars], [c.close for c in bars])
        self.assertIsNone(sar[0])
        self.assertTrue(all(sar[i] < bars[i].low for i in range(2, 20)))

    def test_vwap_resets_each_session_intraday_and_is_the_price_on_daily(self):
        day1 = [datetime(2026, 1, 5, 9, 15) + timedelta(minutes=15 * k) for k in range(3)]
        day2 = [datetime(2026, 1, 6, 9, 15) + timedelta(minutes=15 * k) for k in range(3)]
        out = vwap(day1 + day2, [10.0, 20.0, 30.0, 40.0, 50.0, 60.0], [1.0, 1.0, 2.0, 1.0, 3.0, 0.0])
        self.assertAlmostEqual(out[1], 15.0)
        self.assertAlmostEqual(out[2], (10 + 20 + 60) / 4)
        self.assertAlmostEqual(out[3], 40.0)                    # new session
        self.assertAlmostEqual(out[5], (40 + 150) / 4)
        daily = [datetime(2026, 1, d) for d in (5, 6, 7)]
        self.assertEqual(vwap(daily, [1.0, 2.0, 3.0], [5.0, 5.0, 5.0]), [1.0, 2.0, 3.0])

    def test_benchmark_carries_the_last_close_forward(self):
        stamps = [datetime(2026, 1, d) for d in (1, 2, 3)]
        self.assertEqual(align_benchmark(stamps, [(datetime(2026, 1, 2), 50.0)]), [None, 50.0, 50.0])

    def test_weekly_candles_from_daily(self):
        days = [Candle(datetime(2026, 1, 5) + timedelta(days=d), 10 + d, 20 + d, 5 - d, 11 + d, 100) for d in range(5)]
        week = to_weekly(days)
        self.assertEqual(len(week), 1)
        self.assertEqual((week[0].open, week[0].high, week[0].low, week[0].close, week[0].volume), (10, 24, 1, 15, 500))


class AlphaTests(unittest.TestCase):
    def test_buy_signal_needs_ema_cross_above_sma200(self):
        # Long uptrend (price above SMA200), a dip, then a recovery: EMA3 crosses back above EMA15.
        closes = [100 + i * 0.5 for i in range(260)] + [225 - i * 2 for i in range(10)] + [207 + i * 3 for i in range(10)]
        rows = compute_alpha(candles(closes))
        longs = [i for i, row in enumerate(rows) if row["long"]]
        self.assertTrue(longs)
        self.assertTrue(all(rows[i]["close"] > rows[i]["sma200"] for i in longs))
        self.assertFalse(any(row["short"] for row in rows))      # never below SMA200

    def test_consolidation_and_52_week_levels(self):
        rows = compute_alpha(candles([100.0 + (i % 2) * 0.5 for i in range(260)], spread=0.2))
        self.assertTrue(rows[-1]["consolidating"])
        self.assertIsNone(rows[250]["high52"])
        self.assertAlmostEqual(rows[-1]["high52"], 100.7)

    def test_relative_strength_against_the_benchmark(self):
        bars = candles([100 + i for i in range(130)])
        bench = [(c.timestamp, 1000.0) for c in bars]           # flat market
        last = compute_alpha(bars, bench)[-1]
        self.assertAlmostEqual(last["rs21"], (229 / 208 - 1) * 100)
        self.assertGreater(last["rs123"], 0)
        self.assertTrue(last["rs_bull"])
        self.assertIsNone(compute_alpha(bars)[-1]["rs21"])

    def test_three_rising_candles_on_high_volume_are_aqua(self):
        bars = candles([100 + (i % 2) for i in range(30)])
        for index, close in zip(range(27, 30), (103.0, 106.0, 109.0)):
            prev = bars[index - 1].close
            bars[index] = Candle(bars[index].timestamp, prev, close + 0.5, prev - 0.5, close, 1000.0)
        bars[29].volume = 5000.0
        rows = compute_alpha(bars, params=AlphaParams())
        self.assertTrue(rows[29]["hv_momentum_up"])
        self.assertEqual(rows[29]["bar_color"], "aqua")          # overrides the higher-high yellow

    def test_dashboard_and_summary_on_short_history(self):
        rows = compute_alpha(candles([100 + i % 7 for i in range(40)]))
        table = dashboard(rows)
        self.assertEqual([row["indicator"] for row in table],
                         ["MACD Hist", "RSI (14)", "ADX (14)", "RS 123", "RS 65", "RS 21"])
        self.assertEqual(table[4]["ema_value"], None)            # EMA200 not ready yet
        self.assertEqual(table[3]["signal"], "—")                # no benchmark
        self.assertIn("PSAR", current_state(rows))
        self.assertIsInstance(recent_events(rows), dict)
        self.assertEqual(dashboard([]), [])


if __name__ == "__main__":
    unittest.main()
