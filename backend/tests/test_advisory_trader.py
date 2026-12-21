"""Advisory Trader paper bot (strategies/advisory_trader/paper_bot.py): signals in, paper trades out."""

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from strategies.advisory_trader import paper_bot as at


def signal(**changes):
    return {"symbol": "ABC", "side": "PUT", "at": "11:00", "found": "11:01", "entry": 100.0, "stop": 101.0, "target": 98.0,
            "option": "ABC26DEC100PE", "premium": 4.0, "lot": 500, "result": "OPEN", **changes}


class FakeKite:
    def __init__(self):
        self.stock, self.bid, self.ask = 99.8, 3.9, 4.1

    def nfo_instruments(self, cache, name="NIFTY"):
        if name is not None:            # the shared client's default list has NIFTY contracts only
            return []
        return [{"tradingsymbol": "ABC26DEC100PE", "strike": "100", "expiry": "2026-12-29", "lot_size": "500"}]

    def quotes(self, keys):
        option = {"last_price": 4.0, "depth": {"buy": [{"price": self.bid}], "sell": [{"price": self.ask}]}}
        return {key: option if key.startswith("NFO:") else {"last_price": self.stock} for key in keys}


class AdvisoryTraderTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.kite = FakeKite()
        self.bot = at.AdvisoryTraderBot(self.kite, self.folder / "out", self.folder)
        self.clock(11, 2)
        self.bot.new_day(at.now_ist().date())

    def clock(self, hour, minute, day=22):
        patcher = mock.patch.object(at, "now_ist", return_value=datetime(2026, 12, day, hour, minute))
        patcher.start()
        self.addCleanup(patcher.stop)

    def advise(self, *signals):
        (self.folder / "2026-12-22.json").write_text(json.dumps(signals), encoding="utf-8")
        self.bot.follow_signals()

    def status(self):
        return [s["status"] for s in self.bot.state.signals.values()]

    def test_new_signal_is_bought_at_the_ask_once(self):
        self.advise(signal())
        self.bot.follow_signals()
        leg, = self.bot.state.legs
        self.assertEqual((leg.symbol, leg.entry, leg.qty, leg.stop, leg.target), ("ABC26DEC100PE", 4.1, 500, 101.0, 98.0))
        self.assertEqual((self.bot.state.trades_today, self.status()), (1, ["BOUGHT"]))

    def test_put_is_sold_at_the_bid_when_the_stock_reaches_the_target(self):
        self.advise(signal())
        self.kite.stock, self.kite.bid = 98.0, 5.1
        self.bot.watch_positions()
        self.assertEqual((self.bot.state.legs, self.status()), ([], ["SIGNAL_TARGET"]))
        self.assertAlmostEqual(self.bot.state.realized, (5.1 - 4.1) * 500 - self.bot.state.costs)
        shown = next(iter(self.bot.state.signals.values()))["pnl"]
        self.assertAlmostEqual(shown, self.bot.state.realized, places=1)      # the page shows both orders' charges
        self.bot.follow_signals()
        self.assertEqual(self.bot.state.legs, [])                             # not bought again

    def test_put_is_sold_when_the_stock_reaches_the_stop(self):
        self.advise(signal())
        self.kite.stock = 100.9
        self.bot.watch_positions()
        self.assertEqual(len(self.bot.state.legs), 1)
        self.kite.stock = 101.0
        self.bot.watch_positions()
        self.assertEqual(self.status(), ["SIGNAL_STOP"])

    def test_call_levels_are_the_mirror(self):
        self.assertEqual([at.exit_reason("CE", price, 99.0, 102.0) for price in (99.0, 100.0, 102.0, 0.0)],
                         ["SIGNAL_STOP", "", "SIGNAL_TARGET", ""])

    def test_old_signal_is_not_chased(self):
        self.advise(signal(found="10:50"))
        self.assertEqual((self.bot.state.legs, self.status()), ([], ["SKIPPED"]))

    def test_skipped_when_past_the_stop_without_contract_or_cash(self):
        self.kite.stock = 101.5
        self.advise(signal(), signal(symbol="NOOPT", option=None))
        self.kite.stock = 99.8
        self.bot.state.capital = 1000.0
        self.advise(signal(symbol="POOR"))
        self.assertEqual((self.bot.state.legs, self.status()), ([], ["SKIPPED"] * 3))

    def test_square_off_and_no_entry_at_3_15(self):
        self.advise(signal())
        self.clock(15, 15)
        self.bot.watch_positions()
        self.assertEqual(self.status(), ["SQUARE_OFF"])
        self.advise(signal(symbol="LATE", found="15:14"))
        self.assertEqual(self.bot.state.legs, [])

    def test_restart_keeps_the_position_and_does_not_buy_it_again(self):
        self.advise(signal())
        self.bot = at.AdvisoryTraderBot(self.kite, self.folder / "out", self.folder)
        self.bot.follow_signals()
        self.assertEqual([leg.stock for leg in self.bot.state.legs], ["ABC"])

    def test_position_left_from_an_earlier_day_is_closed(self):
        self.advise(signal())
        self.clock(9, 16, day=23)
        self.bot.new_day(at.now_ist().date())
        self.bot.watch_positions()
        self.assertEqual(self.bot.state.legs, [])

    def test_half_written_signal_log_is_retried(self):
        (self.folder / "2026-12-22.json").write_text('[{"symbol": "AB', encoding="utf-8")
        self.bot.follow_signals()
        self.advise(signal())
        self.assertEqual(self.status(), ["BOUGHT"])


if __name__ == "__main__":
    unittest.main()
