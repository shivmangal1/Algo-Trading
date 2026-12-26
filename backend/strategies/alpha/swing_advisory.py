"""The Advisory page's Daily and Weekly tabs.

DAILY: ALPHA green on every F&O stock and the latest Cash scanner result. Stocks without F&O have no options, so for them only the buy side is checked (buy shares).

    BUY CALL   the ALPHA green buy rule (backtest.buy_signal): every ALPHA box green except RS 123 and VWAP (EMA200
               skipped for new listings), RSI above 60, close above EMA 50
    BUY PUT    the exact mirror: every one of those boxes red, RSI below 40, close below EMA 50
               (the ALPHA green backtests only ever bought stocks: the put side has not been tested)

ADVISED when every condition of a side passes, WATCH when at most two fail. Exit level: 1% beyond EMA 50, as in the
strategy. One scan covers both timeframes, because weekly candles are built from the same daily history.

WEEKLY: the user's own list (26 Dec 2026): the stocks of the latest Cash scan whose weekly close is 0 to 8% above the weekly
EMA 50. See near_ema50(). Buy ideas only. A close above EMA 50 also means that EMA 50 is rising this week.

WEEKLY, ALPHA green list ("green"): the ALPHA green buy rule on weekly candles, on every F&O and Cash scan stock, to buy shares.
This is the "ALPHA green weekly" of portfolio_compare.py, which tested F&O stocks only, bought at the week's last close and took
the highest daily RS 65 first, so the list is in that order.

The candle still forming is included, at the current price, as in the Scanner page's Alpha tab.
Run from the dashboard (scanner segment "swing"), which saves the result in cache/swing_scanner.json.
"""

from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta
from typing import Any, Callable, Sequence

from indicator.alpha import Candle, dashboard, to_weekly
from strategies.alpha import backtest as bt
from strategies.alpha import paper_bot as pb
from strategies.alpha import scanner as alpha_scanner
from strategies.alpha.scanner import _quotes

RSI_CALL, RSI_PUT = 60, 40
WATCH_MISSES = 2
MIN_CANDLES = 70                     # RS 65 needs 66 candles
OPTION_MIN_DAYS = 14                 # swing trades: skip an expiry closer than this
MARKET_CLOSE = time(15, 30)
CHART_CANDLES = 120
NEAR_PCT = 8                         # weekly list: the close is 0 to this % above EMA 50
HIGH_VOLUME = 1.2                    # x the average of the previous VOLUME_WEEKS weeks
VOLUME_WEEKS = 5
WEEKLY_CONDITIONS = [
    "Stocks: the latest Cash scanner result (Scanner page, Cash tab), with its conditions unchanged",
    f"Weekly close 0 to {NEAR_PCT}% above the weekly EMA 50; the closest first. A close above EMA 50 also means it is rising",
    f"High volume (a filter, not a condition): at least {HIGH_VOLUME}x the average of the previous {VOLUME_WEEKS} weeks. During "
    "the week it counts only what has traded so far",
    "The ALPHA score is shown for information only",
    "Exit level: a weekly close more than 1% below EMA 50",
    f"Option: ATM call, the first expiry at least {OPTION_MIN_DAYS} days away; the premium is the best ask",
]
GREEN_CONDITIONS = [
    "ALPHA green, the same buy rules as on the Daily tab, on weekly candles. Buy shares only: no puts, and options were not tested",
    "Stocks: every F&O stock plus the latest Cash scanner result. The backtest covered F&O stocks only",
    "1 MACD histogram 0 or higher",
    "2 RSI (14) above 60",
    "3 ADX box: DI+ above DI-",
    "4-5 RS 65 and RS 21 against NIFTY above 0 (65 and 21 weeks)",
    "6-10 Close above EMA 9, 21, 50, 100 and 200. EMA 200 is skipped while a new listing has none",
    "RS 123 and VWAP are shown but ignored, as in ALPHA green",
    "ADVISED: every condition passes. WATCH: one or two fail",
    "Order: advised first, then the highest daily RS 65, the order in which the backtest bought",
    "Buy only at the close of the week's last trading day: until then a signal can still disappear",
    "Exit: a weekly close more than 1% below the weekly EMA 50",
]
CONDITIONS = [
    "ALPHA green, the same buy rules as the ALPHA green paper bot, on daily candles",
    "Stocks: every F&O stock plus the latest Cash scanner result. A stock without F&O has no options, so only the "
    "call rules are checked and it is shown as Buy SHARES",
    "1 MACD histogram 0 or higher for a call, below 0 for a put",
    "2 RSI (14) above 60 for a call, below 40 for a put",
    "3 ADX box: DI+ above DI- for a call, DI- above DI+ for a put",
    "4-5 RS 65 and RS 21 against NIFTY above 0 for a call, below 0 for a put",
    "6-10 Close above EMA 9, 21, 50, 100 and 200 for a call, below them for a put. EMA 200 is skipped while a new "
    "listing has none",
    "RS 123 and VWAP are shown but ignored, as in ALPHA green",
    "ADVISED: every condition passes. WATCH: one or two fail",
    "Since: the candle from which every condition has passed without a break; freshest first",
    "Exit level: a close more than 1% below EMA 50 for a call (above it for a put)",
    f"Option: ATM, the first expiry at least {OPTION_MIN_DAYS} days away; the premium is the best ask",
    "The candle still forming counts at the current price, so a signal can change until the day closes",
    "The put side mirrors the rules and has not been backtested; the calls' rules were tested on stocks, not options",
]


def _checks(row: bt.Row, up: bool) -> list[tuple[str, bool]]:
    def beyond(a: float | None, b: float | None) -> bool:
        return a is not None and b is not None and (a > b if up else a < b)

    sign = ">" if up else "<"
    hist = row["macd_hist"]
    level = RSI_CALL if up else RSI_PUT
    checks = [
        (f"MACD Hist {bt._fmt(hist)} {'≥' if up else '<'} 0", hist is not None and (hist >= 0 if up else hist < 0)),
        (f"RSI {bt._fmt(row['rsi'], '{:.1f}')} {sign} {level}", beyond(row["rsi"], level)),
        (f"DI+ {bt._fmt(row['di_plus'], '{:.1f}')} {sign} DI- {bt._fmt(row['di_minus'], '{:.1f}')} "
         f"(ADX {bt._fmt(row['adx'], '{:.0f}')})", beyond(row["di_plus"], row["di_minus"])),
        *((f"RS {n} {bt._fmt(row[f'rs{n}'], '{:+.2f}%')} {sign} 0", beyond(row[f"rs{n}"], 0)) for n in (65, 21)),
    ]
    for n in (9, 21, 50, 100, 200):
        line = row[f"ema{n}"]
        if n == 200 and line is None:
            continue
        # the ALPHA boxes count a close exactly on the line as green; EMA 50 must be strictly beaten
        on_line = up and n != 50 and line is not None and row["close"] == line
        checks.append((f"Close {row['close']:,.2f} {sign} EMA{n} {bt._fmt(line, '{:,.2f}')}",
                       on_line or beyond(row["close"], line)))
    return checks


def _side(row: bt.Row, up: bool) -> dict[str, Any]:
    checks = _checks(row, up)
    score = sum(ok for _, ok in checks)
    misses = len(checks) - score
    status = "ADVISED" if misses == 0 else "WATCH" if misses <= WATCH_MISSES else ""
    ema50 = row["ema50"]
    exit_level = ema50 * (1 - bt.EXIT_BUFFER if up else 1 + bt.EXIT_BUFFER) if ema50 else None
    return {"checks": [[text, bool(ok)] for text, ok in checks], "score": score, "out_of": len(checks),
            "status": status, "exit_level": round(exit_level, 2) if exit_level else None}


def near_ema50(rows: Sequence[bt.Row]) -> dict[str, Any] | None:
    """The last weekly close's distance from EMA 50 and the week's volume, or None when it is not 0 to NEAR_PCT % above."""
    last = rows[-1]
    if not last["ema50"]:
        return None
    gap = round((last["close"] / last["ema50"] - 1) * 100, 2)
    if not 0 <= gap <= NEAR_PCT:
        return None
    before = rows[-1 - VOLUME_WEEKS:-1]
    average = sum(r["volume"] for r in before) / len(before) if before else 0
    ratio = last["volume"] / average if average else 0.0
    return {"gap_pct": gap, "ema50": round(last["ema50"], 2), "vol_ratio": round(ratio, 2),
            "high_volume": ratio >= HIGH_VOLUME}


def evaluate(rows: Sequence[bt.Row], buy_only: bool = False) -> dict[str, Any]:
    """Both sides on the last candle, and since when the better one has passed every condition. `buy_only`: a stock
    without options, where only the CALL side (buying the shares) can be traded."""
    last = rows[-1]
    sides = {"CALL": _side(last, True)}
    if not buy_only:
        sides["PUT"] = _side(last, False)
    side = max(sides, key=lambda s: sides[s]["score"] / sides[s]["out_of"])
    since = None
    for row in reversed(rows):
        if _side(row, side == "CALL")["status"] != "ADVISED":
            break
        since = row["timestamp"].date().isoformat()

    def number(key: str) -> float | None:
        return round(last[key], 2) if last[key] is not None else None

    return {"side": side, "sides": sides, "since": since, "fresh": since == last["timestamp"].date().isoformat(),
            "close": round(last["close"], 2), "rsi": number("rsi"), "rs65": number("rs65"), "rs21": number("rs21"),
            "ignored": [f"RS 123 {bt._fmt(last['rs123'], '{:+.2f}%')}", f"VWAP {bt._fmt(last['vwap_pct'], '{:+.2f}%')}"]}


def weekly(daily: Sequence[Candle]) -> list[Candle]:
    """Weekly candles stamped with the week's Monday, so a stock and NIFTY line up even when one of them has no
    candle for the week's first day."""
    return [Candle(c.timestamp - timedelta(days=c.timestamp.weekday()), c.open, c.high, c.low, c.close, c.volume)
            for c in to_weekly(daily)]


def is_forming(day: date, now: datetime, timeframe: str) -> bool:
    """Whether the candle holding the session `day` can still change."""
    if timeframe == "daily":
        return day == now.date() and now.time() < MARKET_CLOSE
    friday = day + timedelta(days=4 - day.weekday())
    return now < datetime.combine(friday, MARKET_CLOSE)


def cash_session() -> str | None:
    """The trading day of the latest Cash scan, or None when there is none."""
    try:
        return json.loads(alpha_scanner.CASH_SCANNER.read_text(encoding="utf-8")).get("session")
    except (OSError, ValueError):
        return None


def add_options(kite: Any, wanted: Sequence[tuple[dict[str, Any], str, str, float]], day: date) -> None:
    """Put the ATM option and its price in each (target dict, symbol, "CE" or "PE", stock price)."""
    chains: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in kite.instruments("NFO"):
        if row.get("instrument_type") in ("CE", "PE") and row.get("expiry") and (row["expiry"] - day).days >= OPTION_MIN_DAYS:
            chains.setdefault((str(row["name"]).upper(), row["instrument_type"]), []).append(row)
    picked = []
    for target, symbol, kind, price in wanted:
        chain = chains.get((symbol, kind))
        if chain:
            picked.append((target, min(chain, key=lambda r: (r["expiry"], abs(float(r["strike"]) - price)))))
    quotes = _quotes(kite, sorted({f"NFO:{c['tradingsymbol']}" for _, c in picked})) if picked else {}
    for target, contract in picked:
        quote = quotes.get(f"NFO:{contract['tradingsymbol']}") or {}
        ask = next((float(x["price"]) for x in (quote.get("depth") or {}).get("sell", []) if x.get("price")), None)
        premium = ask or float(quote.get("last_price") or 0) or None
        lot = int(float(contract.get("lot_size") or 0))
        target["option"] = {"symbol": contract["tradingsymbol"], "strike": float(contract["strike"]),
                            "expiry": str(contract["expiry"]), "lot": lot, "premium": premium,
                            "cost": round(premium * lot, 0) if premium and lot else None}


def daily_series(name: str, quote: dict, day: date, recorded: dict[str, list[Candle]]) -> list[Candle]:
    """Every completed daily candle before `day`, plus the day's own at the current price."""
    candle = pb.today_candle(quote, day)
    if candle is None:
        return []
    return [c for c in pb.merge(bt.download(name), recorded.get(name)) if c.timestamp.date() < day] + [candle]


FRAMES: dict[str, Callable[[list[Candle]], list[Candle]]] = {
    "daily": lambda candles: candles[-pb.HISTORY_CANDLES:], "weekly": weekly}


def chart(kite: Any, symbol: str, timeframe: str, now: datetime | None = None) -> dict[str, Any]:
    """The last CHART_CANDLES candles with the ALPHA lines and table, from the same data as the scan."""
    now = now or datetime.now()
    key = f"NSE:{symbol}"
    quotes = _quotes(kite, [pb.NIFTY_KEY, key])
    day = pb.session_day(quotes) or now.date()
    recorded = pb.load_recorded(pb.OUT_DIR / "candles.csv")
    build = FRAMES[timeframe]
    candles = build(daily_series(symbol, quotes.get(key, {}), day, recorded))
    if not candles:
        raise ValueError(f"No price for {symbol}")
    rows = bt.analyse(candles, build(daily_series(bt.BENCHMARK, quotes.get(pb.NIFTY_KEY, {}), day, recorded)))
    out = []
    for i in range(max(0, len(rows) - CHART_CANDLES), len(rows)):
        row, before = rows[i], rows[i - 1] if i else None
        known = before is not None and row["ema50"] is not None and before["ema50"] is not None
        out.append({"date": row["timestamp"].date().isoformat(),
                    **{k: None if row[k] is None else round(row[k], 2)
                       for k in ("open", "high", "low", "close", "volume", "ema21", "ema50", "sma200", "psar")},
                    "ema50_up": row["ema50"] >= before["ema50"] if known else None,
                    "strong": row["rs_bull"] if row["rs_ema"] is not None else None,
                    "buy": row["long"], "sell": row["short"]})
    return {"symbol": symbol, "timeframe": timeframe, "forming": is_forming(day, now, timeframe), "candles": out,
            "table": dashboard(rows)}


def run_swing_scan(kite: Any, progress: Callable[..., None] | None = None,
                   should_stop: Callable[[], bool] | None = None, now: datetime | None = None) -> dict[str, Any]:
    from indicator.fno_screener import fno_stocks

    now = now or datetime.now()
    fno = {symbol: name for symbol, _token, name in fno_stocks(kite)}
    cash = alpha_scanner._cash_scanner()
    names = {**cash, **fno}
    if progress:
        progress(0, len(names), "prices")
    quotes = _quotes(kite, [pb.NIFTY_KEY] + [f"NSE:{n}" for n in names])
    day = pb.session_day(quotes) or now.date()
    recorded = pb.load_recorded(pb.OUT_DIR / "candles.csv")

    bench = daily_series(bt.BENCHMARK, quotes.get(pb.NIFTY_KEY, {}), day, recorded)
    if not bench:
        raise RuntimeError("No NIFTY price from Zerodha")
    frames = FRAMES
    benches = {timeframe: build(bench) for timeframe, build in frames.items()}
    results: dict[str, list[dict[str, Any]]] = {timeframe: [] for timeframe in frames}
    checked = dict.fromkeys(frames, 0)
    green: list[dict[str, Any]] = []
    green_checked = 0
    failed = []
    for index, (symbol, name) in enumerate(names.items(), 1):
        if should_stop and should_stop():
            raise RuntimeError("Scan stopped")
        if progress:
            progress(index, len(names), "history")
        try:
            daily = daily_series(symbol, quotes.get(f"NSE:{symbol}", {}), day, recorded)
        except (SystemExit, Exception):              # not on Yahoo, or the download failed
            daily = []
        if not daily:
            failed.append(symbol)
            continue
        rs65_daily = None
        for timeframe, build in frames.items():
            candles = build(daily)
            if len(candles) < MIN_CANDLES:
                continue
            rows = bt.analyse(candles, benches[timeframe])
            result = evaluate(rows, buy_only=timeframe == "weekly" or symbol not in fno)
            before = candles[-2].close
            about = {"symbol": symbol, "name": name or symbol, "fno": symbol in fno,
                     "change_pct": round((candles[-1].close / before - 1) * 100, 2) if before else 0.0}
            if timeframe == "daily":
                rs65_daily = result["rs65"]
            else:
                green_checked += 1
                if result["sides"]["CALL"]["status"]:
                    green.append({**about, **result, "rs65_daily": rs65_daily})
                if symbol not in cash:
                    continue
            checked[timeframe] += 1
            if timeframe == "weekly":
                near = near_ema50(rows)
                if near is None:
                    continue
                result.update(near)
            elif not result["sides"][result["side"]]["status"]:
                continue
            results[timeframe].append({**about, **result})

    wanted = [(r, r["symbol"], "CE" if r["side"] == "CALL" else "PE", r["close"])
              for r in results["daily"] if r["sides"][r["side"]]["status"] == "ADVISED"]
    wanted += [(r, r["symbol"], "CE", r["close"]) for r in results["weekly"]]
    try:
        add_options(kite, wanted, now.date())
    except Exception as exc:                         # contracts are a nice-to-have
        print(f"[swing advisory] options skipped: {exc}", flush=True)
    out: dict[str, Any] = {}
    for timeframe, rows in results.items():
        # advised first, the freshest signal on top, then the most conditions, then the strongest against NIFTY
        rows.sort(key=lambda r: abs(r["rs65"] or 0), reverse=True)
        rows.sort(key=lambda r: r["sides"][r["side"]]["score"] / r["sides"][r["side"]]["out_of"], reverse=True)
        rows.sort(key=lambda r: r["since"] or "", reverse=True)
        if timeframe == "weekly":
            rows.sort(key=lambda r: r["gap_pct"])            # the closest to EMA 50 first
        out[timeframe] = {"candle": benches[timeframe][-1].timestamp.date().isoformat(),
                          "forming": is_forming(day, now, timeframe), "checked": checked[timeframe], "matches": rows}
    green.sort(key=lambda r: (r["sides"]["CALL"]["status"] != "ADVISED", -(r["rs65_daily"] or 0)))
    out["weekly"].update(green=green, greenChecked=green_checked)
    return {"segment": "swing", "session": day.isoformat(), "universe": len(names),
            "cashOnly": len(names) - len(fno), "cashSession": cash_session() if cash else None, "failed": failed,
            "conditions": CONDITIONS, "weeklyConditions": WEEKLY_CONDITIONS,
            "greenConditions": GREEN_CONDITIONS, "timeframes": out,
            "matches": [],                           # the scanner routes expect the key; the lists are in timeframes
            "scannedAt": now.isoformat(timespec="seconds")}
