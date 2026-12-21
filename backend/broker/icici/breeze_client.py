"""Small ICICI Direct Breeze client: login session, funds, demat holdings and open positions.

Docs: https://api.icicidirect.com/breezeapi/documents/index.html. Raw HTTP, not the breeze-connect SDK, which
downloads a large contract file every time it is imported. READ-ONLY: nothing here places, changes or cancels orders.

Login, once a day:
  1. Open login_url(api_key) and log in at ICICI (user ID, password, OTP/TOTP).
  2. ICICI sends the browser to the app's redirect URL with `?apisession=...` (the docs call it API_Session).
  3. customer_details(api_key, api_session) turns it into the session_token every other call signs with.

Signed calls send X-Checksum = "token " + sha256(timestamp + compact JSON body + secret key), with the timestamp
in X-Timestamp (UTC, "YYYY-MM-DDTHH:MM:SS.000Z"; ICICI refuses it after 60 seconds). GET requests carry a body.
"""
from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qs, quote, urlparse

import requests

LOGIN_URL = "https://api.icicidirect.com/apiuser/login?api_key="
API_URL = "https://api.icicidirect.com/breezeapi/api/v1"
HISTORY_URL = "https://breezeapi.icicidirect.com/api/v2/historicalcharts"
TIMEOUT = 15

FUND_FIELDS = {
    "bankBalance": "total_bank_balance",
    "allocatedEquity": "allocated_equity",
    "allocatedFno": "allocated_fno",
    "blockedEquity": "block_by_trade_equity",
    "blockedFno": "block_by_trade_fno",
    "blockedBalance": "block_by_trade_balance",
    "unallocated": "unallocated_balance",
}


class IciciError(RuntimeError):
    """A Breeze API call failed; the message is safe to show to the user."""


def login_url(api_key: str) -> str:
    return LOGIN_URL + quote(api_key.strip(), safe="")


def clean_session(text: str) -> str:
    """Accept either the bare API session value or the whole address ICICI redirected to."""
    text = (text or "").strip()
    if "://" in text or "=" in text:
        # a full address, "?apisession=..." or just "apisession=..."
        query = parse_qs(urlparse(text).query if "://" in text else text.split("?", 1)[-1])
        for name, values in query.items():
            if name.lower() in ("apisession", "api_session") and values and values[0].strip():
                return values[0].strip()
        raise IciciError("No API session found in that address. Log in at ICICI again and copy the new address.")
    return text


def _number(value: Any) -> float:
    try:
        return float(str(value).replace(",", "")) if value not in (None, "") else 0.0
    except (TypeError, ValueError):
        return 0.0


def _body(response: requests.Response) -> Any:
    """The `Success` part of a Breeze reply, or IciciError with ICICI's message."""
    try:
        body = response.json()
    except ValueError as exc:
        raise IciciError(f"ICICI returned HTTP {response.status_code} with an unreadable body") from exc
    if not isinstance(body, dict):
        raise IciciError("ICICI returned an unexpected response")
    status = body.get("Status")
    error = body.get("Error")
    if response.status_code == 401 or status == 401:
        raise IciciError("ICICI session has expired. Log in at ICICI Direct again.")
    if error or response.status_code >= 400 or (status not in (None, 200, "200")):
        text = str(error or f"HTTP {status or response.status_code}")
        if "session" in text.lower() or "invalid user" in text.lower():
            text += ". Log in at ICICI Direct again."
        raise IciciError(text)
    return body.get("Success")


def customer_details(api_key: str, api_session: str, session: requests.Session | None = None) -> dict[str, Any]:
    """Exchange the API session from the login redirect for the session token (unsigned call)."""
    http = session or requests
    payload = json.dumps({"SessionToken": api_session, "AppKey": api_key})
    response = http.request("GET", f"{API_URL}/customerdetails", headers={"Content-Type": "application/json"},
                            data=payload, timeout=TIMEOUT)
    success = _body(response)
    if not isinstance(success, dict) or not success.get("session_token"):
        raise IciciError("ICICI did not return a session token. The API session may be used or expired: log in again.")
    segments = success.get("segments_allowed") if isinstance(success.get("segments_allowed"), dict) else {}
    return {
        "sessionToken": str(success["session_token"]),
        "userId": str(success.get("idirect_userid") or ""),
        "userName": str(success.get("idirect_user_name") or ""),
        "lastLogin": str(success.get("idirect_lastlogin_time") or ""),
        "segments": [name for name, flag in segments.items() if str(flag).upper() in ("Y", "YES", "TRUE", "1")],
    }


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()[:19] + ".000Z"


def _signed(method: str, path: str, api_key: str, secret: str, session_token: str,
            body: dict[str, Any] | None = None, session: requests.Session | None = None) -> Any:
    http = session or requests
    payload = json.dumps(body or {}, separators=(",", ":"))
    stamp = _timestamp()
    headers = {
        "Content-Type": "application/json",
        "X-Checksum": "token " + hashlib.sha256((stamp + payload + secret).encode("utf-8")).hexdigest(),
        "X-Timestamp": stamp,
        "X-AppKey": api_key,
        "X-SessionToken": session_token,
    }
    return _body(http.request(method, f"{API_URL}/{path}", headers=headers, data=payload, timeout=TIMEOUT))


def _one(success: Any, what: str) -> dict[str, Any]:
    if isinstance(success, list):
        success = success[0] if success else {}
    if not isinstance(success, dict):
        raise IciciError(f"ICICI returned no {what}")
    return success


def margin(api_key: str, secret: str, session_token: str, exchange: str = "NFO",
           session: requests.Session | None = None) -> dict[str, float]:
    """Trading limit of one segment: `limit` (ICICI's cash_limit, includes collateral), `blocked` by open trades."""
    success = _one(_signed("GET", "margin", api_key, secret, session_token, {"exchange_code": exchange}, session=session), "margin")
    # limit_list holds the settlement obligations; ICICI's positions screen shows their total as "Margin on Position"
    entries = success.get("limit_list") if isinstance(success.get("limit_list"), list) else []
    on_positions = -sum(_number(entry.get("amount")) for entry in entries if isinstance(entry, dict))
    return {"limit": _number(success.get("cash_limit")), "blocked": _number(success.get("block_by_trade")),
            "allocated": _number(success.get("amount_allocated")), "onPositions": on_positions}


def funds(api_key: str, secret: str, session_token: str, session: requests.Session | None = None) -> dict[str, float]:
    """Bank balance and segment allocations (funds API) plus the F&O margin (margin API).

    `free` = F&O limit minus what open trades block: what is left for new F&O trades. The funds API alone is not
    enough: with margin from pledged shares its bank balance is 0 while the F&O limit is lakhs.
    Two API calls (ICICI allows 5000 a day), so callers cache the result.
    """
    success = _one(_signed("GET", "funds", api_key, secret, session_token, session=session), "funds")
    result = {key: _number(success.get(field)) for key, field in FUND_FIELDS.items()}
    fno = margin(api_key, secret, session_token, "NFO", session=session)
    result["fnoLimit"], result["fnoBlocked"], result["positionMargin"] = fno["limit"], fno["blocked"], fno["onPositions"]
    result["free"] = fno["limit"] - fno["blocked"]
    return result


def demat_holdings(api_key: str, secret: str, session_token: str, session: requests.Session | None = None) -> list[dict[str, Any]]:
    """Shares in the demat account: symbol (ICICI stock code), ISIN, total / free / blocked quantity."""
    rows = _signed("GET", "dematholdings", api_key, secret, session_token, session=session) or []
    return [{
        "symbol": str(row.get("stock_code") or ""),
        "isin": str(row.get("stock_ISIN") or ""),
        "quantity": _number(row.get("quantity")),
        "available": _number(row.get("demat_avail_quantity")),
        "blocked": _number(row.get("blocked_quantity")),
    } for row in rows if isinstance(row, dict)]


def _expiry_iso(text: Any) -> str:
    """ICICI writes expiries as "29-Dec-2026"; return "2026-12-29" ("" when absent or unreadable)."""
    try:
        return datetime.strptime(str(text).strip()[:11], "%d-%b-%Y").date().isoformat()
    except ValueError:
        return ""


def positions(api_key: str, secret: str, session_token: str, session: requests.Session | None = None) -> list[dict[str, Any]]:
    """Open positions (equity, futures, options). ICICI often leaves `pnl` empty, so it is worked out from the LTP."""
    rows = _signed("GET", "portfoliopositions", api_key, secret, session_token, session=session) or []
    result = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        action = str(row.get("action") or "")
        quantity, average, ltp = _number(row.get("quantity")), _number(row.get("average_price")), _number(row.get("ltp"))
        sign = -1 if action.lower() == "sell" else 1
        reported = row.get("pnl")
        result.append({
            "symbol": str(row.get("stock_code") or ""),
            "segment": str(row.get("segment") or ""),
            "product": str(row.get("product_type") or ""),
            "expiry": str(row.get("expiry_date") or ""),
            "expiryDate": _expiry_iso(row.get("expiry_date")),
            "strike": _number(row.get("strike_price")),
            "right": str(row.get("right") or ""),
            "action": action,
            "quantity": quantity,
            "averagePrice": average,
            "ltp": ltp,
            "pnl": _number(reported) if reported not in (None, "") else ((ltp - average) * quantity * sign if ltp else 0.0),
        })
    return result


def orders(api_key: str, secret: str, session_token: str, start: datetime, end: datetime, exchange: str = "NFO",
           session: requests.Session | None = None) -> list[dict[str, Any]]:
    """Orders placed between `start` and `end` (newest first): status, side, contract, quantity, price."""
    body = {"exchange_code": exchange, "from_date": start.strftime("%Y-%m-%dT00:00:00.000Z"),
            "to_date": end.strftime("%Y-%m-%dT23:59:59.000Z")}
    rows = _signed("GET", "order", api_key, secret, session_token, body, session=session) or []
    result = [{
        "orderId": str(row.get("order_id") or ""),
        "time": str(row.get("order_datetime") or ""),
        "symbol": str(row.get("stock_code") or ""),
        "product": str(row.get("product_type") or ""),
        "expiry": str(row.get("expiry_date") or ""),
        "strike": _number(row.get("strike_price")),
        "right": str(row.get("right") or ""),
        "action": str(row.get("action") or ""),
        "orderType": str(row.get("order_type") or ""),
        "quantity": _number(row.get("quantity")),
        "pendingQuantity": _number(row.get("pending_quantity")),
        "price": _number(row.get("price")),
        "averagePrice": _number(row.get("average_price")),
        "status": str(row.get("status") or ""),
        "remark": str(row.get("user_remark") or ""),
    } for row in rows if isinstance(row, dict)]

    def when(order: dict[str, Any]) -> datetime:
        try:
            return datetime.strptime(order["time"], "%d-%b-%Y %H:%M:%S")
        except ValueError:
            return datetime.min
    return sorted(result, key=when, reverse=True)


def option_chain(api_key: str, secret: str, session_token: str, stock_code: str, expiry: str, right: str,
                 session: requests.Session | None = None) -> dict[str, Any]:
    """One side ("call"/"put") of an option chain: {"spot", "strikes": {strike: {ltp, previousClose, oi, oiChange}}}.

    `expiry` is "YYYY-MM-DD". One API call for the whole side."""
    rows = _signed("GET", "optionchain", api_key, secret, session_token,
                   {"stock_code": stock_code, "exchange_code": "NFO", "product_type": "options",
                    "expiry_date": f"{expiry}T06:00:00.000Z", "right": right, "strike_price": ""}, session=session) or []
    strikes: dict[float, dict[str, float]] = {}
    spot = 0.0
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        spot = spot or _number(row.get("spot_price"))
        strikes[_number(row.get("strike_price"))] = {
            "ltp": _number(row.get("ltp")), "previousClose": _number(row.get("previous_close")),
            "oi": _number(row.get("open_interest")), "oiChange": _number(row.get("chnge_oi")),
        }
    return {"spot": spot, "strikes": strikes}


def candles(api_key: str, session_token: str, product: str, expiry: str, right: str, strike: float, start: str, end: str,
            interval: str = "30minute", stock_code: str = "NIFTY", session: requests.Session | None = None) -> list[dict[str, Any]]:
    """Past candles, oldest first: {day, time, open, high, low, close, volume, oi}. Expired contracts included.

    `product`: "options" (with `right` "call"/"put" and `strike`), "futures", or "cash" (the index). Dates are
    "YYYY-MM-DD", both included. No data is an empty list. A busy reply or a dropped connection is tried again."""
    params = {"stock_code": stock_code, "exch_code": "NSE" if product == "cash" else "NFO", "product_type": product,
              "from_date": f"{start}T09:15:00.000Z", "to_date": f"{end}T15:30:00.000Z", "interval": interval}
    if product != "cash":
        params["expiry_date"] = f"{expiry}T07:00:00.000Z"
    if product == "options":
        params.update(right=right, strike_price=f"{strike:g}")
    headers = {"Content-Type": "application/json", "X-SessionToken": session_token, "apikey": api_key}
    tries = 4
    for attempt in range(tries):
        try:
            rows = _body((session or requests).get(HISTORY_URL, params=params, headers=headers, timeout=TIMEOUT))
            break
        except IciciError as exc:
            if "no data" in str(exc).lower():
                return []
            if "log in" in str(exc).lower() or attempt == tries - 1:
                raise
        except requests.RequestException as exc:
            if attempt == tries - 1:
                raise IciciError("the connection was dropped several times. Try again in a minute.") from exc
        time.sleep(2 * (attempt + 1))
    out = [{"day": str(row["datetime"])[:10], "time": str(row["datetime"])[11:16],
            **{key: _number(row.get(key)) for key in ("open", "high", "low", "close", "volume")},
            "oi": _number(row.get("open_interest"))}
           for row in (rows if isinstance(rows, list) else []) if isinstance(row, dict) and row.get("datetime")]
    return sorted(out, key=lambda row: (row["day"], row["time"]))


def index_quote(api_key: str, secret: str, session_token: str, stock_code: str = "NIFTY",
                session: requests.Session | None = None) -> dict[str, Any]:
    """Index level (NSE cash quote): ltp, previous close, time of the last trade."""
    rows = _signed("GET", "quotes", api_key, secret, session_token,
                   {"stock_code": stock_code, "exchange_code": "NSE", "product_type": "cash",
                    "expiry_date": "", "right": "", "strike_price": ""}, session=session) or []
    rows = rows if isinstance(rows, list) else [rows]
    row = next((r for r in rows if isinstance(r, dict) and str(r.get("exchange_code")) == "NSE" and _number(r.get("ltp"))), None)
    if row is None:
        raise IciciError(f"ICICI returned no {stock_code} price")
    return {"ltp": _number(row.get("ltp")), "previousClose": _number(row.get("previous_close")), "time": str(row.get("ltt") or "")}
