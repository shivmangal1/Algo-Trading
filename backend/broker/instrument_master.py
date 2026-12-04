"""Daily instrument-master downloads and broker symbol resolution."""

from __future__ import annotations

import csv
import io
import json
import os
import re
import threading
import time
from datetime import date, datetime, time as clock_time, timedelta
from pathlib import Path
from typing import Any, Iterable, Mapping
from urllib.parse import urljoin, urlparse
from zoneinfo import ZoneInfo

import requests

ROOT_DIR = Path(__file__).resolve().parents[2]  # project root (backend/broker/ -> root)
MASTER_DIR = ROOT_DIR / "cache" / "broker_masters"
EXCHANGE_TZ = ZoneInfo(os.getenv("SHIV_EXCHANGE_TIMEZONE", "Asia/Kolkata"))
CANONICAL_FIELDS = (
    "broker", "exchange_segment", "exchange", "token", "trading_symbol",
    "expiry", "strike", "option_type", "lot_size",
)

_SEGMENTS = {
    "kotak": ("nse_cm", "bse_cm", "nse_fo", "bse_fo", "mcx_fo"),
}
_EXCHANGE_TO_SEGMENT = {
    "NSE": "nse_cm", "BSE": "bse_cm", "NFO": "nse_fo",
    "BFO": "bse_fo", "MCX": "mcx_fo",
}


def master_path(broker: str) -> Path:
    name = broker.strip().lower()
    if name not in _SEGMENTS:
        raise ValueError(f"Unsupported instrument-master broker: {broker!r}")
    return MASTER_DIR / f"{name}_instruments.csv"


def refresh_master(broker: str, *, http_client: Any = None) -> Path:
    """Download and atomically replace one broker's canonical master CSV."""
    name = broker.strip().lower()
    rows = _download_kotak(http_client=http_client) if name == "kotak" else None
    if rows is None:
        raise ValueError(f"Unsupported instrument-master broker: {broker!r}")
    canonical = _canonicalize(name, rows)
    if not canonical:
        raise RuntimeError(f"{name.title()} instrument master contained no usable symbols")

    path = master_path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".csv.tmp")
    with temporary.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CANONICAL_FIELDS)
        writer.writeheader()
        writer.writerows(canonical)
    temporary.replace(path)
    return path


def ensure_fresh_master(broker: str, *, now: datetime | None = None) -> Path:
    path = master_path(broker)
    today = (now or datetime.now(EXCHANGE_TZ)).date()
    if path.exists() and datetime.fromtimestamp(path.stat().st_mtime, EXCHANGE_TZ).date() == today:
        return path
    try:
        return refresh_master(broker)
    except Exception:
        # A prior master is preferable to guessing a token. Resolution still
        # fails closed below if today's contract is absent.
        if path.exists() and path.stat().st_size > 0:
            return path
        raise


def resolve_instrument(
    broker: str,
    trading_symbol: str,
    exchange: str,
    *,
    refresh_if_missing: bool = True,
) -> dict[str, str]:
    """Resolve an exact trading symbol to the broker's token and segment."""
    path = ensure_fresh_master(broker)
    match = _find_in_master(path, trading_symbol, exchange)
    if match is None and refresh_if_missing:
        path = refresh_master(broker)
        match = _find_in_master(path, trading_symbol, exchange)
    if match is None:
        raise LookupError(
            f"{broker.title()} symbol {trading_symbol!r} ({exchange}) was not found in {path}"
        )
    return match


def refresh_configured_masters() -> dict[str, str]:
    """Refresh brokers with enough configured credentials; return status text."""
    results: dict[str, str] = {}
    if os.getenv("KOTAK_ACCESS_TOKEN") or os.getenv("KOTAK_FINAL_TOKEN"):
        try:
            results["kotak"] = str(refresh_master("kotak"))
        except Exception as exc:
            results["kotak"] = f"error: {exc}"
    return results


def start_daily_master_scheduler() -> threading.Thread:
    """Start one daemon that refreshes configured masters each morning."""
    refresh_at = _parse_refresh_time(os.getenv("BROKER_MASTER_REFRESH_TIME", "08:00"))

    def run() -> None:
        last_attempt: date | None = None
        while True:
            now = datetime.now(EXCHANGE_TZ)
            if now.time() >= refresh_at and last_attempt != now.date():
                last_attempt = now.date()
                refresh_configured_masters()
            time.sleep(60)

    thread = threading.Thread(target=run, daemon=True, name="broker-master-refresh")
    thread.start()
    return thread


def _download_kotak(*, http_client: Any = None) -> list[dict[str, Any]]:
    token = (os.getenv("KOTAK_ACCESS_TOKEN") or os.getenv("KOTAK_FINAL_TOKEN") or "").strip()
    if not token:
        raise RuntimeError("KOTAK_ACCESS_TOKEN or KOTAK_FINAL_TOKEN is required")
    base_url = (os.getenv("KOTAK_BASE_URL") or "https://mis.kotaksecurities.com").rstrip("/")
    http = http_client or requests.Session()
    response = http.get(
        f"{base_url}/script-details/1.0/masterscrip/file-paths",
        headers={"Authorization": token, "Accept": "application/json"},
        timeout=30,
    )
    response.raise_for_status()
    return _rows_from_response(response, http=http, headers={"Authorization": token})


def _rows_from_response(response: Any, *, http: Any, headers: Mapping[str, str]) -> list[dict[str, Any]]:
    content_type = str(response.headers.get("content-type") or "").lower()
    text = response.text
    if "csv" in content_type or _looks_like_csv(text):
        return list(csv.DictReader(io.StringIO(text.lstrip("\ufeff"))))

    body = response.json()
    direct_rows = _find_row_lists(body)
    if direct_rows:
        return direct_rows
    urls = _master_file_urls(body)
    rows: list[dict[str, Any]] = []
    for url in urls:
        # The catalogue endpoint needs the consumer token, but the returned
        # lapi/CloudFront file URLs must be fetched as ordinary files. Passing
        # Kotak's token as an HTTP Authorization value makes the object store
        # interpret it as an invalid AWS signature and respond with HTTP 400.
        downloaded = http.get(url, headers={"Accept": "text/csv,*/*"}, timeout=60)
        downloaded.raise_for_status()
        rows.extend(csv.DictReader(io.StringIO(downloaded.text.lstrip("\ufeff"))))
    if not rows:
        raise RuntimeError("Instrument-master response contained neither rows nor download URLs")
    return rows


def _master_file_urls(body: Any) -> list[str]:
    """Return concrete CSV URLs from Kotak's absolute or base+relative catalogue."""
    file_paths = list(dict.fromkeys(_find_file_paths(body)))
    if not file_paths:
        return list(dict.fromkeys(_find_urls(body)))

    absolute_files = [path for path in file_paths if _is_http_url(path)]
    relative_files = [path for path in file_paths if not _is_http_url(path)]
    if not relative_files:
        return absolute_files

    base_urls = [url for url in dict.fromkeys(_find_urls(body)) if url not in absolute_files]
    if not base_urls:
        raise RuntimeError("Instrument-master response contained relative file paths but no base URL")
    base = base_urls[0].rstrip("/") + "/"
    return absolute_files + [urljoin(base, path.lstrip("/")) for path in relative_files]


def _canonicalize(broker: str, rows: Iterable[Mapping[str, Any]]) -> list[dict[str, str]]:
    output: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for source in rows:
        row = {_key(key): value for key, value in source.items()}
        # Kotak supplies both pSymbolName (the underlying, e.g. NIFTY) and
        # pTrdSymbol (the orderable contract, e.g. NIFTY26AUG24000PE). Always
        # prefer the latter; using the underlying collapses thousands of option
        # contracts to the same name and makes exact order resolution fail.
        symbol = _pick(row, "tradingsymbol", "tradingsym", "ptrdsymbol", "symbol", "psymbolname", "scripname")
        token = _pick(row, "token", "instrumenttoken", "exchangeidentifier", "psymbol", "scripcode")
        raw_segment = _pick(row, "exchangesegment", "segment", "pexchseg", "exchange", "exchangename")
        if not symbol or not token:
            continue
        segment, exchange = _normalize_segment(raw_segment)
        identity = (_symbol_key(symbol), segment, str(token))
        if identity in seen:
            continue
        seen.add(identity)
        output.append({
            "broker": broker,
            "exchange_segment": segment,
            "exchange": exchange,
            "token": str(token).strip(),
            "trading_symbol": str(symbol).strip(),
            "expiry": str(_pick(row, "expiry", "expirydate", "pexpirydate") or "").strip(),
            "strike": str(_pick(row, "strike", "strikeprice", "pstrikeprice", "dstrikeprice") or "").strip(),
            "option_type": str(_pick(row, "optiontype", "instrumenttype", "poptiontype") or "").strip(),
            "lot_size": str(_pick(row, "lotsize", "marketlot", "llotsize") or "").strip(),
        })
    return output


def _find_in_master(path: Path, symbol: str, exchange: str) -> dict[str, str] | None:
    wanted_symbol = _symbol_key(symbol)
    wanted_segment = _EXCHANGE_TO_SEGMENT.get(exchange.strip().upper(), exchange.strip().lower())
    candidates: list[dict[str, str]] = []
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if _symbol_key(row.get("trading_symbol")) != wanted_symbol:
                continue
            if row.get("exchange_segment") == wanted_segment:
                return row
            candidates.append(row)
    return candidates[0] if len(candidates) == 1 else None


def _normalize_segment(value: Any) -> tuple[str, str]:
    raw = str(value or "").strip().lower().replace("-", "_")
    aliases = {
        "nse": "nse_cm", "nse_cm": "nse_cm", "nse_eq": "nse_cm",
        "bse": "bse_cm", "bse_cm": "bse_cm", "bse_eq": "bse_cm",
        "nfo": "nse_fo", "nse_fo": "nse_fo", "nse_fno": "nse_fo",
        "bfo": "bse_fo", "bse_fo": "bse_fo", "bse_fno": "bse_fo",
        "mcx": "mcx_fo", "mcx_fo": "mcx_fo",
    }
    segment = aliases.get(raw, raw)
    exchange = {
        "nse_cm": "NSE", "bse_cm": "BSE", "nse_fo": "NFO",
        "bse_fo": "BFO", "mcx_fo": "MCX",
    }.get(segment, str(value or "").upper())
    return segment, exchange


def _find_row_lists(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, list) and value and all(isinstance(item, Mapping) for item in value):
        if any(_key(key) in {"token", "instrumenttoken", "psymbol", "tradingsymbol"} for key in value[0]):
            return [dict(item) for item in value]
    if isinstance(value, Mapping):
        for child in value.values():
            found = _find_row_lists(child)
            if found:
                return found
    return []


def _find_urls(value: Any) -> Iterable[str]:
    if isinstance(value, str) and value.startswith(("http://", "https://")):
        yield value
    elif isinstance(value, Mapping):
        for child in value.values():
            yield from _find_urls(child)
    elif isinstance(value, list):
        for child in value:
            yield from _find_urls(child)


def _find_file_paths(value: Any, *, inside_file_paths: bool = False) -> Iterable[str]:
    if isinstance(value, Mapping):
        for key, child in value.items():
            is_file_paths = _key(key) in {"filepath", "filepaths", "filespath", "filespaths"}
            yield from _find_file_paths(child, inside_file_paths=inside_file_paths or is_file_paths)
    elif isinstance(value, list):
        for child in value:
            yield from _find_file_paths(child, inside_file_paths=inside_file_paths)
    elif inside_file_paths and isinstance(value, str) and value.strip():
        yield value.strip()


def _is_http_url(value: str) -> bool:
    return urlparse(value).scheme.lower() in {"http", "https"}


def _pick(row: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        if row.get(key) not in (None, ""):
            return row[key]
    return None


def _key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


def _symbol_key(value: Any) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(value or "").upper())


def _looks_like_csv(text: str) -> bool:
    first = text.lstrip("\ufeff").splitlines()[0] if text.strip() else ""
    return "," in first and not first.lstrip().startswith(("{", "["))


def _parse_refresh_time(value: str) -> clock_time:
    try:
        return datetime.strptime(value.strip(), "%H:%M").time()
    except ValueError as exc:
        raise ValueError("BROKER_MASTER_REFRESH_TIME must use HH:MM") from exc


if __name__ == "__main__":
    statuses = refresh_configured_masters()
    print(json.dumps(statuses, indent=2))
