"""[EQUITY] EMA 50 cross alerts (dashboard_backend/ema50_alerts.py) and the Telegram channels (alerts.py)."""

import json
import os
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

from dashboard_backend import alerts
from dashboard_backend import ema50_alerts as ea


class FakeKite:
    """LUPIN: 60 closes falling from 2,200 to 2,082 (yesterday below EMA 50); TCS: always rising (above it)."""

    def __init__(self, prices):
        self.prices = prices
        self.history_calls = 0

    def instruments(self, exchange):
        return [{"tradingsymbol": "LUPIN", "instrument_token": 1}, {"tradingsymbol": "TCS", "instrument_token": 2}]

    def historical_data(self, token, start, end, interval):
        self.history_calls += 1
        day0 = date(2026, 9, 1)
        closes = [2200 - 2 * i for i in range(60)] if token == 1 else [3000 + 5 * i for i in range(60)]
        return [{"date": day0 + timedelta(days=i), "close": c} for i, c in enumerate(closes)]

    def ltp(self, keys):
        return {k: {"last_price": self.prices[k.split(":")[1]]} for k in keys if k.split(":")[1] in self.prices}


class Ema50Tests(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self.folder = Path(tempfile.mkdtemp())
        patcher = mock.patch.object(ea.clock, "sleep", lambda _s: None)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.stocks = {"LUPIN": "F&O scanner", "TCS": "Cash scanner"}
        self.watcher = ea.Ema50CrossWatcher(self.sent.append, self.folder, lambda: self.stocks, lambda: "scanner")
        self.now = datetime(2026, 12, 17, 10, 30)

    def test_crossed_needs_yesterday_below_and_price_above(self):
        self.assertTrue(ea.crossed(2080, 2100, 2101))
        self.assertFalse(ea.crossed(2080, 2100, 2099))      # still below
        self.assertFalse(ea.crossed(2120, 2100, 2150))      # already above yesterday: not a fresh cross

    def test_a_fresh_cross_is_sent_once_a_day(self):
        kite = FakeKite({"LUPIN": 2100.0, "TCS": 3400.0})
        self.assertEqual(self.watcher.check(kite, self.now), [])           # LUPIN still below its EMA 50
        kite.prices["LUPIN"] = 2300.0
        self.assertEqual(self.watcher.check(kite, self.now), ["LUPIN"])
        self.assertEqual(self.watcher.check(kite, self.now), [])           # once a day
        self.assertEqual(len(self.sent), 1)
        self.assertIn("EMA 50 CROSS · LUPIN", self.sent[0])
        self.assertIn("F&O scanner", self.sent[0])
        self.assertEqual(kite.history_calls, 2)                             # history once a day per stock

    def test_a_second_process_does_not_send_it_again(self):
        kite = FakeKite({"LUPIN": 2300.0})
        other = ea.Ema50CrossWatcher(self.sent.append, self.folder, lambda: self.stocks, lambda: "scanner")
        self.watcher.check(kite, self.now)
        other.check(kite, self.now)
        self.assertEqual(len(self.sent), 1)

    def test_scanner_stocks_merges_every_saved_result(self):
        files = {}
        for label, symbols in (("F&O scanner", ["LUPIN", "TCS"]), ("ALPHA scanner", ["LUPIN"])):
            path = self.folder / f"{label}.json"
            path.write_text(json.dumps({"matches": [{"symbol": s} for s in symbols]}), encoding="utf-8")
            files[label] = path
        files["Cash scanner"] = self.folder / "missing.json"
        self.assertEqual(ea.scanner_stocks(files), {"LUPIN": "F&O scanner, ALPHA scanner", "TCS": "F&O scanner"})


class ChannelTests(unittest.TestCase):
    def test_each_kind_is_tagged_and_can_have_its_own_chat_and_topic(self):
        sent = []
        env = {"TELEGRAM_BOT_TOKEN": "t", "TELEGRAM_CHAT_ID": "main", "TELEGRAM_CHAT_ID_EQUITY": "eq",
               "TELEGRAM_TOPIC_OPTION": "12"}
        with mock.patch.dict(os.environ, env), mock.patch.object(alerts, "ENV_FILE", Path("missing.env")), \
                mock.patch.object(alerts, "telegram_sender", lambda token, chat, topic="": lambda text: sent.append((chat, topic, text))):
            self.assertTrue(alerts.notify("BUY CALL", "option"))
            self.assertTrue(alerts.notify("EMA 50 CROSS", "equity"))
        self.assertEqual(sent[0][:2], ("main", "12"))
        self.assertTrue(sent[0][2].startswith("🟦 [OPTION]\nBUY CALL"))
        self.assertEqual(sent[1][:2], ("eq", ""))
        self.assertTrue(sent[1][2].startswith("🟩 [EQUITY]\nEMA 50 CROSS"))

    def test_paper_bot_messages_are_off_unless_switched_on(self):
        env = {"TELEGRAM_BOT_TOKEN": "t", "TELEGRAM_CHAT_ID": "main"}
        with mock.patch.dict(os.environ, env), mock.patch.object(alerts, "ENV_FILE", Path("missing.env")):
            self.assertIsNone(alerts.start({}, {}, set()))


if __name__ == "__main__":
    unittest.main()
