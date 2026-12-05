"""Daily momentum scan of F&O stocks, the same conditions as this Chartink "futures" scan:

    latest close > 1 day ago close
    and latest close > latest sma(close, 200)
    and latest close > latest sma(close, 50)
    and latest sma(volume * close, 50)  > 20,00,00,000      (average daily turnover above ₹20 crore)
    and latest sma(volume * close, 100) > 20,00,00,000
    and ( latest avg true range(1) > 0.85 * latest avg true range(20)
          or latest avg true range(1) > 0.85 * latest avg true range(100) )
    and latest close > latest low + (latest high - latest low) * 0.4     (closed in the upper 60% of the day's range)

Two universes (segments), the same conditions:
  * fno  - every stock with futures on NFO (index futures are left out, as on Chartink's "futures" scan);
  * cash - every plain NSE equity and ETF, as Chartink's "cash" segment (no -BE/-SM/-SG... series).
Each match is also given its Relative Strength (RS-123 vs Nifty 50) from relative_strength.py.

Speed: one quote call per 500 stocks gives today's candle for the whole universe in a second, so the
two conditions that only look at today's candle (up on the day, closed in the upper part of the range)
are checked first, and daily history (one rate-limited request per stock) is fetched only for the rest.
The full conditions are then evaluated on the candles exactly as before.

Usage (from the project root, with the dashboard's Zerodha session initialized):

    python backend/indicator/fno_screener.py
    python backend/indicator/fno_screener.py --segment cash      # every NSE cash stock
    python backend/indicator/fno_screener.py --show-all          # every stock, with the conditions it failed

ATR is an EMA of the true range, as on Chartink. "avg true range(1)" is the latest true range.
"""

from __future__ import annotations

import argparse
import sys
import time as clock
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Callable, Sequence

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from indicator.relative_strength import DEFAULT_PERIOD as RS_PERIOD, relative_strength, zerodha_credentials  # noqa: E402

TURNOVER_MIN = 200_000_000          # ₹20 crore
ATR_FACTOR = 0.85
RANGE_POSITION = 0.4
HISTORY_CALENDAR_DAYS = 420         # about 285 sessions: enough for SMA 200, ATR 100 and RS-123
INDEX_FUTURES = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "SENSEX", "BANKEX"}
REQUEST_GAP_SECONDS = 0.35          # Zerodha allows about 3 historical requests a second
NIFTY_50_TOKEN = 256265
SEGMENTS = {"fno": "F&O stocks", "cash": "NSE cash stocks"}
QUOTE_BATCH = 500                   # instruments per quote request
PREFILTER_SLACK = 0.02              # the quick check is looser than the real one, so it never drops a match


@dataclass
class Candle:
    day: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float


def sma(values: Sequence[float], length: int) -> float | None:
    return sum(values[-length:]) / length if len(values) >= length else None


def ema(values: Sequence[float], length: int) -> float | None:
    """EMA as TradingView's ta.ema: seeded with the SMA of the first `length` values, alpha = 2 / (length + 1)."""
    if len(values) < length:
        return None
    alpha = 2.0 / (length + 1)
    value = sum(values[:length]) / length
    for price in values[length:]:
        value = price * alpha + value * (1 - alpha)
    return value


ZONE_SUPER_BULLISH = "Super Bullish"
ZONE_BULLISH = "Bullish"
ZONE_MILD_BULLISH = "Mild Bullish"


def zone(close: float, ema50: float | None, rs21: float | None, rs51: float | None, rs123: float | None) -> str | None:
    """Label a stock by its close against EMA 50 and its RS-21, RS-51 and RS-123 vs Nifty 50.

    Above EMA 50 and all three RS positive -> Super Bullish
    Above EMA 50 but RS-51 negative         -> Mild Bullish
    Above EMA 50 and RS-21 positive         -> Bullish
    Anything else (below EMA 50, or RS-21 negative with RS-51 positive) gets no zone.
    """
    if ema50 is None or close <= ema50:
        return None
    if all(value is not None and value > 0 for value in (rs21, rs51, rs123)):
        return ZONE_SUPER_BULLISH
    if rs51 is not None and rs51 < 0:
        return ZONE_MILD_BULLISH
    if rs21 is not None and rs21 > 0:
        return ZONE_BULLISH
    return None


def true_ranges(candles: Sequence[Candle]) -> list[float]:
    ranges = []
    for index, candle in enumerate(candles):
        if index == 0:
            ranges.append(candle.high - candle.low)
        else:
            previous = candles[index - 1].close
            ranges.append(max(candle.high - candle.low, abs(candle.high - previous), abs(candle.low - previous)))
    return ranges


def atr(candles: Sequence[Candle], length: int) -> float | None:
    """ATR as Chartink computes it: an EMA of the true range, alpha = 2 / (length + 1), seeded with the first TR.

    Checked against Chartink's own result list for this scan: the EMA version reproduced all 47 of its
    stocks, while Wilder's smoothing (TradingView's default) missed FORCEMOT and let RADICO, INDHOTEL
    and BSE through.
    """
    ranges = true_ranges(candles)
    if len(ranges) < length:
        return None
    alpha = 2.0 / (length + 1)
    value = ranges[0]
    for tr in ranges[1:]:
        value = tr * alpha + value * (1 - alpha)
    return value


def scan(candles: Sequence[Candle]) -> dict[str, Any]:
    """Evaluate every condition on the latest candle. `passed` is True only when all of them hold."""
    if len(candles) < 201:
        return {"passed": False, "failed": ["not enough history (needs 200+ sessions)"]}
    closes = [c.close for c in candles]
    turnover = [c.close * c.volume for c in candles]
    last, previous = candles[-1], candles[-2]
    values = {
        "close": last.close,
        "change_pct": (last.close / previous.close - 1) * 100,
        "volume": last.volume,
        "sma50": sma(closes, 50),
        "ema50": ema(closes, 50),
        "sma200": sma(closes, 200),
        "turnover50": sma(turnover, 50),
        "turnover100": sma(turnover, 100),
        "atr1": atr(candles, 1),
        "atr20": atr(candles, 20),
        "atr100": atr(candles, 100),
        "range_position": (last.close - last.low) / (last.high - last.low) if last.high > last.low else 0.0,
    }
    checks = {
        "close > previous close": last.close > previous.close,
        "close > SMA 200": last.close > values["sma200"],
        "close > SMA 50": last.close > values["sma50"],
        "SMA(turnover, 50) > ₹20 Cr": values["turnover50"] > TURNOVER_MIN,
        "SMA(turnover, 100) > ₹20 Cr": values["turnover100"] > TURNOVER_MIN,
        "ATR(1) > 0.85 × ATR(20) or ATR(100)": (
            values["atr1"] > ATR_FACTOR * values["atr20"] or values["atr1"] > ATR_FACTOR * values["atr100"]
        ),
        "close in upper 60% of day's range": last.close > last.low + (last.high - last.low) * RANGE_POSITION,
    }
    return {**values, "passed": all(checks.values()), "failed": [name for name, ok in checks.items() if not ok]}


# ------------------------------------------------------------------ Zerodha

def fno_names(kite: Any) -> set[str]:
    """Underlying symbols of every stock future on NFO."""
    return {
        str(row.get("name") or "").upper()
        for row in kite.instruments("NFO")
        if str(row.get("instrument_type") or "").upper() == "FUT"
    } - INDEX_FUTURES


def fno_stocks(kite: Any) -> list[tuple[str, int, str]]:
    """(symbol, NSE cash token, company name) for every stock with futures on NFO."""
    names = fno_names(kite)
    cash = {
        str(row.get("tradingsymbol") or "").upper(): (int(row["instrument_token"]), str(row.get("name") or ""))
        for row in kite.instruments("NSE")
    }
    return sorted((name, *cash[name]) for name in names if name in cash)


def cash_stocks(kite: Any) -> list[tuple[str, int, str]]:
    """(symbol, token, company name) for every plain NSE equity and ETF: Chartink's cash segment.

    Left out: indices, and every special series written with a suffix (-BE trade-to-trade, -SM/-ST
    SME, -SG/-GS/-TB government securities, -N0.. bonds, -GB gold bonds, ...).
    """
    rows = []
    for row in kite.instruments("NSE"):
        symbol = str(row.get("tradingsymbol") or "").upper()
        if (str(row.get("segment") or "").upper() != "NSE" or str(row.get("instrument_type") or "").upper() != "EQ"
                or not symbol or "-" in symbol or not row.get("instrument_token")):
            continue
        rows.append((symbol, int(row["instrument_token"]), str(row.get("name") or "")))
    return sorted(rows)


def passes_today(quote: dict[str, Any]) -> bool:
    """Quick check on today's candle from a quote: up on the day and closed in the upper part of the range.

    The quote carries the same numbers as the latest daily candle (last price = close, ohlc.close =
    previous close), so this only drops stocks the full scan would fail. It is slightly looser than
    the real conditions, and a stock with no usable quote is always kept for the full check.
    """
    ohlc = quote.get("ohlc") or {}
    price = float(quote.get("last_price") or 0)
    previous = float(ohlc.get("close") or 0)
    high, low = float(ohlc.get("high") or 0), float(ohlc.get("low") or 0)
    if price <= 0 or previous <= 0:
        return True
    if price < previous:
        return False
    if high > low and price < low + (high - low) * (RANGE_POSITION - PREFILTER_SLACK):
        return False
    return True


def todays_candidates(kite: Any, universe: Sequence[tuple[str, int, str]]) -> list[tuple[str, int, str]]:
    """The stocks of the universe whose latest quote passes `passes_today` (a few quote calls in all)."""
    quotes: dict[str, Any] = {}
    keys = [f"NSE:{symbol}" for symbol, _, _ in universe]
    for start in range(0, len(keys), QUOTE_BATCH):
        quotes.update(kite.quote(keys[start:start + QUOTE_BATCH]) or {})
        clock.sleep(0.2)
    return [item for item in universe if f"NSE:{item[0]}" not in quotes or passes_today(quotes[f"NSE:{item[0]}"])]


def daily_candles(kite: Any, token: int) -> list[Candle]:
    end = datetime.combine(date.today(), time(15, 30))
    rows = kite.historical_data(token, end - timedelta(days=HISTORY_CALENDAR_DAYS), end, "day")
    candles = []
    for row in rows:
        stamp = row["date"]
        stamp = stamp.replace(tzinfo=None) if isinstance(stamp, datetime) else datetime.combine(stamp, time())
        candles.append(Candle(stamp, float(row["open"]), float(row["high"]), float(row["low"]),
                              float(row["close"]), float(row.get("volume") or 0)))
    return candles


CONDITIONS = [
    "Close > previous close",
    "Close > SMA(close, 200)",
    "Close > SMA(close, 50)",
    "SMA(volume × close, 50) > ₹20 Cr",
    "SMA(volume × close, 100) > ₹20 Cr",
    "ATR(1) > 0.85 × ATR(20)  or  ATR(1) > 0.85 × ATR(100)",
    "Close > low + 40% of the day's range",
]


RS_PERIODS = (21, 51, RS_PERIOD)


def latest_rs(candles: Sequence[Candle], benchmark: Sequence[tuple[datetime, float]]) -> dict[int, float | None]:
    """Latest RS vs the benchmark for each period in RS_PERIODS (21, 51 and 123 sessions)."""
    closes = [(c.day, c.close) for c in candles]
    out: dict[int, float | None] = {}
    for period in RS_PERIODS:
        rows = relative_strength(closes, benchmark, period=period)
        out[period] = rows[-1].rs if rows else None
    return out


def run_scan(
    kite: Any,
    progress: Callable[..., None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    segment: str = "fno",
) -> dict[str, Any]:
    """Scan every stock of the segment ("fno" or "cash").

    `progress(done, total, phase)` is called as it goes: phase "prices" while today's quotes are
    checked, then "history" for each stock whose daily candles are fetched. `should_stop()` ends it early.
    """
    if segment not in SEGMENTS:
        raise ValueError(f"Unknown segment {segment!r}")
    universe = fno_stocks(kite) if segment == "fno" else cash_stocks(kite)
    futures = {symbol for symbol, _, _ in universe} if segment == "fno" else fno_names(kite)
    if progress:
        progress(0, len(universe), "prices")
    candidates = todays_candidates(kite, universe)
    nifty = daily_candles(kite, NIFTY_50_TOKEN)
    nifty_closes = [(c.day, c.close) for c in nifty]
    matches: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    for index, (symbol, instrument_token, company) in enumerate(candidates, 1):
        if should_stop and should_stop():
            raise RuntimeError("Scan stopped")
        try:
            candles = daily_candles(kite, instrument_token)
        except Exception as exc:  # one bad symbol must not stop the scan
            failures.append({"symbol": symbol, "failed": [f"data error: {exc}"]})
            continue
        finally:
            clock.sleep(REQUEST_GAP_SECONDS)
            if progress:
                progress(index, len(candidates), "history")
        result = scan(candles)
        if result["passed"]:
            rs = latest_rs(candles, nifty_closes)
            matches.append({
                "symbol": symbol, "name": company, **result,
                "rs": rs[RS_PERIOD], "rs51": rs[51], "rs21": rs[21],
                "zone": zone(result["close"], result["ema50"], rs[21], rs[51], rs[RS_PERIOD]),
                "fno": symbol in futures,
            })
        else:
            failures.append({"symbol": symbol, "failed": result["failed"]})
    matches.sort(key=lambda item: item["change_pct"], reverse=True)
    return {
        "segment": segment,
        "session": nifty[-1].day.date().isoformat() if nifty else None,
        "universe": len(universe),
        "checked": len(candidates),
        "conditions": CONDITIONS,
        "rsPeriod": RS_PERIOD,
        "matches": matches,
        "failures": failures,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Chartink-style momentum scan of F&O or NSE cash stocks, with RS-123.")
    parser.add_argument("--segment", choices=sorted(SEGMENTS), default="fno", help="fno (default) or cash")
    parser.add_argument("--show-all", action="store_true", help="Also list stocks that failed, with the conditions they missed")
    args = parser.parse_args(argv)

    from kiteconnect import KiteConnect

    api_key, token = zerodha_credentials()
    kite = KiteConnect(api_key=api_key)
    kite.set_access_token(token)

    def report(done: int, total: int, phase: str = "history") -> None:
        if phase == "prices":
            print(f"  checking today's prices of {total} stocks…", flush=True)
        elif done % 50 == 0 or done == total:
            print(f"  {done}/{total} scanned", flush=True)

    label = SEGMENTS[args.segment]
    print(f"Scanning {label} on daily candles…", flush=True)
    outcome = run_scan(kite, progress=report, segment=args.segment)
    matches = sorted(outcome["matches"], key=lambda item: item["rs"] if item["rs"] is not None else float("-inf"), reverse=True)
    failures = [(item["symbol"], item["failed"]) for item in outcome["failures"]]
    print(f"\n{len(matches)} of {outcome['universe']} {label} pass every condition on {outcome['session']} "
          f"({outcome['checked']} checked in full; sorted by RS-{RS_PERIOD} vs Nifty 50)\n")
    header = (f"{'#':>3}  {'Symbol':<14}{'Close':>11}{'Chg %':>8}{'SMA 50':>11}{'SMA 200':>11}"
              f"{'Turnover50 Cr':>15}{'TR/ATR20':>10}{'Range pos':>11}{'RS-123':>10}{'RS-51':>10}{'RS-21':>10}  Zone")
    print(header)
    print("-" * len(header))

    def pct(value: float | None) -> str:
        return "—" if value is None else f"{value * 100:+.2f}%"

    for rank, item in enumerate(matches, 1):
        print(f"{rank:>3}  {item['symbol']:<14}{item['close']:>11,.2f}{item['change_pct']:>+8.2f}{item['sma50']:>11,.2f}"
              f"{item['sma200']:>11,.2f}{item['turnover50'] / 1e7:>15,.1f}{item['atr1'] / item['atr20']:>10.2f}"
              f"{item['range_position'] * 100:>10.0f}%{pct(item['rs']):>10}{pct(item['rs51']):>10}{pct(item['rs21']):>10}"
              f"  {item['zone'] or '—'}")
    if args.show_all:
        print("\nFailed:")
        for symbol, failed in failures:
            print(f"  {symbol:<14}{'; '.join(failed)}")
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
