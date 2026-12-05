import unittest
from datetime import datetime, timedelta
from unittest import mock

from indicator import fno_screener
from indicator.fno_screener import Candle, atr, cash_stocks, ema, passes_today, run_scan, scan, sma, true_ranges, zone


def candles_from(closes, *, spread=2.0, volume=1_000_000, last=None):
    start = datetime(2026, 1, 1)
    rows = [Candle(start + timedelta(days=i), c, c + spread / 2, c - spread / 2, c, volume) for i, c in enumerate(closes)]
    if last:
        rows[-1] = Candle(rows[-1].day, *last)
    return rows


class ScreenerTests(unittest.TestCase):
    def test_true_range_uses_previous_close_gaps(self):
        rows = [Candle(datetime(2026, 1, 1), 10, 11, 9, 10, 0), Candle(datetime(2026, 1, 2), 14, 15, 13, 14, 0)]
        self.assertEqual(true_ranges(rows), [2, 5])  # gap up: high 15 - previous close 10

    def test_atr_is_an_ema_of_true_range(self):
        rows = [Candle(datetime(2026, 1, 1) + timedelta(days=i), 0, h, 0, 0, 0) for i, h in enumerate([2, 4, 6, 8])]
        # TRs: 2, 4, 6, 8 (low 0, close 0). Length 3: alpha 0.5. 2 -> 3 -> 4.5 -> 6.25.
        self.assertEqual(atr(rows, 3), 6.25)
        self.assertEqual(atr(rows, 1), 8)  # ATR(1) is the latest true range
        self.assertIsNone(atr(rows, 5))

    def test_sma(self):
        self.assertEqual(sma([1, 2, 3, 4], 2), 3.5)
        self.assertIsNone(sma([1], 2))

    def test_uptrend_with_liquidity_and_strong_close_passes(self):
        closes = [1000 + day for day in range(260)]
        # Last day: up, closes near its high, and a wide range (big true range vs ATR).
        rows = candles_from(closes, volume=500_000, last=(1255, 1262, 1250, 1260, 500_000))
        result = scan(rows)
        self.assertTrue(result["passed"], result["failed"])

    def test_each_condition_can_fail(self):
        closes = [1000 + day for day in range(260)]
        cases = {
            "close > previous close": (1259, 1262, 1250, 1257, 500_000),
            "SMA(turnover, 50) > ₹20 Cr": None,
            # Range 1240-1290: the close must beat 1260; 1259.5 is still above yesterday's 1258.
            "close in upper 60% of day's range": (1255, 1290, 1240, 1259.5, 500_000),
        }
        for condition, last in cases.items():
            with self.subTest(condition=condition):
                volume = 1_000 if last is None else 500_000
                rows = candles_from(closes, volume=volume, last=last or (1255, 1262, 1250, 1260, volume))
                result = scan(rows)
                self.assertFalse(result["passed"])
                self.assertIn(condition, result["failed"])

    def test_downtrend_fails_moving_averages(self):
        closes = [2000 - day for day in range(260)]
        rows = candles_from(closes, volume=500_000, last=(1745, 1752, 1738, 1750, 500_000))
        failed = scan(rows)["failed"]
        self.assertIn("close > SMA 200", failed)
        self.assertIn("close > SMA 50", failed)

    def test_ema_is_seeded_with_the_sma(self):
        # Length 3: seed (1+2+3)/3 = 2, alpha 0.5: then 4 -> 3, then 6 -> 4.5.
        self.assertEqual(ema([1, 2, 3, 4, 6], 3), 4.5)
        self.assertIsNone(ema([1, 2], 3))

    def test_zone_labels(self):
        self.assertEqual(zone(110, 100, 0.02, 0.05, 0.10), "Super Bullish")
        self.assertEqual(zone(110, 100, 0.02, -0.01, 0.10), "Mild Bullish")
        self.assertEqual(zone(110, 100, -0.02, -0.01, 0.10), "Mild Bullish")   # RS-51 negative wins over RS-21
        self.assertEqual(zone(110, 100, 0.02, 0.05, -0.10), "Bullish")        # RS-123 negative: not Super
        self.assertEqual(zone(110, 100, 0.02, 0.05, None), "Bullish")
        self.assertIsNone(zone(110, 100, -0.02, 0.05, 0.10))                 # no rule covers this
        self.assertIsNone(zone(90, 100, 0.02, 0.05, 0.10))                   # below EMA 50
        self.assertIsNone(zone(100, None, 0.02, 0.05, 0.10))

    def test_short_history_is_rejected(self):
        self.assertFalse(scan(candles_from([100] * 50))["passed"])


def history_rows(closes, last=None, volume=500_000):
    """Kite historical_data rows for a daily series ending with `last` (open, high, low, close, volume)."""
    rows = [{"date": c.day, "open": c.open, "high": c.high, "low": c.low, "close": c.close, "volume": c.volume}
            for c in candles_from(closes, volume=volume, last=last)]
    return rows


class FakeKite:
    """NSE: WINNER and FUTSTOCK pass, LOSER is down today, plus a -BE series and an index that are not stocks."""

    def __init__(self):
        self.history_tokens = []
        self.nse = [
            {"tradingsymbol": "WINNER", "instrument_token": 1, "name": "WINNER LTD", "segment": "NSE", "instrument_type": "EQ"},
            {"tradingsymbol": "LOSER", "instrument_token": 2, "name": "LOSER LTD", "segment": "NSE", "instrument_type": "EQ"},
            {"tradingsymbol": "FUTSTOCK", "instrument_token": 3, "name": "FUT STOCK LTD", "segment": "NSE", "instrument_type": "EQ"},
            {"tradingsymbol": "JUNK-BE", "instrument_token": 4, "name": "JUNK", "segment": "NSE", "instrument_type": "EQ"},
            {"tradingsymbol": "NIFTY 50", "instrument_token": 256265, "name": "NIFTY 50", "segment": "INDICES", "instrument_type": "EQ"},
        ]
        self.nfo = [{"name": "FUTSTOCK", "instrument_type": "FUT"}, {"name": "NIFTY", "instrument_type": "FUT"},
                    {"name": "FUTSTOCK", "instrument_type": "CE"}]

    def instruments(self, exchange):
        return self.nse if exchange == "NSE" else self.nfo

    def quote(self, keys):
        today = {"WINNER": (1260, 1262, 1250, 1258), "FUTSTOCK": (1260, 1262, 1250, 1258), "LOSER": (1240, 1262, 1238, 1258)}
        return {key: {"last_price": today[key[4:]][0], "ohlc": {"high": today[key[4:]][1], "low": today[key[4:]][2],
                                                               "close": today[key[4:]][3]}}
                for key in keys if key[4:] in today}

    def historical_data(self, token, start, end, interval):
        self.history_tokens.append(token)
        closes = [1000 + day for day in range(260)]
        return history_rows(closes, last=(1255, 1262, 1250, 1260, 500_000))


class SegmentTests(unittest.TestCase):
    def test_cash_universe_is_plain_nse_stocks(self):
        symbols = [symbol for symbol, _, _ in cash_stocks(FakeKite())]
        self.assertEqual(symbols, ["FUTSTOCK", "LOSER", "WINNER"])   # no -BE series, no index

    def test_quick_check_on_todays_candle(self):
        def quote(price, high, low, previous):
            return {"last_price": price, "ohlc": {"high": high, "low": low, "close": previous}}
        self.assertTrue(passes_today(quote(709.1, 714, 645.85, 656.65)))    # TATACHEM: up, near the high
        self.assertTrue(passes_today(quote(862.1, 871.8, 846, 862)))         # HDFCBANK: +0.01% still kept
        self.assertFalse(passes_today(quote(850, 871.8, 846, 862)))          # down on the day
        self.assertFalse(passes_today(quote(863, 900, 846, 862)))            # up, but closed low in the range
        self.assertTrue(passes_today({"last_price": 0, "ohlc": {}}))         # no price: the full check decides

    def test_cash_scan_fetches_history_only_for_stocks_that_pass_today(self):
        kite = FakeKite()
        phases = []
        with mock.patch.object(fno_screener, "REQUEST_GAP_SECONDS", 0), mock.patch.object(fno_screener.clock, "sleep"):
            outcome = run_scan(kite, progress=lambda done, total, phase: phases.append((phase, done, total)), segment="cash")
        self.assertEqual(outcome["segment"], "cash")
        self.assertEqual((outcome["universe"], outcome["checked"]), (3, 2))
        self.assertEqual(sorted(kite.history_tokens), [1, 3, 256265])         # LOSER (2) never fetched
        self.assertEqual({row["symbol"]: row["fno"] for row in outcome["matches"]}, {"WINNER": False, "FUTSTOCK": True})
        self.assertEqual(phases[0], ("prices", 0, 3))
        self.assertEqual(phases[-1], ("history", 2, 2))

    def test_fno_scan_uses_only_stocks_with_futures(self):
        kite = FakeKite()
        with mock.patch.object(fno_screener, "REQUEST_GAP_SECONDS", 0), mock.patch.object(fno_screener.clock, "sleep"):
            outcome = run_scan(kite, segment="fno")
        self.assertEqual(outcome["universe"], 1)
        self.assertEqual([row["symbol"] for row in outcome["matches"]], ["FUTSTOCK"])
        self.assertTrue(outcome["matches"][0]["fno"])


if __name__ == "__main__":
    unittest.main()
