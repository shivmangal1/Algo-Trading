"""Paper bot alerts (dashboard_backend/alerts.py): which log lines are sent, and the 9:25 'not started' check."""

import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from dashboard_backend import alerts


class AlertTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.log = self.folder / "bot.log"
        self.log.write_text("[2026-12-15 15:00:00] OPEN old line, already in the log\n", encoding="utf-8")
        self.sent = []
        self.clock = datetime(2026, 12, 16, 10, 0, tzinfo=alerts.IST)
        self.watcher = alerts.BotLogWatcher({"st": self.folder}, {"st": "Straddle Trend"}, {"st"}, self.sent.append, lambda: self.clock)

    def write(self, *lines):
        with self.log.open("a", encoding="utf-8") as handle:
            handle.write("".join(line + "\n" for line in lines))

    def test_only_new_important_lines_are_sent_in_one_message(self):
        self.write("[2026-12-16 09:20:00] Entry check: ✅ Monthly expiry ...",
                   "[2026-12-16 09:20:01]   OPEN  SELL NIFTY27JAN26200CE x65 @ 466.00  [SHORT_CE]",
                   "[2026-12-16 09:21:00] LIVE: 10/10 held (BUY nothing)",
                   "[2026-12-16 10:00:00] DECISION 10:00: future 26,250 -> ROLL. ...",
                   "[2026-12-16 10:00:01] ROLL #1: the untested put up to 26250.")
        self.watcher.poll()
        self.assertEqual(len(self.sent), 1)
        self.assertIn("Straddle Trend (paper)", self.sent[0])
        self.assertIn("OPEN  SELL NIFTY27JAN26200CE", self.sent[0])
        self.assertIn("ROLL #1", self.sent[0])
        self.assertNotIn("old line", self.sent[0])
        self.assertNotIn("LIVE:", self.sent[0])
        self.assertNotIn("DECISION", self.sent[0])
        self.watcher.poll()
        self.assertEqual(len(self.sent), 1)              # nothing new, nothing sent

    def test_a_bot_that_did_not_start_is_reported_once(self):
        self.clock = datetime(2026, 12, 16, 9, 30, tzinfo=alerts.IST)
        self.watcher.poll()
        self.watcher.poll()
        self.assertEqual(len(self.sent), 1)
        self.assertIn("has not started today", self.sent[0])

    def test_a_started_bot_and_a_weekend_raise_nothing(self):
        self.write("[2026-12-16 09:00:05] Session started (Straddle Trend, paper trading).")
        self.clock = datetime(2026, 12, 16, 9, 30, tzinfo=alerts.IST)
        self.watcher.poll()
        self.clock = datetime(2026, 12, 19, 9, 30, tzinfo=alerts.IST)       # Saturday
        self.watcher.poll()
        self.assertEqual(self.sent, [])

    def test_a_failed_send_does_not_raise(self):
        def broken(_):
            raise OSError("no network")
        watcher = alerts.BotLogWatcher({"st": self.folder}, {}, set(), broken, lambda: self.clock)
        self.write("[2026-12-16 10:00:00] HARD STOP: position P&L Rs -40,100")
        watcher.poll()

    def test_off_without_telegram_settings(self):
        self.assertIsNone(alerts.start({}, {}, set()))


if __name__ == "__main__":
    unittest.main()
