"""Download 5-minute history from Zerodha for the Trade Advisor model.

Saves one CSV per instrument in data/zerodha/advisor/ (timestamp, open, high, low, close, volume):
    NIFTY.csv, INDIAVIX.csv and <SYMBOL>.csv for every stock with futures on NFO.
Files already present are only topped up from their last candle, so a re-run is quick.

Run from the project root:
    python backend/strategies/trade_advisor/data.py                  # from 1 Jan 2024
    python backend/strategies/trade_advisor/data.py --start 2023-01-01
    python backend/strategies/trade_advisor/data.py --only NIFTY INDIAVIX
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
ROOT_DIR = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from scripts.download_zerodha_nifty_history import API, Kite, _credentials  # noqa: E402

DATA_DIR = ROOT_DIR / "data" / "zerodha" / "advisor"
INTERVAL = "5minute"
CHUNK = timedelta(days=95)            # Kite allows 100 days of 5-minute candles per request
INDICES = {"NIFTY": 256265, "INDIAVIX": 264969}
INDEX_FUTURES = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "SENSEX", "BANKEX"}
COLUMNS = ["timestamp", "open", "high", "low", "close", "volume"]


def fno_universe(kite: Kite) -> dict[str, int]:
    """{symbol: NSE cash token} for every stock with futures on NFO, plus NIFTY and India VIX."""
    nfo = csv.DictReader(io.StringIO(kite.session.get(f"{API}/instruments/NFO", timeout=60).text))
    names = {row["name"].upper() for row in nfo if row["instrument_type"] == "FUT"} - INDEX_FUTURES
    nse = csv.DictReader(io.StringIO(kite.session.get(f"{API}/instruments/NSE", timeout=60).text))
    cash = {row["tradingsymbol"].upper(): int(row["instrument_token"]) for row in nse
            if row["segment"] == "NSE" and row["instrument_type"] == "EQ"}
    return {**INDICES, **{name: cash[name] for name in sorted(names) if name in cash}}


def last_stamp(path: Path) -> datetime | None:
    if not path.exists():
        return None
    with path.open("rb") as handle:
        handle.seek(0, 2)
        handle.seek(max(handle.tell() - 200, 0))
        tail = handle.read().decode("utf-8").strip().splitlines()
    if not tail or tail[-1].startswith("timestamp"):
        return None
    return datetime.fromisoformat(tail[-1].split(",")[0]).replace(tzinfo=None)


def download(kite: Kite, symbol: str, token: int, start: datetime, end: datetime, out: Path) -> int:
    path = out / f"{symbol}.csv"
    since = last_stamp(path)
    begin = since + timedelta(minutes=5) if since else start
    if begin >= end:
        return 0
    rows: list[list] = []
    cursor = begin
    while cursor < end:
        stop = min(cursor + CHUNK, end)
        rows.extend(kite.candles_chunk(token, cursor, stop))
        cursor = stop + timedelta(seconds=1)
    rows = [r for r in {r[0]: r for r in rows}.values()]
    rows.sort(key=lambda r: r[0])
    new = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        if new:
            writer.writerow(COLUMNS)
        for row in rows:
            writer.writerow(row[:6])
    return len(rows)


class AdvisorKite(Kite):
    def candles_chunk(self, token: int, start: datetime, end: datetime) -> list[list]:
        import time
        for attempt in range(5):
            response = self.session.get(
                f"{API}/instruments/historical/{token}/{INTERVAL}",
                params={"from": start.strftime("%Y-%m-%d %H:%M:%S"), "to": end.strftime("%Y-%m-%d %H:%M:%S")},
                timeout=60)
            if response.status_code == 429 or response.status_code >= 500:
                time.sleep(1.5 * (attempt + 1))
                continue
            break
        time.sleep(0.35)                      # 3 historical requests a second
        if response.status_code != 200:
            raise RuntimeError(f"{token} {start:%Y-%m-%d}: {response.text[:200]}")
        return response.json()["data"]["candles"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--start", default="2024-01-01")
    parser.add_argument("--only", nargs="*", help="symbols to download (default: NIFTY, INDIAVIX and every F&O stock)")
    args = parser.parse_args()
    kite = AdvisorKite(*_credentials())
    kite.check()
    universe = fno_universe(kite)
    if args.only:
        universe = {s: t for s, t in universe.items() if s in {o.upper() for o in args.only}}
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    start = datetime.combine(date.fromisoformat(args.start), datetime.min.time())
    end = datetime.now()
    failed = []
    for n, (symbol, token) in enumerate(universe.items(), 1):
        try:
            count = download(kite, symbol, token, start, end, DATA_DIR)
            print(f"[{n}/{len(universe)}] {symbol}: +{count} candles", flush=True)
        except Exception as exc:          # one bad symbol must not stop the rest
            failed.append(symbol)
            print(f"[{n}/{len(universe)}] {symbol}: FAILED {exc}", flush=True)
    print(f"Done: {len(universe) - len(failed)} saved in {DATA_DIR}" + (f"; failed: {', '.join(failed)}" if failed else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
