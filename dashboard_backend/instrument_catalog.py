"""Public instrument catalogs, cached independently for each exchange."""

import csv
import io
import json
import logging
import os
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

EXCHANGES = ("NSE", "BSE", "NFO", "BFO")
CATEGORY_LABELS = {"EQ": "Equities", "CE": "Call options", "PE": "Put options",
                   "FUT": "Futures", "INDEX": "Indices", "OTHER": "Other instruments"}
TTL = 6 * 60 * 60
TZ = ZoneInfo("Asia/Kolkata")


def normalize_instruments(rows, exchange):
    instruments = {}
    for row in rows:
        symbol = str(row.get("tradingsymbol") or "").strip().upper()
        if not symbol or str(row.get("exchange") or "").strip().upper() != exchange:
            continue
        kind = str(row.get("instrument_type") or "").strip().upper()
        segment = str(row.get("segment") or "").strip().upper()
        category = "INDEX" if segment == "INDICES" else kind if kind in CATEGORY_LABELS else "OTHER"
        instruments[symbol] = {
            "exchange": exchange, "symbol": symbol,
            "name": str(row.get("name") or "").strip(), "type": kind,
            "category": category, "segment": segment,
            "expiry": str(row.get("expiry") or "").strip(),
            "strike": float(row.get("strike") or 0),
            "lotSize": max(int(float(row.get("lot_size") or 1)), 1),
        }
    return sorted(instruments.values(), key=lambda item: item["symbol"])


class InstrumentCatalog:
    def __init__(self, cache_dir):
        self.cache_dir = Path(cache_dir)
        self.memory = {}
        self.locks = {exchange: threading.Lock() for exchange in EXCHANGES}

    def get(self, exchange):
        if exchange not in EXCHANGES:
            raise ValueError("Unsupported instrument exchange")
        # Concurrent searches for the same exchange share a single download.
        with self.locks[exchange]:
            cached = self.memory.get(exchange)
            path = self.cache_dir / f"{exchange.lower()}.json"
            if cached is None:
                try:
                    payload = json.loads(path.read_text(encoding="utf-8"))
                    symbols = payload["symbols"]
                    if payload["exchange"] == exchange and symbols and all(
                        item["exchange"] == exchange and item["symbol"] and item["category"] in CATEGORY_LABELS
                        for item in symbols
                    ):
                        cached = (float(payload["loadedAt"]), symbols)
                except (OSError, ValueError, KeyError, TypeError):
                    pass
            now = time.time()
            if cached and 0 <= now - cached[0] < TTL and self._day(now) == self._day(cached[0]):
                self.memory[exchange] = cached
                return cached[1]
            response = requests.get(f"https://api.kite.trade/instruments/{exchange}",
                                    headers={"X-Kite-Version": "3"}, timeout=30)
            response.raise_for_status()
            symbols = normalize_instruments(csv.DictReader(io.StringIO(response.text.lstrip("\ufeff"))), exchange)
            if not symbols:
                raise ValueError(f"The {exchange} instrument feed returned no usable symbols; retry loading the list")
            loaded_at = time.time()
            self.memory[exchange] = (loaded_at, symbols)
            temporary = None
            try:
                self.cache_dir.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.cache_dir,
                                                 suffix=".tmp", delete=False) as handle:
                    temporary = Path(handle.name)
                    json.dump({"exchange": exchange, "loadedAt": loaded_at, "symbols": symbols}, handle)
                os.replace(temporary, path)
            except OSError:
                logging.getLogger(__name__).warning("Could not persist %s instrument catalog", exchange)
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
            return symbols

    @staticmethod
    def _day(timestamp):
        return datetime.fromtimestamp(timestamp, TZ).date()
