"""Straddle Trend live bot: real-order flow against a fake Zerodha order book (no network, no real orders)."""

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from strategies.straddle_trend import live_bot
from strategies.straddle_trend import paper_bot as pb


class FakeOrders:
    """A Zerodha order book. `plan` decides each order's fate by order type: fill / open / reject / partial:<qty>."""

    def __init__(self, plan=None, market_price=None):
        self.plan = plan or {}
        self.market_price = market_price or (lambda symbol: 100.0)     # where a MARKET order fills
        self.placed, self.cancelled, self.book = [], [], {}

    def place_order(self, order):
        order_id = str(len(self.placed) + 1)
        self.placed.append(dict(order, order_id=order_id))
        fate = self.plan.get(len(self.placed), self.plan.get(order["order_type"], "fill"))
        price = float(order.get("price") or 0) or self.market_price(order["tradingsymbol"])
        qty = int(order["quantity"])
        if fate == "fill":
            row = {"status": "COMPLETE", "filled_quantity": qty, "average_price": price}
        elif fate == "open":
            row = {"status": "OPEN", "filled_quantity": 0, "average_price": 0}
        elif fate == "reject":
            row = {"status": "REJECTED", "filled_quantity": 0, "average_price": 0, "status_message": "margin"}
        else:                                       # partial:<qty>, then cancelled
            got = int(fate.split(":")[1])
            row = {"status": "CANCELLED", "filled_quantity": got, "average_price": price}
        self.book[order_id] = row
        return {"order_id": order_id}

    def get_order_history(self, order_id):
        return {"history": [self.book[order_id]]}

    def cancel_order(self, order_id):
        self.cancelled.append(order_id)
        if self.book[order_id]["status"] == "OPEN":
            self.book[order_id] = dict(self.book[order_id], status="CANCELLED")


class SimLive(live_bot.LiveStraddleTrendBot):
    def now(self):
        return self.kite.clock

    def margin_of(self, legs):
        return 0.0


class LiveBotTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.out = Path(self.folder.name)
        patcher = mock.patch.object(live_bot.time, "sleep", lambda seconds: None)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.folder.cleanup)

    def bot(self, plan=None, price=23800.0, when="2026-11-03 15:00"):
        kite = pb.SimKite()
        kite.clock, kite.future = datetime.strptime(when, "%Y-%m-%d %H:%M"), price
        orders = FakeOrders(plan)
        return SimLive(kite, orders, self.out), orders

    def test_whole_path_matches_the_paper_bot(self):
        """With every limit order filled at the touch, the live account is the paper account."""
        bot, orders = self.bot()
        orders.market_price = lambda symbol: bot.kite.quotes([f"NFO:{symbol}"])[f"NFO:{symbol}"]["last_price"]
        for stamp, price in pb.SIM_PATH:
            bot.kite.clock, bot.kite.future = datetime.strptime(stamp, "%Y-%m-%d %H:%M"), float(price)
            bot.step()
            if bot.state.trades and not bot.state.legs:
                break
        paper = pb.simulate()
        self.assertAlmostEqual(bot.state.realized, paper.state.realized, delta=50)   # limit prices on the 0.05 tick
        self.assertEqual([leg.symbol for leg in bot.state.legs], [leg.symbol for leg in paper.state.legs])
        self.assertFalse(bot.halt_path.exists())
        self.assertTrue(all(order["product"] == "NRML" and order["tag"] == "STRADDLETREND" for order in orders.placed))

    def test_entry_buys_wings_before_selling(self):
        bot, orders = self.bot()
        bot.step()
        sides = [(order["transaction_type"], order["tradingsymbol"][-2:]) for order in orders.placed]
        self.assertEqual(sides, [("BUY", "CE"), ("BUY", "PE"), ("SELL", "CE"), ("SELL", "PE")])
        self.assertEqual(len(bot.state.legs), 4)
        saved = json.loads((self.out / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(len(saved["legs"]), 4)

    def test_unfilled_limit_is_cancelled_then_sent_at_market(self):
        bot, orders = self.bot({1: "open"})
        bot.step()
        self.assertEqual(orders.cancelled, ["1"])
        self.assertEqual([o["order_type"] for o in orders.placed[:2]], ["LIMIT", "MARKET"])
        self.assertEqual(bot.state.legs[0].entry, 100.0)        # the market fill's average price
        self.assertFalse(bot.halt_path.exists())

    def test_rejected_order_halts_with_the_filled_legs_kept(self):
        bot, orders = self.bot({3: "reject"})                    # the sold call is rejected
        bot.step()
        self.assertTrue(bot.halt_path.exists())
        self.assertEqual([leg.role for leg in bot.state.legs], ["WING_CE", "WING_PE"])
        self.assertEqual(len(orders.placed), 3)                  # nothing after the rejection
        self.assertTrue(bot.stop_requested())
        saved = json.loads((self.out / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(len(saved["legs"]), 2)

    def test_partial_close_keeps_the_rest_open_and_halts(self):
        bot, orders = self.bot()
        bot.step()                                               # the iron fly
        count = len(orders.placed)
        orders.plan = {count + 1: "open", count + 2: "partial:30"}   # buy-back of the first short: 30 of 65 filled
        with self.assertRaises(live_bot.LiveOrderError):
            bot.close_position(bot.refresh(), "HARD_STOP")
        bot.halt("test")
        short = bot.state.find("SHORT_CE")
        self.assertEqual(short.qty, 35)
        self.assertTrue(bot.halt_path.exists())

    def test_reconcile_flags_a_missing_leg_only(self):
        bot, _ = self.bot()
        bot.step()
        held = {leg.symbol: leg.side * leg.qty for leg in bot.state.legs}
        with mock.patch.object(bot, "positions", return_value=held):
            self.assertEqual(bot.reconcile(), [])
        short = bot.state.find("SHORT_PE")
        with mock.patch.object(bot, "positions", return_value={**held, short.symbol: -130}):
            self.assertEqual(bot.reconcile(), [])                # more in Kite: another strategy, only noted
        with mock.patch.object(bot, "positions", return_value={**held, short.symbol: 0}):
            self.assertEqual(len(bot.reconcile()), 1)

    def test_halted_bot_does_not_start(self):
        bot, orders = self.bot()
        bot.halt("earlier failure")
        with mock.patch.object(pb.StraddleTrendBot, "run_session") as paper_session:
            bot.run_session()
        paper_session.assert_not_called()
        self.assertEqual(orders.placed, [])


if __name__ == "__main__":
    unittest.main()
