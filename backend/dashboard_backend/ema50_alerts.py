"""Telegram [EQUITY] alert: a stock from the scanner crosses above its daily EMA 50, live during the day.

Stocks: the matches of the dashboard's latest F&O, Cash and ALPHA scanner results (cache/fno_scanner.json,
cash_scanner.json, alpha_scanner.json), as the user chose on 17 Dec 2026. Put {"universe": "fno"} in
cache/ema50_alert.json to watch every F&O stock instead.

Cross (a FRESH cross only): yesterday's daily close was below EMA 50 (EMA of the closes up to yesterday), and the
live price is now above it. Today's EMA 50 with the live price lies between yesterday's EMA and the price, so
"price above today's EMA 50" is the same as "price above yesterday's EMA 50": one level per stock for the whole day.

Checked every 2 minutes, 9:15 am - 3:30 pm on weekdays. One alert per stock per day; a marker file per stock and
day is created atomically, so two dashboard processes never send the same alert twice.
Daily history is fetched from Zerodha once a day per stock.
"""

from __future__ import annotations

import json
import time as clock
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Callable

from indicator.fno_screener import ema

ROOT_DIR = Path(__file__).resolve().parents[2]
SCANNER_FILES = {"F&O scanner": ROOT_DIR / "cache" / "fno_scanner.json",
                 "Cash scanner": ROOT_DIR / "cache" / "cash_scanner.json",
                 "ALPHA scanner": ROOT_DIR / "cache" / "alpha_scanner.json"}
SETTINGS = ROOT_DIR / "cache" / "ema50_alert.json"
SENT_DIR = ROOT_DIR / "cache" / "ema50_alerts"
LENGTH = 50
HISTORY_DAYS = 420                 # ~285 sessions: the EMA 50 settles to TradingView's value
MARKET = (time(9, 15), time(15, 30))
EVERY_MINUTES = 2


def scanner_stocks(files: dict[str, Path] = SCANNER_FILES) -> dict[str, str]:
    """Symbol -> the scanner(s) it came from, from the latest saved results."""
    out: dict[str, str] = {}
    for label, path in files.items():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for match in data.get("matches") or []:
            symbol = str(match.get("symbol") or "").upper()
            if symbol:
                out[symbol] = f"{out[symbol]}, {label}" if symbol in out else label
    return out


def universe_setting(path: Path = SETTINGS) -> str:
    try:
        return str(json.loads(path.read_text(encoding="utf-8")).get("universe") or "scanner")
    except (OSError, ValueError):
        return "scanner"


def crossed(prev_close: float, prev_ema: float, price: float) -> bool:
    """Yesterday's close below its EMA 50, the live price above it."""
    return prev_close < prev_ema < price


def alert_text(symbol: str, source: str, price: float, prev_close: float, level: float, at: datetime) -> str:
    change = (price / prev_close - 1) * 100 if prev_close else 0.0
    return (f"📈 EMA 50 CROSS · {symbol}\n"
            f"Time: {at:%H:%M} · price {price:,.2f} ({change:+.2f}% today)\n"
            f"Crossed above the daily EMA 50 {level:,.2f} (yesterday's close {prev_close:,.2f} was below it)\n"
            f"From: {source}\n"
            f"Live price, not the close: check the chart before 3:30 pm.")


class Ema50CrossWatcher:
    """Call `check(kite)` every few minutes in market hours."""

    def __init__(self, send: Callable[[str], Any], sent_dir: Path = SENT_DIR,
                 stocks: Callable[[], dict[str, str]] = scanner_stocks,
                 setting: Callable[[], str] = universe_setting) -> None:
        self.send, self.sent_dir, self.stocks, self.setting = send, sent_dir, stocks, setting
        self.day: date | None = None
        self.tokens: dict[str, int] = {}
        self.levels: dict[str, tuple[float, float] | None] = {}    # symbol -> (yesterday's close, EMA 50); None = no data

    def universe(self, kite: Any) -> dict[str, str]:
        if self.setting() == "fno":
            from indicator.fno_screener import fno_stocks
            return {symbol: "every F&O stock" for symbol, _token, _name in fno_stocks(kite)}
        return self.stocks()

    def _level(self, kite: Any, symbol: str, today: date) -> tuple[float, float] | None:
        token = self.tokens.get(symbol)
        if token is None:
            return None
        clock.sleep(0.35)                                          # Zerodha: ~3 history requests a second
        end = datetime.combine(today, time(0, 0))
        rows = kite.historical_data(token, end - timedelta(days=HISTORY_DAYS), end, "day")
        closes = [float(r["close"]) for r in rows
                  if (r["date"].date() if isinstance(r["date"], datetime) else r["date"]) < today]
        level = ema(closes, LENGTH)
        return (closes[-1], level) if level is not None else None

    def _claim(self, today: date, symbol: str) -> bool:
        """True for the first caller only (atomic file creation): one alert per stock per day."""
        folder = self.sent_dir / today.isoformat()
        folder.mkdir(parents=True, exist_ok=True)
        try:
            with (folder / symbol).open("x", encoding="utf-8") as handle:
                handle.write(datetime.now().isoformat(timespec="seconds"))
            return True
        except FileExistsError:
            return False

    def check(self, kite: Any, now: datetime | None = None) -> list[str]:
        """Alert on every fresh cross; returns the symbols alerted."""
        now = now or datetime.now()
        today = now.date()
        if self.day != today:
            self.day, self.levels = today, {}
            self.tokens = {str(r["tradingsymbol"]).upper(): int(r["instrument_token"])
                           for r in kite.instruments("NSE") if r.get("instrument_token")}
        stocks = self.universe(kite)
        for symbol in stocks:
            if symbol not in self.levels:
                try:
                    self.levels[symbol] = self._level(kite, symbol, today)
                except Exception as exc:                            # one stock must not stop the rest
                    print(f"[ema50] {symbol}: no history ({exc})", flush=True)
                    self.levels[symbol] = None
        # only stocks that closed below EMA 50 yesterday can cross today
        armed = {s: lv for s, lv in self.levels.items() if s in stocks and lv and lv[0] < lv[1]}
        if not armed:
            return []
        quotes: dict[str, Any] = {}
        keys = [f"NSE:{s}" for s in sorted(armed)]
        for start in range(0, len(keys), 450):
            quotes.update(kite.ltp(keys[start:start + 450]) or {})
        alerted = []
        for symbol, (prev_close, level) in armed.items():
            price = float((quotes.get(f"NSE:{symbol}") or {}).get("last_price") or 0)
            if price and crossed(prev_close, level, price) and self._claim(today, symbol):
                self.send(alert_text(symbol, stocks[symbol], price, prev_close, level, now))
                alerted.append(symbol)
        return alerted


def in_market(now: datetime) -> bool:
    return now.weekday() < 5 and MARKET[0] <= now.time() <= MARKET[1]
