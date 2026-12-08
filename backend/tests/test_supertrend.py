"""Supertrend (indicator/supertrend.py) against values worked out by hand from the Pine v4 script."""

import unittest
from datetime import datetime, timedelta

from indicator.alpha import Candle
from indicator.supertrend import last_flip, supertrend

# (high, low, close); with period 2 and multiplier 1 every step can be checked on paper:
#   bar 1: ATR = SMA(2, 2) = 2      src 11   up 9      dn 13
#   bar 2: TR 3, ATR 2.5            src 13   up 10.5   dn 13 (min with dn1 13: close[1] 11 < 13)
#   bar 3: TR 4, ATR 3.25           src 11   up 10.5 (ratchet: max(7.75, 10.5)), dn 14.25; close 9.5 < up1 10.5 -> SELL
#   bar 4: TR 5.5, ATR 4.375        src 14   up 9.625, dn 14.25 (min(18.375, 14.25)); close 14.5 > dn1 14.25 -> BUY
BARS = [(11, 9, 10), (12, 10, 11), (14, 12, 13), (13, 9, 9.5), (15, 13, 14.5)]


def candles(bars=BARS):
    start = datetime(2026, 12, 1)
    return [Candle(start + timedelta(days=i), (h + l) / 2, h, l, c, 1000.0) for i, (h, l, c) in enumerate(bars)]


class SupertrendTests(unittest.TestCase):
    def test_values_match_the_hand_calculation(self):
        rows = supertrend(candles(), period=2, multiplier=1.0)
        self.assertIsNone(rows[0]["atr"])                         # RMA(2) needs two bars
        self.assertEqual([r["atr"] for r in rows[1:]], [2.0, 2.5, 3.25, 4.375])
        self.assertEqual([r["up"] for r in rows[1:]], [9.0, 10.5, 10.5, 9.625])
        self.assertEqual([r["dn"] for r in rows[1:]], [13.0, 13.0, 14.25, 14.25])
        self.assertEqual([r["trend"] for r in rows], [1, 1, 1, -1, 1])

    def test_signals_and_the_plotted_line(self):
        rows = supertrend(candles(), period=2, multiplier=1.0)
        self.assertEqual([r["sell"] for r in rows], [False, False, False, True, False])
        self.assertEqual([r["buy"] for r in rows], [False, False, False, False, True])
        self.assertEqual(rows[3]["line"], 14.25)                  # red line (dn) while trend is -1
        self.assertEqual(rows[4]["line"], 9.625)                  # green line (up) once trend is 1
        self.assertTrue(last_flip(rows)["buy"])

    def test_no_flip_before_the_atr_exists(self):
        rows = supertrend(candles([(10, 5, 6), (20, 1, 2)]), period=5)
        self.assertEqual([r["trend"] for r in rows], [1, 1])
        self.assertFalse(any(r["buy"] or r["sell"] for r in rows))
        self.assertIsNone(rows[-1]["line"])

    def test_sma_atr_starts_one_bar_later(self):
        rows = supertrend(candles(), period=2, multiplier=1.0, change_atr=False)
        self.assertIsNone(rows[1]["atr"])                         # Pine's `tr` is na on the first bar
        self.assertEqual(rows[2]["atr"], 2.5)                     # SMA of TR 2 and 3


if __name__ == "__main__":
    unittest.main()
