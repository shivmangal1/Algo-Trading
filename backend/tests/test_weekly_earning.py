"""Weekly Earning bot: entry, targets, time exit, the weekly rhythm, and the live order flow (fake Zerodha, no network)."""

import csv
import math
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

from strategies.straddle_trend import live_bot as straddle_live
from strategies.weekly_earning import live_bot, paper_bot as we
from tests.test_straddle_trend_live import FakeOrders

EXPIRIES = ["2026-12-15", "2026-12-22", "2026-12-29", "2027-01-05"]


def contracts() -> list[dict]:
    rows = []
    for expiry in EXPIRIES:
        tag = date.fromisoformat(expiry).strftime("%y%m%d")
        for strike in range(24000, 28050, 50):
            for kind in ("CE", "PE"):
                rows.append({"tradingsymbol": f"NIFTY{tag}{strike}{kind}", "instrument_type": kind, "expiry": expiry,
                             "strike": str(strike), "lot_size": "65", "name": "NIFTY"})
    return rows


class FakeKite:
    """Option prices: intrinsic value plus a time value that falls with distance from NIFTY and with days left."""

    def __init__(self, clock: datetime, spot: float, skew: float = 1.0):
        self.clock, self.spot, self.skew = clock, spot, skew
        self.rows = {f"NFO:{r['tradingsymbol']}": r for r in contracts()}

    def price(self, row: dict) -> float:
        strike, kind = float(row["strike"]), row["instrument_type"]
        days = max((date.fromisoformat(row["expiry"]) - self.clock.date()).days, 0.2)
        width = self.spot * 0.011 * math.sqrt(days / 7)
        distance = strike - self.spot
        time_value = 0.4 * width * math.exp(-(distance / width) ** 2 / 2)
        if kind == "PE" and distance < 0:
            time_value *= self.skew                     # puts below NIFTY cost more (as in the market)
        intrinsic = max(self.spot - strike, 0) if kind == "CE" else max(strike - self.spot, 0)
        return round(max(intrinsic + time_value, 0.05), 2)

    def quotes(self, keys):
        out = {}
        for key in keys:
            if key == we.SPOT_KEY:
                out[key] = {"last_price": self.spot, "timestamp": self.clock.isoformat()}
            elif key in self.rows:
                p = self.price(self.rows[key])
                out[key] = {"last_price": p, "depth": {"buy": [{"price": max(p - 0.5, 0.05)}], "sell": [{"price": p + 0.5}]}}
            else:
                out[key] = {"last_price": 14.0}
        return out


class SimBot(we.WeeklyEarningBot):
    vix = (list(range(10, 25)) * 10, 11.0)            # VIX near the bottom of its year

    def now(self):
        return self.kite.clock

    def _contracts(self):
        return contracts()

    def nifty_closes(self):
        return [25500.0] * 30                         # NIFTY above its 20-day EMA: bullish

    def vix_history(self):
        return self.vix

    def margin_of(self, legs):
        return 60000.0

    def log(self, message):
        with (self.out / "bot.log").open("a", encoding="utf-8") as handle:
            handle.write(message + "\n")


class SimLive(live_bot.LiveWeeklyEarningBot, SimBot):
    free = 500000.0

    def free_margin(self):
        return self.free


def at(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%d %H:%M")


class PaperTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.out = Path(self.folder.name)

    def bot(self, when="2026-12-14 15:15", spot=26000.0, skew=1.6):
        return SimBot(FakeKite(at(when), spot, skew), self.out)

    def ledger(self) -> list[dict]:
        with (self.out / "trades.csv").open(newline="", encoding="utf-8") as handle:
            return list(csv.DictReader(handle))

    def test_monday_entry_opens_all_three_with_bought_legs_first(self):
        bot = self.bot()
        bot.step()
        codes = sorted(p["code"] for p in bot.state.positions)
        self.assertEqual(codes, ["BWB", "CAL", "CS"], bot.state.weekly_plan)
        cs = bot.state.position("CS")
        self.assertEqual(cs["expiry"], "2026-12-22")                       # 8 days away (7-14)
        self.assertIn("bull put", cs["note"])
        self.assertEqual(bot.state.position("CAL")["far_expiry"], "2026-12-29")
        self.assertGreater(bot.state.position("BWB")["credit"], 0)
        self.assertEqual(len(bot.state.legs), 2 + 3 + 4)
        self.assertEqual(sum(l.qty for l in bot.state.legs_of("BWB") if l.side < 0), 130)   # 2 lots sold at the centre
        for code in ("CS", "BWB", "CAL"):                                  # within each structure: buys, then sells
            sides = [row["side"] for row in self.ledger() if row["role"].startswith(code + ":")]
            self.assertEqual(sides, sorted(sides))                          # "BUY" < "SELL"

    def test_no_entry_before_315_and_once_a_week(self):
        bot = self.bot(when="2026-12-14 14:00")
        bot.step()
        self.assertEqual(bot.state.positions, [])
        bot.kite.clock = at("2026-12-14 15:15")
        bot.step()
        self.assertEqual(len(bot.state.positions), 3)
        bot.close_all(bot.refresh(), "CLOSED_BY_HAND")
        bot.kite.clock = at("2026-12-15 15:16")                             # flat, same week: no new entry
        bot.step()
        self.assertEqual(bot.state.positions, [])
        bot.kite.clock = at("2026-12-21 15:15")                             # next week
        bot.step()
        self.assertEqual(len(bot.state.positions), 3)
        self.assertEqual(bot.state.position("CS")["expiry"], "2026-12-29")

    def test_no_calendar_when_vix_is_high(self):
        bot = self.bot()
        bot.vix = (list(range(10, 25)) * 10, 30.0)
        bot.step()
        self.assertIsNone(bot.state.position("CAL"))
        self.assertFalse(bot.state.weekly_plan["plans"]["CAL"]["ok"])
        self.assertEqual(bot.state.entered.get("CAL"), we.week_key(date(2026, 12, 14)))   # checked once this week

    def test_no_butterfly_without_a_credit(self):
        bot = self.bot(skew=1.0)                                            # no put skew: the butterfly costs money
        bot.step()
        self.assertIsNone(bot.state.position("BWB"))
        failed = [text for text, ok in bot.state.weekly_plan["plans"]["BWB"]["checks"] if not ok]
        self.assertEqual(len(failed), 1)
        self.assertIn("Net credit", failed[0])

    def test_target_closes_one_structure_sold_legs_first(self):
        bot = self.bot()
        bot.step()
        bot.kite.clock, bot.kite.spot = at("2026-12-17 11:00"), 26600.0     # rally: the bull put spread decays
        bot.step()
        self.assertIsNone(bot.state.position("CS"))
        closes = [row for row in self.ledger() if row["action"] == "CLOSE" and row["role"].startswith("CS:")]
        self.assertEqual([row["side"] for row in closes], ["BUY", "SELL"])  # the sold put is bought back first
        self.assertTrue(all(row["role"].endswith(":TARGET") for row in closes))
        with (self.out / "positions.csv").open(newline="", encoding="utf-8") as handle:
            self.assertEqual([row["code"] for row in csv.DictReader(handle)][0], "CS")
        self.assertIsNotNone(bot.state.position("CAL"))                   # the calendar loses on the move: kept

    def test_time_exit_the_day_before_expiry_then_new_week(self):
        bot = self.bot()
        bot.step()
        for p in bot.state.positions:
            p["take"] = 1e9                                                 # no target: only the time exit acts
        before = {p["code"] for p in bot.state.positions}
        bot.kite.clock = at("2026-12-21 15:00")
        bot.step()
        self.assertEqual({p["code"] for p in bot.state.positions}, before)  # not yet: 3:15 pm
        bot.kite.clock = at("2026-12-21 15:15")
        bot.step()
        reasons = {row["role"].rsplit(":", 1)[1] for row in self.ledger() if row["action"] == "CLOSE"}
        self.assertEqual(reasons, {"TIME_EXIT"})
        self.assertTrue(all(p["expiry"] == "2026-12-29" for p in bot.state.positions))   # this week's entries

    def test_missed_exit_day_closes_at_once(self):
        bot = self.bot()
        bot.step()
        bot.kite.clock = at("2026-12-22 09:20")                             # expiry day; Monday was missed
        bot.step()
        self.assertEqual(bot.state.positions, [])
        self.assertEqual(bot.state.legs, [])

    def test_account_adds_up(self):
        bot = self.bot()
        bot.step()
        bot.kite.clock = at("2026-12-21 15:15")
        bot.kite.spot = 25900.0
        bot.close_all(bot.refresh(), "CLOSED_BY_HAND")
        booked = sum(float(row["realized_pnl"]) for row in self.ledger())
        self.assertAlmostEqual(bot.state.realized, booked, places=1)
        self.assertAlmostEqual(bot.state.equity(), we.CAPITAL + bot.state.realized)
        saved = we.State.load(self.out / "state.json")
        self.assertEqual(saved.legs, [])


class LiveTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.out = Path(self.folder.name)
        patcher = mock.patch.object(straddle_live.time, "sleep", lambda seconds: None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def bot(self, plan=None):
        kite = FakeKite(at("2026-12-14 15:15"), 26000.0, 1.6)
        orders = FakeOrders(plan)
        return SimLive(kite, orders, self.out), orders

    def test_live_orders_carry_the_tag_and_buy_first(self):
        bot, orders = self.bot()
        bot.step()
        self.assertEqual(len(orders.placed), 9)
        self.assertTrue(all(o["tag"] == "WEEKLYEARN" and o["product"] == "NRML" for o in orders.placed))
        self.assertTrue(all(o["order_type"] == "LIMIT" for o in orders.placed))
        self.assertEqual(len(bot.state.positions), 3)
        self.assertFalse(bot.halt_path.exists())

    def test_rejected_order_halts_and_stops(self):
        bot, orders = self.bot(plan={2: "reject"})
        bot.step()
        self.assertTrue(bot.halt_path.exists())
        self.assertTrue(bot.stop_requested())
        self.assertEqual(len(orders.placed), 2)                              # nothing after the rejected order
        self.assertEqual(len(bot.state.legs), 1)                             # the filled wing is on the books

    def test_too_little_margin_sends_no_order(self):
        bot, orders = self.bot()
        bot.free = 1000.0
        bot.step()
        self.assertEqual(orders.placed, [])
        self.assertEqual(bot.state.positions, [])
        self.assertEqual(set(bot.state.entered), {"CS", "BWB", "CAL"})

    def test_reconcile_finds_a_missing_leg(self):
        bot, _ = self.bot()
        bot.step()
        held = {leg.symbol: 0 for leg in bot.state.legs}
        for leg in bot.state.legs:
            held[leg.symbol] += leg.side * leg.qty
        with mock.patch.object(SimLive, "positions", lambda self: held):
            self.assertEqual(bot.reconcile(), [])
        first = bot.state.legs[0].symbol
        with mock.patch.object(SimLive, "positions", lambda self: {**held, first: 0}):
            self.assertEqual(len(bot.reconcile()), 1)


if __name__ == "__main__":
    unittest.main()
