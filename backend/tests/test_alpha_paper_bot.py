"""ALPHA green paper bot (strategies/alpha/paper_bot.py): rules, sizing, charges and the paper account."""

import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from strategies.alpha import backtest as bt
from strategies.alpha import paper_bot as pb
from indicator.alpha import Candle


def green_row(**changes):
    """An ALPHA row with every box green, RSI 65, close 110 over EMA50 100."""
    row = {"timestamp": datetime(2026, 12, 8), "close": 110.0, "macd_hist": 1.0, "rsi": 65.0, "di_plus": 30.0,
           "di_minus": 10.0, "adx": 20.0, "rs123": -5.0, "rs65": 4.0, "rs21": 2.0, "vwap_pct": -1.0}
    for n in (9, 21, 50, 100, 200):
        row[f"ema{n}"] = 100.0
        row[f"pct{n}"] = 10.0
    row.update(changes)
    return row


def quote(price, bid=None, ask=None, open_=100.0, high=None, low=None):
    depth = {"buy": [{"price": bid or price}], "sell": [{"price": ask or price}]}
    return {"last_price": price, "ohlc": {"open": open_, "high": high or price, "low": low or price, "close": 99.0},
            "volume": 1000, "depth": depth}


class RuleTests(unittest.TestCase):
    def test_buy_ignores_rs123_and_vwap_but_needs_rsi_above_60(self):
        self.assertTrue(bt.buy_signal(green_row()))
        self.assertFalse(bt.buy_signal(green_row(rsi=58.0)))
        self.assertFalse(bt.buy_signal(green_row(rs65=-1.0)))
        self.assertFalse(bt.buy_signal(green_row(close=99.0, pct50=-1.0)))

    def test_buy_ignores_missing_ema200_for_new_listings(self):
        self.assertTrue(bt.buy_signal(green_row(ema200=None, pct200=None)))

    def test_exit_only_more_than_one_percent_below_ema50(self):
        self.assertFalse(bt.exit_signal(green_row(close=99.5)))
        self.assertTrue(bt.exit_signal(green_row(close=98.9)))

    def test_plan_sells_first_and_ranks_buys_by_rs65(self):
        signals = {"HELD1": {"exit": True}, "HELD2": {"exit": False},
                   "A": {"buy": True, "rs65": 5.0}, "B": {"buy": True, "rs65": 20.0}, "C": {"buy": True, "rs65": 10.0},
                   "D": {"buy": False, "rs65": 50.0}}
        sell, buy, waiting = pb.plan(["HELD1", "HELD2"], signals, slots=3)
        self.assertEqual(sell, ["HELD1"])
        self.assertEqual(buy, ["B", "C"])
        self.assertEqual(waiting, ["A"])

    def test_held_stock_is_not_bought_again(self):
        _, buy, _ = pb.plan(["A"], {"A": {"buy": True, "rs65": 9.0}}, slots=10)
        self.assertEqual(buy, [])


class SizingTests(unittest.TestCase):
    def test_quantity_fits_one_slot_with_charges(self):
        qty = pb.quantity(1000.0, 1_000_000.0)
        self.assertEqual(qty, 99)
        self.assertLessEqual(qty * 1000 + pb.charges(qty * 1000, "BUY"), pb.SLOT_SIZE)

    def test_quantity_limited_by_cash_and_zero_for_expensive_shares(self):
        self.assertEqual(pb.quantity(1000.0, 50_000.0), 49)
        self.assertEqual(pb.quantity(150_000.0, 1_000_000.0), 0)

    def test_delivery_charges(self):
        self.assertAlmostEqual(pb.charges(100_000, "BUY"), 100_000 * (0.001 + 0.00015 + 0.0000345), places=2)
        self.assertAlmostEqual(pb.charges(100_000, "SELL"), 100_000 * (0.001 + 0.0000345) + 15.93, places=2)


class CandleTests(unittest.TestCase):
    def test_today_candle_uses_live_price_as_close(self):
        candle = pb.today_candle(quote(105.0, high=104.0, low=98.0), date(2026, 12, 8))
        self.assertEqual((candle.open, candle.high, candle.low, candle.close), (100.0, 105.0, 98.0, 105.0))
        self.assertIsNone(pb.today_candle({}, date(2026, 12, 8)))

    def test_with_today_drops_yahoos_partial_bar(self):
        history = [Candle(datetime(2026, 12, d), 1, 1, 1, float(d)) for d in (4, 5, 8)]
        today = Candle(datetime(2026, 12, 8), 1, 1, 1, 99.0)
        self.assertEqual([c.close for c in pb.with_today(history, today, date(2026, 12, 8))], [4.0, 5.0, 99.0])


class UniverseTests(unittest.TestCase):
    def test_stocks_come_from_the_cash_scanner_result(self):
        import json
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "cash_scanner.json"
            path.write_text(json.dumps({"session": "2026-12-04", "matches": [{"symbol": "syncomf"}, {"symbol": "BANKINDIA"}, {}]}))
            self.assertEqual(pb.scanner_universe(path), (["BANKINDIA", "SYNCOMF"], "2026-12-04"))
            self.assertEqual(pb.scanner_universe(Path(folder) / "missing.json"), ([], ""))


class RecordedCandleTests(unittest.TestCase):
    def test_session_day_comes_from_stock_trade_times(self):
        quotes = {"NSE:NIFTY 50": {"last_price": 1}, "NSE:A": {"last_trade_time": "2026-12-07 15:59:56"},
                  "NSE:B": {"last_trade_time": "2026-12-07 15:59:50"}, "NSE:C": {"last_trade_time": "2026-11-20 10:00:00"}}
        self.assertEqual(pb.session_day(quotes), date(2026, 12, 7))
        self.assertIsNone(pb.session_day({}))

    def test_recorded_candles_fill_days_yahoo_lacks(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "candles.csv"
            pb.record_session(path, {"NSE:ABC": quote(105.0), "NSE:NIFTY 50": quote(25000.0)}, date(2026, 12, 7))
            pb.record_session(path, {"NSE:ABC": quote(106.0)}, date(2026, 12, 7))      # a later save replaces it
            recorded = pb.load_recorded(path)
            self.assertEqual([c.close for c in recorded["ABC"]], [106.0])
            self.assertEqual(recorded[pb.BENCH_NAME][0].close, 25000.0)
            yahoo = [Candle(datetime(2026, 12, 4), 1, 1, 1, 100.0)]
            self.assertEqual([c.close for c in pb.merge(yahoo, recorded["ABC"])], [100.0, 106.0])
            yahoo.append(Candle(datetime(2026, 12, 7), 1, 1, 1, 107.0))                  # Yahoo caught up: it wins
            self.assertEqual([c.close for c in pb.merge(yahoo, recorded["ABC"])], [100.0, 107.0])


class HistoryGapTests(unittest.TestCase):
    def test_gap_when_most_stocks_miss_the_last_session(self):
        days = lambda *ds: [Candle(datetime(2026, 12, d), 1, 1, 1, 1, 1) for d in ds]
        original = pb.now_ist
        pb.now_ist = lambda: datetime(2026, 12, 8, 11, 0)          # Tuesday: the last session is Monday 7 Dec
        try:
            with tempfile.TemporaryDirectory() as folder:
                bot = pb.PaperBot(None, Path(folder))
                bot.benchmark = days(4, 7, 8)
                bot.history = {"A": days(4), "B": days(4), "C": days(4, 7)}
                self.assertEqual(bot.history_gap(), date(2026, 12, 7))     # 2 of 3 stocks stop at Friday
                bot.history = {"A": days(4, 7, 8), "B": days(4, 7), "C": days(4)}
                self.assertIsNone(bot.history_gap())                       # today's partial candle doesn't count
                bot.benchmark = days(4)
                self.assertEqual(bot.history_gap(), date(2026, 12, 7))
        finally:
            pb.now_ist = original


class TestRunTests(unittest.TestCase):
    def test_restore_puts_the_account_back_exactly(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            (out / "state.json").write_text('{"legs": []}', encoding="utf-8")
            (out / "bot.log").write_text("old\n", encoding="utf-8")
            pb.backup_account(out)
            (out / "state.json").write_text('{"legs": ["TEST"]}', encoding="utf-8")
            (out / "bot.log").write_text("old\ntest\n", encoding="utf-8")
            (out / "trades.csv").write_text("time,action\n", encoding="utf-8")      # created by the test
            pb.backup_account(out)                                                   # a second call keeps the first copy
            self.assertTrue(pb.restore_account(out))
            self.assertEqual((out / "state.json").read_text(encoding="utf-8"), '{"legs": []}')
            self.assertEqual((out / "bot.log").read_text(encoding="utf-8"), "old\n")
            self.assertFalse((out / "trades.csv").exists())
            self.assertFalse((out / pb.TEST_BACKUP).exists())
            self.assertFalse(pb.restore_account(out))


class AccountTests(unittest.TestCase):
    def test_buy_then_sell_books_pnl_after_charges(self):
        with tempfile.TemporaryDirectory() as folder:
            bot = pb.PaperBot(kite=None, out_dir=Path(folder))
            bot.buy("ABC", quote(1000.0, ask=1001.0), {"rsi": 65.0, "rs65": 10.0, "ema50": 950.0})
            position = bot.state.legs[0]
            self.assertEqual((position.qty, position.entry, position.exit_level), (99, 1001.0, 940.5))
            buy_cost = bot.state.costs
            self.assertAlmostEqual(bot.state.cash(), pb.CAPITAL - 99 * 1001.0 - buy_cost)

            bot.sell(position, quote(1100.0, bid=1099.0), "test")
            sell_cost = bot.state.costs - buy_cost
            self.assertEqual(bot.state.legs, [])
            self.assertAlmostEqual(bot.state.realized, 99 * 98.0 - buy_cost - sell_cost)
            self.assertAlmostEqual(bot.state.equity(), pb.CAPITAL + bot.state.realized)

            bot.state.save(bot.state_path)
            again = pb.State.load(bot.state_path)
            self.assertAlmostEqual(again.realized, round(bot.state.realized, 2))
            self.assertTrue((Path(folder) / "trades.csv").read_text().count("\n") == 3)


if __name__ == "__main__":
    unittest.main()
