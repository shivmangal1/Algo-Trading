"""Trishul paper bot: rules, and a full simulated cycle against a fake Zerodha client."""

import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from strategies.trishul_nifty import paper_bot as bot


class RuleTests(unittest.TestCase):
    def test_rollover_target_weekend_moves(self):
        self.assertEqual(bot.rollover_target(2026, 12), date(2026, 12, 15))   # Tuesday
        self.assertEqual(bot.rollover_target(2026, 11), date(2026, 11, 16))   # Sunday -> Monday
        self.assertEqual(bot.rollover_target(2027, 5), date(2027, 5, 14))     # Saturday -> Friday

    def test_roll_due_once_per_month_with_catch_up(self):
        self.assertFalse(bot.roll_due(date(2026, 12, 14), None))
        self.assertTrue(bot.roll_due(date(2026, 12, 15), None))
        self.assertTrue(bot.roll_due(date(2026, 12, 16), "2026-11"))  # holiday / missed day
        self.assertFalse(bot.roll_due(date(2026, 12, 16), "2026-12"))
        self.assertFalse(bot.roll_due(date(2026, 12, 23), "2026-11"))

    def test_cycle_expiry_is_after_next_rollover(self):
        expiries = [date(2026, 12, 29), date(2027, 1, 25), date(2027, 2, 23)]
        self.assertEqual(bot.cycle_expiry(expiries, date(2026, 12, 15)), date(2027, 1, 25))
        self.assertEqual(bot.cycle_expiry(expiries, date(2026, 11, 16)), date(2026, 12, 29))

    def test_fill_uses_bid_and_ask(self):
        quote = {"last_price": 100, "depth": {"buy": [{"price": 99.5}], "sell": [{"price": 100.5}]}}
        self.assertEqual(bot.fill_price(quote, "BUY"), 100.5)
        self.assertEqual(bot.fill_price(quote, "SELL"), 99.5)
        self.assertEqual(bot.fill_price({"last_price": 50}, "BUY"), 50)


class FakeKite:
    """Prices: future 25,840; option premium falls with distance from the future price."""

    def __init__(self):
        self.future = 25840.0
        self.spot = 25700.0
        self.rows = []
        for month, expiry in (("JAN", "2027-01-25"), ("FEB", "2027-02-23")):
            self.rows.append({"tradingsymbol": f"NIFTY27{month}FUT", "instrument_type": "FUT", "expiry": expiry,
                              "strike": "0", "lot_size": "65", "name": "NIFTY"})
            for strike in range(23000, 28050, 50):
                for kind in ("CE", "PE"):
                    self.rows.append({"tradingsymbol": f"NIFTY27{month}{strike}{kind}", "instrument_type": kind,
                                      "expiry": expiry, "strike": str(strike), "lot_size": "65", "name": "NIFTY"})

    def nfo_instruments(self, cache_dir):
        return self.rows

    def option_price(self, strike, kind):
        intrinsic = max(self.future - strike, 0) if kind == "CE" else max(strike - self.future, 0)
        return round(intrinsic + 370 * 0.9993 ** abs(strike - self.future), 2)

    def quotes(self, keys):
        data = {}
        for key in keys:
            if key == bot.SPOT_KEY:
                price = self.spot
            elif key.endswith("FUT"):
                price = self.future
            else:
                symbol = key.split(":", 1)[1][len("NIFTY27JAN"):]
                price = self.option_price(float(symbol[:-2]), symbol[-2:])
            data[key] = {"last_price": price, "timestamp": "2026-12-15 09:30:00",
                         "depth": {"buy": [{"price": price - 0.5}], "sell": [{"price": price + 0.5}]}}
        return data

    def daily_closes(self, token, days=400):
        return [(date(2026, 1, 1), 25000.0)] * 60  # EMA ~25,000 -> spot 25,700 is above -> LONG


class SimulatedCycleTests(unittest.TestCase):
    def test_entry_stop_conversion_and_rollover(self):
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(bot, "now_ist", return_value=bot.datetime(2026, 12, 15, 9, 30)):
            kite = FakeKite()
            paper = bot.PaperBot(kite, Path(folder))
            paper.rollover(date(2026, 12, 15))
            state = paper.state
            self.assertEqual(state.cycle.direction, "LONG")
            roles = sorted(leg.role for leg in state.legs)
            self.assertEqual(roles, ["FUTURE", "HEDGE10_CE", "HEDGE10_PE", "SOLD_CE"])
            sold = next(leg for leg in state.legs if leg.role == "SOLD_CE")
            self.assertEqual(sold.strike, 25850.0)  # nearest the future 25,840
            self.assertAlmostEqual(state.cycle.stop, state.cycle.future_entry - sold.entry)

            kite.future = state.cycle.stop - 5  # market falls through the stop
            paper.check_stop()
            roles = sorted(leg.role for leg in state.legs)
            self.assertEqual(roles, ["HEDGE10_CE", "HEDGE10_PE", "HEDGE40_CE", "HEDGE40_PE",
                                     "SOLD_CE", "STRADDLE_CE", "STRADDLE_PE"])
            straddle = next(leg for leg in state.legs if leg.role == "STRADDLE_CE")
            self.assertEqual(straddle.strike % 50, 0)
            self.assertTrue(state.cycle.stop_hit)

            paper.check_stop()  # one stop per cycle: nothing more happens
            self.assertEqual(len(state.legs), 7)

            kite.future, kite.spot = 25600.0, 25450.0
            paper.rollover(date(2027, 1, 15))  # next month: all 7 legs closed, new basket opened
            self.assertEqual(len(state.legs), 4)
            self.assertEqual(state.cycle.expiry, "2027-02-23")
            self.assertEqual(state.last_roll_month, "2027-01")
            self.assertTrue((Path(folder) / "trades.csv").exists())
            reloaded = bot.State.load(Path(folder) / "state.json")
            self.assertEqual(len(reloaded.legs), 4)


if __name__ == "__main__":
    unittest.main()
