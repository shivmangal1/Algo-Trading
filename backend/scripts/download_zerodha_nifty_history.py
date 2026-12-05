"""Download NIFTY intraday history from Zerodha for strategy testing.

Saves, from --start (default 1 Jan 2026) up to now:
  * NIFTY 50 spot, 1-minute candles             -> data/zerodha/NIFTY_SPOT_minute.csv
  * NIFTY 50 spot, daily candles                -> data/zerodha/NIFTY_SPOT_day.csv
  * NIFTY continuous future, daily candles      -> data/zerodha/NIFTY_FUT_CONTINUOUS_day.csv
  * Each listed NIFTY future, 1-minute + OI     -> data/zerodha/<TRADINGSYMBOL>_minute.csv

Zerodha does not serve expired options or expired futures contracts; for those
use download_nse_fo_bhavcopy.py (end-of-day prices).

Credentials: ZERODHA_API_KEY / ZERODHA_ACCESS_TOKEN from the environment, or,
when unset, the first initialized Zerodha profile saved in the dashboard.

Usage (from the project root):
    python backend/scripts/download_zerodha_nifty_history.py
    python backend/scripts/download_zerodha_nifty_history.py --start 2026-01-01
"""

from __future__ import annotations

import argparse
import csv
import io
import os
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import requests

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
DEFAULT_OUT_DIR = ROOT_DIR / "data" / "zerodha"
API = "https://api.kite.trade"
NIFTY_SPOT_TOKEN = 256265
# Kite's maximum date range per request for each interval.
CHUNK_DAYS = {"minute": 60, "day": 2000}
COLUMNS = ["timestamp", "open", "high", "low", "close", "volume", "oi"]


def _credentials() -> tuple[str, str]:
    api_key = os.getenv("ZERODHA_API_KEY", "").strip()
    token = os.getenv("ZERODHA_ACCESS_TOKEN", "").strip()
    if api_key and token:
        return api_key, token
    sys.path.insert(0, str(BACKEND_DIR))
    # Importing the dashboard would otherwise resume every "running" strategy
    # (and start the master/protection threads) inside this script's process.
    os.environ["SHIV_DISABLE_BACKGROUND_TASKS"] = "1"
    from dashboard_backend import app as dashboard  # noqa: PLC0415

    with dashboard.app.app_context():
        for broker in dashboard.Broker.query.order_by(dashboard.Broker.id).all():
            if broker.broker == "zerodha" and broker.access_token_enc:
                return broker.api_key, broker.access_token
    raise SystemExit("No Zerodha credentials: initialize a Zerodha profile in the dashboard first.")


class Kite:
    def __init__(self, api_key: str, token: str) -> None:
        self.session = requests.Session()
        self.session.headers.update({"X-Kite-Version": "3", "Authorization": f"token {api_key}:{token}"})

    def check(self) -> None:
        response = self.session.get(f"{API}/user/profile", timeout=20)
        if response.status_code != 200:
            raise SystemExit(
                f"Zerodha token rejected ({response.status_code}). Log in to Zerodha from the dashboard and retry."
            )

    def nifty_futures(self) -> list[dict[str, str]]:
        text = self.session.get(f"{API}/instruments/NFO", timeout=60).text
        rows = csv.DictReader(io.StringIO(text))
        futures = [row for row in rows if row["name"] == "NIFTY" and row["instrument_type"] == "FUT"]
        return sorted(futures, key=lambda row: row["expiry"])

    def candles(self, token: int | str, interval: str, start: datetime, end: datetime,
                continuous: bool = False) -> list[list]:
        result: list[list] = []
        chunk = timedelta(days=CHUNK_DAYS[interval])
        cursor = start
        while cursor < end:
            stop = min(cursor + chunk, end)
            for attempt in range(4):
                response = self.session.get(
                    f"{API}/instruments/historical/{token}/{interval}",
                    params={
                        "from": cursor.strftime("%Y-%m-%d %H:%M:%S"),
                        "to": stop.strftime("%Y-%m-%d %H:%M:%S"),
                        "continuous": int(continuous),
                        "oi": 1,
                    },
                    timeout=60,
                )
                if response.status_code == 429:  # rate limited: back off and retry
                    time.sleep(1.5 * (attempt + 1))
                    continue
                break
            if response.status_code != 200:
                message = response.json().get("message") if response.content else response.status_code
                raise RuntimeError(f"{token} {interval} {cursor:%Y-%m-%d}: {message}")
            result.extend(response.json()["data"]["candles"])
            cursor = stop + timedelta(seconds=1)
            time.sleep(0.35)  # Kite allows 3 historical requests per second
        unique = {row[0]: row for row in result}
        return [unique[key] for key in sorted(unique)]


def _write(path: Path, candles: list[list]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(COLUMNS)
        for row in candles:
            writer.writerow((list(row) + [""] * len(COLUMNS))[: len(COLUMNS)])
    temporary.replace(path)
    first = candles[0][0] if candles else "-"
    last = candles[-1][0] if candles else "-"
    print(f"{path.name}: {len(candles)} candles  {first} -> {last}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--start", default="2026-01-01")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT_DIR)
    args = parser.parse_args()

    start = datetime.combine(date.fromisoformat(args.start), datetime.min.time())
    end = datetime.now()
    kite = Kite(*_credentials())
    kite.check()

    out = args.out
    _write(out / "NIFTY_SPOT_minute.csv", kite.candles(NIFTY_SPOT_TOKEN, "minute", start, end))
    _write(out / "NIFTY_SPOT_day.csv", kite.candles(NIFTY_SPOT_TOKEN, "day", start, end))

    futures = kite.nifty_futures()
    if futures:
        _write(
            out / "NIFTY_FUT_CONTINUOUS_day.csv",
            kite.candles(futures[0]["instrument_token"], "day", start, end, continuous=True),
        )
    for future in futures:
        _write(
            out / f"{future['tradingsymbol']}_minute.csv",
            kite.candles(future["instrument_token"], "minute", start, end),
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
