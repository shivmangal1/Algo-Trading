"""Download NSE F&O daily bhavcopy files and keep the rows for one underlying.

NSE publishes one file per trading day with the end-of-day prices of every
futures and options contract, including contracts that have since expired.
Zerodha's historical API does not serve expired contracts, so this is the
source for backtesting weekly option strategies on past months.

Usage (from the project root):
    python backend/scripts/download_nse_fo_bhavcopy.py
    python backend/scripts/download_nse_fo_bhavcopy.py --start 2026-01-01 --end 2026-12-04 --symbol NIFTY
    python backend/scripts/download_nse_fo_bhavcopy.py --dates 2026-02-01 2026-11-08   # Sunday sessions

Output: data/nse_fo_bhavcopy/<SYMBOL>/<SYMBOL>_<YYYY-MM-DD>.csv, one file per
trading day. Days already downloaded are skipped, so the script can be re-run
to add new days. Weekends are skipped; holidays return 404 and are recorded in
holidays.txt so they are not requested again.
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
import time
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

import requests

ROOT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_OUT_DIR = ROOT_DIR / "data" / "nse_fo_bhavcopy"
URL = "https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_{day}_F_0000.csv.zip"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "*/*",
}
# Index futures (IDF) and index options (IDO); stock F&O uses STF/STO.
INSTRUMENT_TYPES = {"IDF", "IDO", "STF", "STO"}
KEEP_COLUMNS = [
    "TradDt", "FinInstrmTp", "TckrSymb", "XpryDt", "StrkPric", "OptnTp",
    "FinInstrmNm", "OpnPric", "HghPric", "LwPric", "ClsPric", "LastPric",
    "PrvsClsgPric", "UndrlygPric", "SttlmPric", "OpnIntrst", "ChngInOpnIntrst",
    "TtlTradgVol", "NewBrdLotQty",
]


def _parse_date(value: str) -> date:
    return datetime.strptime(value, "%Y-%m-%d").date()


def _weekdays(start: date, end: date):
    day = start
    while day <= end:
        if day.weekday() < 5:
            yield day
        day += timedelta(days=1)


def _load_holidays(path: Path) -> set[str]:
    if not path.exists():
        return set()
    return {line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()}


def download_day(session: requests.Session, day: date, symbol: str) -> list[dict[str, str]] | None:
    """Return the symbol's rows for one day, or None when NSE has no file (holiday)."""
    response = session.get(URL.format(day=day.strftime("%Y%m%d")), headers=HEADERS, timeout=60)
    if response.status_code == 404:
        return None
    response.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = [name for name in archive.namelist() if name.lower().endswith(".csv")]
        if not names:
            raise ValueError(f"No CSV inside the bhavcopy zip for {day}")
        text = archive.read(names[0]).decode("utf-8-sig")
    rows = []
    for row in csv.DictReader(io.StringIO(text)):
        if row.get("TckrSymb") == symbol and row.get("FinInstrmTp") in INSTRUMENT_TYPES:
            rows.append({column: row.get(column, "") for column in KEEP_COLUMNS})
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--start", type=_parse_date, default=date(2026, 1, 1))
    parser.add_argument("--end", type=_parse_date, default=date.today() - timedelta(days=1))
    parser.add_argument("--symbol", default="NIFTY")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--delay", type=float, default=0.6, help="seconds between requests")
    parser.add_argument(
        "--dates", type=_parse_date, nargs="+",
        help="download only these days, weekends included (special sessions such as Budget day or Muhurat trading)",
    )
    args = parser.parse_args()

    symbol = args.symbol.strip().upper()
    out_dir = args.out / symbol
    out_dir.mkdir(parents=True, exist_ok=True)
    holidays_path = out_dir / "holidays.txt"
    holidays = _load_holidays(holidays_path)

    session = requests.Session()
    saved = skipped = closed = failed = 0
    for day in args.dates or _weekdays(args.start, args.end):
        iso = day.isoformat()
        target = out_dir / f"{symbol}_{iso}.csv"
        if target.exists() or iso in holidays:
            skipped += 1
            continue
        try:
            rows = download_day(session, day, symbol)
        except Exception as exc:  # keep going; a re-run retries failed days
            failed += 1
            print(f"{iso} FAILED {exc}", flush=True)
            time.sleep(args.delay * 3)
            continue
        if rows is None:
            closed += 1
            holidays.add(iso)
            with holidays_path.open("a", encoding="utf-8") as handle:
                handle.write(iso + "\n")
            print(f"{iso} no file (holiday)", flush=True)
        else:
            temporary = target.with_suffix(".tmp")
            with temporary.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=KEEP_COLUMNS)
                writer.writeheader()
                writer.writerows(rows)
            temporary.replace(target)
            saved += 1
            print(f"{iso} saved {len(rows)} rows", flush=True)
        time.sleep(args.delay)

    print(f"Done: saved={saved} already-had={skipped} holidays={closed} failed={failed} -> {out_dir}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
