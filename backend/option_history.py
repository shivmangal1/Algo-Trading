"""NIFTY option history kept on this PC, in data/option_history/: downloaded once from ICICI, then read by any test.

    cd backend && ../venv/Scripts/python.exe option_history.py 22           the 22 newest finished expiries
    cd backend && ../venv/Scripts/python.exe option_history.py 200 3000     as many as 3,000 requests allow

    NIFTY_2026-12-22.csv        every option of that weekly expiry: day,time,right,strike,open,high,low,close,volume,oi
    NIFTY_FUT_2026-12-29.csv    the monthly future: the same columns, right and strike empty

30-minute candles for the 41 days before the expiry. Strikes: for each day of the expiry's last week, the 23 the Option
investment page uses. (ICICI answers with at most 1,000 candles: 30-minute ones fit, 1-minute ones would only cover the
last 2-3 days.) A file already there is not downloaded again, so the same command goes on after a stop. About 70 of
ICICI's 5,000 requests a day for each expiry; needs that day's ICICI login.
"""

from __future__ import annotations

import csv
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import option_investment as oi

FOLDER = oi.ROOT_DIR / "data" / "option_history"
CALLS_A_MINUTE = 85                     # ICICI allows 100
DAYS_OPTIONS, DAYS_FUTURE = 41, 55
COLUMNS = ("day", "time", "right", "strike", "open", "high", "low", "close", "volume", "oi")
NUMBERS = COLUMNS[4:]


def _save(path: Path, rows: list[dict[str, Any]]) -> None:
    FOLDER.mkdir(parents=True, exist_ok=True)
    ignore = FOLDER / ".gitignore"
    if not ignore.exists():
        ignore.write_text("*\n", encoding="utf-8")                  # market data stays out of git
    part = path.with_suffix(".part")                                # a stop half way leaves no half file
    with part.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, COLUMNS, restval="")
        writer.writeheader()
        writer.writerows(rows)
    part.replace(path)


def _read(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as handle:
        return [{**row, **{key: float(row[key]) for key in NUMBERS}} for row in csv.DictReader(handle)]


def options(expiry: str) -> dict[tuple[int, str], list[dict[str, Any]]]:
    out: dict[tuple[int, str], list[dict[str, Any]]] = {}
    for row in _read(FOLDER / f"NIFTY_{expiry}.csv"):
        out.setdefault((int(row["strike"]), row["right"]), []).append(row)
    return out


def future(month: str) -> list[dict[str, Any]]:
    return _read(FOLDER / f"NIFTY_FUT_{month}.csv")


def downloaded() -> list[str]:
    return sorted(p.stem[6:] for p in FOLDER.glob("NIFTY_2*.csv"))


def saved_first(fetch: oi.Fetch) -> oi.Fetch:
    """`fetch` that looks in the saved files first and asks ICICI only for what is not there."""
    lock, files = threading.Lock(), {}

    def look(product: str, expiry: str, right: str, strike: float, start: str, end: str) -> list[dict[str, Any]]:
        bars = None
        if product in ("options", "futures"):
            with lock:                                              # each file is read once
                if (product, expiry) not in files:
                    try:
                        files[product, expiry] = options(expiry) if product == "options" else future(expiry)
                    except FileNotFoundError:
                        files[product, expiry] = None
            kept = files[product, expiry]
            bars = kept.get((int(strike), right)) if kept and product == "options" else kept
        if not bars or (product == "futures" and bars[-1]["day"] < end):
            return fetch(product, expiry, right, strike, start, end)
        return [dict(bar) for bar in bars if start <= bar["day"] <= end]

    return look


def finished_expiries(today: date) -> list[str]:
    return [e for e in oi._all_expiries()[0] if e < today.isoformat()]


def last_week(expiry: str, bars: list[dict[str, Any]]) -> list[str]:
    """The trading days on which this expiry was the nearest one."""
    before = max((e for e in oi._all_expiries()[0] if e < expiry), default="")
    return sorted({bar["day"] for bar in bars if before < bar["day"] <= expiry})


def strikes_on(day: str, month: str, bars: list[dict[str, Any]]) -> list[int]:
    first = next(bar for bar in bars if bar["day"] == day)
    return oi.strikes_around(oi.nse_open(month, day) or first["open"])


def download(count: int, budget: int) -> None:
    os.environ["SHIV_DISABLE_BACKGROUND_TASKS"] = "1"
    import requests
    from broker.icici import breeze_client as icici
    from dashboard_backend import app as dashboard

    with dashboard.app.app_context():
        login = dashboard.Broker.query.filter_by(broker="icici").order_by(dashboard.Broker.created_at).first().credentials
    http, gate, next_at, calls = requests.Session(), threading.Lock(), [0.0], [0]

    def candles(*args: Any) -> list[dict[str, Any]]:
        with gate:
            wait = next_at[0] - time.monotonic()
            next_at[0] = max(next_at[0], time.monotonic()) + 60 / CALLS_A_MINUTE
            calls[0] += 1
        if wait > 0:
            time.sleep(wait)
        return icici.candles(login["apiKey"], login["sessionToken"], *args, session=http)

    def back(expiry: str, days: int) -> str:
        return (date.fromisoformat(expiry) - timedelta(days=days)).isoformat()

    yesterday = (date.today() - timedelta(days=1)).isoformat()
    for expiry in finished_expiries(date.today())[::-1][:count]:
        path = FOLDER / f"NIFTY_{expiry}.csv"
        if path.exists():
            continue
        if calls[0] + 100 > budget:
            print(f"Stopped at the limit of {budget} requests; the same command goes on from here.")
            break
        # The week can cross a monthly expiry only between two weekly ones, so its days share one future.
        month = oi.future_expiry(expiry)
        month_path = FOLDER / f"NIFTY_FUT_{month}.csv"
        bars = future(month) if month_path.exists() else []
        if not bars or bars[-1]["day"] < min(expiry, yesterday):
            bars = candles("futures", month, "", 0, back(month, DAYS_FUTURE), min(month, yesterday))
            _save(month_path, bars)
        days = last_week(expiry, bars)
        keys = [(s, r) for s in sorted({s for day in days for s in strikes_on(day, month, bars)}) for r in ("put", "call")]
        with ThreadPoolExecutor(4) as pool:
            found = list(pool.map(lambda key: candles("options", expiry, key[1], key[0], back(expiry, DAYS_OPTIONS), expiry), keys))
        empty = sum(not rows for rows in found)
        if not keys or empty > len(keys) / 4:
            print(f"{expiry}: NOT saved, {empty} of {len(keys)} options came back empty", flush=True)
            continue
        _save(path, [{**bar, "right": r, "strike": s} for (s, r), rows in zip(keys, found) for bar in rows])
        print(f"{expiry}: {len(days)} days, {len(keys)} options, {empty} empty; {calls[0]} requests", flush=True)
    print(f"{len(downloaded())} expiries in {FOLDER}")


if __name__ == "__main__":
    download(int(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 3000)
