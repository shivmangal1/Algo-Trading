from datetime import date, datetime, time, timedelta
import unittest

from backtest import run_backtest


def candles(closes, lows=None, highs=None):
    start = datetime(2026, 1, 5, 9, 15)
    lows = lows or closes
    highs = highs or closes
    return [
        {
            "date": start + timedelta(minutes=5 * index),
            "open": close,
            "high": highs[index],
            "low": lows[index],
            "close": close,
            "volume": 100,
        }
        for index, close in enumerate(closes)
    ]


class BacktestTests(unittest.TestCase):
    def test_equity_is_long_only_and_exits_on_cross_below(self):
        result = run_backtest(
            candles([10, 9, 11, 12, 8]),
            start_date=date(2026, 1, 5), end_date=date(2026, 1, 5),
            scope="EQUITY", ema_length=2, stop_loss_percent=50, quantity=2,
        )
        self.assertEqual(result["summary"]["trades"], 1)
        self.assertEqual(result["trades"][0]["direction"], "LONG")
        self.assertEqual(result["trades"][0]["exit_reason"], "EMA_CROSS")
        self.assertEqual(result["trades"][0]["pnl"], -6.0)

    def test_fno_proxy_can_take_bearish_cross(self):
        result = run_backtest(
            candles([10, 11, 9, 8]),
            start_date=date(2026, 1, 5), end_date=date(2026, 1, 5),
            scope="FNO", ema_length=2, stop_loss_percent=50, start_time=time(9, 25),
        )
        self.assertEqual(result["summary"]["trades"], 1)
        self.assertEqual(result["trades"][0]["direction"], "SHORT")
        self.assertEqual(result["trades"][0]["points"], 1.0)

    def test_intrabar_stop_uses_configured_stop_price(self):
        result = run_backtest(
            candles([10, 9, 11, 12], lows=[10, 9, 11, 8], highs=[10, 9, 11, 12]),
            start_date=date(2026, 1, 5), end_date=date(2026, 1, 5),
            scope="EQUITY", ema_length=2, stop_loss_percent=10,
        )
        trade = result["trades"][0]
        self.assertEqual(trade["exit_reason"], "STOP_LOSS")
        self.assertAlmostEqual(trade["exit_price"], 9.9)
        self.assertAlmostEqual(trade["points"], -1.1)


if __name__ == "__main__":
    unittest.main()
