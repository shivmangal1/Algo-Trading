"""Delta Calendar paper bot (strategies/delta_calendar/paper_bot.py): deltas, strike choice, exits and one full trade."""

import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

from strategies.delta_calendar import paper_bot as dc

NOW = datetime(2026, 12, 14, 15, 16)          # the Monday of the user's position
NEAR, FAR = date(2026, 12, 22), date(2026, 12, 29)
SPOT = 25931.5


def flat_prices(forward, expiry, vol=0.147, now=NOW):
    years = dc.years_to(expiry, now)
    return {float(k): tuple(dc.option_price(forward, k, years, vol, kind) for kind in ("CE", "PE")) for k in range(24500, 27501, 50)}


class DeltaTests(unittest.TestCase):
    def test_volatility_and_forward_are_recovered_from_prices(self):
        years = dc.years_to(NEAR, NOW)
        prices = flat_prices(25905, NEAR)
        self.assertAlmostEqual(dc.implied_forward(prices, SPOT, years), 25905, places=3)
        self.assertAlmostEqual(dc.implied_vol(prices[26000.0][0], 25905, 26000, years, "CE"), 0.147, places=5)

    def test_call_and_put_delta_agree_and_fall_with_the_strike(self):
        deltas = dc.call_deltas(flat_prices(25905, NEAR), SPOT, dc.years_to(NEAR, NOW))
        self.assertAlmostEqual(dc.leg_delta(deltas, 26000, "CE") - dc.leg_delta(deltas, 26000, "PE"), 1)
        self.assertEqual(sorted(deltas.values(), reverse=True), [deltas[k] for k in sorted(deltas)])
        self.assertLess(deltas[25400.0], 0.9)     # the spot-based formula showed 1.00 here

    def test_price_below_intrinsic_has_no_volatility(self):
        self.assertIsNone(dc.implied_vol(1.0, 25905, 25000, dc.years_to(NEAR, NOW), "CE"))


class RuleTests(unittest.TestCase):
    def chains(self):
        chains = {"near": flat_prices(25905, NEAR), "far": flat_prices(25938, FAR, 0.141)}
        deltas = {name: dc.call_deltas(chains[name], SPOT, dc.years_to(day, NOW)) for name, day in (("near", NEAR), ("far", FAR))}
        return chains, deltas

    def test_expiries(self):
        expiries = [date(2026, 12, 15), NEAR, FAR, date(2027, 1, 5)]
        self.assertEqual(dc.pick_expiries(expiries, NOW.date()), (NEAR, FAR))
        with self.assertRaises(ValueError):
            dc.pick_expiries(expiries[:2], NOW.date())

    def test_the_users_position_is_rebuilt_from_its_deltas(self):
        legs, checks = dc.choose_strikes(*self.chains())
        self.assertTrue(all(ok for _, ok in checks), checks)
        self.assertEqual([(r.expiry, r.kind, r.side, k) for r, k, _ in legs], [
            ("near", "CE", 1, 25500), ("near", "CE", -1, 26000), ("far", "CE", -1, 26200),
            ("near", "PE", 1, 26200), ("near", "PE", -1, 26000), ("far", "PE", -1, 26000)])

    def test_a_strike_too_far_from_its_delta_fails(self):
        chains, deltas = self.chains()
        chains["near"] = {k: ((ce if not 25250 <= k <= 25750 else 0.0), pe) for k, (ce, pe) in chains["near"].items()}
        _, checks = dc.choose_strikes(chains, deltas)
        self.assertFalse(checks[0][1])

    def test_stop_prices_of_the_bought_options(self):
        self.assertIsNone(dc.stop_side(482, 399))
        self.assertEqual(dc.stop_side(200, 700), "CE")
        self.assertEqual(dc.stop_side(800, 179.9), "PE")
        self.assertIsNone(dc.stop_side(0, 399))            # no price is not a stop

    def test_expiry_is_3_16_pm_on_the_day(self):
        self.assertFalse(dc.expiry_due(datetime(2026, 12, 21, 15, 29), NEAR))
        self.assertFalse(dc.expiry_due(datetime(2026, 12, 22, 15, 15), NEAR))
        self.assertTrue(dc.expiry_due(datetime(2026, 12, 22, 15, 16), NEAR))
        self.assertTrue(dc.expiry_due(datetime(2026, 12, 23, 9, 20), NEAR))


class FakeKite:
    """Two flat-volatility chains; `forward` moves the market."""

    def __init__(self):
        self.forward, self.now = 25905.0, NOW
        self.rows = [{"tradingsymbol": f"{e}-{k}-{kind}", "instrument_type": kind, "expiry": e, "strike": str(k), "lot_size": "65", "name": "NIFTY"}
                     for e in ("2026-12-15", "2026-12-22", "2026-12-29", "2027-01-05") for k in range(24500, 27501, 50) for kind in ("CE", "PE")]

    def nfo_instruments(self, _):
        return self.rows

    def quotes(self, keys):
        result = {}
        for key in keys:
            if not key.startswith("NFO:"):
                result[key] = {"last_price": self.forward + 26}
                continue
            expiry, strike, kind = key[4:].rsplit("-", 2)
            years = dc.years_to(date.fromisoformat(expiry), self.now)
            result[key] = {"last_price": dc.option_price(self.forward, float(strike), years, 0.145, kind)}
        return result


class SessionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.kite = FakeKite()
        self.bot = dc.DeltaCalendarBot(self.kite, Path(folder.name))
        self.bot.margin_of = lambda legs: 0.0      # falls back to MARGIN_PER_SET
        patcher = mock.patch.object(dc, "now_ist", lambda: self.kite.now)
        patcher.start()
        self.addCleanup(patcher.stop)

    def saved(self):
        return json.loads(self.bot.state_path.read_text(encoding="utf-8"))

    def ledger(self):
        return (self.bot.out / "trades.csv").read_text(encoding="utf-8")

    def test_a_fall_stops_the_bought_call_and_keeps_only_the_far_sold_call(self):
        self.bot.open_position(SPOT)
        self.assertEqual(len(self.saved()["legs"]), 6)
        self.bot.watch()
        self.assertEqual(len(self.bot.state.legs), 6)              # nothing moved: still open
        self.kite.forward -= 500
        self.bot.watch()
        state = self.saved()
        self.assertEqual([(leg["kind"], leg["side"], leg["expiry"]) for leg in state["legs"]], [("CE", -1, "2026-12-29")])
        self.assertEqual((state["legs"][0]["kept"], state["expiry"], state["far_expiry"]), (True, "", ""))
        self.assertEqual(self.ledger().count("CALL_STOP"), 5)

    def test_a_rise_stops_the_bought_put_and_keeps_only_the_far_sold_put(self):
        self.bot.open_position(SPOT)
        self.kite.forward += 500
        self.bot.watch()
        self.assertEqual([(leg.kind, leg.side, leg.expiry) for leg in self.bot.state.legs], [("PE", -1, "2026-12-29")])
        self.assertEqual(self.ledger().count("PUT_STOP"), 5)

    def test_the_monday_before_the_expiry(self):
        self.assertEqual(dc.kept_exit_day(date(2026, 12, 29)), date(2026, 12, 28))
        self.assertEqual(dc.kept_exit_day(date(2026, 12, 28)), date(2026, 12, 28))

    def test_the_kept_option_is_bought_back_35_percent_above_its_entry(self):
        self.bot.open_position(SPOT)
        self.kite.forward -= 500
        self.bot.watch()
        leg = self.bot.state.legs[0]
        self.assertEqual(leg.stop, round(leg.entry * 1.35, 2))
        self.bot.watch()
        self.assertEqual(len(self.bot.state.legs), 1)
        self.kite.forward += 1000
        self.bot.watch()
        self.assertEqual(self.bot.state.legs, [])
        self.assertIn("KEPT_STOP", self.ledger())

    def test_the_kept_option_without_a_stop_closes_on_the_monday_before_its_expiry(self):
        self.bot.open_position(SPOT)
        self.kite.forward -= 500
        self.bot.watch()
        self.kite.now = datetime(2026, 12, 22, 15, 20)             # the near expiry does not matter any more
        self.bot.watch()
        self.assertEqual(len(self.bot.state.legs), 1)
        self.kite.now = datetime(2026, 12, 28, 12, 59)
        self.bot.watch()
        self.assertEqual(len(self.bot.state.legs), 1)
        self.kite.now = datetime(2026, 12, 28, 13, 0)
        self.bot.watch()
        self.assertEqual(self.bot.state.legs, [])
        self.assertIn("KEPT_MONDAY", self.ledger())

    def test_a_kept_option_does_not_block_the_next_set_and_each_ends_on_its_own(self):
        self.bot.open_position(SPOT)
        self.kite.forward -= 500
        self.bot.watch()
        kept = self.bot.state.legs[0]
        self.bot.next_try = 0.0
        self.assertTrue(self.bot.state.last_near == "2026-12-22" and not self.bot.entry_due())    # same week: no re-entry
        self.kite.now, self.bot.next_try = datetime(2026, 12, 21, 9, 50), 0.0
        self.assertTrue(self.bot.entry_due())
        self.bot.open_position(SPOT - 500)
        self.assertFalse(self.bot.entry_due())
        self.assertEqual(len(self.bot.state.set_legs()), 6)
        self.assertEqual((self.bot.state.expiry, self.bot.state.far_expiry), ("2026-12-29", "2027-01-05"))
        self.assertIn(kept, self.bot.state.legs)
        reloaded = dc.State.load(self.bot.state_path)
        self.assertEqual((len(reloaded.legs), len(reloaded.set_legs())), (7, 6))
        self.kite.forward -= 500                                   # the new set stops too: both sold calls stay
        self.bot.watch()
        self.assertEqual([(leg.kind, leg.expiry, leg.cycle) for leg in self.bot.state.legs],
                         [("CE", "2026-12-29", "2026-12-14#1"), ("CE", "2027-01-05", "2026-12-21#2")])
        self.kite.now = datetime(2026, 12, 28, 15, 16)
        self.bot.watch()
        self.assertEqual([leg.expiry for leg in self.bot.state.legs], ["2027-01-05"])
        self.assertRegex(self.ledger(), "2026-12-14#1,CLOSE,KEPT_MONDAY")

    def test_closing_by_hand_closes_the_set_and_the_kept_options(self):
        self.bot.open_position(SPOT)
        self.kite.forward -= 500
        self.bot.watch()
        self.kite.now = datetime(2026, 12, 21, 9, 50)
        self.bot.open_position(SPOT - 500)
        self.bot.close_legs({}, "CLOSED_BY_HAND")
        self.assertEqual((self.bot.state.legs, self.bot.state.expiry), ([], ""))

    def test_an_account_saved_with_the_old_kept_field_is_read(self):
        self.bot.open_position(SPOT)
        old = self.saved()
        old.pop("last_near")
        old.update(kept="CE", legs=[{k: v for k, v in old["legs"][2].items() if k not in ("kept", "cycle", "stop", "exit_day")}])
        self.bot.state_path.write_text(json.dumps(old), encoding="utf-8")
        state = dc.State.load(self.bot.state_path)
        self.assertEqual((state.legs[0].kept, state.legs[0].cycle, state.set_legs(), state.expiry, state.last_near),
                         (True, "2026-12-14#1", [], "", "2026-12-22"))
        self.assertEqual((state.legs[0].stop, state.legs[0].exit_day), (dc.kept_stop(state.legs[0].entry), "2026-12-28"))

    def test_without_a_stop_all_six_close_on_the_near_expiry_and_the_next_position_opens(self):
        self.bot.open_position(SPOT)
        self.kite.now = datetime(2026, 12, 21, 15, 29)
        with mock.patch.object(dc, "stop_side", lambda *_: None):
            self.bot.watch()
            self.assertEqual(len(self.bot.state.legs), 6)
            self.kite.now = datetime(2026, 12, 22, 15, 16)
            self.bot.watch()
        self.assertEqual(self.bot.state.legs, [])
        self.bot.open_position(SPOT)
        self.assertEqual((self.bot.state.expiry, self.bot.state.far_expiry), ("2026-12-29", "2027-01-05"))

    def test_no_entry_when_a_bought_option_already_costs_less_than_its_stop(self):
        with mock.patch.dict(dc.STOPS, {"CE": 600.0}):
            self.bot.open_position(SPOT)
        self.assertEqual(self.bot.state.legs, [])
        self.assertFalse(self.saved()["last_plan"]["ok"])


if __name__ == "__main__":
    unittest.main()
