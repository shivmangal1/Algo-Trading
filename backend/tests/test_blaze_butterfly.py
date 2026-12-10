"""Blaze Butterfly paper bot (strategies/blaze_butterfly/paper_bot.py): checked against the strategy's slide.

Slide: NIFTY, Monday 8 DTE, bi-weekly expiry; BUY 1 put 200 OTM, SELL 2 puts 400 OTM, BUY 1 put 800 OTM;
max credit 0.6%, max debit 0.7%, target and stop-loss 1% of deployed capital.
"""

import unittest
from datetime import date, time

from strategies.blaze_butterfly import paper_bot as bb


def chain_rows(expiries=("2026-09-29", "2026-10-06", "2026-10-13"), strikes=range(21000, 23601, 50)):
    return [{"tradingsymbol": f"NIFTY{e}{s}PE", "instrument_type": "PE", "segment": "NFO-OPT", "expiry": e,
             "strike": str(s), "lot_size": "65"} for e in expiries for s in strikes]


def priced(table):
    """price_of stub: {strike: price}, the same price to buy and to sell; other strikes 5.0."""
    return lambda rows: {r["tradingsymbol"]: (table.get(float(r["strike"]), 5.0),) * 2 for r in rows}


# The broker screenshot: NIFTY 22,780.25 on Monday 28 Sep 2026, expiry 06 Oct 26 (8 DTE).
SCREENSHOT = {22600.0: 91.7, 22400.0: 53.1, 22000.0: 22.95}
MONDAY = date(2026, 9, 28)


class SlideTests(unittest.TestCase):
    def test_strikes_from_the_slide_spot_23000(self):
        self.assertEqual(bb.strikes_for(23000), (22800, 22600, 22200))

    def test_strikes_from_the_screenshot_spot_22780(self):
        self.assertEqual(bb.strikes_for(22800), (22600, 22400, 22000))

    def test_monday_8_dte_expiry(self):
        expiries = [date(2026, 9, 29), date(2026, 10, 6), date(2026, 10, 13)]
        expiry = bb.pick_expiry(expiries, MONDAY)
        self.assertEqual((expiry, (expiry - MONDAY).days), (date(2026, 10, 6), 8))

    def test_expiry_day_still_skips_the_current_week(self):
        self.assertEqual(bb.pick_expiry([date(2026, 9, 29), date(2026, 10, 6)], date(2026, 9, 29)), date(2026, 10, 6))

    def test_net_premium_of_the_screenshot_with_two_sold_lots(self):
        # 2 x 53.10 - 91.70 - 22.95 = -8.45: a debit of 8.45 points, Rs 549.25 for 65 qty
        self.assertAlmostEqual(bb.net_premium(91.7, 53.1, 22.95), -8.45)

    def test_limits_0_6_and_0_7_percent(self):
        passed = lambda net, deployed: all(ok for _, ok in bb.limits_check(net, 65, deployed))
        self.assertFalse(passed(-8.45, 70000))     # debit Rs 549 > 0.7% of 70,000 (Rs 490)
        self.assertTrue(passed(-8.45, 80000))      # Rs 549 <= 0.7% of 80,000 (Rs 560)
        self.assertTrue(passed(6.4, 70000))        # credit Rs 416 <= 0.6% of 70,000 (Rs 420)
        self.assertFalse(passed(6.5, 70000))       # credit Rs 422.50

    def test_entry_monday_316_pm(self):
        self.assertTrue(bb.is_entry_time(MONDAY, time(15, 16)))
        self.assertFalse(bb.is_entry_time(MONDAY, time(15, 15)))
        self.assertFalse(bb.is_entry_time(MONDAY, time(15, 30)))
        self.assertFalse(bb.is_entry_time(date(2026, 9, 29), time(15, 16)))


class PlanTests(unittest.TestCase):
    def test_ten_lakh_is_12_butterflies(self):
        self.assertEqual((bb.CAPITAL, bb.LOTS), (1_000_000.0, 12))

    def test_opstra_trade_of_9_dec_2026(self):
        # B 25800 @104.75, S 2x 25600 @55.95, B 25200 @14.45; margin Rs 79,798 per butterfly
        net = bb.net_premium(104.75, 55.95, 14.45)
        self.assertAlmostEqual(net, -7.30)                                       # Rs 474.50 debit
        self.assertTrue(all(ok for _, ok in bb.limits_check(net, 65, 79798)))   # <= 0.7% = Rs 558.59
        self.assertEqual(bb.exit_reason(798, 79798), "TARGET")

    def test_screenshot_trade_when_the_margin_allows_it(self):
        margin = 80000.0 * bb.LOTS
        p = bb.plan(chain_rows(), 22780.25, MONDAY, priced(SCREENSHOT), margin_of=lambda legs: margin)
        self.assertTrue(p["ok"])
        self.assertEqual((p["expiry"], p["atm"], p["shift"], p["deployed"]), (date(2026, 10, 6), 22800.0, 0, margin))
        self.assertEqual([(float(r["strike"]), side, n, price) for r, side, n, price in p["legs"]],
                         [(22600.0, 1, 1, 91.7), (22400.0, -1, 2, 53.1), (22000.0, 1, 1, 22.95)])
        self.assertAlmostEqual(p["net"], -8.45)

    def test_margin_basket_is_the_4_lots_per_butterfly(self):
        seen = []
        bb.plan(chain_rows(), 22780.25, MONDAY, priced(SCREENSHOT), margin_of=lambda legs: seen.append(legs) or 1.0e6)
        q = 65 * bb.LOTS
        self.assertEqual([(float(r["strike"]), side, qty) for r, side, qty in seen[0]],
                         [(22600.0, 1, q), (22400.0, -1, 2 * q), (22000.0, 1, q)])

    def test_outside_the_limits_moves_the_strikes_further_otm(self):
        prices = priced({22600.0: 99.0, 22400.0: 53.1, 22000.0: 22.95,          # debit 15.75 pts: too much
                         22500.0: 70.0, 22300.0: 38.0, 21900.0: 9.0})
        p = bb.plan(chain_rows(), 22780.25, MONDAY, prices)          # no margin: Rs 80,000 -> max debit 8.62 pts
        self.assertTrue(p["ok"])
        self.assertEqual((p["shift"], p["strikes"]), (100, (22500.0, 22300.0, 21900.0)))   # debit 3 pts = Rs 195

    def test_screenshot_trade_passes_on_80000_margin(self):
        p = bb.plan(chain_rows(), 22780.25, MONDAY, priced(SCREENSHOT))   # debit 8.45 pts = Rs 549 <= Rs 560
        self.assertEqual((p["ok"], p["shift"]), (True, 0))

    def test_no_fit_means_no_trade(self):
        expensive = lambda rows: {r["tradingsymbol"]: (500.0, 1.0) for r in rows}
        p = bb.plan(chain_rows(), 22780.25, MONDAY, expensive)
        self.assertFalse(p["ok"])
        self.assertEqual(len(p["tried"]), 5)                         # shifts 0, 100, 200, 300, 400


class ExitTests(unittest.TestCase):
    def test_one_percent_of_deployed_capital(self):
        self.assertIsNone(bb.exit_reason(799, 80000))
        self.assertEqual(bb.exit_reason(800, 80000), "TARGET")
        self.assertIsNone(bb.exit_reason(-799, 80000))
        self.assertEqual(bb.exit_reason(-800, 80000), "STOP_LOSS")

    def test_time_exit_after_5_trading_days(self):
        expiry = date(2026, 10, 6)                                   # entered Monday 28 Sep
        self.assertFalse(bb.time_exit_due(date(2026, 10, 2), expiry, time(15, 20)))   # Friday
        self.assertFalse(bb.time_exit_due(date(2026, 10, 5), expiry, time(15, 15)))
        self.assertTrue(bb.time_exit_due(date(2026, 10, 5), expiry, time(15, 16)))    # next Monday 3:16 pm


if __name__ == "__main__":
    unittest.main()
