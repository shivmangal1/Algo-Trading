"""Telegram messages sent by the dashboard.

Since 17 Dec 2026 only two kinds of signal are sent, each tagged at the top of the message:
    🟦 [OPTION]  the Advisory page's option-buying signals (new signal, then target / stop hit)
    🟩 [EQUITY]  a scanner stock crossing above its daily EMA 50 (dashboard_backend/ema50_alerts.py)

Settings in .env (create the bot with @BotFather, then send it a message and read the chat id from
https://api.telegram.org/bot<token>/getUpdates):
    TELEGRAM_BOT_TOKEN=123456:ABC...
    TELEGRAM_CHAT_ID=123456789                  every message goes here unless a kind has its own chat
    TELEGRAM_CHAT_ID_OPTION=-100...             optional: a chat (group) of its own for [OPTION]
    TELEGRAM_CHAT_ID_EQUITY=-100...             optional: a chat (group) of its own for [EQUITY]
    TELEGRAM_TOPIC_OPTION=12                    optional: in a group with Topics, the topic (thread) id for each
    TELEGRAM_TOPIC_EQUITY=14
    TELEGRAM_PAPER_BOT_ALERTS=1                 optional: also the paper bots' log lines (trades, stops, errors,
                                                missed logins, bots that did not start). Off by default.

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


def telegram_sender(token: str, chat_id: str, topic: str = "") -> Callable[[str], None]:
    """`topic`: the message thread id of a topic, in a Telegram group with Topics switched on."""
    def send(text: str) -> None:
        fields = {"chat_id": chat_id, "text": text[:4000], "disable_web_page_preview": "true"}
        if topic:
            fields["message_thread_id"] = topic
        body = urllib.parse.urlencode(fields).encode()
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
    """Start the watcher when Telegram is configured AND TELEGRAM_PAPER_BOT_ALERTS=1 (off by default since
    17 Dec 2026: the user wants only the Option and Equity signals on Telegram); None otherwise."""
    token, chat = telegram_settings()
    if not token or not chat or _env_value("TELEGRAM_PAPER_BOT_ALERTS") != "1":
        return None
    watcher = BotLogWatcher(bot_dirs, names, scheduled, telegram_sender(token, chat))
    thread = threading.Thread(target=watcher.run_forever, name="paper-bot-alerts", daemon=True)
    thread.start()
    return thread


ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


def _env_value(name: str) -> str:
    """A setting from the environment, else from .env (read each time, so a value added later works without a
    restart)."""
    if os.getenv(name, "").strip():
        return os.getenv(name, "").strip()
    try:
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition("=")
            if key.strip() == name and not key.lstrip().startswith("#"):
                return value.strip()
    except OSError:
        pass
    return ""


def telegram_settings() -> tuple[str, str]:
    """(token, chat id), read from .env each time so a chat id added later works without a restart."""
    return _env_value("TELEGRAM_BOT_TOKEN"), _env_value("TELEGRAM_CHAT_ID")


# The two kinds of signal on Telegram. Each message starts with its tag; each kind can also go to a chat of its own
# (TELEGRAM_CHAT_ID_OPTION / _EQUITY) or to a topic of one group (TELEGRAM_TOPIC_OPTION / _EQUITY).
CHANNELS = {"option": "🟦 [OPTION]", "equity": "🟩 [EQUITY]"}


def channel_target(channel: str | None) -> tuple[str, str]:
    """(chat id, topic id) for a channel: its own chat when set, else the main chat."""
    if channel not in CHANNELS:
        return telegram_settings()[1], ""
    key = channel.upper()
    return (_env_value(f"TELEGRAM_CHAT_ID_{key}") or telegram_settings()[1]), _env_value(f"TELEGRAM_TOPIC_{key}")


def notify(text: str, channel: str | None = None) -> bool:
    """Send one message now. `channel`: "option" (Advisory signals) or "equity" (EMA 50 crosses): the message gets
    the channel's tag and goes to its chat / topic. False when Telegram is not set up or sending failed; it never
    raises, so a scan is never lost to a network problem."""
    token = telegram_settings()[0]
    chat, topic = channel_target(channel)
    if not token or not chat:
        return False
    if channel in CHANNELS:
        text = f"{CHANNELS[channel]}\n{text}"
    try:
        telegram_sender(token, chat, topic)(text)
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
