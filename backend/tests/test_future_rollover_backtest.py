"""Rule helpers of the Future Rollover backtest (strategies/future_rollover/backtest.py)."""

import unittest
from datetime import date

from strategies.future_rollover import backtest as bt


class ExpiryChoiceTests(unittest.TestCase):
    EXPIRIES = [date(2026, 12, 8), date(2026, 12, 15), date(2026, 12, 22), date(2026, 12, 29)]

    def test_monday_skips_this_weeks_expiry(self):
        self.assertEqual(
            bt.choose_expiries(self.EXPIRIES, date(2026, 12, 7)),
            (date(2026, 12, 15), date(2026, 12, 22)),
        )

    def test_next_week_rolls_forward(self):
        self.assertEqual(
            bt.choose_expiries(self.EXPIRIES, date(2026, 12, 14)),
            (date(2026, 12, 22), date(2026, 12, 29)),
        )

    def test_monday_expiry_on_entry_day_is_skipped(self):
        # 25 Jan 2027 is a Monday expiry (26 Jan holiday).
        expiries = [date(2027, 1, 25), date(2027, 2, 2), date(2027, 2, 9)]
        self.assertEqual(
            bt.choose_expiries(expiries, date(2027, 1, 25)),
            (date(2027, 2, 2), date(2027, 2, 9)),
        )

    def test_week_without_expiry_sells_the_first(self):
        expiries = [date(2026, 12, 15), date(2026, 12, 22)]
        self.assertEqual(
            bt.choose_expiries(expiries, date(2026, 12, 7)),
            (date(2026, 12, 15), date(2026, 12, 22)),
        )


class PremiumPickTests(unittest.TestCase):
    EXP = date(2026, 12, 15)

    def chain(self):
        q = bt.Quote
        return {
            (self.EXP, 25600.0, "PE"): q(150.0, 10, 65),
            (self.EXP, 25650.0, "PE"): q(187.1, 10, 65),
            (self.EXP, 25700.0, "PE"): q(215.0, 10, 65),   # in the money at spot 25690
            (self.EXP, 25950.0, "CE"): q(180.35, 10, 65),
            (self.EXP, 26000.0, "CE"): q(160.0, 0, 65),    # did not trade
        }

    def test_put_inside_band_and_out_of_the_money(self):
        strike, quote = bt.pick_by_premium(self.chain(), self.EXP, "PE", (180, 200), spot=25690)
        self.assertEqual((strike, quote.close), (25650.0, 187.1))

    def test_untraded_strike_is_ignored(self):
        strike, _ = bt.pick_by_premium(self.chain(), self.EXP, "CE", (150, 160), spot=25690)
        self.assertEqual(strike, 25950.0)  # nearest to the band among traded strikes

    def test_exit_levels(self):
        self.assertEqual(bt.exit_levels(190, 0.35, 0.45), (256.5, 104.5))
        self.assertEqual(bt.exit_reason(260, 256.5, 104.5), "STOP")
        self.assertEqual(bt.exit_reason(100, 256.5, 104.5), "TARGET")
        self.assertIsNone(bt.exit_reason(190, 256.5, 104.5))


if __name__ == "__main__":
    unittest.main()
