"""Whole-account NIFTY gap risk (dashboard_backend/paper_risk.py) and the F&O charges schedule (fno_charges.py)."""

import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from dashboard_backend import paper_risk as pr
from fno_charges import breakdown, fno_charges

NOW = datetime(2026, 12, 16, 10, 0, tzinfo=pr.IST)
SPOT = 26000.0


def option(kind, strike, side, expiry="2026-12-29"):
    years = pr.years_to(expiry, NOW)
    return {"symbol": f"NIFTY26DEC{strike}{kind}", "kind": kind, "strike": strike, "expiry": expiry, "side": side, "qty": 65,
            "last": round(pr.price(SPOT, strike, years, 0.14, kind), 2)}


class GapRiskTests(unittest.TestCase):
    def account(self, legs, spot=SPOT):
        folder = Path(tempfile.mkdtemp()) / "bot"
        folder.mkdir()
        (folder / "state.json").write_text(json.dumps({"legs": legs}), encoding="utf-8")
        (folder / "live.json").write_text(json.dumps({"time": "2026-12-16T10:00:00+05:30", "spot": spot}), encoding="utf-8")
        return pr.account_risk({"bot": folder}, NOW)

    def test_a_long_future_gains_point_for_point(self):
        risk = self.account([{"symbol": "NIFTY26DECFUT", "kind": "FUT", "strike": None, "expiry": "2026-12-29", "side": 1, "qty": 65, "last": SPOT}])
        self.assertAlmostEqual(risk["total"]["1.0"], 260 * 65, places=2)
        self.assertAlmostEqual(risk["delta_per_point"], 65, places=2)

    def test_a_short_straddle_loses_both_ways_and_more_on_bigger_gaps(self):
        risk = self.account([option("CE", 26000, -1), option("PE", 26000, -1)])
        total = risk["total"]
        self.assertLess(total["3.0"], total["1.0"])
        self.assertLess(total["-3.0"], total["-1.0"])
        self.assertLess(total["1.0"], 0)
        self.assertLess(total["-1.0"], 0)
        self.assertLess(abs(risk["delta_per_point"]), 10)          # at the money: little net delta
        self.assertEqual(risk["bots"][0]["unread_vol"], 0)

    def test_wings_cap_the_loss(self):
        naked = self.account([option("CE", 26000, -1), option("PE", 26000, -1)])["total"]["-3.0"]
        fly = self.account([option("CE", 26000, -1), option("PE", 26000, -1), option("CE", 27000, 1), option("PE", 25000, 1)])["total"]["-3.0"]
        self.assertGreater(fly, naked)

    def test_stocks_and_other_bots_are_left_out(self):
        risk = self.account([{"symbol": "TCS", "kind": "EQ", "strike": None, "expiry": "", "side": 1, "qty": 10, "last": 3000}])
        self.assertEqual(risk["bots"], [])
        self.assertEqual(risk["spot"], 0.0)


class ChargesTests(unittest.TestCase):
    def test_option_sell_after_the_2026_stt_change(self):
        parts = breakdown(500, 65, "SELL", "CE", date(2026, 12, 16))
        self.assertAlmostEqual(parts["stt"], 32500 * 0.0015)
        self.assertEqual(parts["stamp"], 0.0)
        self.assertAlmostEqual(parts["gst"], (20 + 32500 * 0.0003553 + 32500 * 1e-6) * 0.18)

    def test_stt_before_april_2026_and_buy_side_stamp_duty(self):
        self.assertAlmostEqual(breakdown(500, 65, "SELL", "PE", date(2025, 6, 2))["stt"], 32500 * 0.001)
        self.assertAlmostEqual(breakdown(500, 65, "BUY", "PE", date(2026, 12, 16))["stamp"], 32500 * 0.00003)

    def test_futures_brokerage_is_the_lower_of_20_and_0_03_percent(self):
        self.assertEqual(breakdown(26000, 65, "BUY", "FUT")["brokerage"], 20.0)
        self.assertAlmostEqual(breakdown(100, 1, "BUY", "FUT")["brokerage"], 0.03)
        self.assertAlmostEqual(fno_charges(26000, 65, "SELL", "FUT", date(2026, 12, 16)), 907.09, places=2)


if __name__ == "__main__":
    unittest.main()
