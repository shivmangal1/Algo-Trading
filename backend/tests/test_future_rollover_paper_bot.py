"""Future Rollover paper bot: rules, and a simulated week against a fake Zerodha client."""

import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

from strategies.future_rollover import paper_bot as bot

WEEKLIES = ["2026-12-08", "2026-12-15", "2026-12-22", "2026-12-29", "2027-01-05"]
FUTURES = {"2026-12-29": 25840.0, "2027-01-25": 26010.0, "2027-02-23": 26170.0}


class FakeKite:
    """Spot 25,700. Option premium falls with distance from spot and rises with time to expiry."""

    def __init__(self):
        self.spot = 25700.0
        self.futures = dict(FUTURES)
        self.override: dict[str, float] = {}
        self.rows, self.by_symbol = [], {}
        for expiry in FUTURES:
            self._add({"tradingsymbol": f"NIFTY{expiry[2:4]}{date.fromisoformat(expiry):%b}FUT".upper(),
                       "instrument_type": "FUT", "expiry": expiry, "strike": "0"})
        for index, expiry in enumerate(WEEKLIES):
            for strike in range(23000, 28050, 50):
                for kind in ("CE", "PE"):
                    self._add({"tradingsymbol": f"NIFTY{expiry.replace('-', '')[2:]}{strike}{kind}",
                               "instrument_type": kind, "expiry": expiry, "strike": str(strike), "_index": index})

    def _add(self, row):
        row.update(lot_size="65", name="NIFTY")
        self.rows.append(row)
        self.by_symbol[row["tradingsymbol"]] = row

    def nfo_instruments(self, cache_dir):
        return self.rows

    def price(self, row):
        if row["tradingsymbol"] in self.override:
            return self.override[row["tradingsymbol"]]
        if row["instrument_type"] == "FUT":
            return self.futures[row["expiry"]]
        strike, kind = float(row["strike"]), row["instrument_type"]
        intrinsic = max(self.spot - strike, 0) if kind == "CE" else max(strike - self.spot, 0)
        return round(intrinsic + (300 + 40 * row["_index"]) * 0.998 ** abs(strike - self.spot), 2)

    def quotes(self, keys):
        data = {}
        for key in keys:
            price = self.spot if key == bot.SPOT_KEY else self.price(self.by_symbol[key.split(":", 1)[1]])
            data[key] = {"last_price": price, "volume": 1000, "timestamp": "2026-12-07 09:30:00",
                         "depth": {"buy": [{"price": price - 0.5}], "sell": [{"price": price + 0.5}]}}
        return data


class RuleTests(unittest.TestCase):
    def test_week_key(self):
        self.assertEqual(bot.week_key(date(2026, 12, 7)), "2026-W50")
        self.assertEqual(bot.week_key(date(2026, 12, 11)), "2026-W50")

    def test_pick_by_premium_prefers_inside_band(self):
        rows = [({"strike": "26000"}, {"last_price": 210}), ({"strike": "26050"}, {"last_price": 192}),
                ({"strike": "26100"}, {"last_price": 181}), ({"strike": "26150"}, {"last_price": 0})]
        self.assertEqual(bot.pick_by_premium(rows, (180, 200))[0]["strike"], "26050")
        self.assertEqual(bot.pick_by_premium(rows[:1], (180, 200))[0]["strike"], "26000")  # nearest the band
        traded = [({"strike": "26050"}, {"last_price": 192, "volume": 0}),
                  ({"strike": "26100"}, {"last_price": 181, "volume": 500})]
        self.assertEqual(bot.pick_by_premium(traded, (180, 200))[0]["strike"], "26100")   # traded today wins
        self.assertEqual(bot.pick_by_premium(traded[:1], (180, 200))[0]["strike"], "26050")  # none traded yet

    def test_futures_triggers_add_basis(self):
        self.assertEqual(bot.futures_triggers(25200, 26400, 25700, 25845, 26016), (25345, 26716))


class SimulatedWeekTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.clock = patch.object(bot, "now_ist", return_value=datetime(2026, 12, 7, 9, 30))
        self.clock.start()
        self.kite = FakeKite()
        self.paper = bot.FutureRolloverBot(self.kite, Path(self.folder.name))

    def tearDown(self):
        self.clock.stop()
        self.folder.cleanup()

    def test_monday_entry(self):
        self.paper.step(date(2026, 12, 7))
        state = self.paper.state
        roles = {leg.role: leg for leg in state.legs}
        self.assertEqual(sorted(roles), ["BUY_CE", "BUY_PE", "LONG_NEAR", "SELL_CE", "SELL_PE", "SHORT_FAR"])
        self.assertEqual(roles["LONG_NEAR"].expiry, "2026-12-29")
        self.assertEqual(roles["SHORT_FAR"].expiry, "2027-01-25")
        self.assertEqual(roles["SELL_CE"].expiry, "2026-12-15")   # 8 Dec skipped
        self.assertEqual(roles["BUY_CE"].expiry, "2026-12-22")
        self.assertEqual(roles["SELL_PE"].qty, 130)               # 2 lots
        self.assertEqual(roles["BUY_PE"].qty, 65)                 # 1 lot
        self.assertTrue(179.5 <= roles["SELL_CE"].entry <= 200)   # picked by LTP, filled at bid
        self.assertTrue(150 <= roles["BUY_PE"].entry <= 160.5)    # picked by LTP, filled at ask
        week = state.week
        self.assertAlmostEqual(week.be_low, roles["SELL_PE"].strike - week.credit, places=2)
        self.assertAlmostEqual(week.low_trigger, week.be_low + (25840 - 25700), places=2)
        self.paper.step(date(2026, 12, 7))                         # same week: no second entry
        self.assertEqual(len(state.legs), 6)

    def test_stop_reentry_and_adjustment(self):
        self.paper.step(date(2026, 12, 7))
        week, pair = self.paper.state.week, self.paper.state.pair
        self.kite.futures["2026-12-29"] = week.low_trigger - 5
        self.paper.poll()
        self.assertIsNone(self.paper._leg("LONG_NEAR"))
        self.assertEqual(pair.stopped, ["LONG_NEAR"])
        self.kite.futures["2026-12-29"] = week.low_trigger + 10    # inside the 30-point buffer
        self.paper.poll()
        self.assertIsNone(self.paper._leg("LONG_NEAR"))
        self.kite.futures["2026-12-29"] = week.low_trigger + 31
        self.paper.poll()
        self.assertIsNotNone(self.paper._leg("LONG_NEAR"))
        self.assertEqual(pair.stopped, [])

        sold_put = self.paper._leg("SELL_PE")
        self.kite.override[sold_put.symbol] = 99.0
        self.paper.poll()
        adjust = self.paper._leg("ADJUST_PE")
        self.assertIsNotNone(adjust)
        self.assertEqual((adjust.expiry, adjust.qty, adjust.side), ("2026-12-15", 65, 1))
        self.assertTrue(week.adjusted_put)
        self.paper.poll()                                          # once per side per week
        self.assertEqual(sum(leg.role == "ADJUST_PE" for leg in self.paper.state.legs), 1)

    def test_next_monday_and_futures_roll(self):
        self.paper.step(date(2026, 12, 7))
        self.clock.stop()
        with patch.object(bot, "now_ist", return_value=datetime(2026, 12, 14, 9, 30)):
            self.paper.step(date(2026, 12, 14))
            roles = {leg.role: leg for leg in self.paper.state.legs}
            self.assertEqual(roles["SELL_CE"].expiry, "2026-12-22")
            self.assertEqual(len(self.paper.state.legs), 6)
        with patch.object(bot, "now_ist", return_value=datetime(2026, 12, 29, 15, 0)):
            self.assertTrue(self.paper.futures_roll_due(date(2026, 12, 29)))
            self.paper.roll_futures(date(2026, 12, 29))
            roles = {leg.role: leg for leg in self.paper.state.legs}
            self.assertEqual(roles["LONG_NEAR"].expiry, "2027-01-25")
            self.assertEqual(roles["SHORT_FAR"].expiry, "2027-02-23")
            self.assertFalse(self.paper.futures_roll_due(date(2026, 12, 29)))
        self.clock.start()
        reloaded = bot.State.load(Path(self.folder.name) / "state.json")
        self.assertEqual(reloaded.pair.near_expiry, "2027-01-25")
        self.assertTrue((Path(self.folder.name) / "trades.csv").exists())


if __name__ == "__main__":
    unittest.main()
