"""Relative Strength (RS) of a stock against a benchmark index.

A Python port of the TradingView "Relative Strength" indicator by bharatTrader:

    RS = (close / close[period]) / (benchmark / benchmark[period]) - 1

* RS > 0: over the last `period` candles the stock did better than the benchmark.
* RS < 0: it did worse.
  RS = 0.25 means the stock's return was 25% better than the benchmark's, relative to its start.

Everything else in the indicator is reproduced too:

* RS trend: the slope of RS over the last `trend_range` candles (rising or falling).
* RS mean: the SMA of RS, and whether that SMA is rising or falling ("Rising/Declining
  Strength", the indicator's two alerts).
* Price confirmation ("bubbles"): bullish when the price SMA is rising and the price is at or
  above it; bearish when the SMA is falling and the price is below it.
* Reference date: the candle `period` bars back that RS is measured from.

Usage (run from the project root, with the dashboard's Zerodha session initialized):

    python backend/indicator/relative_strength.py RELIANCE
    python backend/indicator/relative_strength.py RELIANCE TCS INFY HDFCBANK --benchmark NIFTY
    python backend/indicator/relative_strength.py PAYTM --period 55 --interval week --rows 10

Zerodha credentials come from ZERODHA_API_KEY / ZERODHA_ACCESS_TOKEN when set, otherwise from the
session the dashboard saved when you logged in to Zerodha. Nothing secret is printed.
"""

from __future__ import annotations

import argparse
import math
import os
import sqlite3
import sys
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Iterable, Sequence

BACKEND_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

DEFAULT_PERIOD = 123          # "Period" in the indicator
DEFAULT_TREND_RANGE = 5       # "RS Trend, Range"
DEFAULT_RS_MA_PERIOD = 50     # "RS Mean, Period"
DEFAULT_PRICE_MA_PERIOD = 50  # "Price Confirmation, Period"
DEFAULT_BENCHMARK = "NIFTY"   # NSE:NIFTY on TradingView is the Nifty 50 index

# Benchmark names people type, mapped to Zerodha's NSE/BSE index symbols.
INDEX_ALIASES = {
    "NIFTY": "NSE:NIFTY 50", "NIFTY50": "NSE:NIFTY 50", "NIFTY 50": "NSE:NIFTY 50",
    "BANKNIFTY": "NSE:NIFTY BANK", "NIFTYBANK": "NSE:NIFTY BANK",
    "FINNIFTY": "NSE:NIFTY FIN SERVICE", "MIDCPNIFTY": "NSE:NIFTY MID SELECT",
    "NIFTYNXT50": "NSE:NIFTY NEXT 50", "NIFTY500": "NSE:NIFTY 500", "NIFTYMIDCAP100": "NSE:NIFTY MIDCAP 100",
    "NIFTYSMALLCAP100": "NSE:NIFTY SMLCAP 100", "NIFTYIT": "NSE:NIFTY IT", "NIFTYAUTO": "NSE:NIFTY AUTO",
    "NIFTYPHARMA": "NSE:NIFTY PHARMA", "NIFTYFMCG": "NSE:NIFTY FMCG", "NIFTYMETAL": "NSE:NIFTY METAL",
    "SENSEX": "BSE:SENSEX", "BANKEX": "BSE:BANKEX",
}

# Kite interval name, and the longest date range one historical request may cover.
INTERVALS = {
    "minute": ("minute", 60), "3minute": ("3minute", 100), "5minute": ("5minute", 100),
    "10minute": ("10minute", 100), "15minute": ("15minute", 200), "30minute": ("30minute", 200),
    "60minute": ("60minute", 400), "day": ("day", 2000), "week": ("day", 2000),
}
# Rough candles per calendar day, used to size the history request.
CANDLES_PER_DAY = {
    "minute": 375 * 5 / 7, "3minute": 125 * 5 / 7, "5minute": 75 * 5 / 7, "10minute": 38 * 5 / 7,
    "15minute": 25 * 5 / 7, "30minute": 13 * 5 / 7, "60minute": 7 * 5 / 7, "day": 5 / 7 * 0.95, "week": 1 / 7,
}


# ------------------------------------------------------------------ calculation

@dataclass
class RSRow:
    timestamp: datetime
    close: float
    benchmark: float
    rs: float | None                 # None until `period` candles of history exist
    rs_trend_angle: float | None     # radians; > 0 means RS is rising over the trend range
    rs_ma: float | None
    rs_ma_rising: bool
    rs_ma_falling: bool
    price_ma: float | None
    price_bullish: bool              # confirmation bubble, green
    price_bearish: bool              # confirmation bubble, red
    reference_time: datetime | None  # the candle RS is measured from

    @property
    def outperforming(self) -> bool | None:
        return None if self.rs is None else self.rs > 0


def _sma(values: Sequence[float | None], length: int) -> list[float | None]:
    """Pine's ta.sma: None until `length` values exist, and None while any value in the window is None."""
    out: list[float | None] = []
    for index in range(len(values)):
        window = values[max(0, index - length + 1): index + 1]
        out.append(sum(window) / length if len(window) == length and all(v is not None for v in window) else None)
    return out


def _rising(values: Sequence[float | None], index: int, length: int) -> bool:
    """Pine's ta.rising(x, length): x is greater than each of its previous `length` values."""
    if index < length or values[index] is None:
        return False
    past = values[index - length: index]
    return all(v is not None and values[index] > v for v in past)


def _falling(values: Sequence[float | None], index: int, length: int) -> bool:
    if index < length or values[index] is None:
        return False
    past = values[index - length: index]
    return all(v is not None and values[index] < v for v in past)


def align_closes(
    stock: Sequence[tuple[datetime, float]],
    benchmark: Sequence[tuple[datetime, float]],
) -> list[tuple[datetime, float, float]]:
    """Pair each stock candle with the latest benchmark close at or before it, like TradingView's request.security."""
    bench = sorted(benchmark)
    rows: list[tuple[datetime, float, float]] = []
    pointer = -1
    for timestamp, close in sorted(stock):
        while pointer + 1 < len(bench) and bench[pointer + 1][0] <= timestamp:
            pointer += 1
        if pointer >= 0:
            rows.append((timestamp, float(close), float(bench[pointer][1])))
    return rows


def relative_strength(
    stock: Sequence[tuple[datetime, float]],
    benchmark: Sequence[tuple[datetime, float]],
    *,
    period: int = DEFAULT_PERIOD,
    trend_range: int = DEFAULT_TREND_RANGE,
    rs_ma_period: int = DEFAULT_RS_MA_PERIOD,
    price_ma_period: int = DEFAULT_PRICE_MA_PERIOD,
) -> list[RSRow]:
    """RS for every stock candle. `stock` and `benchmark` are (timestamp, close) pairs, oldest first or not."""
    for name, value in (("period", period), ("trend_range", trend_range), ("rs_ma_period", rs_ma_period),
                        ("price_ma_period", price_ma_period)):
        if value < 1:
            raise ValueError(f"{name} must be at least 1")
    aligned = align_closes(stock, benchmark)
    closes = [row[1] for row in aligned]
    benches = [row[2] for row in aligned]

    rs: list[float | None] = []
    for index in range(len(aligned)):
        if index < period or not closes[index - period] or not benches[index - period] or not benches[index]:
            rs.append(None)
            continue
        rs.append((closes[index] / closes[index - period]) / (benches[index] / benches[index - period]) - 1)

    rs_ma = _sma(rs, rs_ma_period)
    price_ma = _sma(closes, price_ma_period)
    rows: list[RSRow] = []
    for index, (timestamp, close, bench) in enumerate(aligned):
        angle = None
        if rs[index] is not None and index >= trend_range and rs[index - trend_range] is not None:
            angle = math.atan((rs[index] - rs[index - trend_range]) / trend_range)
        price_rising, price_falling = _rising(price_ma, index, 3), _falling(price_ma, index, 3)
        rows.append(RSRow(
            timestamp=timestamp,
            close=close,
            benchmark=bench,
            rs=rs[index],
            rs_trend_angle=angle,
            rs_ma=rs_ma[index],
            rs_ma_rising=_rising(rs_ma, index, 3),
            rs_ma_falling=_falling(rs_ma, index, 3),
            price_ma=price_ma[index],
            price_bullish=bool(price_rising and price_ma[index] is not None and close >= price_ma[index]),
            price_bearish=bool(price_falling and price_ma[index] is not None and close < price_ma[index]),
            reference_time=aligned[index - period][0] if index >= period else None,
        ))
    return rows


def summarize(symbol: str, rows: Sequence[RSRow], benchmark: str, period: int) -> dict[str, Any]:
    """The latest values, in words, as the indicator shows them on the last bar."""
    if not rows or rows[-1].rs is None:
        return {"symbol": symbol, "error": f"Need more than {period} candles of history to compute RS-{period}"}
    last = rows[-1]
    angle = last.rs_trend_angle
    return {
        "symbol": symbol,
        "benchmark": benchmark,
        "date": last.timestamp,
        "close": last.close,
        "rs": last.rs,
        "status": "Outperforming" if last.rs > 0 else "Underperforming",
        "reference": last.reference_time,
        "rs_trend": "—" if angle is None else ("Rising" if angle > 0 else "Falling"),
        "rs_ma": last.rs_ma,
        "strength": "Rising strength" if last.rs_ma_rising else "Declining strength" if last.rs_ma_falling else "Flat",
        "price": "Bullish" if last.price_bullish else "Bearish" if last.price_bearish else "No confirmation",
    }


# ------------------------------------------------------------------ Zerodha data

def zerodha_credentials() -> tuple[str, str]:
    """API key and access token: from the environment, else from the dashboard's saved Zerodha session."""
    api_key = (os.getenv("ZERODHA_API_KEY") or os.getenv("KITE_API_KEY") or "").strip()
    token = (os.getenv("ZERODHA_ACCESS_TOKEN") or os.getenv("KITE_ACCESS_TOKEN") or "").strip()
    if api_key and token:
        return api_key, token
    instance = Path(os.getenv("SHIV_INSTANCE_DIR") or ROOT_DIR / "instance")
    database, key_file = instance / "deepak.db", instance / "credentials.key"
    if not database.exists() or not key_file.exists():
        raise SystemExit("No Zerodha session found. Log in to Zerodha from the dashboard, or set "
                         "ZERODHA_API_KEY and ZERODHA_ACCESS_TOKEN.")
    from cryptography.fernet import Fernet

    cipher = Fernet(key_file.read_bytes().strip())
    with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as connection:
        row = connection.execute(
            "SELECT api_key_enc, access_token_enc FROM broker "
            "WHERE broker = 'zerodha' AND access_token_enc IS NOT NULL ORDER BY created_at DESC LIMIT 1"
        ).fetchone()
    if not row:
        raise SystemExit("The dashboard has no initialized Zerodha account. Log in to Zerodha from the dashboard first.")
    return cipher.decrypt(row[0].encode()).decode(), cipher.decrypt(row[1].encode()).decode()


def resolve_instrument(kite: Any, name: str, cache: dict[str, list[dict[str, Any]]]) -> tuple[str, int]:
    """Turn RELIANCE, NSE:RELIANCE, NIFTY or BSE:SENSEX into (label, instrument_token)."""
    text = name.strip().upper()
    text = INDEX_ALIASES.get(text.replace(" ", ""), INDEX_ALIASES.get(text, text))
    exchange, _, symbol = text.partition(":") if ":" in text else ("NSE", "", text)
    if exchange not in cache:
        cache[exchange] = kite.instruments(exchange)
    for row in cache[exchange]:
        if str(row.get("tradingsymbol") or "").upper() == symbol:
            return f"{exchange}:{symbol}", int(row["instrument_token"])
    raise SystemExit(f"{exchange}:{symbol} was not found in Zerodha's instrument list")


def fetch_closes(kite: Any, token: int, interval: str, candles_needed: int) -> list[tuple[datetime, float]]:
    """Enough history for `candles_needed` candles, fetched in chunks Zerodha accepts. Weekly is built from daily."""
    kite_interval, max_days = INTERVALS[interval]
    calendar_days = int(candles_needed / CANDLES_PER_DAY[interval] * 1.25) + 15
    end = datetime.combine(date.today(), time(15, 30))
    cursor = end - timedelta(days=calendar_days)
    rows: list[dict[str, Any]] = []
    while cursor < end:
        chunk_end = min(cursor + timedelta(days=max_days), end)
        rows.extend(kite.historical_data(token, cursor, chunk_end, kite_interval))
        cursor = chunk_end + timedelta(seconds=1)
    closes = {}
    for row in rows:
        stamp = row["date"]
        stamp = stamp.replace(tzinfo=None) if isinstance(stamp, datetime) else datetime.combine(stamp, time())
        closes[stamp] = float(row["close"])
    series = sorted(closes.items())
    return to_weekly(series) if interval == "week" else series


def to_weekly(daily: Sequence[tuple[datetime, float]]) -> list[tuple[datetime, float]]:
    """Weekly closes (the last daily close of each ISO week), stamped with the week's first trading day."""
    weeks: dict[tuple[int, int], tuple[datetime, float]] = {}
    for stamp, close in sorted(daily):
        key = stamp.isocalendar()[:2]
        first = weeks[key][0] if key in weeks else stamp
        weeks[key] = (first, close)
    return list(weeks.values())


# ------------------------------------------------------------------ command line

def _pct(value: float | None) -> str:
    return "—" if value is None else f"{value * 100:+.2f}%"


def _day(value: datetime | None, interval: str) -> str:
    if value is None:
        return "—"
    return value.strftime("%d-%m-%Y") if interval in {"day", "week"} else value.strftime("%d-%m-%Y %H:%M")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Relative Strength of stocks against a benchmark index (Zerodha data).")
    parser.add_argument("symbols", nargs="+", help="Stocks, e.g. RELIANCE TCS or BSE:500325")
    parser.add_argument("--benchmark", default=DEFAULT_BENCHMARK, help="Comparative symbol (default NIFTY = Nifty 50)")
    parser.add_argument("--period", type=int, default=DEFAULT_PERIOD, help="RS period in candles (default 123)")
    parser.add_argument("--interval", default="day", choices=sorted(INTERVALS), help="Candle size (default day)")
    parser.add_argument("--trend-range", type=int, default=DEFAULT_TREND_RANGE, help="RS trend range (default 5)")
    parser.add_argument("--rs-ma", type=int, default=DEFAULT_RS_MA_PERIOD, help="RS mean period (default 50)")
    parser.add_argument("--price-ma", type=int, default=DEFAULT_PRICE_MA_PERIOD, help="Price confirmation SMA period (default 50)")
    parser.add_argument("--rows", type=int, default=0, help="Also print the last N candles for each stock")
    args = parser.parse_args(argv)

    from kiteconnect import KiteConnect

    api_key, token = zerodha_credentials()
    kite = KiteConnect(api_key=api_key)
    kite.set_access_token(token)
    cache: dict[str, list[dict[str, Any]]] = {}
    needed = args.period + max(args.rs_ma, args.price_ma, args.trend_range) + 10

    bench_label, bench_token = resolve_instrument(kite, args.benchmark, cache)
    bench_closes = fetch_closes(kite, bench_token, args.interval, needed)
    results = []
    for symbol in args.symbols:
        try:
            label, stock_token = resolve_instrument(kite, symbol, cache)
        except SystemExit as exc:
            results.append({"symbol": symbol.upper(), "error": str(exc)})
            continue
        rows = relative_strength(fetch_closes(kite, stock_token, args.interval, needed), bench_closes,
                                 period=args.period, trend_range=args.trend_range,
                                 rs_ma_period=args.rs_ma, price_ma_period=args.price_ma)
        results.append({**summarize(label, rows, bench_label, args.period), "_rows": rows})

    print(f"\nRelative Strength RS-{args.period} vs {bench_label} · {args.interval} candles\n")
    header = f"{'Symbol':<18}{'Close':>11}{'RS':>10}  {'Status':<16}{'RS trend':<10}{'RS mean':<20}{'Price':<17}{'Reference'}"
    print(header)
    print("-" * len(header))
    ranked = sorted(results, key=lambda item: item.get("rs", -math.inf) if "error" not in item else -math.inf, reverse=True)
    for item in ranked:
        if "error" in item:
            print(f"{item['symbol']:<18}{item['error']}")
            continue
        print(f"{item['symbol']:<18}{item['close']:>11,.2f}{_pct(item['rs']):>10}  {item['status']:<16}"
              f"{item['rs_trend']:<10}{item['strength']:<20}{item['price']:<17}{_day(item['reference'], args.interval)}")

    if args.rows > 0:
        for item in ranked:
            if "error" in item:
                continue
            print(f"\n{item['symbol']} · last {args.rows} candles")
            print(f"{'Date':<18}{'Close':>11}{'Benchmark':>12}{'RS':>10}{'RS mean':>10}  {'Bubble'}")
            for row in item["_rows"][-args.rows:]:
                bubble = "bullish" if row.price_bullish else "bearish" if row.price_bearish else ""
                print(f"{_day(row.timestamp, args.interval):<18}{row.close:>11,.2f}{row.benchmark:>12,.2f}"
                      f"{_pct(row.rs):>10}{_pct(row.rs_ma):>10}  {bubble}")
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
