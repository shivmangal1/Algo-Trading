"""Gann Buying paper bot (strategies/gann_buying/paper_bot.py): GANN regain/loss, the four ALPHA boxes, exits."""

import unittest
from datetime import datetime, timedelta

from strategies.gann_buying import paper_bot as ga

BUY = {"rsi": 58.0, "di_plus": 26.0, "di_minus": 14.0}      # ALPHA table: RSI Buy, ADX Buy+
SELL = {"rsi": 42.0, "di_plus": 14.0, "di_minus": 26.0}     # RSI Sell, ADX Sell-


def rows(closes_emas, alpha=BUY, last=None):
    """ALPHA-like rows from (close, ema) pairs, EMA21 = EMA50 = ema; `alpha` on every row, `last` overrides the last."""
    start = datetime(2026, 12, 11, 10, 0)
    out = [{"timestamp": start + timedelta(minutes=5 * i), "close": c, "high": c, "low": c, "ema21": e, "ema50": e,
            **alpha} for i, (c, e) in enumerate(closes_emas)]
    if last:
        out[-1].update(last)
    return out


class GannTests(unittest.TestCase):
    def test_nearest_level_either_side(self):
        self.assertEqual(ga.nearest_level(25910.0), (25921.0, 11.0))
        self.assertEqual(ga.nearest_level(25612.0), (25601.0, 11.0))

    def test_target_is_the_next_level(self):
        self.assertEqual(ga.target_level(25601.0, "LONG"), 25921.0)
        self.assertEqual(ga.target_level(25921.0, "SHORT"), 25601.0)

    def test_setup_level(self):
        self.assertEqual(ga.setup_level(25700.0, "LONG"), 25601.0)
        self.assertEqual(ga.setup_level(25601.0, "LONG"), 25601.0)                # on it counts
        self.assertEqual(ga.setup_level(25900.0, "SHORT"), 25921.0)


class BoxTests(unittest.TestCase):
    def row(self, **changes):
        return {"close": 25700.0, "ema21": 25690.0, "ema50": 25650.0, **BUY, **changes}

    def test_four_boxes_coloured_like_the_alpha_table(self):
        self.assertEqual([ok for _, ok in ga.alpha_boxes(self.row(), "LONG")], [True] * 4)
        self.assertEqual([ok for _, ok in ga.alpha_boxes(self.row(close=25600.0, **SELL), "SHORT")], [True] * 4)

    def test_each_box(self):
        self.assertEqual([ok for _, ok in ga.alpha_boxes(self.row(rsi=50.0), "LONG")], [False, True, True, True])
        self.assertEqual([ok for _, ok in ga.alpha_boxes(self.row(di_minus=30.0), "LONG")], [True, False, True, True])
        self.assertEqual([ok for _, ok in ga.alpha_boxes(self.row(close=25680.0), "LONG")], [True, True, False, True])
        self.assertEqual([ok for _, ok in ga.alpha_boxes(self.row(close=25690.0), "LONG")], [True, True, True, True])  # on EMA21: green

    def test_missing_values_are_neither_colour(self):
        empty = {"close": 25700.0, "ema21": None, "ema50": None, "rsi": None, "di_plus": None, "di_minus": None}
        self.assertEqual([ok for _, ok in ga.alpha_boxes(empty, "LONG")], [False] * 4)
        self.assertEqual([ok for _, ok in ga.alpha_boxes(empty, "SHORT")], [False] * 4)


class SetupTests(unittest.TestCase):
    # 11 Dec: gap down under 25601 (25560), back above it under the EMAs, then a close above them at 25705
    LONG = [(25560.0, 25750.0), (25580.0, 25745.0), (25620.0, 25735.0), (25650.0, 25720.0),
            (25680.0, 25700.0), (25705.0, 25698.0)]
    # 23 Nov: above 25601, back below it while still over the EMAs, then a close under them
    SHORT = [(25650.0, 25560.0), (25620.0, 25570.0), (25595.0, 25585.0), (25592.0, 25588.0),
             (25591.0, 25589.0), (25580.0, 25590.0)]

    def test_long(self):
        result = ga.evaluate(rows(self.LONG))
        self.assertEqual(result["signal"], "LONG")
        self.assertEqual((result["level"], result["target"]), (25601.0, 25921.0))
        self.assertEqual([ok for _, ok in result["checks"]["LONG"]], [True] * 6)

    def test_short(self):
        result = ga.evaluate(rows(self.SHORT, SELL))
        self.assertEqual(result["signal"], "SHORT")
        self.assertEqual((result["level"], result["target"]), (25601.0, 25281.0))

    def test_gap_that_regains_the_level(self):
        # 25 Nov 9:15: the day before under 25601 and the EMAs; the opening candle above all of them
        gap = [(25380.0, 25480.0)] * 5 + [(25690.0, 25470.0)]
        self.assertEqual(ga.evaluate(rows(gap))["signal"], "LONG")

    def test_box_turning_green_last_completes_the_setup(self):
        # above 25601 and the EMAs already, RSI turns Buy on this candle
        late = [(25560.0, 25500.0)] * 3 + [(25620.0, 25550.0)] * 2 + [(25630.0, 25555.0)]
        data = rows(late)
        data[-2].update(rsi=48.0)
        self.assertEqual(ga.evaluate(data)["signal"], "LONG")

    def test_each_condition_is_needed(self):
        never_below = [(25620.0, 25750.0)] * 5 + [(25705.0, 25698.0)]           # never under 25601
        self.assertEqual(ga.evaluate(rows(never_below))["signal"], "")
        self.assertEqual(ga.evaluate(rows(self.LONG[:-1] + [(25690.0, 25698.0)]))["signal"], "")   # under the EMAs
        self.assertEqual(ga.evaluate(rows(self.LONG + [(25720.0, 25699.0)]))["signal"], "")       # complete a candle ago
        self.assertEqual(ga.evaluate(rows(self.LONG, last={"rsi": 49.0}))["signal"], "")           # RSI Sell
        self.assertEqual(ga.evaluate(rows(self.LONG, last={"di_minus": 30.0}))["signal"], "")      # ADX Sell-
        self.assertEqual(ga.evaluate(rows(self.LONG, last={"ema21": 25710.0}))["signal"], "")      # under EMA21
        self.assertEqual(ga.evaluate(rows(self.LONG, SELL))["signal"], "")

    def test_regain_lookback(self):
        self.assertEqual(ga.evaluate(rows(self.LONG), lookback=3)["signal"], "")     # 25580 is 4 candles back

    def test_every_condition_is_reported(self):
        result = ga.evaluate(rows(self.LONG, last={"rsi": 45.0}))
        self.assertEqual([len(result["checks"][side]) for side in ("LONG", "SHORT")], [6, 6])
        self.assertEqual([ok for _, ok in result["checks"]["LONG"]], [True, False, True, True, True, True])


class ExitTests(unittest.TestCase):
    def test_stop_is_a_close_back_across_the_gann_level(self):
        self.assertTrue(ga.stop_hit("LONG", 25599.0, 25601.0))
        self.assertFalse(ga.stop_hit("LONG", 25601.0, 25601.0))
        self.assertTrue(ga.stop_hit("SHORT", 25605.0, 25601.0))
        self.assertFalse(ga.stop_hit("SHORT", 25595.0, 25601.0))
        self.assertFalse(ga.stop_hit("LONG", 25500.0, 0.0))

    def test_target_on_nifty(self):
        self.assertTrue(ga.target_hit("LONG", 25921.0, 25921.0))
        self.assertFalse(ga.target_hit("LONG", 25920.0, 25921.0))
        self.assertTrue(ga.target_hit("SHORT", 25280.0, 25281.0))
        self.assertFalse(ga.target_hit("LONG", 0.0, 25921.0))


if __name__ == "__main__":
    unittest.main()
