import unittest
from datetime import datetime, timedelta

from indicator.fno_screener import Candle, atr, ema, scan, sma, true_ranges, zone


def candles_from(closes, *, spread=2.0, volume=1_000_000, last=None):
    start = datetime(2026, 1, 1)
    rows = [Candle(start + timedelta(days=i), c, c + spread / 2, c - spread / 2, c, volume) for i, c in enumerate(closes)]
    if last:
        rows[-1] = Candle(rows[-1].day, *last)
    return rows


class ScreenerTests(unittest.TestCase):
    def test_true_range_uses_previous_close_gaps(self):
        rows = [Candle(datetime(2026, 1, 1), 10, 11, 9, 10, 0), Candle(datetime(2026, 1, 2), 14, 15, 13, 14, 0)]
        self.assertEqual(true_ranges(rows), [2, 5])  # gap up: high 15 - previous close 10

    def test_atr_is_an_ema_of_true_range(self):
        rows = [Candle(datetime(2026, 1, 1) + timedelta(days=i), 0, h, 0, 0, 0) for i, h in enumerate([2, 4, 6, 8])]
        # TRs: 2, 4, 6, 8 (low 0, close 0). Length 3: alpha 0.5. 2 -> 3 -> 4.5 -> 6.25.
        self.assertEqual(atr(rows, 3), 6.25)
        self.assertEqual(atr(rows, 1), 8)  # ATR(1) is the latest true range
        self.assertIsNone(atr(rows, 5))

    def test_sma(self):
        self.assertEqual(sma([1, 2, 3, 4], 2), 3.5)
        self.assertIsNone(sma([1], 2))

    def test_uptrend_with_liquidity_and_strong_close_passes(self):
        closes = [1000 + day for day in range(260)]
        # Last day: up, closes near its high, and a wide range (big true range vs ATR).
        rows = candles_from(closes, volume=500_000, last=(1255, 1262, 1250, 1260, 500_000))
        result = scan(rows)
        self.assertTrue(result["passed"], result["failed"])

    def test_each_condition_can_fail(self):
        closes = [1000 + day for day in range(260)]
        cases = {
            "close > previous close": (1259, 1262, 1250, 1257, 500_000),
            "SMA(turnover, 50) > ₹20 Cr": None,
            # Range 1240-1290: the close must beat 1260; 1259.5 is still above yesterday's 1258.
            "close in upper 60% of day's range": (1255, 1290, 1240, 1259.5, 500_000),
        }
        for condition, last in cases.items():
            with self.subTest(condition=condition):
                volume = 1_000 if last is None else 500_000
                rows = candles_from(closes, volume=volume, last=last or (1255, 1262, 1250, 1260, volume))
                result = scan(rows)
                self.assertFalse(result["passed"])
                self.assertIn(condition, result["failed"])

    def test_downtrend_fails_moving_averages(self):
        closes = [2000 - day for day in range(260)]
        rows = candles_from(closes, volume=500_000, last=(1745, 1752, 1738, 1750, 500_000))
        failed = scan(rows)["failed"]
        self.assertIn("close > SMA 200", failed)
        self.assertIn("close > SMA 50", failed)

    def test_ema_is_seeded_with_the_sma(self):
        # Length 3: seed (1+2+3)/3 = 2, alpha 0.5: then 4 -> 3, then 6 -> 4.5.
        self.assertEqual(ema([1, 2, 3, 4, 6], 3), 4.5)
        self.assertIsNone(ema([1, 2], 3))

    def test_zone_labels(self):
        self.assertEqual(zone(110, 100, 0.02, 0.05, 0.10), "Super Bullish")
        self.assertEqual(zone(110, 100, 0.02, -0.01, 0.10), "Mild Bullish")
        self.assertEqual(zone(110, 100, -0.02, -0.01, 0.10), "Mild Bullish")   # RS-51 negative wins over RS-21
        self.assertEqual(zone(110, 100, 0.02, 0.05, -0.10), "Bullish")        # RS-123 negative: not Super
        self.assertEqual(zone(110, 100, 0.02, 0.05, None), "Bullish")
        self.assertIsNone(zone(110, 100, -0.02, 0.05, 0.10))                 # no rule covers this
        self.assertIsNone(zone(90, 100, 0.02, 0.05, 0.10))                   # below EMA 50
        self.assertIsNone(zone(100, None, 0.02, 0.05, 0.10))

    def test_short_history_is_rejected(self):
        self.assertFalse(scan(candles_from([100] * 50))["passed"])


if __name__ == "__main__":
    unittest.main()
