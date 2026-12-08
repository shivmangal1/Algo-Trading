"""NIFTY intraday option-selling paper bot (strategies/nifty_intraday/paper_bot.py): candles, setups, exits, contract."""

import unittest
from datetime import date, datetime

from strategies.nifty_intraday import paper_bot as ib


def ind(**changes):
    """A bullish 5-minute reading: every BULL condition passes."""
    values = {"time": datetime(2026, 12, 8, 10, 0), "close": 26100.0, "rsi": 75.0, "macd": 12.0, "supertrend": 1,
              "st_line": 26000.0, "ema20": 26050.0, "adx": 30.0}
    values.update(changes)
    return values


class CandleTests(unittest.TestCase):
    def test_bucket_starts_on_five_minutes(self):
        self.assertEqual(ib.bucket(datetime(2026, 12, 8, 9, 19, 59)), datetime(2026, 12, 8, 9, 15))
        self.assertEqual(ib.bucket(datetime(2026, 12, 8, 9, 20, 0)), datetime(2026, 12, 8, 9, 20))

    def test_builder_returns_the_candle_when_its_five_minutes_end(self):
        b = ib.CandleBuilder()
        self.assertIsNone(b.update(datetime(2026, 12, 8, 9, 15, 3), 100))
        self.assertIsNone(b.update(datetime(2026, 12, 8, 9, 17, 0), 104))
        self.assertIsNone(b.update(datetime(2026, 12, 8, 9, 19, 30), 98))
        self.assertIsNone(b.update(datetime(2026, 12, 8, 9, 19, 57), 101))
        done = b.update(datetime(2026, 12, 8, 9, 20, 1), 102)
        self.assertEqual((done.timestamp, done.open, done.high, done.low, done.close),
                         (datetime(2026, 12, 8, 9, 15), 100, 104, 98, 101))
        self.assertEqual(b.current.open, 102)


class SetupTests(unittest.TestCase):
    def test_bullish_setup_sells_the_put(self):
        self.assertEqual(ib.signal(ib.checklist(ind(), prev_close=26000)), "BULL")

    def test_each_bullish_condition_is_needed(self):
        for change in ({"rsi": 70.0}, {"macd": -0.1}, {"supertrend": -1}, {"ema20": 26100.0}, {"adx": 25.0}):
            self.assertIsNone(ib.signal(ib.checklist(ind(**change), prev_close=26000)), change)
        self.assertIsNone(ib.signal(ib.checklist(ind(), prev_close=26150)))        # NIFTY down on the day

    def test_bearish_mirror_sells_the_call(self):
        bear = ind(close=25900.0, rsi=25.0, macd=-10.0, supertrend=-1, ema20=25950.0, adx=28.0)
        self.assertEqual(ib.signal(ib.checklist(bear, prev_close=26000)), "BEAR")

    def test_missing_indicator_never_trades(self):
        self.assertIsNone(ib.signal(ib.checklist(ind(adx=None), prev_close=26000)))


class ExitTests(unittest.TestCase):
    def test_sold_at_190_stop_220_target_130(self):
        self.assertIsNone(ib.exit_reason(190, 219.95))
        self.assertEqual(ib.exit_reason(190, 220), "STOP_LOSS")
        self.assertIsNone(ib.exit_reason(190, 130.05))
        self.assertEqual(ib.exit_reason(190, 130), "TARGET")
        self.assertIsNone(ib.exit_reason(190, 0))                                  # no price: no exit


class ContractTests(unittest.TestCase):
    ROWS = [{"tradingsymbol": f"NIFTY{e}{k}{s}", "instrument_type": k, "segment": "NFO-OPT", "expiry": e,
             "strike": str(s), "lot_size": "65"}
            for e in ("2026-12-08", "2026-12-15", "2026-12-22") for k in ("CE", "PE") for s in (25950, 26000, 26050)]

    def test_atm_put_of_the_nearest_weekly_expiry(self):
        row = ib.pick_option(self.ROWS, 26012.0, "PE", date(2026, 12, 7))
        self.assertEqual((row["expiry"], row["strike"], row["instrument_type"]), ("2026-12-08", "26000", "PE"))

    def test_expiry_day_uses_the_next_expiry(self):
        row = ib.pick_option(self.ROWS, 26040.0, "CE", date(2026, 12, 8))
        self.assertEqual((row["expiry"], row["strike"]), ("2026-12-15", "26050"))


if __name__ == "__main__":
    unittest.main()
