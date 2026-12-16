"""Gann Buying paper bot (strategies/gann_buying/paper_bot.py): GANN regain/loss, the four ALPHA boxes, exits."""

import unittest
from unittest import mock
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


def day_rows(closes, alpha=BUY, ema=None, day=15, start=(11, 0)):
    """One session's rows from closes; EMA21 = EMA50 = `ema` (default: 40 points on the setup's losing side)."""
    first = datetime(2026, 12, day, *start)
    return [{"timestamp": first + timedelta(minutes=5 * i), "close": c, "high": c, "low": c,
             "ema21": ema if ema is not None else c - 40 * (1 if alpha is BUY else -1),
             "ema50": ema if ema is not None else c - 40 * (1 if alpha is BUY else -1), **alpha}
            for i, c in enumerate(closes)]


class BreakoutTests(unittest.TestCase):
    """The GANN level as a breakout line (the user's rule since 17 Dec 2026)."""

    def test_breakout_candle_closes_across_the_level(self):
        # 15 Dec 12:25: 25,898.85 under 25921, then 25,931.60 above it, boxes green
        result = ga.evaluate(day_rows([25890.0, 25898.85, 25931.60]))
        self.assertEqual(result["signal"], "LONG")
        self.assertEqual((result["level"], result["target"]), (25921.0, 26245.0))
        self.assertEqual([ok for _, ok in result["checks"]["LONG"]], [True] * 6)

    def test_breakdown_is_the_mirror(self):
        result = ga.evaluate(day_rows([25940.0, 25925.0, 25905.0], SELL))
        self.assertEqual(result["signal"], "SHORT")
        self.assertEqual((result["level"], result["target"]), (25921.0, 25601.0))

    def test_a_gap_over_the_level_is_not_a_breakout(self):
        # 15 Dec 9:15: yesterday closed 25,885.85 under 25921, the first candle 26,005.85 above it
        data = day_rows([25885.85], day=12, start=(15, 25)) + day_rows([26005.85], start=(9, 15))
        result = ga.evaluate(data)
        self.assertEqual(result["signal"], "")
        self.assertEqual([ok for _, ok in result["checks"]["LONG"]], [True, False, True, True, True, True])
        # 16 Dec 9:15: gap down under 25921: no short either
        down = day_rows([25939.25], SELL, day=15, start=(15, 25)) + day_rows([25824.20], SELL, day=16, start=(9, 15))
        self.assertEqual(ga.evaluate(down)["signal"], "")

    def test_only_the_crossing_candle_counts(self):
        # already above the level a candle ago: no new breakout, even with every box green
        self.assertEqual(ga.evaluate(day_rows([25898.0, 25931.0, 25950.0]))["signal"], "")
        # crossed with the boxes not ready, the last box turns green a candle later: no trade (15 Dec 9:40-9:50)
        data = day_rows([25898.0, 25931.0, 25950.0])
        data[1].update(rsi=48.0)
        self.assertEqual(ga.evaluate(data[:2])["signal"], "")
        self.assertEqual(ga.evaluate(data)["signal"], "")

    def test_each_box_is_needed_on_the_breakout_candle(self):
        base = [25890.0, 25898.85, 25931.60]
        for change in ({"rsi": 49.0}, {"di_minus": 30.0}, {"ema21": 25940.0}, {"ema50": 25940.0}):
            data = day_rows(base)
            data[-1].update(change)
            self.assertEqual(ga.evaluate(data)["signal"], "", change)

    def test_replay_trades_15_dec_once_at_12_30(self):
        """The whole 15 Dec session: gap up, back under 25921 from 9:40, breakout at the 12:25 candle."""
        def candle(when, price):
            return ga.Candle(when, price, price, price, price)
        start = datetime(2026, 12, 10, 9, 15)
        history = [candle(start + timedelta(minutes=5 * i), 25700.0 + (i % 7)) for i in range(260)]
        day = datetime(2026, 12, 15, 9, 15)
        path = [26005.85, 25984.60, 25950.65, 25935.0, 25929.50, 25906.00, 25886.30, 25822.80]
        path += [25830.0 + 2 * i for i in range(29)] + [25898.85, 25931.60]     # the 12:25 candle breaks out
        path += [25965.90] * (73 - len(path))                                   # held to the 3:10 square-off
        candles = history + [candle(day + timedelta(minutes=5 * i), p) for i, p in enumerate(path)]
        with mock.patch.object(ga, "compute_alpha", side_effect=lambda cs: [
                {"timestamp": c.timestamp, "open": c.open, "high": c.high, "low": c.low, "close": c.close,
                 "ema21": c.close - 30, "ema50": c.close - 40, **BUY} for c in cs]):
            trades = [t for t in ga.replay(candles) if t["time"].date().day == 15]
        self.assertEqual([(t["side"], f"{t['time']:%H:%M}", t["entry"], t["reason"]) for t in trades],
                         [("LONG", "12:25", 25931.60, "SQUARE_OFF")])


class SetupTests(unittest.TestCase):
    """The first version of the entry rule (regained within 75 candles, gaps count), kept for the replay comparison."""
    # 11 Dec: gap down under 25601 (25560), back above it under the EMAs, then a close above them at 25705
    LONG = [(25560.0, 25750.0), (25580.0, 25745.0), (25620.0, 25735.0), (25650.0, 25720.0),
            (25680.0, 25700.0), (25705.0, 25698.0)]
    # 23 Nov: above 25601, back below it while still over the EMAs, then a close under them
    SHORT = [(25650.0, 25560.0), (25620.0, 25570.0), (25595.0, 25585.0), (25592.0, 25588.0),
             (25591.0, 25589.0), (25580.0, 25590.0)]

    def test_long(self):
        result = ga.evaluate(rows(self.LONG), breakout=False)
        self.assertEqual(result["signal"], "LONG")
        self.assertEqual((result["level"], result["target"]), (25601.0, 25921.0))
        self.assertEqual([ok for _, ok in result["checks"]["LONG"]], [True] * 6)

    def test_short(self):
        result = ga.evaluate(rows(self.SHORT, SELL), breakout=False)
        self.assertEqual(result["signal"], "SHORT")
        self.assertEqual((result["level"], result["target"]), (25601.0, 25281.0))

    def test_gap_that_regains_the_level(self):
        # 25 Nov 9:15: the day before under 25601 and the EMAs; the opening candle above all of them
        gap = [(25380.0, 25480.0)] * 5 + [(25690.0, 25470.0)]
        self.assertEqual(ga.evaluate(rows(gap), breakout=False)["signal"], "LONG")

    def test_box_turning_green_last_completes_the_setup(self):
        # above 25601 and the EMAs already, RSI turns Buy on this candle
        late = [(25560.0, 25500.0)] * 3 + [(25620.0, 25550.0)] * 2 + [(25630.0, 25555.0)]
        data = rows(late)
        data[-2].update(rsi=48.0)
        self.assertEqual(ga.evaluate(data, breakout=False)["signal"], "LONG")

    def test_each_condition_is_needed(self):
        never_below = [(25620.0, 25750.0)] * 5 + [(25705.0, 25698.0)]           # never under 25601
        self.assertEqual(ga.evaluate(rows(never_below), breakout=False)["signal"], "")
        self.assertEqual(ga.evaluate(rows(self.LONG[:-1] + [(25690.0, 25698.0)]), breakout=False)["signal"], "")   # under the EMAs
        self.assertEqual(ga.evaluate(rows(self.LONG + [(25720.0, 25699.0)]), breakout=False)["signal"], "")       # complete a candle ago
        self.assertEqual(ga.evaluate(rows(self.LONG, last={"rsi": 49.0}), breakout=False)["signal"], "")           # RSI Sell
        self.assertEqual(ga.evaluate(rows(self.LONG, last={"di_minus": 30.0}), breakout=False)["signal"], "")      # ADX Sell-
        self.assertEqual(ga.evaluate(rows(self.LONG, last={"ema21": 25710.0}), breakout=False)["signal"], "")      # under EMA21
        self.assertEqual(ga.evaluate(rows(self.LONG, SELL), breakout=False)["signal"], "")

    def test_regain_lookback(self):
        self.assertEqual(ga.evaluate(rows(self.LONG), lookback=3, breakout=False)["signal"], "")     # 25580 is 4 candles back

    def test_every_condition_is_reported(self):
        result = ga.evaluate(rows(self.LONG, last={"rsi": 45.0}), breakout=False)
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

    def test_max_loss_is_two_thousand_rupees_a_trade(self):
        self.assertEqual(ga.MAX_LOSS_RS, 2000.0)
        self.assertEqual(ga.MAX_TRADES, 2)
        # 65 qty bought at 100: Rs 2,000 is a fall of 30.77 points, so 69.23 or lower sells
        self.assertTrue(ga.max_loss_hit(100.0, 69.20, 65))
        self.assertFalse(ga.max_loss_hit(100.0, 69.30, 65))
        self.assertFalse(ga.max_loss_hit(100.0, 0.0, 65))          # no price yet: never a stop

    def test_watch_position_sells_at_the_max_loss(self):
        bot = ga.GannBuyingBot.__new__(ga.GannBuyingBot)
        bot.state = ga.State(legs=[ga.Leg("BUY_CE", "NIFTY26DEC25900CE", "CE", 25900.0, "2026-12-22",
                                          1, 65, 100.0, "2026-12-17T10:00:00", 100.0)],
                             side="LONG", level=25921.0, target=26245.0)
        bot.kite = mock.Mock()
        bot.kite.quotes.return_value = {"NFO:NIFTY26DEC25900CE": {"last_price": 69.0}}
        bot.log = mock.Mock()
        bot.close_trade = mock.Mock()
        with mock.patch.object(ga, "now_ist", return_value=datetime(2026, 12, 17, 11, 0)):
            bot.watch_position(25935.0)
        bot.close_trade.assert_called_once()
        self.assertEqual(bot.close_trade.call_args.args[1], "MAX_LOSS")


if __name__ == "__main__":
    unittest.main()
