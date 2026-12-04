"""Validation and broker adapters for explicit dashboard order actions.

No mutation is retried: a lost response can still mean the broker accepted it.
Kotak wire fields follow the official SDK's services/order.py,
services/modify_order.py and settings.py in Kotak-Neo/kotak-neo-python.
"""
from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from typing import Any

import requests

from networking import build_user_requests_session, configure_kite_client


EXCHANGES = {"NSE", "BSE", "NFO", "BFO", "MCX", "CDS"}
PRODUCTS = {"MIS", "CNC", "NRML", "MTF"}
ORDER_TYPES = {"MARKET", "LIMIT", "SL", "SL-M"}
PENDING_STATUSES = {"OPEN", "TRIGGER PENDING", "PENDING", "AMO REQ RECEIVED", "PARTIALLY FILLED"}
_SEGMENTS = {"NSE": "nse_cm", "BSE": "bse_cm", "NFO": "nse_fo", "BFO": "bse_fo", "MCX": "mcx_fo"}
_ALIASES = {"tradingSymbol": "tradingsymbol", "trading_symbol": "tradingsymbol", "symbol": "tradingsymbol",
            "transactionType": "transaction_type", "side": "transaction_type", "orderType": "order_type",
            "triggerPrice": "trigger_price", "limitPrice": "price"}


def _canonical_payload(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, Mapping):
        raise ValueError("Order must be a JSON object")
    result = dict(payload)
    for alias, canonical in _ALIASES.items():
        if alias in result:
            if canonical in result and result[canonical] != result[alias]:
                raise ValueError(f"Conflicting values for {canonical}")
            result[canonical] = result.pop(alias)
    return result


def _choice(value: Any, field: str, choices: set[str]) -> str:
    if not isinstance(value, str) or value.strip().upper() not in choices:
        raise ValueError(f"Invalid {field}; choose {', '.join(sorted(choices))}")
    return value.strip().upper()


def _quantity(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError("Quantity must be a positive whole number of units")
    if isinstance(value, str) and not re.fullmatch(r"[0-9]+", value.strip()):
        raise ValueError("Quantity must be a positive whole number of units")
    quantity = int(value)
    if quantity <= 0:
        raise ValueError("Quantity must be a positive whole number of units")
    return quantity


def _price(value: Any, field: str, required: bool) -> float:
    if value is None or value == "":
        value = 0
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ValueError(f"{field} must be a finite {'positive' if required else 'non-negative'} number")
    try:
        price = float(value)
    except (ValueError, OverflowError) as exc:
        raise ValueError(f"Invalid {field}") from exc
    if not math.isfinite(price) or price < 0 or (required and price == 0):
        raise ValueError(f"{field} must be a finite {'positive' if required else 'non-negative'} number")
    return price


def normalize_order(payload: Any) -> dict[str, Any]:
    """Validate an order without reading credentials or contacting a broker."""
    data = _canonical_payload(payload)
    symbol = data.get("tradingsymbol")
    if not isinstance(symbol, str) or not symbol.strip() or len(symbol.strip()) > 100:
        raise ValueError("Trading symbol is required")
    if any(ord(char) < 32 for char in symbol):
        raise ValueError("Invalid trading symbol")
    side = _choice(data.get("transaction_type"), "transaction type", {"BUY", "SELL"})
    order_type = _choice(data.get("order_type", "MARKET"), "order type", ORDER_TYPES)
    price = _price(data.get("price"), "Limit price", order_type in {"LIMIT", "SL"})
    trigger = _price(data.get("trigger_price"), "SL trigger price", order_type in {"SL", "SL-M"})
    if order_type == "SL" and ((side == "BUY" and price < trigger) or (side == "SELL" and price > trigger)):
        raise ValueError("SL BUY limit price must be at least its trigger; SL SELL limit price must be at most its trigger")
    variety = data.get("variety", "regular")
    if not isinstance(variety, str) or variety.lower() != "regular":
        raise ValueError("Only regular orders are supported")
    return {
        "tradingsymbol": symbol.strip().upper(),
        "exchange": _choice(data.get("exchange"), "exchange", EXCHANGES),
        "transaction_type": side,
        "quantity": _quantity(data.get("quantity")),
        "product": _choice(data.get("product", "NRML"), "product", PRODUCTS),
        "order_type": order_type,
        "price": price if order_type in {"LIMIT", "SL"} else 0.0,
        "trigger_price": trigger if order_type in {"SL", "SL-M"} else 0.0,
        "validity": _choice(data.get("validity", "DAY"), "validity", {"DAY"}),
        "variety": "regular",
    }


def _broker(profile: Any) -> str:
    broker = str(profile.broker).lower()
    if broker not in {"zerodha", "kotak"}:
        raise ValueError("Manual orders are supported for Zerodha and Kotak")
    return broker


def _kite(profile: Any, client: Any) -> Any:
    if client is not None:
        return client
    if not profile.api_key or not profile.access_token:
        raise ValueError("Broker initialization required")
    from kiteconnect import KiteConnect
    client = KiteConnect(api_key=profile.api_key)
    configure_kite_client(client, username=getattr(profile, "dashboard_user", None))
    client.set_access_token(profile.access_token)
    return client


def _kotak_request(profile: Any, path: str, body: dict[str, str] | None = None) -> dict[str, Any]:
    credentials = profile.credentials
    if not all(credentials.get(key) for key in ("baseUrl", "finalToken", "sid")):
        raise ValueError("Kotak initialization required")
    headers = {"Auth": credentials["finalToken"], "Sid": credentials["sid"],
               "neo-fin-key": "neotradeapi", "Content-Type": "application/x-www-form-urlencoded"}
    if credentials.get("consumerKey"):
        headers["Authorization"] = credentials["consumerKey"]
    url = str(credentials["baseUrl"]).rstrip("/") + path
    http = build_user_requests_session(profile.id, broker="kotak", username=getattr(profile, "dashboard_user", None))
    try:
        if body is None:
            response = http.get(url, headers=headers, timeout=15)
        else:
            response = http.post(url, headers=headers, data={"jData": json.dumps(body, separators=(",", ":"))}, timeout=15)
        result = response.json()
    except requests.RequestException as exc:
        raise RuntimeError("Kotak request failed; refresh the order book before retrying") from exc
    except ValueError as exc:
        raise RuntimeError("Kotak returned an invalid response; refresh the order book before retrying") from exc
    finally:
        http.close()
    if response.status_code not in (200, 201) or not isinstance(result, dict) or str(result.get("stat", "")).lower() != "ok":
        # Do not include response bodies or headers: broker errors can echo credentials.
        raise RuntimeError(f"Kotak rejected the request (HTTP {response.status_code}); check the broker order book or reconnect")
    return result


def _number(value: Any) -> float:
    try:
        result = float(value or 0)
        return result if math.isfinite(result) else 0.0
    except (TypeError, ValueError, OverflowError):
        return 0.0


def _normalize_row(profile: Any, row: Mapping[str, Any]) -> dict[str, Any]:
    kotak = _broker(profile) == "kotak"
    exchange = str(row.get("exSeg" if kotak else "exchange") or "").upper()
    exchange = {value.upper(): key for key, value in _SEGMENTS.items()}.get(exchange, exchange)
    status = str(row.get("ordSt" if kotak else "status") or "UNKNOWN").upper().replace("_", " ")
    status = {"COMPLETED": "COMPLETE", "TRADED": "COMPLETE", "EXECUTED": "COMPLETE", "FILLED": "COMPLETE",
              "CANCELED": "CANCELLED", "TRIGGERPENDING": "TRIGGER PENDING", "PARTIALLYFILLED": "PARTIALLY FILLED"}.get(status, status)
    side = str(row.get("trnsTp" if kotak else "transaction_type") or "").upper()
    order_type = str(row.get("prcTp" if kotak else "order_type") or "").upper()
    return {
        "order_id": str(row.get("nOrdNo" if kotak else "order_id") or ""),
        "broker_id": profile.id,
        "source": "Kotak Live" if kotak else "Zerodha Live",
        "tradingsymbol": str((row.get("trdSym") or row.get("sym")) if kotak else row.get("tradingsymbol") or ""),
        "exchange": exchange,
        "transaction_type": {"B": "BUY", "S": "SELL"}.get(side, side),
        "quantity": int(_number(row.get("qty" if kotak else "quantity"))),
        "filled_quantity": int(_number((row.get("fldQty") or row.get("flQty")) if kotak else row.get("filled_quantity"))),
        "product": str(row.get("prod" if kotak else "product") or "").upper(),
        "order_type": {"MKT": "MARKET", "L": "LIMIT"}.get(order_type, order_type),
        "price": _number(row.get("prc" if kotak else "price")),
        "trigger_price": _number(row.get("trgPrc" if kotak else "trigger_price")),
        "status": status,
        "variety": ("amo" if str(row.get("amo", row.get("am", ""))).upper() == "YES" else "regular") if kotak else row.get("variety", "regular"),
        "order_timestamp": (row.get("ordDtTm") or row.get("flDtTm") or row.get("exTm")) if kotak else row.get("order_timestamp"),
        "average_price": _number(row.get("avgPrc" if kotak else "average_price")),
    }


def fetch_orders(profile: Any, kite: Any = None) -> list[dict[str, Any]]:
    rows = _kite(profile, kite).orders() if _broker(profile) == "zerodha" else _kotak_request(profile, "/quick/user/orders").get("data", [])
    if not isinstance(rows, list):
        raise RuntimeError("Broker returned an invalid order book")
    return [_normalize_row(profile, row) for row in rows if isinstance(row, Mapping)]


def _kotak_fields(order: dict[str, Any]) -> dict[str, str]:
    if order["exchange"] not in _SEGMENTS:
        raise ValueError("This exchange is not supported for Kotak manual orders")
    return {
        "am": "NO", "dq": "0", "es": _SEGMENTS[order["exchange"]], "mp": "0", "pc": order["product"],
        "pf": "N", "pr": str(order["price"]), "pt": {"MARKET": "MKT", "LIMIT": "L"}.get(order["order_type"], order["order_type"]),
        "qt": str(order["quantity"]), "rt": "DAY", "tp": str(order["trigger_price"]), "ts": order["tradingsymbol"],
        "tt": "B" if order["transaction_type"] == "BUY" else "S", "os": "NEOTRADEAPI",
    }


def _order_id(value: Any) -> str:
    if isinstance(value, Mapping):
        value = value.get("nOrdNo") or value.get("order_id")
    if not isinstance(value, (str, int)) or isinstance(value, bool) or not str(value).strip():
        raise RuntimeError("Broker did not return an order ID; refresh the order book before retrying")
    return str(value).strip()


def place_order(profile: Any, payload: Any, kite: Any = None) -> str:
    order = normalize_order(payload)
    if _broker(profile) == "zerodha":
        if order["order_type"] in {"MARKET", "SL-M"}:
            order["market_protection"] = -1
        return _order_id(_kite(profile, kite).place_order(**order))
    return _order_id(_kotak_request(profile, "/quick/order/rule/ms/place", _kotak_fields(order)))


def _pending_order(profile: Any, existing: Any) -> str:
    if not isinstance(existing, Mapping):
        raise ValueError("Order was not found")
    if str(existing.get("broker_id", profile.id)) != str(profile.id):
        raise ValueError("Order belongs to another broker account")
    if str(existing.get("status", "")).upper() not in PENDING_STATUSES:
        raise ValueError("Only pending orders can be modified or cancelled")
    if existing.get("variety", "regular") != "regular":
        raise ValueError("Only regular orders can be modified or cancelled here")
    if int(_number(existing.get("filled_quantity"))) >= int(_number(existing.get("quantity"))):
        raise ValueError("The order is already fully filled")
    return _order_id(existing.get("order_id"))


def modify_order(profile: Any, existing: Any, updates: Any, kite: Any = None) -> str:
    order_id = _pending_order(profile, existing)
    updates = _canonical_payload(updates)
    for field in ("tradingsymbol", "transaction_type", "exchange", "product", "variety", "validity"):
        if field in updates and str(updates[field]).upper() != str(existing.get(field, "DAY" if field == "validity" else "regular" if field == "variety" else "")).upper():
            raise ValueError(f"Cannot change {field} on an existing order")
    order = normalize_order({**existing, **updates})
    if order["quantity"] <= int(_number(existing.get("filled_quantity"))):
        raise ValueError("Quantity must exceed the already filled quantity")
    if _broker(profile) == "zerodha":
        fields = {key: order[key] for key in ("quantity", "price", "order_type", "trigger_price", "validity")}
        if order["order_type"] in {"MARKET", "SL-M"}:
            fields["market_protection"] = -1
        return _order_id(_kite(profile, kite).modify_order(variety="regular", order_id=order_id, **fields))
    fields = _kotak_fields(order)
    body = {key: fields[key] for key in ("mp", "dq", "pr", "pt", "am", "tp", "qt", "os")}
    body.update(no=order_id, vd=fields["rt"])
    return _order_id(_kotak_request(profile, "/quick/order/vr/modify", body))


def cancel_order(profile: Any, existing: Any, kite: Any = None) -> str:
    order_id = _pending_order(profile, existing)
    if _broker(profile) == "zerodha":
        return _order_id(_kite(profile, kite).cancel_order(variety="regular", order_id=order_id))
    return _order_id(_kotak_request(profile, "/quick/order/cancel", {"on": order_id, "am": "NO"}))
