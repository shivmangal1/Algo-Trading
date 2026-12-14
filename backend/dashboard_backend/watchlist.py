"""Stock watchlist with price alerts. Reads prices only: nothing here places orders.

The list lives in one JSON file of the account's instance folder. Alerts are checked each
time the dashboard asks for the list, so they work while the dashboard is open in a browser.
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from flask import jsonify, request

MAX_ITEMS = 100
MAX_ALERTS = 100            # history kept
MAX_NOTES = 200
QUOTE_TTL = 4.0             # seconds: several open tabs share one Kite call
REARM = 0.0025              # "every time": the price must come back 0.25% inside the level first
SIDES = ("above", "below")


def check_alerts(item: dict[str, Any], price: float, now: str) -> list[dict[str, Any]]:
    """Update the item's alert state with a new price; return the alerts it triggered."""
    hits: list[dict[str, Any]] = []
    if not price or price <= 0:
        return hits
    armed = item.setdefault("armed", {})
    for side in SIDES:
        level = item.get(side)
        if not level or item.get("status") == "triggered":
            continue
        sign = 1 if side == "above" else -1
        if armed.get(side, True):
            if (price - level) * sign >= 0:
                armed[side] = False
                item["hits"] = int(item.get("hits") or 0) + 1
                item["lastHit"] = {"side": side, "level": level, "price": price, "time": now}
                if item.get("freq") == "once":
                    item["status"] = "triggered"
                hits.append({"symbol": item["symbol"], "side": side, "level": level, "price": price,
                             "time": now, "notes": item.get("notes") or ""})
        elif (level - price) * sign >= level * REARM:
            armed[side] = True
    return hits


class WatchlistStore:
    """The JSON file, always read and written under one lock."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.lock = threading.RLock()

    def load(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"items": [], "alerts": [], "lastAlertId": 0}
        # A damaged file must fail loudly: treating it as empty would overwrite the user's list.
        data = json.loads(self.path.read_text(encoding="utf-8"))
        return {"items": data.get("items") or [], "alerts": data.get("alerts") or [],
                "lastAlertId": int(data.get("lastAlertId") or 0)}

    def save(self, data: dict[str, Any]) -> None:
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temporary, self.path)


def _level(value: Any, name: str) -> float | None:
    if value in (None, ""):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} price must be a number") from None
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{name} price must be more than zero")
    return round(number, 2)


def _settings(payload: dict[str, Any], price: float | None) -> dict[str, Any]:
    """The alert fields of a request, validated against the current price."""
    above, below = _level(payload.get("above"), "Above"), _level(payload.get("below"), "Below")
    if above and below and above <= below:
        raise ValueError("The above price must be higher than the below price")
    if price and above and above <= price:
        raise ValueError(f"The above price must be higher than the current price, {price:,.2f}")
    if price and below and below >= price:
        raise ValueError(f"The below price must be lower than the current price, {price:,.2f}")
    freq = payload.get("freq") or "every"
    if freq not in {"every", "once"}:
        raise ValueError("Choose every time or once")
    notes = str(payload.get("notes") or "").strip()
    if len(notes) > MAX_NOTES:
        raise ValueError(f"Notes can have at most {MAX_NOTES} characters")
    return {"above": above, "below": below, "freq": freq, "notes": notes}


def register_watchlist(app, db, Broker, kite_for, login_required, tz, path) -> WatchlistStore:
    store = WatchlistStore(path)
    cache: dict[int, tuple[float, frozenset, dict[str, Any]]] = {}

    def quotes_for(broker_id: Any, keys: list[str], fresh: bool = False) -> dict[str, Any]:
        """Kite quotes by "NSE:SYMBOL". Raises ValueError without a Zerodha login."""
        broker = db.session.get(Broker, broker_id) if broker_id else None
        if broker is None or broker.broker != "zerodha" or not broker.access_token:
            raise ValueError("Log in to Zerodha to see live prices")
        wanted = frozenset(keys)
        cached = cache.get(broker_id)
        if not fresh and cached and time.time() - cached[0] < QUOTE_TTL and wanted <= cached[1]:
            return cached[2]
        quotes = kite_for(broker).quote(sorted(wanted))
        if not fresh:
            cache[broker_id] = (time.time(), wanted, quotes)
        return quotes

    def view(item: dict[str, Any], quote: dict[str, Any] | None) -> dict[str, Any]:
        last = (quote or {}).get("last_price") or None
        close = ((quote or {}).get("ohlc") or {}).get("close")
        change = round(last - close, 2) if last and close else None
        return {**{key: value for key, value in item.items() if key != "armed"}, "price": last, "change": change,
                "changePct": round(change / close * 100, 2) if change is not None else None,
                "volume": (quote or {}).get("volume")}

    def current_price(broker_id: Any, key: str) -> float:
        try:
            quote = quotes_for(broker_id, [key], fresh=True).get(key)
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError(f"Could not get the price from Zerodha: {exc}") from exc
        if not quote or not quote.get("last_price"):
            raise ValueError(f"No price found for {key}")
        return float(quote["last_price"])

    @app.get("/api/watchlist")
    @login_required
    def watchlist():
        broker_id = request.args.get("brokerId", type=int)
        with store.lock:
            keys = [f"{item['exchange']}:{item['symbol']}" for item in store.load()["items"]]
        quotes: dict[str, Any] = {}
        error = None
        if keys:
            try:                                    # network call: outside the lock
                quotes = quotes_for(broker_id, keys)
            except ValueError as exc:
                error = str(exc)
            except Exception as exc:
                error = f"Prices are unavailable: {exc}"
        now = datetime.now(tz).isoformat(timespec="seconds")
        with store.lock:
            data = store.load()
            before = json.dumps(data, sort_keys=True)
            rows = []
            for item in data["items"]:
                quote = quotes.get(f"{item['exchange']}:{item['symbol']}")
                for hit in check_alerts(item, float((quote or {}).get("last_price") or 0), now):
                    data["lastAlertId"] += 1
                    data["alerts"].append({"id": data["lastAlertId"], **hit})
                rows.append(view(item, quote))
            data["alerts"] = data["alerts"][-MAX_ALERTS:]
            if json.dumps(data, sort_keys=True) != before:
                store.save(data)
        return jsonify({"items": rows, "alerts": data["alerts"][::-1], "lastAlertId": data["lastAlertId"],
                        "time": now, "error": error})

    @app.get("/api/watchlist/price")
    @login_required
    def watchlist_price():
        symbol = str(request.args.get("symbol") or "").strip().upper()
        try:
            return jsonify({"price": current_price(request.args.get("brokerId", type=int), f"NSE:{symbol}")})
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

    @app.post("/api/watchlist")
    @login_required
    def watchlist_add():
        payload = request.get_json(silent=True) or {}
        symbol = str(payload.get("symbol") or "").strip().upper()
        if not re.fullmatch(r"[A-Z0-9&.\-]{1,40}", symbol):
            return jsonify({"error": "Choose a stock from the list"}), 400
        try:
            settings = _settings(payload, current_price(payload.get("brokerId"), f"NSE:{symbol}"))
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        with store.lock:
            data = store.load()
            if any(item["symbol"] == symbol for item in data["items"]):
                return jsonify({"error": f"{symbol} is already in your watchlist"}), 409
            if len(data["items"]) >= MAX_ITEMS:
                return jsonify({"error": f"A watchlist can have at most {MAX_ITEMS} stocks"}), 400
            item = {"id": uuid.uuid4().hex[:12], "symbol": symbol, "exchange": "NSE",
                    "name": str(payload.get("name") or "").strip()[:120],
                    "added": datetime.now(tz).isoformat(timespec="seconds"),
                    "status": "active", "armed": {}, "hits": 0, "lastHit": None, **settings}
            data["items"].append(item)
            store.save(data)
        return jsonify({"item": view(item, None)}), 201

    @app.put("/api/watchlist/<item_id>")
    @login_required
    def watchlist_edit(item_id: str):
        payload = request.get_json(silent=True) or {}
        with store.lock:
            found = next((item for item in store.load()["items"] if item["id"] == item_id), None)
        if found is None:
            return jsonify({"error": "This stock is no longer in your watchlist"}), 404
        try:
            settings = _settings(payload, None)
            levels = {side: settings[side] for side in SIDES}
            unchanged = settings["freq"] == found["freq"] and all(levels[side] == found.get(side) for side in SIDES)
            if not unchanged:                       # a note can be edited without a price
                settings = _settings(payload, current_price(payload.get("brokerId"), f"{found['exchange']}:{found['symbol']}"))
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        with store.lock:
            data = store.load()
            item = next((item for item in data["items"] if item["id"] == item_id), None)
            if item is None:
                return jsonify({"error": "This stock is no longer in your watchlist"}), 404
            item.update(settings)
            if not unchanged:                       # new levels: the alert starts again
                item.update(status="active", armed={})
            store.save(data)
        return jsonify({"item": view(item, None)})

    @app.delete("/api/watchlist/<item_id>")
    @login_required
    def watchlist_remove(item_id: str):
        with store.lock:
            data = store.load()
            data["items"] = [item for item in data["items"] if item["id"] != item_id]
            store.save(data)
        return jsonify({"ok": True})

    return store
