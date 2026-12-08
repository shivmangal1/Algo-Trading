"""Entry, exit and re-entry rules of the ALPHA + EMA50 backtest (strategies/alpha/backtest.py)."""

import unittest
from datetime import datetime, timedelta

from strategies.alpha import backtest as bt


def rows_from(closes, ema50=100.0, green=None):
    """Minimal rows: a close per day against a flat EMA50; `green` marks the days ALPHA is all green."""
    green = set(green or [])
    out = []
    for i, close in enumerate(closes):
        out.append({"timestamp": datetime(2026, 1, 1) + timedelta(days=i), "close": float(close), "ema50": ema50,
                    "green": i in green})
    return out


def system(reentry_closes=1, buffer=0.0):
    return bt.System("t", "test", lambda rows, k: rows[k]["green"],
                     lambda rows, k: bt.closes_above(rows, k, reentry_closes), exit_buffer=buffer)


class EngineTests(unittest.TestCase):
    def test_enters_on_green_exits_on_close_below_ema50_and_reenters_on_close_above(self):
        rows = rows_from([95, 105, 110, 99, 98, 103, 108], green=[1])
        trades = bt.run_system(rows, 0, system())
        self.assertEqual([(t.entry, t.exit) for t in trades], [(1, 3), (5, None)])
        self.assertEqual(trades[0].entry_reason, "ALPHA green")
        self.assertEqual(trades[1].entry_reason, "close back above EMA50")
        self.assertAlmostEqual(bt.trade_return(rows, trades[0]), (99 / 105 - 1) * 100)

    def test_never_enters_without_green_alpha(self):
        self.assertEqual(bt.run_system(rows_from([105, 110, 120]), 0, system()), [])

    def test_two_close_reentry_waits_a_day(self):
        rows = rows_from([105, 99, 101, 102, 103], green=[0])
        trades = bt.run_system(rows, 0, system(reentry_closes=2))
        self.assertEqual([(t.entry, t.exit) for t in trades], [(0, 1), (3, None)])

    def test_one_percent_buffer_ignores_a_shallow_dip(self):
        rows = rows_from([105, 99.5, 104, 98.5], green=[0])
        self.assertEqual([(t.entry, t.exit) for t in bt.run_system(rows, 0, system(buffer=0.01))], [(0, 3)])
        self.assertEqual([(t.entry, t.exit) for t in bt.run_system(rows, 0, system())][0], (0, 1))

    def test_stats_compound_returns(self):
        rows = rows_from([100, 110, 99, 99.5, 120, 98], green=[0])
        rows[0]["close"] = 100.5
        trades = [bt.Trade(0, "x", 2), bt.Trade(3, "x", 5)]
        st = bt.stats(rows, 0, trades)
        expected = ((99 / 100.5) * (98 / 99.5) - 1) * 100
        self.assertAlmostEqual(st.total_pct, expected)
        self.assertEqual((st.trades, st.wins), (2, 0))


class ConditionTests(unittest.TestCase):
    def full_row(self, **overrides):
        row = {"macd_hist": 1.0, "rsi": 55.0, "di_plus": 25.0, "di_minus": 15.0, "adx": 20.0, "rs123": -5.0,
               "rs65": 3.0, "rs21": 1.0, "rs51": 2.0, "vwap_pct": 0.5, "close": 110.0, "macd": 2.0}
        for n in (9, 10, 20, 21, 50, 100, 200):
            row[f"ema{n}"] = 100.0
            row[f"pct{n}"] = 10.0
        row.update(overrides)
        return row

    def test_rs123_is_ignored(self):
        self.assertTrue(bt.alpha_green(self.full_row(rs123=-30.0)))

    def test_missing_ema200_is_ignored_for_new_listings(self):
        self.assertTrue(bt.alpha_green(self.full_row(ema200=None, pct200=None)))
        self.assertEqual(bt.alpha_red(self.full_row(ema200=None, pct200=None), skip_missing_ema200=False), ["EMA200"])

    def test_any_other_red_box_blocks_entry(self):
        self.assertEqual(bt.alpha_red(self.full_row(rs21=-0.1)), ["RS 21"])
        self.assertEqual(bt.alpha_red(self.full_row(vwap_pct=-0.2)), ["VWAP"])

    def test_checklist_needs_adx_above_25_and_rsi_above_60(self):
        self.assertEqual(bt.rule8_missing(self.full_row()), ["ADX > 25", "RSI > 60"])
        self.assertEqual(bt.rule8_missing(self.full_row(adx=26.0, rsi=61.0)), [])


if __name__ == "__main__":
    unittest.main()
