"""Rule helpers of the Trishul backtest (strategies/trishul_nifty/backtest.py)."""

import unittest
from datetime import date, timedelta

from strategies.trishul_nifty import backtest as tb


def weekdays(start, end, closed=()):
    day, days = start, []
    while day <= end:
        if day.weekday() < 5 and day not in closed:
            days.append(day)
        day += timedelta(days=1)
    return days


class RolloverDayTests(unittest.TestCase):
    def test_fifteenth_or_nearest_trading_day(self):
        days = weekdays(date(2026, 11, 1), date(2027, 5, 31), closed={date(2026, 1, 15)})
        rolls = tb.rollover_days(days)
        self.assertIn(date(2026, 11, 16), rolls)  # Sunday 15th -> Monday (nearer than Friday)
        self.assertIn(date(2026, 12, 15), rolls)
        self.assertIn(date(2027, 1, 15), rolls)
        self.assertIn(date(2027, 5, 14), rolls)   # Saturday 15th -> Friday

    def test_tie_goes_to_the_day_after(self):
        days = weekdays(date(2026, 1, 1), date(2026, 1, 31), closed={date(2026, 1, 15)})
        self.assertEqual(tb.rollover_days(days), [date(2026, 1, 16)])


class StrikeAndPricingTests(unittest.TestCase):
    def test_nearest_strike(self):
        self.assertEqual(tb.nearest_strike([25400, 25450, 25500], 25474), 25450)

    def test_implied_vol_round_trip(self):
        price = tb.black76(25500, 25450, 30 / 365, 0.14, "CE")
        vol = tb.implied_vol(price, 25500, 25450, 30 / 365, "CE")
        self.assertAlmostEqual(vol, 0.14, places=4)

    def test_put_call_parity(self):
        years = 30 / 365
        call = tb.black76(25500, 25450, years, 0.14, "CE")
        put = tb.black76(25500, 25450, years, 0.14, "PE")
        import math
        self.assertAlmostEqual(call - put, math.exp(-0.065 * years) * 50, places=6)


if __name__ == "__main__":
    unittest.main()
