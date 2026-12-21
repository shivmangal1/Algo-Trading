import unittest
from datetime import datetime, timedelta

from indicator.alpha import Candle, compute_alpha
from strategies.trade_advisor import scanner as sc


def session(closes_by_day, volume=1000.0, last_volume=None):
    """15-minute candles, 25 a day from 9:15, each day's closes given as a list."""
    candles = []
    day = datetime(2026, 12, 1, 9, 15)
    for d, closes in enumerate(closes_by_day):
        start = day + timedelta(days=d)
        for i, close in enumerate(closes):
            open_ = closes[i - 1] if i else close
            candles.append(Candle(start + timedelta(minutes=15 * i), open_, max(open_, close) + 0.5,
                                  min(open_, close) - 0.5, close, volume))
    if last_volume is not None:
        last = candles[-1]
        candles[-1] = Candle(last.timestamp, last.open, last.high, last.low, last.close, last_volume)
    return candles


class EvaluateTests(unittest.TestCase):
    def setUp(self):
        flat = [[100.0 + (i % 2) * 0.2 for i in range(25)] for _ in range(4)]
        self.up_day = flat + [[100.0 + i * 0.4 for i in range(12)]]       # trending up from the open
        self.down_day = flat + [[100.0 - i * 0.4 for i in range(12)]]

    def test_strong_up_day_is_an_advised_call(self):
        rows = compute_alpha(session(self.up_day, last_volume=5000.0))
        result = sc.evaluate(rows, prev_close=100.2, nifty_change=0.1)
        self.assertEqual(result["side"], "CALL")
        call = result["sides"]["CALL"]
        self.assertEqual((call["score"], call["out_of"], call["status"]), (8, 8, "ADVISED"), call["checks"])
        self.assertLess(call["stop"], result["close"])
        self.assertAlmostEqual(call["target"] - result["close"], 2 * (result["close"] - call["stop"]), places=1)

    def test_mirror_is_an_advised_put(self):
        rows = compute_alpha(session(self.down_day, last_volume=5000.0))
        result = sc.evaluate(rows, prev_close=100.2, nifty_change=0.1)
        self.assertEqual((result["side"], result["sides"]["PUT"]["status"]), ("PUT", "ADVISED"))

    def test_low_volume_makes_it_watch_only(self):
        rows = compute_alpha(session(self.up_day))                              # volume equal to its average
        call = sc.evaluate(rows, prev_close=100.2, nifty_change=0.1)["sides"]["CALL"]
        self.assertEqual((call["score"], call["status"]), (7, "WATCH"))

    def test_weaker_than_nifty_fails_the_strength_check(self):
        rows = compute_alpha(session(self.up_day, last_volume=5000.0))
        call = sc.evaluate(rows, prev_close=100.2, nifty_change=9.0)["sides"]["CALL"]
        self.assertFalse(dict(call["checks"])[next(t for t, _ in call["checks"] if "vs NIFTY" in t)])
        self.assertEqual(call["status"], "WATCH")

    def test_index_has_six_conditions_without_volume_and_vwap(self):
        rows = compute_alpha(session(self.up_day, volume=0.0))
        call = sc.evaluate(rows, prev_close=100.2, nifty_change=None, is_index=True)["sides"]["CALL"]
        self.assertEqual((call["out_of"], call["status"]), (6, "ADVISED"))

    def test_since_is_when_the_setup_started(self):
        rows = compute_alpha(session(self.up_day, volume=0.0))
        since = sc.setup_since(rows, 100.2, "CALL", [], 0.0, is_index=True)
        self.assertIsNotNone(since)
        self.assertLess(since, rows[-1]["timestamp"].strftime("%H:%M"))

    def test_forming_candle_is_ignored(self):
        class Kite:
            def historical_data(self, token, start, end, interval):
                base = datetime(2026, 12, 16, 9, 15)
                return [{"date": base + timedelta(minutes=15 * i), "open": 1, "high": 1, "low": 1, "close": 1, "volume": 1}
                        for i in range(4)]                               # 9:15, 9:30, 9:45, 10:00
        candles = sc.completed_candles(Kite(), 1, datetime(2026, 12, 16, 10, 5), {})
        self.assertEqual(candles[-1].timestamp.strftime("%H:%M"), "09:45")


class OpenInterestTests(unittest.TestCase):
    def test_buildup_table(self):
        self.assertEqual(sc.buildup(0.8, 5.0), "Long buildup")
        self.assertEqual(sc.buildup(0.8, -5.0), "Short covering")
        self.assertEqual(sc.buildup(-0.8, 5.0), "Short buildup")
        self.assertEqual(sc.buildup(-0.8, -5.0), "Long unwinding")
        self.assertIsNone(sc.buildup(0.8, 0.3))                         # OI flat
        self.assertIsNone(sc.buildup(0.8, None))

    def test_oi_is_the_ninth_condition(self):
        flat = [[100.0 + (i % 2) * 0.2 for i in range(25)] for _ in range(4)]
        rows = compute_alpha(session(flat + [[100.0 + i * 0.4 for i in range(12)]], last_volume=5000.0))
        long = sc.evaluate(rows, 100.2, 0.1, oi_change=4.0)
        self.assertEqual((long["buildup"], long["sides"]["CALL"]["status"], long["sides"]["CALL"]["out_of"]),
                         ("Long buildup", "ADVISED", 9))
        covering = sc.evaluate(rows, 100.2, 0.1, oi_change=-4.0)["sides"]["CALL"]
        self.assertEqual((covering["score"], covering["status"]), (8, "WATCH"))   # short covering: wait
        missing = sc.evaluate(rows, 100.2, 0.1, oi_change=None)["sides"]["CALL"]
        self.assertEqual(missing["status"], "WATCH")

    def test_oi_change_adds_every_expiry_and_uses_the_previous_close(self):
        import tempfile
        from pathlib import Path
        day = datetime(2026, 12, 17).date()
        instruments = [
            {"instrument_type": "FUT", "name": "ABC", "tradingsymbol": "ABC26DECFUT", "expiry": datetime(2026, 12, 29).date(), "instrument_token": 1},
            {"instrument_type": "FUT", "name": "ABC", "tradingsymbol": "ABC27JANFUT", "expiry": datetime(2027, 1, 26).date(), "instrument_token": 2},
        ]

        class Kite:
            calls = 0
            def quote(self, keys):
                return {"NFO:ABC26DECFUT": {"oi": 800.0}, "NFO:ABC27JANFUT": {"oi": 400.0}}    # rollover: Dec down, Jan up
            def historical_data(self, token, start, end, interval, oi=False):
                Kite.calls += 1
                return [{"date": datetime(2026, 12, 16), "oi": 1000.0 if token == 1 else 100.0}]

        cache = Path(tempfile.mkdtemp()) / "oi.json"
        futures = sc.futures_by_name(instruments, day)
        change = sc.oi_changes(Kite(), futures, ["ABC"], day, {}, cache)["ABC"]
        self.assertAlmostEqual(change, (1200 / 1100 - 1) * 100)          # +9.1%, not Dec's own -20%
        sc.oi_changes(Kite(), futures, ["ABC"], day, {}, cache)
        self.assertEqual(Kite.calls, 2)                                 # yesterday's OI fetched once, then cached


class SignalLogTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        self.folder = Path(tempfile.mkdtemp())
        self.day = datetime(2026, 12, 17).date()

    def advised(self, candle="10:45", close=100.0, stop=99.0, target=102.0):
        return {"symbol": "ABC", "name": "Abc Ltd", "index": False, "side": "CALL", "candle": candle, "close": close,
                "since": candle, "option": {"symbol": "ABC26DEC100CE", "premium": 3.5, "lot": 500},
                "sides": {"CALL": {"stop": stop, "target": target, "risk_pct": 1.0, "score": 8, "out_of": 8}}}

    def candles(self, *bars):
        start = datetime(2026, 12, 17, 9, 15)
        return [Candle(start + timedelta(minutes=15 * i), c, h, l, c) for i, (h, l, c) in enumerate(bars)]

    def test_new_signal_is_logged_with_its_time_once(self):
        bars = [(100, 99.5, 100)] * 7                                   # up to the 10:45 candle
        log, events = sc.update_signal_log(self.day, [self.advised()], {"ABC": self.candles(*bars)}, {},
                                           datetime(2026, 12, 17, 11, 0, 40), self.folder)
        self.assertEqual([(e, s["at"], s["candle"], s["found"]) for e, s in events], [("NEW", "11:00", "10:45", "11:00")])
        log, events = sc.update_signal_log(self.day, [self.advised()], {"ABC": self.candles(*bars)}, {},
                                           datetime(2026, 12, 17, 11, 15, 40), self.folder)
        self.assertEqual((len(log), events), (1, []))                   # the next scan does not repeat it

    def test_target_then_reported_once(self):
        bars = [(100, 99.5, 100)] * 7 + [(102.5, 100, 102)]             # the 11:00 candle reaches 102
        sc.update_signal_log(self.day, [self.advised()], {"ABC": self.candles(*bars[:7])}, {},
                             datetime(2026, 12, 17, 11, 0, 40), self.folder)
        log, events = sc.update_signal_log(self.day, [], {"ABC": self.candles(*bars)}, {},
                                           datetime(2026, 12, 17, 11, 15, 40), self.folder)
        self.assertEqual([(e, s["result_at"], s["r"]) for e, s in events], [("TARGET", "11:15", 2.0)])
        self.assertIn("TARGET hit", sc.alert_text(*events[0]))
        _, events = sc.update_signal_log(self.day, [], {"ABC": self.candles(*bars)}, {},
                                         datetime(2026, 12, 17, 11, 30, 40), self.folder)
        self.assertEqual(events, [])

    def test_candle_touching_both_counts_as_stop(self):
        bars = [(100, 99.5, 100)] * 7 + [(102.5, 98.5, 100)]
        sc.update_signal_log(self.day, [self.advised()], {"ABC": self.candles(*bars[:7])}, {},
                             datetime(2026, 12, 17, 11, 0, 40), self.folder)
        _, events = sc.update_signal_log(self.day, [], {"ABC": self.candles(*bars)}, {},
                                         datetime(2026, 12, 17, 11, 15, 40), self.folder)
        self.assertEqual(events[0][0], "STOP")

    def test_signals_outside_the_entry_window_are_not_logged(self):
        bars = [(100, 99.5, 100)] * 23
        log, events = sc.update_signal_log(self.day, [self.advised(candle="14:45")], {"ABC": self.candles(*bars)}, {},
                                           datetime(2026, 12, 17, 15, 0, 40), self.folder)
        self.assertEqual((log, events), ([], []))

    def test_alert_text_has_the_time_and_levels(self):
        bars = [(100, 99.5, 100)] * 7
        _, events = sc.update_signal_log(self.day, [self.advised()], {"ABC": self.candles(*bars)}, {},
                                         datetime(2026, 12, 17, 11, 0, 40), self.folder)
        text = sc.alert_text(*events[0])
        for part in ("BUY CALL · ABC", "Time: 11:00", "10:45", "Entry 100.00", "Stop 99.00", "Target 102.00",
                     "ABC26DEC100CE @ 3.50", "₹1,750/lot"):
            self.assertIn(part, text)


class RupeeResultTests(unittest.TestCase):
    DAY = datetime(2026, 12, 17).date()

    def signal(self, **changes):
        return {"symbol": "ABC", "side": "PUT", "found": "11:01", "entry": 100.0, "stop": 101.0, "target": 98.0,
                "option": "ABC26DEC100PE", "premium": 4.0, "lot": 500, "result": "OPEN", **changes}

    def kite(self, stock=(), option=(), quote=None):
        class Kite:
            calls = 0

            def historical_data(self, token, start, end, interval):
                Kite.calls += 1
                rows = stock if token == 1 else option
                return [{"date": datetime(2026, 12, 17, *hm), "high": h, "low": l, "close": c, "volume": v}
                        for hm, h, l, c, v in rows]

            def quote(self, keys):
                return quote or {}
        return Kite()

    def price(self, kite, signal):
        sc.price_signals(kite, [signal], {"ABC": 1}, [{"tradingsymbol": "ABC26DEC100PE", "instrument_token": 2}], self.DAY, {})
        return signal

    def test_open_signal_uses_the_bid(self):
        quote = {"NFO:ABC26DEC100PE": {"last_price": 5.0, "depth": {"buy": [{"price": 4.6}]}}}
        s = self.price(self.kite(quote=quote), self.signal())
        self.assertEqual((s["exit_premium"], s["pnl"], "exit_at" in s), (4.6, 300.0, False))

    def test_put_target_uses_the_option_price_of_the_touch_minute_once(self):
        kite = self.kite(stock=[((11, 16), 99.5, 98.4, 98.5, 9), ((11, 17), 98.5, 97.9, 98.0, 9)],
                         option=[((11, 16), 5, 5, 5.0, 9), ((11, 17), 6, 6, 6.0, 0), ((11, 18), 6, 6, 5.8, 9)])
        s = self.price(kite, self.signal(result="TARGET", result_at="11:30"))
        self.assertEqual((s["exit_at"], s["exit_premium"], s["pnl"]), ("11:18", 5.8, 900.0))   # 11:17 had no trade
        self.price(kite, s)
        self.assertEqual(kite.calls, 2)                                # already priced: not fetched again

    def test_put_stop_is_a_loss(self):
        kite = self.kite(stock=[((11, 20), 101.2, 100, 101, 9)], option=[((11, 20), 3, 3, 3.0, 9)])
        s = self.price(kite, self.signal(result="STOP", result_at="11:30"))
        self.assertEqual(s["pnl"], -500.0)

    def test_closed_without_an_option_price_drops_the_open_figure(self):
        s = self.price(self.kite(), self.signal(result="STOP", result_at="11:30", pnl=300.0, exit_premium=4.6))
        self.assertIsNone(s["pnl"])


if __name__ == "__main__":
    unittest.main()
