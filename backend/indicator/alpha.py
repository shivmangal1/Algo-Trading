"""ALPHA indicator: a port of the TradingView Pine Script v5 "ALPHA" indicator.

Everything in the original is reproduced:
  1. GMMA EMAs (EMA20 / EMA50 plotted)            7. Bollinger Band compression dots
  2. 52-week high / low (252 bars)                8. Pivot highs / lows (10/10)
  3. SMA200 + session VWAP                        9. Consolidation background (<5% range)
  4. Buy/Sell: EMA3 x EMA15 filtered by SMA200   10. Dashboard table (MACD, RSI, ADX, RS, EMA %)
  5. Relative-strength background vs NIFTY       11. Morning / evening star
  6. Parabolic SAR                               12. High-volume momentum bars
  + Higher-high / lower-low 3-bar highlighting, and the bar colours they give.

The maths follow Pine's built-ins: EMA and RMA seeded with an SMA, population stdev for the
Bollinger Bands, Wilder smoothing for RSI/ATR/ADX, and Pine's exact ta.sar algorithm. Values line
up with TradingView once enough history is loaded (EMA200 needs several hundred candles to settle).

Plain Python, no pandas: a missing value is None, as `na` is in Pine.

Usage (from the project root, with the dashboard's Zerodha session initialized):

    python backend/indicator/alpha.py RELIANCE
    python backend/indicator/alpha.py TCS --interval week
    python backend/indicator/alpha.py INFY --interval 60minute --candles 1500
    python backend/indicator/alpha.py SBIN --rows 10 --save-csv sbin_alpha.csv

As a library:

    from indicator.alpha import Candle, compute_alpha, dashboard
    rows = compute_alpha(candles, benchmark_closes)   # one dict per candle, oldest first
    table = dashboard(rows)                           # the 6-row table for the last candle
"""

from __future__ import annotations

import argparse
import csv
import math
import statistics
import sys
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Callable, Sequence

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from indicator.relative_strength import (  # noqa: E402  (needs BACKEND_DIR on the path)
    CANDLES_PER_DAY, DEFAULT_BENCHMARK, INTERVALS, resolve_instrument, zerodha_credentials,
)

Series = list  # list[float | None]: one value per candle, None where Pine would give na

EMA_LENGTHS = (3, 5, 8, 9, 10, 12, 15, 20, 21, 35, 40, 45, 50, 60, 100, 200)


# =====================================================================
# Inputs (mirror the Pine `input.*` calls)
# =====================================================================
@dataclass
class AlphaParams:
    show_gmma: bool = True
    atr_mult: float = 2.0            # declared in the Pine script but unused there too
    bb_len: int = 20
    bb_mult: float = 2.0
    pivot_len: int = 10
    con_len: int = 20
    con_threshold: float = 0.05
    momentum_bars: int = 3
    vol_multiplier: float = 1.5


@dataclass
class Candle:
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


# =====================================================================
# Pine-compatible primitives
# =====================================================================
def _ok(*values: Any) -> bool:
    return all(v is not None for v in values)


def _gt(a: float | None, b: float | None) -> bool:
    return _ok(a, b) and a > b


def _lt(a: float | None, b: float | None) -> bool:
    return _ok(a, b) and a < b


def _div(a: float | None, b: float | None) -> float | None:
    return a / b if _ok(a, b) and b != 0 else None


def _at(values: Sequence[Any], index: int, default: Any = None) -> Any:
    """values[index], or `default` before the first candle (Pine's x[n] on early bars)."""
    return values[index] if index >= 0 else default


def seeded_ma(src: Sequence[float | None], length: int, alpha: float) -> Series:
    """Pine-style recursive MA: first value = SMA(length), then alpha*src + (1-alpha)*prev."""
    out: Series = []
    prev: float | None = None
    for index, value in enumerate(src):
        if prev is None:
            if index >= length - 1:
                window = src[index - length + 1: index + 1]
                if _ok(*window):
                    prev = sum(window) / length
        elif value is not None:
            prev = alpha * value + (1 - alpha) * prev
        out.append(prev)
    return out


def ema(src: Sequence[float | None], length: int) -> Series:
    return seeded_ma(src, length, 2.0 / (length + 1))


def rma(src: Sequence[float | None], length: int) -> Series:
    return seeded_ma(src, length, 1.0 / length)


def rolling(src: Sequence[float | None], length: int, fn: Callable[[list[float]], float]) -> Series:
    """fn over each full window of `length` values; None while the window is short or has a gap."""
    out: Series = []
    for index in range(len(src)):
        window = list(src[index - length + 1: index + 1]) if index >= length - 1 else []
        out.append(fn(window) if window and _ok(*window) else None)
    return out


def sma(src: Sequence[float | None], length: int) -> Series:
    return rolling(src, length, lambda w: sum(w) / len(w))


def stdev(src: Sequence[float | None], length: int) -> Series:
    """Population standard deviation, as Pine's ta.stdev."""
    return rolling(src, length, statistics.pstdev)


def true_range(high: Sequence[float], low: Sequence[float], close: Sequence[float], handle_na: bool) -> Series:
    out: Series = []
    for index in range(len(close)):
        if index == 0:
            out.append(high[0] - low[0] if handle_na else None)
            continue
        prev = close[index - 1]
        out.append(max(high[index] - low[index], abs(high[index] - prev), abs(low[index] - prev)))
    return out


def atr(high, low, close, length: int = 14) -> Series:
    return rma(true_range(high, low, close, handle_na=True), length)


def rsi(src: Sequence[float], length: int = 14) -> Series:
    change = [None] + [src[i] - src[i - 1] for i in range(1, len(src))]
    up = rma([None if c is None else max(c, 0.0) for c in change], length)
    down = rma([None if c is None else max(-c, 0.0) for c in change], length)
    out: Series = []
    for u, d in zip(up, down):
        if not _ok(u, d):
            out.append(None)
        elif u == 0:
            out.append(0.0)
        elif d == 0:
            out.append(100.0)
        else:
            out.append(100 - 100 / (1 + u / d))
    return out


def macd(src: Sequence[float], fast: int = 12, slow: int = 26, signal: int = 9) -> tuple[Series, Series, Series]:
    line = [a - b if _ok(a, b) else None for a, b in zip(ema(src, fast), ema(src, slow))]
    sig = ema(line, signal)
    hist = [a - b if _ok(a, b) else None for a, b in zip(line, sig)]
    return line, sig, hist


def _ffill(values: Series) -> Series:
    out: Series = []
    last = None
    for value in values:
        last = value if value is not None else last
        out.append(last)
    return out


def dmi(high, low, close, di_len: int = 14, adx_len: int = 14) -> tuple[Series, Series, Series]:
    plus_dm: Series = [None]
    minus_dm: Series = [None]
    for i in range(1, len(close)):
        up, down = high[i] - high[i - 1], -(low[i] - low[i - 1])
        plus_dm.append(up if up > down and up > 0 else 0.0)
        minus_dm.append(down if down > up and down > 0 else 0.0)
    trur = rma(true_range(high, low, close, handle_na=False), di_len)
    plus = _ffill([None if x is None else 100 * x for x in (_div(a, b) for a, b in zip(rma(plus_dm, di_len), trur))])
    minus = _ffill([None if x is None else 100 * x for x in (_div(a, b) for a, b in zip(rma(minus_dm, di_len), trur))])
    spread = [abs(p - m) / ((p + m) or 1.0) if _ok(p, m) else None for p, m in zip(plus, minus)]
    adx = [None if x is None else 100 * x for x in rma(spread, adx_len)]
    return plus, minus, adx


def crossover(a: Series, b: Series) -> list[bool]:
    return [i > 0 and _gt(a[i], b[i]) and _ok(a[i - 1], b[i - 1]) and a[i - 1] <= b[i - 1] for i in range(len(a))]


def crossunder(a: Series, b: Series) -> list[bool]:
    return [i > 0 and _lt(a[i], b[i]) and _ok(a[i - 1], b[i - 1]) and a[i - 1] >= b[i - 1] for i in range(len(a))]


def is_intraday(stamps: Sequence[datetime]) -> bool:
    if len(stamps) < 2:
        return False
    gaps = [(stamps[i] - stamps[i - 1]).total_seconds() for i in range(1, len(stamps))]
    return statistics.median(gaps) < 86400


def vwap(stamps: Sequence[datetime], src: Sequence[float], volume: Sequence[float]) -> Series:
    """ta.vwap anchored to the session: resets each day intraday; equals src on daily and longer candles."""
    intraday = is_intraday(stamps)
    out: Series = []
    key, pv, vv = None, 0.0, 0.0
    for index, (stamp, price, vol) in enumerate(zip(stamps, src, volume)):
        this_key = stamp.date() if intraday else index
        if this_key != key:
            key, pv, vv = this_key, 0.0, 0.0
        pv += price * vol
        vv += vol
        out.append(pv / vv if vv else price)
    return out


def pivots(src: Sequence[float], left: int, right: int, high: bool) -> Series:
    """Confirmed pivot value placed AT the pivot candle (Pine plots it with offset=-len)."""
    out: Series = [None] * len(src)
    for i in range(left, len(src) - right):
        value, before, after = src[i], src[i - left:i], src[i + 1:i + right + 1]
        if high and value > max(before) and value >= max(after):
            out[i] = value
        elif not high and value < min(before) and value <= min(after):
            out[i] = value
    return out


def parabolic_sar(high, low, close, start: float = 0.02, inc: float = 0.02, maximum: float = 0.2) -> Series:
    """Exact port of Pine's ta.sar reference implementation."""
    n = len(close)
    out: Series = [None] * n
    result = max_min = accel = 0.0
    is_below = False
    for i in range(1, n):
        first = False
        if i == 1:
            if close[1] > close[0]:
                is_below, max_min, result = True, high[1], low[0]
            else:
                is_below, max_min, result = False, low[1], high[0]
            first, accel = True, start
        result = result + accel * (max_min - result)
        if is_below:
            if result > low[i]:
                first, is_below = True, False
                result = max(high[i], max_min)
                max_min, accel = low[i], start
        else:
            if result < high[i]:
                first, is_below = True, True
                result = min(low[i], max_min)
                max_min, accel = high[i], start
        if not first:
            if is_below and high[i] > max_min:
                max_min, accel = high[i], min(accel + inc, maximum)
            elif not is_below and low[i] < max_min:
                max_min, accel = low[i], min(accel + inc, maximum)
        if is_below:
            result = min(result, low[i - 1])
            if i > 1:
                result = min(result, low[i - 2])
        else:
            result = max(result, high[i - 1])
            if i > 1:
                result = max(result, high[i - 2])
        out[i] = result
    return out


def align_benchmark(stamps: Sequence[datetime], benchmark: Sequence[tuple[datetime, float]] | None) -> Series:
    """The latest benchmark close at or before each candle, like request.security (None before the first)."""
    if not benchmark:
        return [None] * len(stamps)
    bench = sorted(benchmark)
    out: Series = []
    pointer = -1
    for stamp in stamps:
        while pointer + 1 < len(bench) and bench[pointer + 1][0] <= stamp:
            pointer += 1
        out.append(float(bench[pointer][1]) if pointer >= 0 else None)
    return out


# =====================================================================
# The ALPHA indicator
# =====================================================================
def compute_alpha(
    candles: Sequence[Candle],
    benchmark: Sequence[tuple[datetime, float]] | None = None,
    params: AlphaParams | None = None,
) -> list[dict[str, Any]]:
    """Every ALPHA value for every candle. `candles` oldest first; `benchmark` is (timestamp, close) pairs.

    Returns one dict per candle: timestamp, open, high, low, close, volume, then the indicator columns.
    """
    p = params or AlphaParams()
    candles = sorted(candles, key=lambda c: c.timestamp)
    n = len(candles)
    t = [c.timestamp for c in candles]
    o = [float(c.open) for c in candles]
    h = [float(c.high) for c in candles]
    l = [float(c.low) for c in candles]
    c = [float(c.close) for c in candles]
    v = [float(c.volume or 0.0) for c in candles]
    r: dict[str, list[Any]] = {}

    # 1. GMMA + table EMAs
    for length in EMA_LENGTHS:
        r[f"ema{length}"] = ema(c, length)

    # 2. 52-week high / low
    r["high52"] = rolling(h, 252, max)
    r["low52"] = rolling(l, 252, min)

    # 3. SMA200 + VWAP of hlc3
    r["sma200"] = sma(c, 200)
    r["vwap"] = vwap(t, [(a + b + d) / 3 for a, b, d in zip(h, l, c)], v)

    # 4. Buy / sell signals: EMA3 crosses EMA15, on the side of SMA200
    r["atr"] = atr(h, l, c, 14)
    up_cross, down_cross = crossover(r["ema3"], r["ema15"]), crossunder(r["ema3"], r["ema15"])
    r["long"] = [up_cross[i] and _gt(c[i], r["sma200"][i]) for i in range(n)]
    r["short"] = [down_cross[i] and _lt(c[i], r["sma200"][i]) for i in range(n)]

    # 5. Relative strength vs the benchmark
    bench = align_benchmark(t, benchmark)
    r["benchmark"] = bench
    r["rs"] = [_div(c[i], bench[i]) for i in range(n)]
    r["rs_ema"] = ema(r["rs"], 50)
    r["rs_bull"] = [_gt(a, b) for a, b in zip(r["rs"], r["rs_ema"])]

    # 6. Parabolic SAR
    r["psar"] = parabolic_sar(h, l, c, 0.02, 0.02, 0.2)

    # 7. Bollinger compression: band width below its own 50-candle average
    basis, dev = sma(c, p.bb_len), stdev(c, p.bb_len)
    r["bb_width"] = [_div(2 * p.bb_mult * d, b) if _ok(d) else None for b, d in zip(basis, dev)]
    bbw_avg = sma(r["bb_width"], 50)
    r["bb_compressed"] = [_lt(a, b) for a, b in zip(r["bb_width"], bbw_avg)]

    # 8. Pivots
    r["pivot_high"] = pivots(h, p.pivot_len, p.pivot_len, high=True)
    r["pivot_low"] = pivots(l, p.pivot_len, p.pivot_len, high=False)

    # 9. Consolidation: the last con_len candles span less than con_threshold of the close
    top, bottom = rolling(h, p.con_len, max), rolling(l, p.con_len, min)
    r["con_range"] = [_div(a - b, c[i]) if _ok(a, b) else None for i, (a, b) in enumerate(zip(top, bottom))]
    r["consolidating"] = [_lt(x, p.con_threshold) for x in r["con_range"]]

    # 10. Table indicators
    r["macd"], r["macd_signal"], r["macd_hist"] = macd(c, 12, 26, 9)
    r["rsi"] = rsi(c, 14)
    r["di_plus"], r["di_minus"], r["adx"] = dmi(h, l, c, 14, 14)

    def calc_rs(length: int) -> Series:
        out: Series = []
        for i in range(n):
            if i < length or not _ok(bench[i], bench[i - length]) or not c[i - length] or not bench[i - length]:
                out.append(None)
                continue
            out.append(((c[i] / c[i - length]) / (bench[i] / bench[i - length]) - 1) * 100)
        return out

    r["rs123"], r["rs65"], r["rs21"] = calc_rs(123), calc_rs(65), calc_rs(21)
    for length in (9, 21, 50, 100, 200):
        line = r[f"ema{length}"]
        r[f"pct{length}"] = [None if x is None else _div(c[i] - x, x) * 100 if x else None for i, x in enumerate(line)]
    vw = r["vwap"]
    r["vwap_pct"] = [0.0] + [(vw[i] - vw[i - 1]) / vw[i - 1] * 100 if vw[i - 1] else 0.0 for i in range(1, n)]

    # Higher-high / lower-low 3-candle runs
    hh, ll = [False] * n, [False] * n
    for i in range(2, n):
        hh[i] = (h[i] > h[i - 1] > h[i - 2] and c[i] > c[i - 1] > c[i - 2]
                 and c[i] > o[i] and c[i - 1] > o[i - 1] and c[i - 2] > o[i - 2]
                 and l[i] > o[i - 1] and l[i - 1] > o[i - 2] and (o[i] + l[i]) < (o[i] + c[i]))
        ll[i] = (l[i] < l[i - 1] < l[i - 2] and c[i] < c[i - 1] < c[i - 2]
                 and c[i] < o[i] and c[i - 1] < o[i - 1] and c[i - 2] < o[i - 2]
                 and h[i] < o[i - 1] and h[i - 1] < o[i - 2])
    r["higher_high"], r["lower_low"] = hh, ll

    # 11. Morning / evening star
    body = [abs(a - b) for a, b in zip(c, o)]
    avg_body = sma(body, 14)
    ms, es = [False] * n, [False] * n
    for i in range(2, n):
        first_big = _gt(body[i - 2], avg_body[i - 2])
        middle_small = _ok(avg_body[i - 1]) and body[i - 1] < avg_body[i - 1] * 0.5
        last_big = _gt(body[i], avg_body[i])
        midpoint = (o[i - 2] + c[i - 2]) / 2
        ms[i] = c[i - 2] < o[i - 2] and first_big and middle_small and c[i] > o[i] and last_big and c[i] > midpoint
        es[i] = c[i - 2] > o[i - 2] and first_big and middle_small and c[i] < o[i] and last_big and c[i] < midpoint
    r["morning_star"], r["evening_star"] = ms, es

    # 12. High-volume momentum: momentum_bars candles the same colour, on volume above vol_multiplier x average
    vol_avg = sma(v, 20)
    k = p.momentum_bars
    r["hv_momentum_up"], r["hv_momentum_down"] = [False] * n, [False] * n
    for i in range(k - 1, n):
        high_volume = _ok(vol_avg[i]) and v[i] > vol_avg[i] * p.vol_multiplier
        window = range(i - k + 1, i + 1)
        r["hv_momentum_up"][i] = high_volume and all(c[j] > o[j] for j in window)
        r["hv_momentum_down"][i] = high_volume and all(c[j] < o[j] for j in window)

    # Bar colour: later barcolor() calls override earlier ones, exactly like Pine
    def last3(flags: list[bool]) -> list[bool]:
        return [flags[i] or _at(flags, i - 1, False) or _at(flags, i - 2, False) for i in range(n)]

    colors: list[str | None] = [None] * n
    for flags, color in ((last3(hh), "yellow"), (last3(ll), "black"), (last3(ms), "darkgreen"),
                         (last3(es), "darkred"), (r["hv_momentum_up"], "aqua"), (r["hv_momentum_down"], "orange")):
        for i in range(n):
            if flags[i]:
                colors[i] = color
    r["bar_color"] = colors

    rows: list[dict[str, Any]] = []
    for i in range(n):
        row: dict[str, Any] = {"timestamp": t[i], "open": o[i], "high": h[i], "low": l[i], "close": c[i], "volume": v[i]}
        row.update({name: values[i] for name, values in r.items()})
        rows.append(row)
    return rows


# =====================================================================
# Dashboard table (section 10)
# =====================================================================
def _signed(value: float | None) -> str:
    return "—" if value is None else f"{value:+.2f}%"


def dashboard(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """The 6-row table the indicator shows on the last candle. signal_bull / pct_bull are the cell colours."""
    if not rows:
        return []
    z = rows[-1]

    def num(value: float | None, fmt: str) -> str:
        return "—" if value is None else format(value, fmt)

    hist, rsi_val, adx_val = z["macd_hist"], z["rsi"], z["adx"]
    di_bull = _ok(z["di_plus"], z["di_minus"]) and z["di_plus"] > z["di_minus"]
    table = [
        ("MACD Hist", f"{'Buy' if _ok(hist) and hist >= 0 else 'Sell'}({num(hist, '.2f')})",
         _ok(hist) and hist >= 0, "EMA9", z["ema9"], z["pct9"]),
        ("RSI (14)", f"{'Buy' if _gt(rsi_val, 50) else 'Sell'}({num(rsi_val, '.0f')})",
         _gt(rsi_val, 50), "EMA21", z["ema21"], z["pct21"]),
        ("ADX (14)", f"{'Buy+' if di_bull else 'Sell-'} (ST)({num(adx_val, '.0f')})",
         di_bull, "EMA50", z["ema50"], z["pct50"]),
        ("RS 123", _signed(z["rs123"]), _gt(z["rs123"], 0), "EMA100", z["ema100"], z["pct100"]),
        ("RS 65", _signed(z["rs65"]), _gt(z["rs65"], 0), "EMA200", z["ema200"], z["pct200"]),
        ("RS 21", _signed(z["rs21"]), _gt(z["rs21"], 0), "VWAP", z["vwap"], z["vwap_pct"]),
    ]
    return [{
        "indicator": name, "signal": signal, "signal_bull": bool(bull),
        "ema_label": label, "ema_value": None if value is None else round(value, 1),
        "pct_change": "—" if pct is None else f"{pct:.2f}%", "pct_bull": _ok(pct) and pct >= 0,
    } for name, signal, bull, label, value, pct in table]


EVENTS = {
    "Buy signal": "long", "Sell signal": "short",
    "Morning star": "morning_star", "Evening star": "evening_star",
    "HV momentum up": "hv_momentum_up", "HV momentum down": "hv_momentum_down",
    "Higher-high pattern": "higher_high", "Lower-low pattern": "lower_low",
}


def recent_events(rows: Sequence[dict[str, Any]], last: int = 20) -> dict[str, list[datetime]]:
    """Signal and pattern candles among the last `last` candles, by event name."""
    window = rows[-last:]
    found = {label: [row["timestamp"] for row in window if row[key]] for label, key in EVENTS.items()}
    return {label: stamps for label, stamps in found.items() if stamps}


def current_state(rows: Sequence[dict[str, Any]]) -> dict[str, str]:
    z = rows[-1]
    psar = z["psar"]
    return {
        "RS vs benchmark": "—" if z["rs"] is None else "strong" if z["rs_bull"] else "weak",
        "BB compression": "yes" if z["bb_compressed"] else "no",
        "Consolidating (<5% range)": "yes" if z["consolidating"] else "no",
        "PSAR": "—" if psar is None else "below price (bullish)" if psar < z["close"] else "above price (bearish)",
    }


# =====================================================================
# Zerodha data
# =====================================================================
def to_weekly(daily: Sequence[Candle]) -> list[Candle]:
    """Weekly candles from daily ones (ISO weeks), stamped with the week's first trading day."""
    weeks: dict[tuple[int, int], Candle] = {}
    for day in sorted(daily, key=lambda x: x.timestamp):
        key = tuple(day.timestamp.isocalendar()[:2])
        week = weeks.get(key)
        if week is None:
            weeks[key] = Candle(day.timestamp, day.open, day.high, day.low, day.close, day.volume)
        else:
            week.high, week.low = max(week.high, day.high), min(week.low, day.low)
            week.close, week.volume = day.close, week.volume + day.volume
    return list(weeks.values())


def fetch_candles(kite: Any, token: int, interval: str, candles_needed: int) -> list[Candle]:
    """OHLCV history for about `candles_needed` candles, in chunks Zerodha accepts. Weekly is built from daily."""
    kite_interval, max_days = INTERVALS[interval]
    calendar_days = int(candles_needed / CANDLES_PER_DAY[interval] * 1.25) + 15
    end = datetime.combine(date.today(), time(15, 30))
    cursor = end - timedelta(days=calendar_days)
    by_time: dict[datetime, Candle] = {}
    while cursor < end:
        chunk_end = min(cursor + timedelta(days=max_days), end)
        for row in kite.historical_data(token, cursor, chunk_end, kite_interval):
            stamp = row["date"]
            stamp = stamp.replace(tzinfo=None) if isinstance(stamp, datetime) else datetime.combine(stamp, time())
            by_time[stamp] = Candle(stamp, float(row["open"]), float(row["high"]), float(row["low"]),
                                    float(row["close"]), float(row.get("volume") or 0))
        cursor = chunk_end + timedelta(seconds=1)
    candles = [by_time[stamp] for stamp in sorted(by_time)]
    return to_weekly(candles) if interval == "week" else candles


# =====================================================================
# Command line
# =====================================================================
def _stamp(value: datetime, intraday: bool) -> str:
    return value.strftime("%d-%m-%Y %H:%M" if intraday else "%d-%m-%Y")


def print_dashboard(table: Sequence[dict[str, Any]]) -> None:
    color = sys.stdout.isatty()
    green, red, reset = ("\033[42;97m", "\033[41;97m", "\033[0m") if color else ("", "", "")
    widths = (11, 20, 9, 11, 9)
    print("  ".join(h.ljust(w) for h, w in zip(("Indicators", "Buy/Sell", "EMA Label", "EMA Value", "%Change"), widths)))
    print("-" * (sum(widths) + 8))
    for row in table:
        signal = (green if row["signal_bull"] else red) + row["signal"].ljust(widths[1]) + reset
        pct = (green if row["pct_bull"] else red) + row["pct_change"].ljust(widths[4]) + reset
        value = "—" if row["ema_value"] is None else f"{row['ema_value']:,.1f}"
        print(f"{row['indicator']:<{widths[0]}}  {signal}  {row['ema_label']:<{widths[2]}}  {value:<{widths[3]}}  {pct}")


def load_csv(path: str) -> list[Candle]:
    """Candles from a CSV with date (or datetime/timestamp), open, high, low, close and optional volume columns."""
    candles: list[Candle] = []
    with open(path, newline="", encoding="utf-8-sig") as handle:
        for raw in csv.DictReader(handle):
            row = {k.strip().lower(): (v or "").strip() for k, v in raw.items() if k}
            stamp = row.get("date") or row.get("datetime") or row.get("timestamp")
            if not stamp or not row.get("close"):
                continue
            parsed = datetime.fromisoformat(stamp.replace("Z", "+00:00")).replace(tzinfo=None)
            candles.append(Candle(parsed, float(row["open"]), float(row["high"]), float(row["low"]),
                                  float(row["close"]), float(row.get("volume") or 0)))
    return sorted(candles, key=lambda x: x.timestamp)


def save_csv(rows: Sequence[dict[str, Any]], path: str) -> None:
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            writer.writerow({k: "" if v is None else v for k, v in row.items()})


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ALPHA indicator on Zerodha data (port of the TradingView Pine Script).")
    parser.add_argument("symbol", nargs="?", help="Stock or index, e.g. RELIANCE, NSE:TCS, NIFTY")
    parser.add_argument("--csv", help="Read the stock's candles from this CSV instead of Zerodha")
    parser.add_argument("--bench-csv", help="Benchmark candles CSV for RS (with --csv)")
    parser.add_argument("--benchmark", default=DEFAULT_BENCHMARK, help="Benchmark for RS (default NIFTY = Nifty 50)")
    parser.add_argument("--interval", default="day", choices=sorted(INTERVALS), help="Candle size (default day)")
    parser.add_argument("--candles", type=int, default=800,
                        help="Candles of history to load (default 800; 52-week needs 252, EMA200 settles after ~600)")
    parser.add_argument("--rows", type=int, default=0, help="Also print the last N candles")
    parser.add_argument("--save-csv", help="Write every computed column to this CSV")
    args = parser.parse_args(argv)
    if not args.symbol and not args.csv:
        parser.error("give a symbol, or --csv FILE")

    bench: list[tuple[datetime, float]] | None
    if args.csv:
        candles, label = load_csv(args.csv), args.symbol or Path(args.csv).stem
        bench = [(x.timestamp, x.close) for x in load_csv(args.bench_csv)] if args.bench_csv else None
        bench_label = Path(args.bench_csv).stem if args.bench_csv else "no benchmark"
        args.interval = "minute" if is_intraday([x.timestamp for x in candles]) else "day"
    else:
        from kiteconnect import KiteConnect
        from kiteconnect.exceptions import PermissionException

        api_key, token = zerodha_credentials()
        kite = KiteConnect(api_key=api_key)
        kite.set_access_token(token)
        cache: dict[str, list[dict[str, Any]]] = {}
        label, stock_token = resolve_instrument(kite, args.symbol, cache)
        bench_label, bench_token = resolve_instrument(kite, args.benchmark, cache)
        try:
            candles = fetch_candles(kite, stock_token, args.interval, args.candles)
            bench = [(x.timestamp, x.close) for x in fetch_candles(kite, bench_token, args.interval, args.candles)]
        except PermissionException:
            print("Zerodha refused historical candles for this app (its Kite Connect plan has no historical-data "
                  "access). Use --csv with exported candles instead.")
            return 1
    if not candles:
        print(f"No candles returned for {label}")
        return 1

    rows = compute_alpha(candles, bench)
    intraday = is_intraday([row["timestamp"] for row in rows])
    last = rows[-1]
    print(f"\nALPHA | {label} vs {bench_label} | {args.interval} | {len(rows)} candles | "
          f"last {_stamp(last['timestamp'], intraday)} close {last['close']:,.2f}\n")
    print_dashboard(dashboard(rows))

    print("\nEvents in the last 20 candles:")
    events = recent_events(rows, 20)
    for name, stamps in events.items():
        print(f"  {name:<20} {', '.join(_stamp(s, intraday) for s in stamps)}")
    if not events:
        print("  none")

    print("\nCurrent state:")
    for name, value in current_state(rows).items():
        print(f"  {name:<26} {value}")

    if args.rows > 0:
        print(f"\nLast {args.rows} candles")
        print(f"{'Date':<18}{'Close':>11}{'EMA3':>11}{'EMA15':>11}{'SMA200':>11}{'PSAR':>11}  Signal / colour")
        for row in rows[-args.rows:]:
            mark = "BUY" if row["long"] else "SELL" if row["short"] else ""
            cells = "".join("{:>11}".format("—" if row[k] is None else f"{row[k]:,.2f}")
                            for k in ("close", "ema3", "ema15", "sma200", "psar"))
            print(f"{_stamp(row['timestamp'], intraday):<18}{cells}  {' '.join(x for x in (mark, row['bar_color'] or '') if x)}")

    if args.save_csv:
        save_csv(rows, args.save_csv)
        print(f"\nSaved all columns to {args.save_csv}")
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
