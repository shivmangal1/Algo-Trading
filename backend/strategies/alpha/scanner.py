"""ALPHA scanner tab: where the "ALPHA green" strategy stands today on F&O stocks and the Cash scanner list.

For every stock the strategy's rules (backtest.SYSTEMS "green": buy on ALPHA green + RSI > 60, sell on a close more
than 1% below EMA 50) are run over its daily history, ending with today's candle from Zerodha quotes, so its state
on the last candle is exact:
    BUY   the strategy buys on today's candle
    SELL  the strategy sells on today's candle
    HOLD  the strategy is in a trade and the close is still above the exit level
Stocks in none of these states are left out.

Daily history: Yahoo Finance (cached), plus the candles the ALPHA green paper bot recorded for days Yahoo lacks.
Run from the dashboard's Scanner page (segment "alpha"), which saves the result in cache/alpha_scanner.json.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable

from strategies.alpha import backtest as bt
from strategies.alpha import paper_bot as pb

GREEN = next(s for s in bt.SYSTEMS if s.key == "green")
CASH_SCANNER = pb.ROOT_DIR / "cache" / "cash_scanner.json"
WARMUP = 252                  # candles before the strategy starts trading (indicators settle)
SIGNAL_ORDER = {"BUY": 0, "SELL": 1, "HOLD": 2}
CONDITIONS = [
    "Strategy: ALPHA green, the same rules as the ALPHA green paper bot and the strategy lab",
    "BUY: every ALPHA box green except RS 123 and VWAP (EMA200 skipped for new listings), RSI above 60, close above EMA 50",
    "SELL: a daily close more than 1% below EMA 50",
    "HOLD: bought earlier, the close is still above the exit level",
    "Stocks: every F&O stock plus the latest Cash scanner result; today's candle from Zerodha prices",
]


def _cash_scanner() -> dict[str, str]:
    """Symbol -> company name from the last Cash scan."""
    try:
        data = json.loads(Path(CASH_SCANNER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(m["symbol"]).upper(): str(m.get("name") or "") for m in data.get("matches", []) if m.get("symbol")}


def _quotes(kite: Any, keys: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for start in range(0, len(keys), 450):
        out.update(kite.quote(keys[start:start + 450]) or {})
    return {k: {**v, "last_trade_time": str(v.get("last_trade_time") or "")} for k, v in out.items()}


def classify(rows: list[bt.Row]) -> dict[str, Any] | None:
    """The strategy's state on the last candle, or None when it is not buying, holding or selling."""
    if len(rows) <= WARMUP + 1:
        return None
    trades = bt.run_system(rows, WARMUP, GREEN)
    last = len(rows) - 1
    trade = trades[-1] if trades else None
    if trade is None:
        return None
    if trade.exit == last:
        signal = "SELL"
    elif trade.exit is None:
        signal = "BUY" if trade.entry == last else "HOLD"
    else:
        return None
    row = rows[-1]
    exit_level = row["ema50"] * (1 - bt.EXIT_BUFFER) if row["ema50"] else None
    entry = rows[trade.entry]
    return {
        "signal": signal,
        "since": entry["timestamp"].date().isoformat(),
        "entry": round(entry["close"], 2),
        "trade_pct": round((row["close"] / entry["close"] - 1) * 100, 2),
        "exit_level": round(exit_level, 2) if exit_level else None,
        "exit_gap_pct": round((row["close"] / exit_level - 1) * 100, 2) if exit_level else None,
        "rsi": round(row["rsi"], 1) if row["rsi"] is not None else None,
        "rs65": round(row["rs65"], 2) if row["rs65"] is not None else None,
        "rs21": round(row["rs21"], 2) if row["rs21"] is not None else None,
        "red": [x for x in bt.alpha_red(row) if x != "VWAP"],
    }


def run_alpha_scan(kite: Any, progress: Callable[..., None] | None = None,
                   should_stop: Callable[[], bool] | None = None) -> dict[str, Any]:
    from indicator.fno_screener import fno_stocks

    cash = _cash_scanner()
    fno = {symbol: name for symbol, _token, name in fno_stocks(kite)}
    held = pb.State.load(pb.OUT_DIR / "state.json").held()
    names = sorted(set(fno) | set(cash) | set(held))
    if progress:
        progress(0, len(names), "prices")
    quotes = _quotes(kite, [pb.NIFTY_KEY] + [f"NSE:{n}" for n in names])
    day = pb.session_day(quotes) or date.today()
    recorded = pb.load_recorded(pb.OUT_DIR / "candles.csv")
    bench = pb.with_today(pb.merge(bt.download(bt.BENCHMARK), recorded.get(pb.BENCH_NAME)),
                          pb.today_candle(quotes.get(pb.NIFTY_KEY, {}), day), day)

    matches, checked = [], 0
    for index, name in enumerate(names, 1):
        if should_stop and should_stop():
            raise RuntimeError("Scan stopped")
        if progress:
            progress(index, len(names), "history")
        candle = pb.today_candle(quotes.get(f"NSE:{name}", {}), day)
        if candle is None:
            continue
        try:
            history = pb.merge(bt.download(name), recorded.get(name))
        except (SystemExit, Exception):  # not on Yahoo
            continue
        series = pb.with_today(history, candle, day)
        if len(series) < WARMUP + 2:
            continue
        checked += 1
        rows = bt.analyse(series, bench)
        state = classify(rows)
        if state is None:
            continue
        prev = rows[-2]["close"]
        quote = quotes[f"NSE:{name}"]
        matches.append({
            "symbol": name, "name": fno.get(name) or cash.get(name) or name,
            "close": candle.close, "change_pct": round((candle.close / prev - 1) * 100, 2) if prev else 0.0,
            "volume": float(quote.get("volume") or 0), "fno": name in fno, "held_by_bot": name in held,
            **state,
        })
    matches.sort(key=lambda m: (SIGNAL_ORDER[m["signal"]], -(m["rs65"] or 0)))
    return {"segment": "alpha", "session": day.isoformat(), "universe": len(names), "checked": checked,
            "conditions": CONDITIONS, "rsPeriod": 65, "matches": matches,
            "counts": {s: sum(1 for m in matches if m["signal"] == s) for s in SIGNAL_ORDER},
            "scannedAt": datetime.now().isoformat(timespec="seconds")}
