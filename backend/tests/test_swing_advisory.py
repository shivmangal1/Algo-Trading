import math
import unittest
from datetime import date, datetime, timedelta
from unittest import mock

from indicator.alpha import Candle
from strategies.alpha import backtest as bt
from strategies.alpha import swing_advisory as sw


def candles(daily_growth, count=900, end=date(2026, 12, 24), wave=0.0):
    days, day = [], end
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day -= timedelta(days=1)
    out, price = [], 1000.0
    for i, day in enumerate(reversed(days)):
        price *= 1 + daily_growth + wave * math.sin(i / 9)
        out.append(Candle(datetime(day.year, day.month, day.day), price * 0.998, price * 1.004, price * 0.995, price, 1000))
    return out


def rising(rate=0.00002, **kwargs):
    """A trend that speeds up, so the MACD histogram agrees with it."""
    out = candles(0.0, **kwargs)
    for i, c in enumerate(out):
        factor = math.exp(rate * i * i / 20)
        c.open, c.high, c.low, c.close = (v * factor for v in (c.open, c.high, c.low, c.close))
    return out


def falling():
    """rising() upside down: the fall speeds up."""
    return [Candle(c.timestamp, 5000 - c.open, 5000 - c.low, 5000 - c.high, 5000 - c.close, c.volume) for c in rising()]


class EvaluateTests(unittest.TestCase):
    def test_call_is_exactly_the_alpha_green_buy_rule(self):
        rows = bt.analyse(candles(0.0008, wave=0.012), candles(0.0003))
        signals = [bt.buy_signal(r) for r in rows]
        self.assertTrue(any(signals) and not all(signals))
        self.assertEqual(signals, [sw._side(r, True)["status"] == "ADVISED" for r in rows])

    def test_strong_uptrend_is_a_call_and_downtrend_a_put(self):
        bench = candles(0.0)
        up = sw.evaluate(bt.analyse(rising(), bench))
        self.assertEqual((up["side"], up["sides"]["CALL"]["status"]), ("CALL", "ADVISED"))
        self.assertLess(up["sides"]["CALL"]["exit_level"], up["close"])
        down = sw.evaluate(bt.analyse(falling(), bench))
        self.assertEqual((down["side"], down["sides"]["PUT"]["status"]), ("PUT", "ADVISED"))
        self.assertGreater(down["sides"]["PUT"]["exit_level"], down["close"])

    def test_ema200_is_skipped_for_a_new_listing(self):
        result = sw.evaluate(bt.analyse(candles(0.001, count=150), candles(0.0)))
        self.assertEqual(result["sides"]["CALL"]["out_of"], 9)


class NearEma50Tests(unittest.TestCase):
    def test_range_is_0_to_8_percent_and_volume_is_only_a_flag(self):
        def near(close, volume=1000):
            return sw.near_ema50([{"ema50": 100, "close": 100, "volume": 1000}] * 6 + [{"ema50": 100, "close": close, "volume": volume}])

        self.assertIsNone(near(99.9))
        self.assertIsNone(near(108.1))
        self.assertEqual((near(100)["gap_pct"], near(108)["gap_pct"]), (0, 8))
        self.assertFalse(near(105, 1100)["high_volume"])
        self.assertTrue(near(105, 1200)["high_volume"])
        self.assertIsNone(sw.near_ema50([{"ema50": None, "close": 100, "volume": 1}]))


class CandleTests(unittest.TestCase):
    def test_weeks_are_stamped_on_monday_even_without_a_monday_candle(self):
        week = [c for c in candles(0.001, count=5, end=date(2026, 12, 18)) if c.timestamp.weekday() > 0]
        self.assertEqual([c.timestamp for c in sw.weekly(week)], [datetime(2026, 12, 14)])

    def test_forming(self):
        thursday = date(2026, 12, 24)
        self.assertTrue(sw.is_forming(thursday, datetime(2026, 12, 24, 11), "daily"))
        self.assertFalse(sw.is_forming(thursday, datetime(2026, 12, 24, 15, 30), "daily"))
        self.assertTrue(sw.is_forming(thursday, datetime(2026, 12, 24, 16), "weekly"))
        self.assertFalse(sw.is_forming(thursday, datetime(2026, 12, 26, 11), "weekly"))


class FakeKite:
    def quote(self, keys):
        price = {"NSE:UP": 5000.0, "NSE:CASHUP": 5000.0, "NSE:CASHDOWN": 4000.0, "NSE:NEAR": 1050.0, "NSE:FNONEAR": 1050.0, "NSE:NIFTY 50": 1000.0}
        return {k: {"last_price": price.get(k, 40.0), "last_trade_time": "2026-12-24 11:00:00",
                    "ohlc": {}, "depth": {"sell": [{"price": 41.0}]}} for k in keys}

    def instruments(self, exchange):
        return [{"name": "UP", "instrument_type": kind, "expiry": expiry, "strike": strike, "lot_size": 100,
                 "tradingsymbol": f"UP{expiry:%b}{strike}{kind}"}
                for kind in ("CE", "PE") for expiry in (date(2026, 12, 29), date(2027, 1, 28)) for strike in (4900, 5000)]


class ScanTests(unittest.TestCase):
    def test_scan_gives_both_timeframes_and_skips_the_near_expiry(self):
        up = rising(end=date(2026, 12, 23))
        scale = 4950 / up[-1].close
        up = [Candle(c.timestamp, *(v * scale for v in (c.open, c.high, c.low, c.close)), c.volume) for c in up]
        drop = [Candle(c.timestamp, 9000 - c.open, 9000 - c.low, 9000 - c.high, 9000 - c.close, c.volume) for c in up]
        flat = [Candle(c.timestamp, 1000, 1005, 995, 1000, 1000) for c in up]
        history = {"UP": up, "CASHUP": up, "NEAR": flat, "FNONEAR": flat, "CASHDOWN": drop, bt.BENCHMARK: candles(0.0, end=date(2026, 12, 23))}

        def download(name):
            if name not in history:
                raise SystemExit("not on Yahoo")
            return history[name]

        with mock.patch("indicator.fno_screener.fno_stocks", return_value=[("UP", 1, "UP LTD"), ("GONE", 2, "GONE LTD"), ("FNONEAR", 3, "FN")]), \
                mock.patch.object(sw.alpha_scanner, "_cash_scanner", return_value={"UP": "UP LTD", "CASHUP": "C", "CASHDOWN": "D", "NEAR": "N"}), \
                mock.patch.object(sw, "cash_session", return_value="2026-12-23"), \
                mock.patch.object(sw.bt, "download", download), mock.patch.object(sw.pb, "load_recorded", return_value={}):
            result = sw.run_swing_scan(FakeKite(), now=datetime(2026, 12, 24, 11))
        self.assertEqual(result["failed"], ["GONE"])
        self.assertEqual((result["universe"], result["cashOnly"], result["cashSession"]), (6, 3, "2026-12-23"))
        frame = result["timeframes"]["daily"]
        self.assertEqual((frame["candle"], frame["forming"], frame["checked"]), ("2026-12-24", True, 5))
        by_symbol = {m["symbol"]: m for m in frame["matches"]}
        self.assertTrue({"UP", "CASHUP"} <= set(by_symbol))
        self.assertNotIn("CASHDOWN", by_symbol)                      # no options on it: no put idea
        self.assertEqual(list(by_symbol["CASHUP"]["sides"]), ["CALL"])
        self.assertNotIn("option", by_symbol["CASHUP"])
        match = by_symbol["UP"]
        self.assertEqual((match["side"], match["close"], match["fno"]), ("CALL", 5000.0, True))
        self.assertEqual((match["option"]["symbol"], match["option"]["cost"]), ("UPJan5000CE", 4100))
        # weekly: only Cash scan stocks (not FNONEAR) that are 0 to 8% above EMA 50 (not UP, far above it)
        frame = result["timeframes"]["weekly"]
        self.assertEqual((frame["candle"], frame["checked"]), ("2026-12-21", 4))
        self.assertEqual([m["symbol"] for m in frame["matches"]], ["NEAR"])
        # weekly ALPHA green: F&O and Cash scan stocks, buy side only, by the same rule, shares without an option
        self.assertEqual(frame["greenChecked"], 5)
        self.assertEqual([(m["symbol"], m["sides"]["CALL"]["status"], list(m["sides"]), "option" in m) for m in frame["green"]],
                         [(s, "ADVISED", ["CALL"], False) for s in ("UP", "CASHUP", "NEAR", "FNONEAR")])
        self.assertEqual(frame["green"][0]["rs65_daily"], match["rs65"])

    def test_chart_ends_on_the_live_candle_and_colours_ema50_by_its_slope(self):
        up = rising(end=date(2026, 12, 23))
        up = [Candle(c.timestamp, *(v * 4950 / up[-1].close for v in (c.open, c.high, c.low, c.close)), c.volume) for c in up]
        with mock.patch.object(sw.bt, "download", lambda name: up if name == "UP" else candles(0.0, end=date(2026, 12, 23))), \
                mock.patch.object(sw.pb, "load_recorded", return_value={}):
            for timeframe, last in (("daily", "2026-12-24"), ("weekly", "2026-12-21")):
                data = sw.chart(FakeKite(), "UP", timeframe, now=datetime(2026, 12, 24, 11))
                self.assertEqual(len(data["candles"]), sw.CHART_CANDLES)
                self.assertEqual((data["candles"][-1]["date"], data["candles"][-1]["close"]), (last, 5000.0))
                self.assertTrue(data["candles"][-1]["ema50_up"])
                self.assertEqual(len(data["table"]), 6)


if __name__ == "__main__":
    unittest.main()
