"""Equity strategy lab: backtest any mix of entry conditions and exits on NSE daily candles.

Used by the dashboard's Backtest page (Equity tab) through /api/equity-lab. Long only; signals on the daily
close, fills at the close (stops and targets at their price, or at the open when the day gaps past them).
Prices: Yahoo Finance daily candles (cached in data/), the same as backtest.py and the ALPHA green bot.

A request (all optional except symbols):
    {"symbols": ["RELIANCE"], "start": "2022-01-01", "end": "2026-12-08",
     "entry": [{"type": "alpha_green"}, {"type": "rsi_above", "value": 60}],
     "exit": {"emaLength": 50, "emaBuffer": 1, "stopLoss": null, "target": null, "trailing": null,
              "maxDays": null, "onEntryFail": false, "psar": false, "psarStep": 0.02, "psarMax": 0.2},
     "freshSignal": false, "capital": 100000, "costs": true, "detail": true}
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable, Sequence

from indicator.alpha import ema
from strategies.alpha import backtest as bt

Row = dict[str, Any]
WARMUP = 500                 # candles before the start date, so EMA200 / 52-week high / RS 123 are settled
MAX_SYMBOLS = 250
STT, STAMP, EXCHANGE, DP = 0.001, 0.00015, 0.0000345, 15.93   # equity delivery charges (same as the bot)


def charges(value: float, side: str) -> float:
    return value * (STT + EXCHANGE) + (value * STAMP if side == "BUY" else DP)


# ===================================================================== conditions

@dataclass(frozen=True)
class Check:
    label: str
    test: Callable[[Sequence[Row], int], bool]
    show: Callable[[Sequence[Row], int], str]
    emas: tuple[int, ...] = ()           # EMA lengths this condition draws on the chart


def _num(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _f(value: float | None, pattern: str = "{:,.2f}") -> str:
    return "n/a" if value is None else pattern.format(value)


def build_check(spec: dict) -> Check:
    """One entry condition from its JSON description."""
    kind = str(spec.get("type") or "")
    gt = bt._gt
    if kind == "alpha_green":
        def alpha_test(rows, k):
            return not [x for x in bt.alpha_red(rows[k]) if x != "VWAP"]
        return Check("ALPHA green (RS 123, VWAP ignored)", alpha_test,
                     lambda rows, k: "all green" if alpha_test(rows, k) else "red: " + ", ".join(
                         x for x in bt.alpha_red(rows[k]) if x != "VWAP"), (50,))
    if kind == "close_above_ema":
        n = int(_num(spec.get("length"), 50))
        return Check(f"Close above EMA {n}", lambda rows, k: gt(rows[k]["close"], rows[k][f"ema{n}"]),
                     lambda rows, k: f"close {_f(rows[k]['close'])} vs EMA {_f(rows[k][f'ema{n}'])}", (n,))
    if kind == "ema_above_ema":
        fast, slow = int(_num(spec.get("fast"), 20)), int(_num(spec.get("slow"), 50))
        return Check(f"EMA {fast} above EMA {slow}", lambda rows, k: gt(rows[k][f"ema{fast}"], rows[k][f"ema{slow}"]),
                     lambda rows, k: f"{_f(rows[k][f'ema{fast}'])} vs {_f(rows[k][f'ema{slow}'])}", (fast, slow))
    if kind == "rsi_above":
        x = _num(spec.get("value"), 60)
        return Check(f"RSI above {x:g}", lambda rows, k: gt(rows[k]["rsi"], x), lambda rows, k: _f(rows[k]["rsi"], "{:.1f}"))
    if kind == "adx_above":
        x = _num(spec.get("value"), 25)
        return Check(f"ADX above {x:g}", lambda rows, k: gt(rows[k]["adx"], x), lambda rows, k: _f(rows[k]["adx"], "{:.1f}"))
    if kind == "macd_positive":
        return Check("MACD above 0", lambda rows, k: gt(rows[k]["macd"], 0), lambda rows, k: _f(rows[k]["macd"]))
    if kind == "rs_positive":
        p = int(_num(spec.get("period"), 65))
        key = {21: "rs21", 51: "rs51", 65: "rs65", 123: "rs123"}.get(p, "rs65")
        return Check(f"RS {p} above 0 (beats NIFTY)", lambda rows, k: gt(rows[k][key], 0),
                     lambda rows, k: _f(rows[k][key], "{:+.2f}%"))
    if kind == "near_high":
        pct = _num(spec.get("pct"), 10)
        return Check(f"Within {pct:g}% of the 52-week high",
                     lambda rows, k: rows[k]["high52"] is not None and rows[k]["close"] >= rows[k]["high52"] * (1 - pct / 100),
                     lambda rows, k: f"{(rows[k]['close'] / rows[k]['high52'] - 1) * 100:+.1f}% from high" if rows[k]["high52"] else "n/a")
    if kind == "volume_surge":
        mult = _num(spec.get("mult"), 1.5)
        def vol_test(rows, k):
            window = [r["volume"] for r in rows[max(0, k - 20):k]]
            return len(window) == 20 and rows[k]["volume"] > mult * (sum(window) / 20)
        return Check(f"Volume above {mult:g}x its 20-day average", vol_test,
                     lambda rows, k: f"{rows[k]['volume']:,.0f}")
    if kind == "checklist8":
        return Check("Your 8-rule checklist", lambda rows, k: not bt.rule8_missing(rows[k]),
                     lambda rows, k: "all 8 met" if not bt.rule8_missing(rows[k]) else "missing: " + ", ".join(bt.rule8_missing(rows[k])),
                     (10, 20, 50))
    raise ValueError(f"Unknown condition: {kind or '(empty)'}")


# ===================================================================== Parabolic SAR

def parabolic_sar(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float],
                  start: float = 0.02, inc: float = 0.02, maximum: float = 0.2) -> list[tuple[float | None, bool | None, float | None]]:
    """TradingView's ta.sar, bar by bar: (dot, dots below price?, stop hit today).

    stop hit today = the SAR level the price fell through on the bar the dots flipped from below to above
    the price (a long position's stop for that day), else None.
    """
    n = len(highs)
    out: list[tuple[float | None, bool | None, float | None]] = [(None, None, None)] * n
    if n < 2:
        return out
    result = max_min = acceleration = 0.0
    below = False
    for i in range(1, n):
        first_trend_bar = False
        if i == 1:
            if closes[1] > closes[0]:
                below, max_min, result = True, highs[1], lows[0]
            else:
                below, max_min, result = False, lows[1], highs[0]
            first_trend_bar = True
            acceleration = start
        result = result + acceleration * (max_min - result)
        stop_hit = None
        if below:
            if result > lows[i]:                   # long stop hit: dots flip above the price
                stop_hit = result
                first_trend_bar, below = True, False
                result, max_min, acceleration = max(highs[i], max_min), lows[i], start
        elif result < highs[i]:
            first_trend_bar, below = True, True
            result, max_min, acceleration = min(lows[i], max_min), highs[i], start
        if not first_trend_bar:
            if below and highs[i] > max_min:
                max_min, acceleration = highs[i], min(acceleration + inc, maximum)
            elif not below and lows[i] < max_min:
                max_min, acceleration = lows[i], min(acceleration + inc, maximum)
        if below:
            result = min(result, lows[i - 1], lows[i - 2] if i > 1 else lows[i - 1])
        else:
            result = max(result, highs[i - 1], highs[i - 2] if i > 1 else highs[i - 1])
        out[i] = (result, below, stop_hit)
    return out


# ===================================================================== settings

@dataclass
class Exits:
    ema_length: int | None = 50
    ema_buffer: float = 0.0          # percent
    stop_loss: float | None = None   # percent below entry
    target: float | None = None      # percent above entry
    trailing: float | None = None    # percent below the highest high since entry
    max_days: int | None = None      # trading days held
    on_entry_fail: bool = False      # sell when the entry conditions stop holding
    psar: bool = False               # stop at the Parabolic SAR: sell when the price falls through the dots
    psar_step: float = 0.02          # TradingView's start and increment
    psar_max: float = 0.2


@dataclass
class Settings:
    checks: list[Check]
    exits: Exits
    start: date
    end: date
    fresh_signal: bool = False       # after an exit, wait until the entry turns off and on again
    capital: float = 100000.0
    costs: bool = True
    compound: bool = True            # each trade invests the account (capital + P&L so far), not a fixed amount

    @property
    def emas(self) -> list[int]:
        lengths = {n for c in self.checks for n in c.emas}
        if self.exits.ema_length:
            lengths.add(self.exits.ema_length)
        return sorted(lengths)


def _optional(value: Any) -> float | None:
    number = _num(value, 0.0)
    return number if number > 0 else None


def parse(payload: dict) -> Settings:
    entry = payload.get("entry") or []
    if not entry:
        raise ValueError("Choose at least one entry condition")
    exit_spec = payload.get("exit") or {}
    ema_length = int(_num(exit_spec.get("emaLength"), 0)) or None
    exits = Exits(ema_length=ema_length, ema_buffer=max(0.0, _num(exit_spec.get("emaBuffer"), 0)),
                  stop_loss=_optional(exit_spec.get("stopLoss")), target=_optional(exit_spec.get("target")),
                  trailing=_optional(exit_spec.get("trailing")),
                  max_days=int(_optional(exit_spec.get("maxDays")) or 0) or None,
                  on_entry_fail=bool(exit_spec.get("onEntryFail")), psar=bool(exit_spec.get("psar")),
                  psar_step=_num(exit_spec.get("psarStep"), 0.02), psar_max=_num(exit_spec.get("psarMax"), 0.2))
    if exits.psar and not (0 < exits.psar_step <= exits.psar_max <= 1):
        raise ValueError("Parabolic SAR: the step must be above 0 and not more than the maximum (at most 1)")
    if not any([exits.ema_length, exits.stop_loss, exits.target, exits.trailing, exits.max_days, exits.on_entry_fail, exits.psar]):
        raise ValueError("Choose at least one exit")
    start = date.fromisoformat(str(payload.get("start") or "2022-01-01"))
    end = date.fromisoformat(str(payload.get("end") or date.today().isoformat()))
    if start >= end:
        raise ValueError("The start date must be before the end date")
    for n in [n for c in [build_check(s) for s in entry] for n in c.emas] + ([ema_length] if ema_length else []):
        if not 2 <= n <= 400:
            raise ValueError("EMA lengths must be between 2 and 400")
    return Settings([build_check(s) for s in entry], exits, start, end, bool(payload.get("freshSignal")),
                    max(1000.0, _num(payload.get("capital"), 100000)), bool(payload.get("costs", True)),
                    bool(payload.get("compound", True)))


# ===================================================================== data

def symbols_from(payload: dict) -> list[str]:
    raw = payload.get("symbols") or []
    if isinstance(raw, str):
        raw = raw.replace(",", " ").split()
    names = list(dict.fromkeys(str(s).strip().upper().removesuffix(".NS") for s in raw if str(s).strip()))
    if not names:
        raise ValueError("Enter at least one NSE symbol")
    if len(names) > MAX_SYMBOLS:
        raise ValueError(f"At most {MAX_SYMBOLS} stocks at once")
    return names


def prepare(name: str, settings: Settings, bench) -> list[Row]:
    """ALPHA rows for the period plus warm-up, with every EMA length the strategy needs."""
    candles = [c for c in bt.download(name) if c.timestamp.date() <= settings.end]
    first = next((i for i, c in enumerate(candles) if c.timestamp.date() >= settings.start), len(candles))
    candles = candles[max(0, first - WARMUP):]
    if not candles or candles[-1].timestamp.date() < settings.start:
        raise ValueError("no prices in this period")
    rows = bt.analyse(candles, bench)
    closes = [r["close"] for r in rows]
    for n in settings.emas:
        if f"ema{n}" not in rows[0]:
            for row, value in zip(rows, ema(closes, n)):
                row[f"ema{n}"] = value
    if settings.exits.psar:
        add_psar(rows, settings.exits)
    return rows


def add_psar(rows: list[Row], x: Exits) -> None:
    sar = parabolic_sar([r["high"] for r in rows], [r["low"] for r in rows], [r["close"] for r in rows],
                        x.psar_step, x.psar_step, x.psar_max)
    for row, (dot, below, stop_hit) in zip(rows, sar):
        row["psar"], row["psar_below"], row["psar_stop"] = dot, below, stop_hit


# ===================================================================== engine

@dataclass
class Trade:
    entry: int
    entry_price: float
    qty: int
    exit: int | None = None
    exit_price: float | None = None
    reason: str = ""
    peak: float = 0.0
    costs: float = 0.0


def entry_ok(settings: Settings, rows: Sequence[Row], k: int) -> bool:
    return all(c.test(rows, k) for c in settings.checks)


def run(rows: Sequence[Row], settings: Settings) -> tuple[list[Trade], list[float]]:
    """Trades, and the account's P&L (rupees) at each candle from the start date."""
    start = next((i for i, r in enumerate(rows) if r["timestamp"].date() >= settings.start), len(rows))
    x = settings.exits
    trades: list[Trade] = []
    pos: Trade | None = None
    realized = 0.0
    curve: list[float] = []
    armed = True                                  # fresh-signal mode: entry must turn off before re-arming
    for k in range(start, len(rows)):
        r = rows[k]
        signal = entry_ok(settings, rows, k)
        if pos is not None:
            price, reason = None, ""
            stop = pos.entry_price * (1 - x.stop_loss / 100) if x.stop_loss else None
            trail = pos.peak * (1 - x.trailing / 100) if x.trailing else None
            sar = r.get("psar_stop") if x.psar else None     # set only on the day the price falls through the dots
            floor = max([v for v in (stop, trail, sar) if v is not None], default=None)
            target = pos.entry_price * (1 + x.target / 100) if x.target else None
            if floor is not None and r["low"] <= floor:
                price = min(floor, r["open"])
                reason = ("stop-loss" if stop is not None and floor == stop
                          else "Parabolic SAR" if sar is not None and floor == sar else "trailing stop")
            elif target is not None and r["high"] >= target:
                price, reason = max(target, r["open"]), "target"
            elif x.ema_length and r[f"ema{x.ema_length}"] is not None and \
                    r["close"] < r[f"ema{x.ema_length}"] * (1 - x.ema_buffer / 100):
                price = r["close"]
                reason = f"close {'more than ' + format(x.ema_buffer, 'g') + '% ' if x.ema_buffer else ''}below EMA {x.ema_length}"
            elif x.on_entry_fail and not signal:
                price, reason = r["close"], "entry conditions off"
            elif x.max_days and k - pos.entry >= x.max_days:
                price, reason = r["close"], f"held {x.max_days} days"
            if price is not None:
                price = round(price, 2)
                cost = charges(price * pos.qty, "SELL") if settings.costs else 0.0
                pos.exit, pos.exit_price, pos.reason = k, price, reason
                pos.costs += cost
                realized += (price - pos.entry_price) * pos.qty - cost
                trades.append(pos)
                pos = None
                armed = not settings.fresh_signal
            else:
                pos.peak = max(pos.peak, r["high"])
        if not signal:
            armed = True
        if pos is None and signal and armed and (not trades or trades[-1].exit != k):
            budget = settings.capital + realized if settings.compound else settings.capital
            qty = math.floor(budget / (r["close"] * (1 + STT + STAMP + EXCHANGE)))
            if qty >= 1:
                cost = charges(r["close"] * qty, "BUY") if settings.costs else 0.0
                realized -= cost
                pos = Trade(k, r["close"], qty, peak=r["close"], costs=cost)
                armed = False
        curve.append(realized + ((r["close"] - pos.entry_price) * pos.qty if pos else 0.0))
    if pos is not None:
        trades.append(pos)
    return trades, curve


def trade_pnl(rows: Sequence[Row], t: Trade, costs: bool) -> float:
    price = t.exit_price if t.exit is not None else rows[-1]["close"]
    extra = 0.0 if t.exit is not None or not costs else charges(price * t.qty, "SELL")
    return (price - t.entry_price) * t.qty - t.costs - extra


def summarise(name: str, rows: Sequence[Row], settings: Settings, trades: list[Trade], curve: list[float]) -> dict:
    start = len(rows) - len(curve)
    capital = settings.capital
    pnls = [trade_pnl(rows, t, settings.costs) for t in trades]
    closed = [p for t, p in zip(trades, pnls) if t.exit is not None]
    wins = [p for p in closed if p > 0]
    losses = [p for p in closed if p <= 0]
    peak, dd, dd_pct = capital, 0.0, 0.0          # deepest fall of the account from its highest value
    for v in curve:
        value = capital + v
        peak = max(peak, value)
        if value - peak < dd:
            dd = value - peak
        dd_pct = min(dd_pct, (value / peak - 1) * 100)
    streak = longest = 0
    for p in closed:
        streak = streak + 1 if p <= 0 else 0
        longest = max(longest, streak)
    first, last = rows[start], rows[-1]
    days = max(1, (last["timestamp"] - first["timestamp"]).days)
    total = curve[-1] if curve else 0.0
    held = sum((t.exit if t.exit is not None else len(rows) - 1) - t.entry for t in trades)
    open_trade = trades[-1] if trades and trades[-1].exit is None else None
    hold_pct = (last["close"] / first["close"] - 1) * 100
    k = len(rows) - 1
    return {
        "symbol": name, "from": first["timestamp"].date().isoformat(), "to": last["timestamp"].date().isoformat(),
        "candles": len(curve), "trades": len(trades), "closed": len(closed), "wins": len(wins),
        "winRate": round(len(wins) / len(closed) * 100, 1) if closed else None,
        "pnl": round(total, 2), "returnPct": round(total / capital * 100, 2),
        "cagr": round(((max(capital + total, 1) / capital) ** (365.25 / days) - 1) * 100, 2),
        "buyHoldPct": round(hold_pct, 2), "buyHoldPnl": round(capital * hold_pct / 100, 2),
        "beatBuyHold": total / capital * 100 > hold_pct,
        "profitFactor": round(sum(wins) / abs(sum(losses)), 2) if wins and losses and sum(losses) else None,
        "avgWin": round(statistics.mean(wins), 2) if wins else None,
        "avgLoss": round(statistics.mean(losses), 2) if losses else None,
        "best": round(max(pnls), 2) if pnls else None, "worst": round(min(pnls), 2) if pnls else None,
        "maxDrawdown": round(dd, 2), "maxDrawdownPct": round(dd_pct, 2),
        "exposurePct": round(held / max(1, len(curve)) * 100, 1),
        "avgDays": round(statistics.mean(((t.exit if t.exit is not None else k) - t.entry) for t in trades), 1) if trades else None,
        "losingStreak": longest, "costs": round(sum(t.costs for t in trades), 2),
        "holding": {"since": rows[open_trade.entry]["timestamp"].date().isoformat(), "entry": open_trade.entry_price,
                    "pnl": round(pnls[-1], 2), "pct": round((last["close"] / open_trade.entry_price - 1) * 100, 2)} if open_trade else None,
        "signalToday": entry_ok(settings, rows, k), "lastClose": last["close"],
    }


def detail(rows: Sequence[Row], settings: Settings, trades: list[Trade], curve: list[float]) -> dict:
    """Chart series, trade list and today's checklist for one stock."""
    start = len(rows) - len(curve)
    capital = settings.capital
    first_close = rows[start]["close"]
    series = [{"date": r["timestamp"].date().isoformat(), "open": r["open"], "high": r["high"], "low": r["low"],
               "close": r["close"], "pnl": round(curve[i - start], 2),
               "hold": round(capital * (r["close"] / first_close - 1), 2),
               **{f"ema{n}": None if r[f"ema{n}"] is None else round(r[f"ema{n}"], 2) for n in settings.emas}}
              for i, r in enumerate(rows) if i >= start]
    k = len(rows) - 1
    checklist = [{"label": c.label, "pass": c.test(rows, k), "value": c.show(rows, k)} for c in settings.checks]
    x = settings.exits
    if x.ema_length:
        level = rows[k][f"ema{x.ema_length}"]
        if level is not None:
            level *= 1 - x.ema_buffer / 100
            checklist.append({"label": f"Exit level (EMA {x.ema_length}{f' − {x.ema_buffer:g}%' if x.ema_buffer else ''})",
                              "pass": rows[k]["close"] >= level, "value": f"{level:,.2f} ({(rows[k]['close'] / level - 1) * 100:+.1f}% away)",
                              "exit": True})
    if x.psar and rows[k].get("psar") is not None:
        dot, below = rows[k]["psar"], rows[k]["psar_below"]
        checklist.append({"label": f"Parabolic SAR stop ({x.psar_step:g} / {x.psar_max:g})", "pass": bool(below),
                          "value": f"{dot:,.2f} ({(rows[k]['close'] / dot - 1) * 100:+.1f}% away)" if below
                          else f"{dot:,.2f}, dots above the price (no stop until they flip below)", "exit": True})
    trade_rows = []
    for t in trades:
        out = rows[t.exit] if t.exit is not None else rows[k]
        price = t.exit_price if t.exit is not None else out["close"]
        trade_rows.append({"entry": rows[t.entry]["timestamp"].date().isoformat(), "entryPrice": t.entry_price,
                           "exit": out["timestamp"].date().isoformat() if t.exit is not None else None,
                           "exitPrice": price, "qty": t.qty, "reason": t.reason or "open",
                           "days": (t.exit if t.exit is not None else k) - t.entry,
                           "returnPct": round((price / t.entry_price - 1) * 100, 2),
                           "pnl": round(trade_pnl(rows, t, settings.costs), 2)})
    return {"series": series, "emas": settings.emas, "trades": trade_rows, "checklist": checklist,
            "date": rows[k]["timestamp"].date().isoformat()}


def run_lab(payload: dict) -> dict:
    settings = parse(payload)
    names = symbols_from(payload)
    bench = bt.download(bt.BENCHMARK)
    results, errors = [], []
    single = len(names) == 1
    out: dict[str, Any] = {}
    for name in names:
        try:
            rows = prepare(name, settings, bench)
            trades, curve = run(rows, settings)
            if not curve:
                raise ValueError("no candles in this period")
            results.append(summarise(name, rows, settings, trades, curve))
            if single:
                out["detail"] = detail(rows, settings, trades, curve)
        except (SystemExit, Exception) as exc:  # one bad symbol must not stop a 100-stock run
            errors.append({"symbol": name, "error": str(exc) or type(exc).__name__})
    if not results:
        raise ValueError("; ".join(f"{e['symbol']}: {e['error']}" for e in errors[:5]) or "No results")
    results.sort(key=lambda r: -r["returnPct"])
    closed = sum(r["closed"] for r in results)
    out.update({
        "results": results, "errors": errors,
        "rules": {"entry": [c.label for c in settings.checks], "capital": settings.capital, "costs": settings.costs,
                  "compound": settings.compound},
        "aggregate": {
            "stocks": len(results), "trades": sum(r["trades"] for r in results),
            "winRate": round(sum(r["wins"] for r in results) / closed * 100, 1) if closed else None,
            "pnl": round(sum(r["pnl"] for r in results), 2),
            "avgReturnPct": round(statistics.mean(r["returnPct"] for r in results), 2),
            "medianReturnPct": round(statistics.median(r["returnPct"] for r in results), 2),
            "avgBuyHoldPct": round(statistics.mean(r["buyHoldPct"] for r in results), 2),
            "beatBuyHold": sum(r["beatBuyHold"] for r in results),
            "profitable": sum(r["pnl"] > 0 for r in results),
            "signalsToday": [r["symbol"] for r in results if r["signalToday"] and not r["holding"]],
            "holdingNow": [r["symbol"] for r in results if r["holding"]],
        },
    })
    return out
