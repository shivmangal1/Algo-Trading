"""NIFTY option investment by expiry and date: how much premium sits in puts and calls, and who is ahead.

For one expiry and day, from ICICI's 30-minute candles (price + open interest; expired contracts included):
    INV     open interest x the option's average traded price of the day so far (volume-weighted)
    CURR    open interest x its price now
    PROFIT  INV - CURR: what the option SELLERS have made (minus = lost) if every open contract was sold today at the
            day's average price. An estimate: open interest does not say who holds a contract or since when.
    PCR     put amount / call amount, for INV and for CURR (premium value, not the usual open-interest PCR)
    MAX INVESTMENT  the strike with the largest INV, for puts and for calls; SHIFT when it moved since the previous day
    BUILDUP the monthly future's price and open interest against the previous day's close
Strikes: the 50-point strike nearest the future's open, and 11 on each side (23 strikes).

The formulas were worked out from a screenshot of another tool for 4 Nov 2025, expiry 11 Nov (22 Dec 2026): INV of the
26000 PE 68.2 against 68.3 Cr there, of the 25700 CE 68.3 against 68.1 Cr.

A finished day never changes, so it is saved in cache/option_investment/ and read from there the next time. Today is
fetched again at most every TODAY_SECONDS: one day is about 50 of ICICI's 5,000 calls a day (100 a minute).
"""

from __future__ import annotations

import csv
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

ROOT_DIR = Path(__file__).resolve().parents[1]
BHAVCOPY_DIR = ROOT_DIR / "data" / "nse_fo_bhavcopy" / "NIFTY"      # NSE's daily files: past trading days and expiries
CONTRACTS_PATH = ROOT_DIR / "cache" / "nfo.cache.json"              # Zerodha's contract list: expiries still to come
CACHE_DIR = ROOT_DIR / "cache" / "option_investment"
STEP, STRIKES_EACH_SIDE = 50, 11
DAYS_BEFORE_EXPIRY = 35                 # dates offered for an expiry
FIRST_DATA = "09:17"                    # today is offered from here (the market opens at 09:15)
LAST_BAR = "15:15"                      # the last 30-minute candle of a session
TODAY_SECONDS = 300
OI_FLAT_PCT = 0.5
SAVED_VERSION = 2                       # raise it when the calculation changes: older saved days are fetched again
CRORE = 1e7

Bar = dict[str, Any]                    # day, time, open, high, low, close, volume, oi
Fetch = Callable[..., list[Bar]]        # fetch(product, expiry, right, strike, start, end) -> bars, oldest first
_FETCH_LOCK = threading.Lock()          # one day at a time: two together would pass ICICI's calls-a-minute limit


# ===================================================================== calculation (pure, tested)

def strikes_around(price: float) -> list[int]:
    centre = int(price / STEP + 0.5) * STEP
    return [centre + STEP * i for i in range(-STRIKES_EACH_SIDE, STRIKES_EACH_SIDE + 1)]


def readings(bars: list[Bar]) -> dict[str, tuple[float, float, float]]:
    """time -> (INV, CURR, open interest) of one option after each candle of ONE day, in rupees."""
    out, value, volume = {}, 0.0, 0.0
    for bar in bars:
        value += bar.get("typical", (bar["high"] + bar["low"] + bar["close"]) / 3) * bar["volume"]
        volume += bar["volume"]
        average = value / volume if volume else bar["close"]
        out[bar["time"]] = (bar["oi"] * average, bar["oi"] * bar["close"], bar["oi"])
    return out


def at_time(series: dict[str, tuple[float, float, float]], when: str) -> tuple[float, float, float]:
    """The reading at a time, or the last one before it (an option that did not trade in that half hour)."""
    earlier = [t for t in series if t <= when]
    return series[max(earlier)] if earlier else (0.0, 0.0, 0.0)


def buildup(price_change: float, oi_change_pct: float) -> str:
    if abs(oi_change_pct) < OI_FLAT_PCT or not price_change:
        return "No clear buildup"
    if oi_change_pct > 0:
        return "Long buildup" if price_change > 0 else "Short buildup"
    return "Short covering" if price_change > 0 else "Long unwinding"


def _ratio(a: float, b: float) -> float | None:
    return round(a / b, 2) if b else None


def _change(bars: list[Bar], before: list[Bar], when: str) -> dict[str, Any] | None:
    """Price (and OI) at a time against the previous day's close and the day's open."""
    seen = [bar for bar in bars if bar["time"] <= when]
    if not seen:
        return None
    last, prev = seen[-1], before[-1] if before else None
    oi_change = last["oi"] - prev["oi"] if prev else None
    return {"price": last["close"], "fromOpen": round(last["close"] - bars[0]["open"], 2),
            "change": round(last["close"] - prev["close"], 2) if prev else None, "oi": last["oi"], "oiChange": oi_change,
            "oiChangePct": round(oi_change / prev["oi"] * 100, 2) if prev and prev["oi"] else None}


def summarize(day: str, options: dict[tuple[int, str], list[Bar]], future: list[Bar], spot: list[Bar]) -> dict[str, Any]:
    """Every figure of the page for `day`, after each half hour. The bars may include earlier days: the latest one
    before `day` is the previous day."""
    everything = [bar for bars in options.values() for bar in bars] + future
    previous_day = max((bar["day"] for bar in everything if bar["day"] < day), default=None)

    def split(bars: list[Bar]) -> tuple[list[Bar], list[Bar]]:
        return [b for b in bars if b["day"] == day], [b for b in bars if b["day"] == previous_day]

    today = {key: readings(split(bars)[0]) for key, bars in options.items()}
    before = {key: at_time(readings(split(bars)[1]), "99:99") for key, bars in options.items()}
    times = sorted({t for series in today.values() for t in series})
    (fut, fut_before), (index, index_before) = split(future), split(spot)

    def side(right: str, when: str) -> dict[str, Any]:
        now = {strike: at_time(series, when) for (strike, r), series in today.items() if r == right}
        old = {strike: reading for (strike, r), reading in before.items() if r == right}
        inv, curr = (sum(row[i] for row in now.values()) / CRORE for i in (0, 1))
        old_inv = sum(row[0] for row in old.values()) / CRORE
        top = max(now, key=lambda s: now[s][0], default=None)
        old_top = max(old, key=lambda s: old[s][0], default=None) if old_inv else None
        return {"inv": round(inv, 1), "curr": round(curr, 1), "profit": round(inv - curr, 1),
                "invChange": round(inv - old_inv, 1) if old_inv else None,
                "maxStrike": top, "maxInv": round(now[top][0] / CRORE, 1) if top is not None else None,
                "maxInvBefore": round(old[top][0] / CRORE, 1) if old_inv and top in old else None,
                "maxStrikeBefore": old_top, "shift": top - old_top if old_top is not None and top is not None else None}

    snapshots = []
    for when in times:
        put, call = side("put", when), side("call", when)
        move = _change(fut, fut_before, when)
        end = (datetime.strptime(when, "%H:%M") + timedelta(minutes=30 if when < LAST_BAR else 15)).strftime("%H:%M")
        snapshots.append({"time": end, "put": put, "call": call, "pcrInv": _ratio(put["inv"], call["inv"]),
                          "pcrCurr": _ratio(put["curr"], call["curr"]), "future": move, "spot": _change(index, index_before, when),
                          "buildup": buildup(move["change"], move["oiChangePct"])
                          if move and move["change"] is not None and move["oiChangePct"] is not None else None})
    table = []
    for strike in sorted({strike for strike, _ in options}):
        row: dict[str, Any] = {"strike": strike}
        for right in ("put", "call"):
            inv, curr, oi = at_time(today.get((strike, right), {}), "99:99")
            row[right] = {"inv": round(inv / CRORE, 2), "curr": round(curr / CRORE, 2),
                          "profit": round((inv - curr) / CRORE, 2), "oi": oi}
        table.append(row)
    return {"day": day, "previousDay": previous_day, "snapshots": snapshots, "strikes": table,
            "complete": bool(times) and times[-1] >= LAST_BAR}


# ===================================================================== past and coming expiries

def _index() -> dict[str, dict[str, list[str]]]:
    """Trading day -> its option ("o") and future ("f") expiries, from NSE's daily files. Each file is read once."""
    path = CACHE_DIR / "expiries.json"
    try:
        known = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        known = {}
    new = False
    for file in BHAVCOPY_DIR.glob("NIFTY_*.csv"):
        day = file.stem[6:]
        if day in known:
            continue
        found: dict[str, set[str]] = {"o": set(), "f": set()}
        with file.open(encoding="utf-8") as handle:
            for line in handle:
                part = line.split(",", 4)
                if len(part) > 3 and part[1] in ("IDO", "IDF"):
                    found["o" if part[1] == "IDO" else "f"].add(part[3])
        known[day], new = {k: sorted(v) for k, v in found.items()}, True
    if new:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(known), encoding="utf-8")
    return known


def _coming() -> dict[str, set[str]]:
    """NIFTY option and future expiries in Zerodha's current contract list."""
    out: dict[str, set[str]] = {"o": set(), "f": set()}
    try:
        rows = json.loads(CONTRACTS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return out
    for row in rows:
        if row.get("name") == "NIFTY" and row.get("expiry"):
            text = str(row["expiry"])
            try:
                day = text[:10] if re.match(r"\d{4}-", text) else datetime.strptime(text, "%d%b%Y").date().isoformat()
            except ValueError:
                continue
            out["f" if row.get("instrument_type") == "FUT" else "o"].add(day)
    return out


def _all_expiries() -> tuple[list[str], list[str], list[str]]:
    """(option expiries, future expiries, trading days known from NSE's files). An expiry that a holiday moved is
    listed under both dates in old files: only one that traded on its last day is kept."""
    index, coming = _index(), _coming()
    days = sorted(index)
    last = days[-1] if days else ""
    result = []
    for kind in ("o", "f"):
        past = {e for day in days for e in index[day][kind] if e <= last and e in index and e in index[e][kind]}
        result.append(sorted(past | {e for e in coming[kind] if e > last} | {e for e in (index[last][kind] if last else []) if e > last}))
    return result[0], result[1], days


def choices(now: datetime) -> list[dict[str, Any]]:
    """Expiries, newest first, each with the dates that can be chosen (newest first). Today only once it has a candle."""
    today = now.date() if now.strftime("%H:%M") >= FIRST_DATA else now.date() - timedelta(days=1)
    options, _, days = _all_expiries()
    last = days[-1] if days else "0000"
    soon = (today + timedelta(days=DAYS_BEFORE_EXPIRY)).isoformat()
    later, day = [], date.fromisoformat(last) + timedelta(days=1) if days else today
    while day <= today:                                             # after the last NSE file: weekdays (a holiday shows no data)
        if day.weekday() < 5:
            later.append(day.isoformat())
        day += timedelta(days=1)
    out = []
    for expiry in reversed(options):
        if expiry > soon:
            continue
        start = (date.fromisoformat(expiry) - timedelta(days=DAYS_BEFORE_EXPIRY)).isoformat()
        dates = [d for d in days + later if start <= d <= expiry]
        if dates:
            out.append({"expiry": expiry, "dates": dates[::-1]})
    return out


def future_expiry(day: str) -> str | None:
    return next((e for e in _all_expiries()[1] if e >= day), None)


def nse_open(expiry: str, day: str) -> float | None:
    """The future's opening price in NSE's daily file. ICICI's first candle of an older day can open at the previous
    day's close (4 Nov 2025: 25,904.4; NSE 25,874.7), which would move the strike range."""
    try:
        with (BHAVCOPY_DIR / f"NIFTY_{day}.csv").open(encoding="utf-8") as handle:
            return next((float(row["OpnPric"]) or None for row in csv.DictReader(handle)
                         if row["FinInstrmTp"] == "IDF" and row["XpryDt"] == expiry), None)
    except (OSError, KeyError, ValueError):
        return None


def nse_closing(day: str) -> dict[tuple[str, int, str], tuple[float, float]]:
    """NSE's official (closing price, open interest) of a day, by (expiry, strike, right); a future is (expiry, 0, "")."""
    try:
        with (BHAVCOPY_DIR / f"NIFTY_{day}.csv").open(encoding="utf-8") as handle:
            return {(row["XpryDt"], int(float(row["StrkPric"] or 0)) if row["FinInstrmTp"] == "IDO" else 0,
                     {"PE": "put", "CE": "call"}.get(row["OptnTp"], "")): (float(row["ClsPric"]), float(row["OpnIntrst"]))
                    for row in csv.DictReader(handle) if row["FinInstrmTp"] in ("IDO", "IDF")}
    except (OSError, KeyError, ValueError):
        return {}


def use_official_close(bars: list[Bar], key: tuple[str, int, str], closing: dict[str, dict]) -> None:
    """Put NSE's closing price and open interest in the last candle of each finished day (ICICI's last trade differs a
    little). The day's average price stays the traded one."""
    for bar, after in zip(bars, bars[1:] + [None]):
        official = closing.get(bar["day"], {}).get(key)
        if official and bar["time"] >= LAST_BAR and (after is None or after["day"] != bar["day"]):
            bar["typical"] = (bar["high"] + bar["low"] + bar["close"]) / 3
            bar["close"], bar["oi"] = official


# ===================================================================== one day

def load_day(expiry: str, day: str, fetch: Fetch, now: datetime, refresh: bool = False) -> dict[str, Any]:
    """The page's figures for one expiry and day, from the saved copy or from ICICI. Raises LookupError when the
    market has no data for that day (a holiday, or before the open)."""
    path = CACHE_DIR / f"{expiry}_{day}.json"

    def saved() -> dict[str, Any] | None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if data.get("version") != SAVED_VERSION:
            return None
        return data if data["final"] or (not refresh and time.time() - path.stat().st_mtime < TODAY_SECONDS) else None

    if (data := saved()) is not None:
        return data
    with _FETCH_LOCK:
        if (data := saved()) is not None:                           # another tab fetched it meanwhile
            return data
        start = (date.fromisoformat(day) - timedelta(days=6)).isoformat()      # includes the previous trading day
        month = future_expiry(day) or expiry
        future = fetch("futures", month, "", 0, start, day)
        first = next((bar for bar in future if bar["day"] == day), None)
        if first is None:
            raise LookupError(f"No market data for {day}: a holiday, or the market has not opened yet.")
        first["open"] = opening = nse_open(month, day) or first["open"]
        spot = fetch("cash", "", "", 0, start, day)
        keys = [(strike, right) for strike in strikes_around(opening) for right in ("put", "call")]
        with ThreadPoolExecutor(3) as pool:
            bars = list(pool.map(lambda key: fetch("options", expiry, key[1], key[0], start, day), keys))
        closing = {d: nse_closing(d) for d in {bar["day"] for bar in future}}
        use_official_close(future, (month, 0, ""), closing)
        for key, rows in zip(keys, bars):
            use_official_close(rows, (expiry, *key), closing)
        result = summarize(day, dict(zip(keys, bars)), future, spot)
        if not result["snapshots"]:
            raise LookupError(f"No option data for the {expiry} expiry on {day}.")
        result.update(version=SAVED_VERSION, expiry=expiry, fetchedAt=now.isoformat(timespec="seconds"),
                      missing=[f"{strike} {'PE' if right == 'put' else 'CE'}" for (strike, right), rows in zip(keys, bars)
                               if not any(bar["day"] == day for bar in rows)],
                      final=result["complete"] and day < now.date().isoformat())
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result), encoding="utf-8")
        return result
