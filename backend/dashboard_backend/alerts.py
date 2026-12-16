"""Telegram alerts for the paper bots, sent by the dashboard: trades, stops, errors, missed logins, and bots that did
not start. One watcher reads every bot's bot.log, so no bot needs code of its own.

Off unless both are set in .env (create the bot with @BotFather, then send it a message and read the chat id from
https://api.telegram.org/bot<token>/getUpdates):
    TELEGRAM_BOT_TOKEN=123456:ABC...
    TELEGRAM_CHAT_ID=123456789

Test from the project root:  python backend/dashboard_backend/alerts.py --test
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, time as dt_time, timedelta, timezone
from pathlib import Path
from typing import Callable

IST = timezone(timedelta(hours=5, minutes=30))
POLL_SECONDS = 20
START_CHECK = (dt_time(9, 25), dt_time(9, 40))     # a scheduled bot with no log line today by then has not started

# Lines worth a message; the rest (per-minute marks, decision details) stay in the log.
IMPORTANT = re.compile(r"\b(OPEN|CLOSE|EXIT ALL|HARD STOP|ROLL #|HEDGE #|HEDGE STOP|STOP|HALTED|CRASHED|ERROR|SELL|BUY|ENTRY|"
                       r"Waiting for Zerodha login|NO TRADE|Exited with code)\b")
NOISE = re.compile(r"^\[[^\]]+\]\s*(LIVE:|DECISION|Entry check|Session started|END OF DAY)")


def telegram_sender(token: str, chat_id: str) -> Callable[[str], None]:
    def send(text: str) -> None:
        body = urllib.parse.urlencode({"chat_id": chat_id, "text": text[:4000], "disable_web_page_preview": "true"}).encode()
        urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data=body, timeout=15).read()
    return send


def important(line: str) -> bool:
    return bool(IMPORTANT.search(line)) and not NOISE.search(line)


class BotLogWatcher:
    """Sends each bot's new important log lines (one message per bot per poll), and a warning when a scheduled bot
    has written nothing by 9:25 on a weekday."""

    def __init__(self, bot_dirs: dict[str, Path], names: dict[str, str], scheduled: set[str], send: Callable[[str], None],
                 now: Callable[[], datetime] = lambda: datetime.now(IST)) -> None:
        self.dirs, self.names, self.scheduled, self.send, self.now = bot_dirs, names, scheduled, send, now
        self.offsets = {bot: self._size(bot) for bot in bot_dirs}       # start at the end: no flood of old lines
        self.start_checked: set[str] = set()                            # "<date> <bot>"

    def _log(self, bot: str) -> Path:
        return self.dirs[bot] / "bot.log"

    def _size(self, bot: str) -> int:
        path = self._log(bot)
        return path.stat().st_size if path.exists() else 0

    def poll(self) -> list[str]:
        sent = []
        for bot in self.dirs:
            path = self._log(bot)
            size = self._size(bot)
            start = self.offsets.get(bot, 0)
            if size < start:                    # the log was replaced: read it from the top
                start = 0
            if size == start:
                continue
            with path.open("rb") as handle:
                handle.seek(start)
                text = handle.read(size - start).decode("utf-8", errors="replace")
            self.offsets[bot] = size
            lines = [line.strip() for line in text.splitlines() if line.strip() and important(line)]
            if lines:
                message = f"{self.names.get(bot, bot)} (paper)\n" + "\n".join(re.sub(r"^\[\d{4}-\d{2}-\d{2} ", "[", l) for l in lines[-15:])
                self._deliver(message)
                sent.append(message)
        sent += self.check_started()
        return sent

    def check_started(self) -> list[str]:
        now = self.now()
        if now.weekday() >= 5 or not START_CHECK[0] <= now.time() <= START_CHECK[1]:
            return []
        today = now.date().isoformat()
        sent = []
        for bot in sorted(self.scheduled):
            key = f"{today} {bot}"
            if key in self.start_checked:
                continue
            self.start_checked.add(key)
            path = self._log(bot)
            tail = path.read_text(encoding="utf-8", errors="replace")[-20000:] if path.exists() else ""
            if f"[{today} " not in tail:
                message = (f"⚠ {self.names.get(bot, bot)} has not started today (nothing in its log since 9:00). "
                           "Check the PC was on and the 9:00 task ran, unless today is a market holiday.")
                self._deliver(message)
                sent.append(message)
        return sent

    def _deliver(self, message: str) -> None:
        try:
            self.send(message)
        except Exception as exc:  # no network / bad token: never stop the dashboard
            print(f"[alerts] Telegram message not sent: {exc}", flush=True)

    def run_forever(self) -> None:
        while True:
            try:
                self.poll()
            except Exception as exc:
                print(f"[alerts] {type(exc).__name__}: {exc}", flush=True)
            time.sleep(POLL_SECONDS)


def start(bot_dirs: dict[str, Path], names: dict[str, str], scheduled: set[str]) -> threading.Thread | None:
    """Start the watcher when Telegram is configured; None (and no network use at all) otherwise."""
    token, chat = os.getenv("TELEGRAM_BOT_TOKEN", "").strip(), os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat:
        return None
    watcher = BotLogWatcher(bot_dirs, names, scheduled, telegram_sender(token, chat))
    thread = threading.Thread(target=watcher.run_forever, name="paper-bot-alerts", daemon=True)
    thread.start()
    return thread


ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


def telegram_settings() -> tuple[str, str]:
    """(token, chat id), read from .env each time so a chat id added later works without a restart."""
    values: dict[str, str] = {}
    try:
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            name, _, value = line.partition("=")
            if name.strip() and not name.lstrip().startswith("#"):
                values[name.strip()] = value.strip()
    except OSError:
        pass
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip() or values.get("TELEGRAM_BOT_TOKEN", "")
    chat = os.getenv("TELEGRAM_CHAT_ID", "").strip() or values.get("TELEGRAM_CHAT_ID", "")
    return token, chat


def notify(text: str) -> bool:
    """Send one message now (the Advisory page's signals). False when Telegram is not set up or sending failed;
    it never raises, so a scan is never lost to a network problem."""
    token, chat = telegram_settings()
    if not token or not chat:
        return False
    try:
        telegram_sender(token, chat)(text)
        return True
    except Exception as exc:
        print(f"[alerts] Telegram message not sent: {exc}", flush=True)
        return False


if __name__ == "__main__":
    import sys

    token, chat = telegram_settings()
    if "--test" not in sys.argv:
        print(__doc__)
    elif not token or not chat:
        print("Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in .env first.")
    else:
        telegram_sender(token, chat)("✅ Shiv Algo: paper bot alerts are working.")
        print("Sent. Check Telegram.")
