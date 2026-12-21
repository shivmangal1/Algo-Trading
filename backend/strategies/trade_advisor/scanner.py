"""Intraday Advisory scanner: option-buying ideas on NIFTY and every F&O stock, from 15-minute candles.

Only COMPLETED 15-minute candles are used (the one still forming is ignored). For each instrument moving today,
the conditions below are checked on the last completed candle, separately for each side:

    BUY CALL (bullish)                              BUY PUT (bearish)
    1 RSI (14) above 50                             RSI (14) below 50
    2 ADX (14): DI+ above DI-, ADX 25 or more       DI- above DI+, ADX 25 or more
    3 Close > EMA 21 > EMA 50                       Close < EMA 21 < EMA 50
    4 EMA 21 and EMA 50 both rising                 both falling (vs 3 candles ago)
      (1-4 = a strong trend: the user's ALPHA boxes plus "price > 20 EMA > 50 EMA, both rising, ADX above 25")
    5 Close above today's VWAP                      Close below today's VWAP
    6 Close above the opening 15-min candle's high  Close below the opening candle's low (opening-range breakout)
    7 Stronger than NIFTY today                     Weaker than NIFTY today
    8 Volume of the candle 1.5x its 20-candle avg   the same
    9 Futures OI: LONG BUILDUP (price up, OI up)    SHORT BUILDUP (price down, OI up)
      Short covering (price up, OI down) and long unwinding (price down, OI down) pass neither side: wait.
      OI = all listed futures of the name added together (the monthly rollover does not distort it), today's
      change against the previous session's close; under 0.5% either way is flat.
For NIFTY (no volume) conditions 5 and 8 do not apply; its score is out of 7.

Advice: ADVISED when every condition of a side passes; WATCH when the four ALPHA boxes (1-4) pass and at most two
others fail. Entry = the candle's close; stop = the signal candle's low (high for a put), at least 0.3% away;
target = 2x the risk. Contract: the ATM option of the nearest expiry, priced from Zerodha.

These are RULE-BASED IDEAS, not a tested strategy: the rules have not been backtested on option prices.
"""

from __future__ import annotations

import json
import time as clock
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Callable

from indicator.alpha import Candle, compute_alpha

INTERVAL = "15minute"
HISTORY_DAYS = 12                    # ~ 250 candles: enough for EMA50 / ADX to settle
MIN_MOVE_PCT = 0.5                   # stocks moving less than this today are skipped (cheap pre-filter on quotes)
ENTRY_FROM, ENTRY_UNTIL = time(9, 30), time(14, 30)
NIFTY = ("NIFTY", 256265, "NSE:NIFTY 50")
MIN_STOP_PCT = 0.3
ADX_MIN = 25                         # strong trend (the user's note, 17 Dec 2026)
EMA_SLOPE_CANDLES = 3                # "rising": the EMA is higher than 3 candles (45 minutes) ago
REWARD = 2.0

CONDITIONS = [
    "Candles: 15-minute, the last COMPLETED candle; stocks moving 0.5% or more today, plus NIFTY",
    "1 RSI (14) above 50 for a call, below 50 for a put",
    "2 ADX (14): DI+ above DI- for a call (DI- above DI+ for a put), ADX 25 or more",
    "3 Close > EMA 21 > EMA 50 for a call (close < EMA 21 < EMA 50 for a put)",
    "4 EMA 21 and EMA 50 both rising for a call (both falling for a put), against 3 candles ago",
    "5 Close above today's VWAP (below for a put); not for NIFTY",
    "6 Opening-range breakout: close above the 9:15 candle's high (below its low for a put)",
    "7 Stronger than NIFTY today (weaker for a put); for NIFTY: up on the day (down for a put)",
    "8 Volume of the candle at least 1.5x the average of the previous 20 candles; not for NIFTY",
    "9 Futures OI today: LONG BUILDUP (price up + OI up) for a call, SHORT BUILDUP (price down + OI up) for a put. "
    "Short covering (price up, OI down) or long unwinding (price down, OI down): wait. OI of all expiries added "
    "together; a change under 0.5% is flat",
    "ADVISED: every condition passes (9 of 9; NIFTY 7 of 7). WATCH: 1-4 pass and at most 2 others fail",
    "Since: the candle from which every condition has passed without a break today; freshest first (a late entry "
    "after a long run is riskier)",
    "Entry: the candle's close. Stop: the candle's low (high for a put), at least 0.3% away. Target: 2x the risk",
    "Rule-based ideas, not a backtested strategy",
]


def _throttle(state: dict[str, float]) -> None:
    """Zerodha allows 3 historical-data requests a second."""
    wait = state.get("last", 0.0) + 0.35 - clock.monotonic()
    if wait > 0:
        clock.sleep(wait)
    state["last"] = clock.monotonic()


def completed_candles(kite: Any, token: int, now: datetime, pace: dict[str, float]) -> list[Candle]:
    _throttle(pace)
    rows = kite.historical_data(token, now - timedelta(days=HISTORY_DAYS), now, INTERVAL)
    out = []
    for row in rows:
        stamp = row["date"].replace(tzinfo=None) if isinstance(row["date"], datetime) else row["date"]
        if stamp + timedelta(minutes=15) > now:          # still forming
            continue
        out.append(Candle(stamp, float(row["open"]), float(row["high"]), float(row["low"]), float(row["close"]),
                          float(row.get("volume") or 0)))
    return out


def _today(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    day = rows[-1]["timestamp"].date()
    return [r for r in rows if r["timestamp"].date() == day]


OI_FLAT_PCT = 0.5          # an OI change smaller than this (either way) is "flat": no buildup


def buildup(price_change: float, oi_change: float | None) -> str | None:
    """The price + open-interest reading of the day (the user's table):
    price up + OI up = Long buildup; price up + OI down = Short covering;
    price down + OI up = Short buildup; price down + OI down = Long unwinding."""
    if oi_change is None or abs(oi_change) < OI_FLAT_PCT or price_change == 0:
        return None
    if price_change > 0:
        return "Long buildup" if oi_change > 0 else "Short covering"
    return "Short buildup" if oi_change > 0 else "Long unwinding"


BUILDUP_NOTE = {"Long buildup": "strong uptrend", "Short covering": "weak uptrend",
                "Short buildup": "strong downtrend", "Long unwinding": "weak downtrend"}


def evaluate(rows: list[dict[str, Any]], prev_close: float, nifty_change: float | None,
             is_index: bool = False, oi_change: float | None | bool = False) -> dict[str, Any]:
    """Both sides' conditions on the last completed candle. `rows` from compute_alpha, oldest first.
    `oi_change`: today's futures OI change in % (None = no OI data: the condition fails); False = no OI condition."""
    last = rows[-1]
    today = _today(rows)
    first = today[0]
    close = last["close"]
    change = (close / prev_close - 1) * 100 if prev_close else 0.0
    rsi, dip, dim, adx = last.get("rsi"), last.get("di_plus"), last.get("di_minus"), last.get("adx")
    e21, e50, vwap = last.get("ema21"), last.get("ema50"), last.get("vwap")
    back = rows[-1 - EMA_SLOPE_CANDLES] if len(rows) > EMA_SLOPE_CANDLES else rows[0]
    e21_was, e50_was = back.get("ema21"), back.get("ema50")
    previous = [r["volume"] for r in rows[-21:-1]]
    avg_vol = sum(previous) / len(previous) if previous else 0.0
    vol_ratio = last["volume"] / avg_vol if avg_vol else None
    relative = change - nifty_change if (nifty_change is not None and not is_index) else change

    def fmt(x: float | None, digits: int = 2) -> str:
        return "—" if x is None else f"{x:,.{digits}f}"

    sides = {}
    for side, up in (("CALL", True), ("PUT", False)):
        def above(a: float | None, b: float | None) -> bool:
            return a is not None and b is not None and (a > b if up else a < b)
        sign = ">" if up else "<"
        checks = [
            (f"RSI {fmt(rsi, 1)} {sign} 50", above(rsi, 50)),
            (f"DI+ {fmt(dip, 1)} / DI- {fmt(dim, 1)}, ADX {fmt(adx, 1)} (25+)",
             above(dip, dim) and adx is not None and adx >= ADX_MIN),
            (f"Close {fmt(close)} {sign} EMA21 {fmt(e21)} {sign} EMA50 {fmt(e50)}", above(close, e21) and above(e21, e50)),
            (f"EMA21 and EMA50 both {'rising' if up else 'falling'} (vs {EMA_SLOPE_CANDLES} candles ago)",
             above(e21, e21_was) and above(e50, e50_was)),
        ]
        if not is_index:
            checks.append((f"Close {'above' if up else 'below'} VWAP {fmt(vwap)}", above(close, vwap)))
        level = first["high"] if up else first["low"]
        checks.append((f"Opening range {'high' if up else 'low'} {fmt(level)} {'broken' if above(close, level) else 'not broken'}",
                       len(today) > 1 and above(close, level)))
        if is_index:
            checks.append((f"NIFTY {change:+.2f}% today", change > 0 if up else change < 0))
        else:
            checks.append((f"{change:+.2f}% today vs NIFTY {nifty_change or 0:+.2f}% ({relative:+.2f}%)",
                           relative > 0 if up else relative < 0))
            checks.append((f"Volume {fmt(vol_ratio, 1)}x the 20-candle average", vol_ratio is not None and vol_ratio >= 1.5))
        if oi_change is not False:
            reading = buildup(change, oi_change)
            want = "Long buildup" if up else "Short buildup"
            text = ("OI: no futures data" if oi_change is None else
                    f"OI {oi_change:+.1f}%, price {change:+.2f}%: "
                    + (f"{reading} ({BUILDUP_NOTE[reading]})" if reading else "OI flat, no buildup"))
            checks.append((text, reading == want))
        score = sum(ok for _, ok in checks)
        alpha_ok = all(ok for _, ok in checks[:4])
        status = ("ADVISED" if alpha_ok and score == len(checks)
                  else "WATCH" if alpha_ok and score >= len(checks) - 2 else "")
        risk_level = last["low"] if up else last["high"]
        risk = max(abs(close - risk_level), close * MIN_STOP_PCT / 100)
        stop = close - risk if up else close + risk
        sides[side] = {
            "checks": checks, "score": score, "out_of": len(checks), "status": status, "advised": status == "ADVISED",
            "stop": round(stop, 2), "target": round(close + REWARD * risk if up else close - REWARD * risk, 2),
            "risk_pct": round(risk / close * 100, 2),
        }
    rank = {"ADVISED": 2, "WATCH": 1, "": 0}
    best = max(("CALL", "PUT"), key=lambda s: (rank[sides[s]["status"]], sides[s]["score"]))
    reading = buildup(change, oi_change) if oi_change is not False else None
    return {
        "candle": last["timestamp"].strftime("%H:%M"), "close": round(close, 2), "change_pct": round(change, 2),
        "relative_pct": round(relative, 2), "rsi": rsi, "adx": adx, "vol_ratio": round(vol_ratio, 2) if vol_ratio else None,
        "oi_change": round(oi_change, 2) if isinstance(oi_change, float) else None, "buildup": reading,
        "side": best, "sides": sides,
    }


def setup_since(rows: list[dict[str, Any]], prev_close: float, side: str, nifty_candles: list[Candle],
                nifty_prev: float, is_index: bool, oi_change: float | None | bool = False) -> str | None:
    """The start time of the candle from which the side has passed every condition without a break, today
    ("HH:MM"), or None when the last candle does not pass them all. A late time = a fresh signal.
    The OI reading is today's latest for every candle (no intraday OI history is fetched)."""
    today = len(_today(rows))
    nifty_close = {c.timestamp: c.close for c in nifty_candles}
    since = None
    for i in range(len(rows) - 1, len(rows) - today, -1):      # newest first; the first candle cannot break out
        stamp = rows[i]["timestamp"]
        n = nifty_close.get(stamp)
        change = (n / nifty_prev - 1) * 100 if n and nifty_prev else None
        if not evaluate(rows[:i + 1], prev_close, change, is_index, oi_change)["sides"][side]["advised"]:
            break
        since = stamp.strftime("%H:%M")
    return since


def _option_chain(instruments: list[dict[str, Any]], today: date) -> dict[str, list[dict[str, Any]]]:
    """Name -> its options of the nearest expiry."""
    by_name: dict[str, list[dict[str, Any]]] = {}
    for row in instruments:
        if row.get("instrument_type") in ("CE", "PE") and row.get("expiry") and row["expiry"] >= today:
            by_name.setdefault(str(row["name"]).upper(), []).append(row)
    nearest = {}
    for name, rows in by_name.items():
        expiry = min(r["expiry"] for r in rows)
        nearest[name] = [r for r in rows if r["expiry"] == expiry]
    return nearest


def _contract(chain: list[dict[str, Any]], price: float, kind: str) -> dict[str, Any] | None:
    rows = [r for r in chain if r["instrument_type"] == kind]
    if not rows:
        return None
    return min(rows, key=lambda r: abs(float(r["strike"]) - price))


OI_CACHE = Path(__file__).resolve().parents[3] / "cache" / "advisory_oi.json"


def futures_by_name(instruments: list[dict[str, Any]], today: date) -> dict[str, list[dict[str, Any]]]:
    """Name -> every listed future of it (usually 3 months). Their OI is added together, so the monthly rollover
    (OI moving from one contract to the next) does not look like OI falling."""
    by_name: dict[str, list[dict[str, Any]]] = {}
    for row in instruments:
        if row.get("instrument_type") == "FUT" and row.get("expiry") and row["expiry"] >= today:
            by_name.setdefault(str(row["name"]).upper(), []).append(row)
    return {name: sorted(rows, key=lambda r: r["expiry"]) for name, rows in by_name.items()}


def oi_changes(kite: Any, futures: dict[str, list[dict[str, Any]]], names: list[str], day: date,
               pace: dict[str, float], cache: Path = OI_CACHE) -> dict[str, float | None]:
    """Name -> today's futures OI change in % against the previous session's close (None when unknown).
    Now: one quote call for every contract. Previous session: the cache when a scan saved that day's OI at 3:15 pm
    or later (or it came from Zerodha's daily candle), otherwise that contract's daily candle with OI from Zerodha
    (once a day per contract). Cache: {day: {contract: [oi, "HH:MM" saved or "close"]}}."""
    try:
        saved: dict[str, dict[str, list]] = json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    contracts = {r["tradingsymbol"]: r for name in names for r in futures.get(name, [])}
    # quote EVERY future (2 calls), so a scan at 3:15 pm leaves tomorrow's previous-close OI for all of them
    every = {r["tradingsymbol"] for rows in futures.values() for r in rows}
    keys = [f"NFO:{s}" for s in sorted(every | set(contracts))]
    now_oi: dict[str, float] = {}
    for start in range(0, len(keys), 450):
        for key, q in (kite.quote(keys[start:start + 450]) or {}).items():
            if q.get("oi") is not None:
                now_oi[key.split(":", 1)[1]] = float(q["oi"])
    today = day.isoformat()
    earlier = sorted(d for d in saved if d < today)
    prev_oi: dict[str, float] = {}
    def final(entry: list) -> bool:
        return entry[1] == "close" or entry[1] >= "15:15"

    for symbol, row in contracts.items():
        last_day = next((d for d in reversed(earlier) if symbol in saved[d]), None)
        found = saved[last_day][symbol][0] if last_day and final(saved[last_day][symbol]) else None
        if found is None:
            try:
                _throttle(pace)
                candles = kite.historical_data(int(row["instrument_token"]), day - timedelta(days=10),
                                               day - timedelta(days=1), "day", oi=True)
                found = float(candles[-1]["oi"]) if candles else None
            except Exception:
                found = None
            if found is not None:
                day_before = candles[-1]["date"]
                stamp = (day_before.date() if isinstance(day_before, datetime) else day_before).isoformat()
                saved.setdefault(stamp, {})[symbol] = [found, "close"]
        if found is not None:
            prev_oi[symbol] = found
    clock_now = datetime.now().strftime("%H:%M")
    saved.setdefault(today, {}).update({s: [v, clock_now] for s, v in now_oi.items()})
    keep = sorted(saved)[-6:]
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps({d: saved[d] for d in keep}), encoding="utf-8")
    out: dict[str, float | None] = {}
    for name in names:
        rows = futures.get(name, [])
        if not rows or any(r["tradingsymbol"] not in now_oi or r["tradingsymbol"] not in prev_oi for r in rows):
            out[name] = None
            continue
        now_total = sum(now_oi[r["tradingsymbol"]] for r in rows)
        prev_total = sum(prev_oi[r["tradingsymbol"]] for r in rows)
        out[name] = (now_total / prev_total - 1) * 100 if prev_total else None
    return out


def run_intraday_scan(kite: Any, progress: Callable[..., None] | None = None,
                      should_stop: Callable[[], bool] | None = None, now: datetime | None = None,
                      notify: Callable[[str], Any] | None = None) -> dict[str, Any]:
    """One scan. `notify(text)` (Telegram) gets a message for each NEW signal in the entry window and for each
    logged signal that reaches its target or stop."""
    from indicator.fno_screener import fno_stocks

    now = now or datetime.now()
    stocks = fno_stocks(kite)                                     # (symbol, token, name)
    if progress:
        progress(0, len(stocks) + 1, "prices")
    keys = [NIFTY[2]] + [f"NSE:{s}" for s, _, _ in stocks]
    quotes: dict[str, dict] = {}
    for start in range(0, len(keys), 450):
        quotes.update(kite.quote(keys[start:start + 450]) or {})

    def move(key: str) -> tuple[float, float] | None:
        q = quotes.get(key) or {}
        last, prev = float(q.get("last_price") or 0), float((q.get("ohlc") or {}).get("close") or 0)
        return (last, prev) if last and prev else None

    nifty_q = move(NIFTY[2])
    nifty_change = (nifty_q[0] / nifty_q[1] - 1) * 100 if nifty_q else None
    nifty_prev = nifty_q[1] if nifty_q else 0.0
    movers = []
    for symbol, token, name in stocks:
        m = move(f"NSE:{symbol}")
        if m and abs(m[0] / m[1] - 1) * 100 >= MIN_MOVE_PCT:
            movers.append((symbol, token, name, m[1]))
    todo = [(NIFTY[0], NIFTY[1], "Nifty 50", nifty_q[1] if nifty_q else 0.0)] + movers

    pace: dict[str, float] = {}
    try:
        instruments = kite.instruments("NFO")
    except Exception:
        instruments = []
    try:
        oi = oi_changes(kite, futures_by_name(instruments, now.date()), [t[0] for t in todo], now.date(), pace)
    except Exception:                                             # OI is one condition; the scan goes on without it
        oi = {}
    nifty_candles: list[Candle] = []
    results, failed = [], []
    today_candles: dict[str, list[Candle]] = {}
    for index, (symbol, token, name, prev_close) in enumerate(todo, 1):
        if should_stop and should_stop():
            raise RuntimeError("Scan stopped")
        if progress:
            progress(index, len(todo), "history")
        try:
            candles = completed_candles(kite, token, now, pace)
        except Exception:                                         # one failed request must not end the scan
            failed.append(symbol)
            continue
        if len(candles) < 60:
            continue
        if symbol == NIFTY[0]:
            nifty_candles = candles
        bench = [(c.timestamp, c.close) for c in nifty_candles] or None
        rows = compute_alpha(candles, bench)
        is_index = symbol == NIFTY[0]
        oi_change = oi.get(symbol)
        result = evaluate(rows, prev_close, nifty_change, is_index=is_index, oi_change=oi_change)
        result["since"] = setup_since(rows, prev_close, result["side"], nifty_candles, nifty_prev, is_index, oi_change)
        results.append({"symbol": symbol, "name": name, "index": symbol == NIFTY[0], **result})
        today_candles[symbol] = [c for c in candles if c.timestamp.date() == now.date()]

    # option contracts and premiums for the advised ones
    advised = [r for r in results if r["sides"][r["side"]]["advised"]]
    if advised:
        try:
            chains = _option_chain(instruments or kite.instruments("NFO"), now.date())
            contracts = {}
            for r in advised:
                kind = "CE" if r["side"] == "CALL" else "PE"
                c = _contract(chains.get(r["symbol"], []), r["close"], kind)
                if c:
                    contracts[r["symbol"]] = c
            option_quotes = kite.quote([f"NFO:{c['tradingsymbol']}" for c in contracts.values()]) if contracts else {}
            for r in advised:
                c = contracts.get(r["symbol"])
                if not c:
                    continue
                q = option_quotes.get(f"NFO:{c['tradingsymbol']}") or {}
                depth = q.get("depth") or {}
                ask = next((float(x["price"]) for x in depth.get("sell", []) if x.get("price")), None)
                premium = ask or float(q.get("last_price") or 0) or None
                lot = int(float(c.get("lot_size") or 0))
                r["option"] = {"symbol": c["tradingsymbol"], "strike": float(c["strike"]), "expiry": str(c["expiry"]),
                               "lot": lot, "premium": premium, "cost": round(premium * lot, 0) if premium and lot else None}
        except Exception:                                         # contracts are a nice-to-have
            pass

    scanned_at = datetime.now()
    signals, events = update_signal_log(now.date(), advised, today_candles, quotes, scanned_at)
    try:
        tokens = {NIFTY[0]: NIFTY[1], **{symbol: token for symbol, token, _ in stocks}}
        price_signals(kite, signals, tokens, instruments, now.date(), pace)
        save_signal_log(now.date(), signals)
    except Exception as exc:                                      # the rupee result must not end the scan
        print(f"[advisory] rupee results skipped: {exc}", flush=True)
    if notify:
        for kind, signal in events:
            notify(alert_text(kind, signal))
    session_open = ENTRY_FROM <= now.time() <= ENTRY_UNTIL and now.weekday() < 5
    last_candle = max((r["candle"] for r in results), default=None)
    order = {"ADVISED": 0, "WATCH": 1, "": 2}
    # advised: the freshest signal first; then the most conditions, then the strongest against NIFTY
    results.sort(key=lambda r: (order[r["sides"][r["side"]]["status"]],
                                -int((r.get("since") or "00:00").replace(":", "")),
                                -r["sides"][r["side"]]["score"], -abs(r["relative_pct"])))
    return {
        "segment": "intraday", "session": now.date().isoformat(), "candle": last_candle,
        "entryWindow": session_open, "universe": len(stocks) + 1, "checked": len(results),
        "movers": len(movers), "failed": failed, "niftyChange": round(nifty_change, 2) if nifty_change is not None else None,
        "conditions": CONDITIONS,
        "matches": [_jsonable(r) for r in results if r["sides"][r["side"]]["status"] or r["index"]],
        "advisedCount": len(advised),
        "watchCount": sum(1 for r in results if r["sides"][r["side"]]["status"] == "WATCH"),
        "signals": signals,
        "scannedAt": scanned_at.isoformat(timespec="seconds"),
    }


# ===================================================================== today's signal log

SIGNAL_DIR = Path(__file__).resolve().parents[3] / "cache" / "advisory_signals"


def _close_time(candle_start: str) -> str:
    """"10:45" (the candle's start) -> "11:00", when it closed and the signal could be acted on."""
    stamp = datetime.strptime(candle_start, "%H:%M") + timedelta(minutes=15)
    return stamp.strftime("%H:%M")


def track(signal: dict[str, Any], candles: list[Candle]) -> None:
    """Follow a logged signal on the candles after it: the first touch of its stop or target, else open.
    A candle that touches both counts as the stop (the worse case)."""
    if signal.get("result") in ("TARGET", "STOP"):
        return
    up = signal["side"] == "CALL"
    after = [c for c in candles if c.timestamp.strftime("%H:%M") > signal["candle"]]
    for c in after:
        stop_hit = c.low <= signal["stop"] if up else c.high >= signal["stop"]
        target_hit = c.high >= signal["target"] if up else c.low <= signal["target"]
        if stop_hit or target_hit:
            signal["result"] = "STOP" if stop_hit else "TARGET"
            signal["result_at"] = _close_time(c.timestamp.strftime("%H:%M"))
            signal["last"] = signal["stop"] if stop_hit else signal["target"]
            break
    else:
        signal["result"] = "OPEN"
        if after:
            signal["last"] = after[-1].close
    move = (signal["last"] - signal["entry"]) / signal["entry"] * 100
    signal["move_pct"] = round(move if up else -move, 2)
    signal["r"] = round((signal["last"] - signal["entry"]) / (signal["entry"] - signal["stop"]), 2)


def update_signal_log(day: date, advised: list[dict[str, Any]], today_candles: dict[str, list[Candle]],
                      quotes: dict[str, dict], scanned_at: datetime, folder: Path | None = None) -> list[dict[str, Any]]:
    """Today's ADVISED signals with the time each first appeared, kept across scans (each scan replaces the list,
    the log does not). Only signals from candles that close in the entry window (9:30 am - 2:30 pm) are logged."""
    path = (folder or SIGNAL_DIR) / f"{day.isoformat()}.json"
    try:
        log = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        log = []
    known = {(s["symbol"], s["side"]) for s in log}
    events: list[tuple[str, dict[str, Any]]] = []
    for r in advised:
        side = r["sides"][r["side"]]
        at = _close_time(r["candle"])
        if (r["symbol"], r["side"]) in known or not (ENTRY_FROM.strftime("%H:%M") <= at <= ENTRY_UNTIL.strftime("%H:%M")):
            continue
        candles = today_candles.get(r["symbol"]) or []
        if not candles or candles[-1].timestamp.date() != day:
            continue
        option = r.get("option") or {}
        log.append({
            "symbol": r["symbol"], "name": r["name"], "index": r["index"], "side": r["side"],
            "candle": r["candle"], "at": at, "since": r.get("since"), "found": scanned_at.strftime("%H:%M"),
            "entry": r["close"], "stop": side["stop"], "target": side["target"], "risk_pct": side["risk_pct"],
            "option": option.get("symbol"), "premium": option.get("premium"), "lot": option.get("lot"),
            "result": "OPEN", "last": r["close"], "score": f"{side['score']}/{side['out_of']}",
        })
        events.append(("NEW", log[-1]))
        known.add((r["symbol"], r["side"]))
    for signal in log:
        candles = today_candles.get(signal["symbol"])
        if candles:
            before = signal.get("result")
            track(signal, candles)
            if before == "OPEN" and signal["result"] in ("TARGET", "STOP"):
                events.append((signal["result"], signal))
        elif signal.get("result") == "OPEN":           # no longer a mover: today's price from the quote
            price = float((quotes.get(f"NSE:{signal['symbol']}") or {}).get("last_price") or 0)
            if price:
                signal["last"] = price
                move = (price - signal["entry"]) / signal["entry"] * 100
                signal["move_pct"] = round(move if signal["side"] == "CALL" else -move, 2)
                signal["r"] = round((price - signal["entry"]) / (signal["entry"] - signal["stop"]), 2)
    log.sort(key=lambda s: (s["at"], s["symbol"]))
    save_signal_log(day, log, folder)
    return log, events


def save_signal_log(day: date, log: list[dict[str, Any]], folder: Path | None = None) -> None:
    path = (folder or SIGNAL_DIR) / f"{day.isoformat()}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(log, indent=1), encoding="utf-8")


# ===================================================================== profit / loss in rupees

def _minutes(kite: Any, token: int, start: datetime, end: datetime, pace: dict[str, float]) -> list[dict[str, Any]]:
    _throttle(pace)
    return [{**row, "at": row["date"].strftime("%H:%M")} for row in kite.historical_data(token, start, end, "minute")]


def option_exit(kite: Any, signal: dict[str, Any], stock_token: int, option_token: int, day: date,
                pace: dict[str, float]) -> tuple[float, str] | None:
    """The option's price when the stock touched the signal's stop or target, and that minute ("HH:MM").
    The log knows only the 15-minute candle of the touch; the stock's 1-minute candles give the minute. The price is
    the option's close of that minute, or of the next minute it traded in."""
    end = datetime.combine(day, datetime.strptime(signal["result_at"], "%H:%M").time())
    level = signal["stop"] if signal["result"] == "STOP" else signal["target"]
    rises = (signal["side"] == "CALL") == (signal["result"] == "TARGET")      # the stock rose to the level
    touch = next((row["at"] for row in _minutes(kite, stock_token, end - timedelta(minutes=15), end, pace)
                  if (row["high"] >= level if rises else row["low"] <= level)), None)
    if touch is None:
        return None
    touch = max(touch, signal["found"])                           # not before the option could be bought
    start = datetime.combine(day, datetime.strptime(touch, "%H:%M").time())
    traded = next((row for row in _minutes(kite, option_token, start, datetime.combine(day, time(15, 30)), pace)
                   if row["at"] >= touch and row["close"] and row.get("volume", 1)), None)
    return (float(traded["close"]), traded["at"]) if traded else None


def price_signals(kite: Any, log: list[dict[str, Any]], tokens: dict[str, int], instruments: list[dict[str, Any]],
                  day: date, pace: dict[str, float]) -> None:
    """Add each signal's profit or loss in rupees for ONE lot of its option, before charges: bought at the ask of the
    signal's scan, and sold when the stock touched the stop or target (worked out once, then kept). While the signal
    is open: at the option's bid now. `pnl` stays None when a price is missing; the next scan tries again."""
    option_tokens = {r["tradingsymbol"]: int(r["instrument_token"]) for r in instruments if r.get("instrument_token")}
    todo = [s for s in log if s.get("option") and s.get("premium") and s.get("lot") and not s.get("exit_at")]

    def book(signal: dict[str, Any], price: float) -> None:
        signal["exit_premium"] = round(price, 2)
        signal["pnl"] = round((price - signal["premium"]) * signal["lot"], 2)

    still_open = [s for s in todo if s["result"] == "OPEN"]
    if still_open:
        try:
            quotes = kite.quote([f"NFO:{s['option']}" for s in still_open]) or {}
        except Exception:
            quotes = {}
        for s in still_open:
            q = quotes.get(f"NFO:{s['option']}") or {}
            bid = next((float(x["price"]) for x in (q.get("depth") or {}).get("buy", []) if x.get("price")), None)
            price = bid or float(q.get("last_price") or 0)
            if price:
                book(s, price)
    for s in todo:
        if s["result"] == "OPEN":
            continue
        found = None
        if s["symbol"] in tokens and s["option"] in option_tokens:
            try:
                found = option_exit(kite, s, tokens[s["symbol"]], option_tokens[s["option"]], day, pace)
            except Exception:
                found = None
        if found:
            book(s, found[0])
            s["exit_at"] = found[1]
        else:                                                     # do not leave the open-time figure on a closed one
            s["exit_premium"] = s["pnl"] = None


def alert_text(kind: str, s: dict[str, Any]) -> str:
    """The Telegram message for a new signal, or for one that reached its target or stop."""
    action = "BUY CALL" if s["side"] == "CALL" else "BUY PUT"
    if kind == "NEW":
        lines = [f"{'🟢' if s['side'] == 'CALL' else '🔴'} {action} · {s['symbol']}",
                 f"Time: {s['at']} ({s['candle']} 15-min candle closed){' · scanned ' + s['found'] if s['found'] != s['at'] else ''}",
                 f"Entry {s['entry']:,.2f} · Stop {s['stop']:,.2f} ({s['risk_pct']:.1f}%) · Target {s['target']:,.2f}",
                 f"Conditions {s.get('score', '')}" + (f" · passing since {s['since']}" if s.get("since") and s["since"] != s["candle"] else "")]
        if s.get("option"):
            premium = s.get("premium")
            cost = f" · ₹{premium * s['lot']:,.0f}/lot" if premium and s.get("lot") else ""
            lines.append(f"Option: {s['option']}" + (f" @ {premium:.2f} (ask)" if premium else "") + cost)
        lines.append("Advisory idea (rules, not backtested). Check the chart; use the stop.")
        return "\n".join(lines)
    word = "TARGET hit ✅" if kind == "TARGET" else "STOP hit ❌"
    return (f"{word} · {action} {s['symbol']} (signal {s['at']})\n"
            f"At {s.get('result_at', '')}: {s['last']:,.2f} from entry {s['entry']:,.2f} ({s['move_pct']:+.2f}%, {s['r']:+.1f} R)")


def _jsonable(r: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in r.items() if k != "sides"}
    for key in ("rsi", "adx"):
        out[key] = round(out[key], 1) if out.get(key) is not None else None
    out["sides"] = {side: {**s, "checks": [[text, bool(ok)] for text, ok in s["checks"]]} for side, s in r["sides"].items()}
    return out


# ===================================================================== replay of a past day

def _oi_candles(kite: Any, token: int, day: date, pace: dict[str, float]) -> dict[datetime, float]:
    _throttle(pace)
    rows = kite.historical_data(token, day - timedelta(days=7), datetime.combine(day, time(15, 30)), INTERVAL, oi=True)
    return {r["date"].replace(tzinfo=None): float(r.get("oi") or 0) for r in rows}


def replay_day(kite: Any, day: date, progress: Callable[[int, int], None] | None = None) -> list[dict[str, Any]]:
    """The scan as it would have run after every 15-minute candle of `day`, using only what was known then:
    the candles so far, NIFTY at that moment, and the current-month future's OI at that candle against the previous
    session's close. Every stock is checked (no 0.5% pre-filter on the closing price, which would look ahead).
    Returns the signals in the order the alerts would have come, each tracked to its target / stop / 3:15 pm.
    Differences from live: OI of the current-month future only (live adds every expiry); no option prices."""
    from indicator.fno_screener import fno_stocks

    pace: dict[str, float] = {}
    end = datetime.combine(day, time(15, 30))
    stocks = fno_stocks(kite)
    futures = futures_by_name(kite.instruments("NFO"), day)
    nifty = [c for c in completed_candles(kite, NIFTY[1], end, pace) if c.timestamp.date() <= day]
    nifty_today = [c for c in nifty if c.timestamp.date() == day]
    nifty_prev = next(c.close for c in reversed(nifty) if c.timestamp.date() < day)
    nifty_at = {c.timestamp: c.close for c in nifty_today}
    found: dict[tuple[str, str], dict[str, Any]] = {}
    todo = [(NIFTY[0], NIFTY[1], "Nifty 50")] + stocks
    for n, (symbol, token, name) in enumerate(todo, 1):
        if progress:
            progress(n, len(todo))
        try:
            candles = nifty if symbol == NIFTY[0] else \
                [c for c in completed_candles(kite, token, end, pace) if c.timestamp.date() <= day]
            fut = futures.get(symbol, [None])[0]
            oi = _oi_candles(kite, int(fut["instrument_token"]), day, pace) if fut else {}
        except Exception:
            continue
        today = [i for i, c in enumerate(candles) if c.timestamp.date() == day]
        if len(candles) < 60 or not today or today[0] == 0:
            continue
        prev_close = candles[today[0] - 1].close
        oi_prev = next((v for t, v in sorted(oi.items(), reverse=True) if t.date() < day and v), None)
        rows = compute_alpha(candles, [(c.timestamp, c.close) for c in nifty])
        is_index = symbol == NIFTY[0]
        for i in today[1:]:
            stamp = candles[i].timestamp
            at = _close_time(stamp.strftime("%H:%M"))
            if not (ENTRY_FROM.strftime("%H:%M") <= at <= ENTRY_UNTIL.strftime("%H:%M")):
                continue
            change = (candles[i].close / prev_close - 1) * 100
            if not is_index and abs(change) < MIN_MOVE_PCT:
                continue
            n_close = nifty_at.get(stamp)
            n_change = (n_close / nifty_prev - 1) * 100 if n_close else None
            oi_now = oi.get(stamp)
            oi_change = (oi_now / oi_prev - 1) * 100 if oi_now and oi_prev else None
            result = evaluate(rows[:i + 1], prev_close, n_change, is_index, oi_change)
            for side in ("CALL", "PUT"):
                s = result["sides"][side]
                if not s["advised"] or (symbol, side) in found:
                    continue
                signal = {"symbol": symbol, "name": name, "index": is_index, "side": side,
                          "candle": stamp.strftime("%H:%M"), "at": at, "found": at, "since": None,
                          "entry": result["close"], "stop": s["stop"], "target": s["target"], "risk_pct": s["risk_pct"],
                          "option": None, "premium": None, "lot": None, "result": "OPEN", "last": result["close"],
                          "score": f"{s['score']}/{s['out_of']}", "buildup": result["buildup"],
                          "oi_change": result["oi_change"]}
                track(signal, [c for c in candles if c.timestamp.date() == day
                               and c.timestamp.strftime("%H:%M") <= "15:00"])     # held until the 3:15 close
                found[(symbol, side)] = signal
    return sorted(found.values(), key=lambda s: (s["at"], s["symbol"]))


def main() -> int:
    import argparse
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Replay the Advisory scan on a past day, candle by candle.")
    parser.add_argument("--replay", required=True, help="the day, e.g. 2026-12-16")
    parser.add_argument("--telegram", action="store_true", help="also send the day's summary to Telegram")
    args = parser.parse_args()
    from kiteconnect import KiteConnect
    from scripts.download_zerodha_nifty_history import _credentials
    key, token = _credentials()
    kite = KiteConnect(api_key=key)
    kite.set_access_token(token)
    day = date.fromisoformat(args.replay)
    signals = replay_day(kite, day, lambda n, total: print(f"\r  {n}/{total}", end="", flush=True))
    print(f"\n\nAdvisory replay {day:%a %d %b %Y}: {len(signals)} signals (time = when the alert would have come)\n")
    lines = []
    for s in signals:
        move = f"{s['move_pct']:+.2f}%" if s.get("move_pct") is not None else ""
        end_at = s.get("result_at") or "15:15"
        line = (f"{s['at']}  {'BUY CALL' if s['side'] == 'CALL' else 'BUY PUT ':8} {s['symbol']:11} entry {s['entry']:>9,.2f}  "
                f"stop {s['stop']:>9,.2f}  target {s['target']:>9,.2f}  {s['buildup'] or '':14} -> "
                f"{s['result'] if s['result'] != 'OPEN' else 'EXIT 3:15'} {end_at} {move} ({s.get('r', 0):+.1f} R)")
        print(line)
        lines.append(line)
    closed = [s for s in signals if s.get("r") is not None]
    if closed:
        wins = sum(1 for s in closed if s["r"] > 0)
        total = sum(s["r"] for s in closed)
        summary = f"\n{wins} of {len(closed)} made money; total {total:+.1f} R (before option costs), average {total / len(closed):+.2f} R"
        print(summary)
    if args.telegram:
        from dashboard_backend.alerts import notify
        text = f"Advisory REPLAY {day:%d %b} (test, not live): {len(signals)} signals\n" + "\n".join(
            f"{s['at']} {'CALL' if s['side'] == 'CALL' else 'PUT'} {s['symbol']} {s['entry']:,.2f} -> "
            f"{s['result'] if s['result'] != 'OPEN' else '3:15'} ({s.get('r', 0):+.1f}R)" for s in signals)
        print("Telegram:", "sent" if notify(text) else "NOT sent")
    return 0


if __name__ == "__main__":
    import os
    import sys
    os.environ.setdefault("SHIV_DISABLE_BACKGROUND_TASKS", "1")
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    raise SystemExit(main())
