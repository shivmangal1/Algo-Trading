"""Small DhanHQ v2 client: funds, holdings, positions, orders (all read-only), token renewal and login.

Docs: https://docs.dhanhq.co (API v2). Every call sends the 24-hour access token in the
`access-token` header. Nothing here places orders.
"""
from __future__ import annotations

import base64
import json
from datetime import datetime, timezone
from typing import Any

import requests

API_URL = "https://api.dhan.co/v2"
AUTH_URL = "https://auth.dhan.co"
TIMEOUT = 15

# Dhan spells two fund fields this way in its API ("availabelBalance", "receiveableAmount").
FUND_FIELDS = {
    "available": "availabelBalance",
    "sodLimit": "sodLimit",
    "collateral": "collateralAmount",
    "receivable": "receiveableAmount",
    "utilized": "utilizedAmount",
    "blockedPayout": "blockedPayoutAmount",
    "withdrawable": "withdrawableBalance",
}


class DhanError(RuntimeError):
    """A Dhan API call failed; the message is safe to show to the user."""


def _error_text(response: requests.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        body = {}
    if isinstance(body, dict):
        code = body.get("errorCode") or ""
        message = body.get("errorMessage") or body.get("message") or body.get("remarks") or ""
        if isinstance(message, dict):
            message = message.get("error_message") or json.dumps(message)
        if code in ("DH-901", "807", "808") or response.status_code == 401:
            return "Dhan access token is invalid or expired. Generate a new one on web.dhan.co."
        if message:
            return f"{message} ({code})" if code else str(message)
    return f"Dhan returned HTTP {response.status_code}"


def _check(response: requests.Response) -> dict[str, Any]:
    if response.status_code >= 400:
        raise DhanError(_error_text(response))
    try:
        body = response.json()
    except ValueError as exc:
        raise DhanError("Dhan returned an unreadable response") from exc
    if not isinstance(body, dict):
        raise DhanError("Dhan returned an unexpected response")
    if body.get("status") == "failure" or body.get("errorCode"):
        raise DhanError(_error_text(response))
    return body


def fund_limit(access_token: str, session: requests.Session | None = None) -> dict[str, float]:
    """Margin and balances: available, SOD limit, collateral, receivable, utilized, blocked payout, withdrawable."""
    http = session or requests
    body = _check(http.get(f"{API_URL}/fundlimit", headers={"access-token": access_token, "Accept": "application/json"}, timeout=TIMEOUT))
    funds: dict[str, float] = {}
    for key, field in FUND_FIELDS.items():
        try:
            funds[key] = float(body.get(field) or 0)
        except (TypeError, ValueError):
            funds[key] = 0.0
    return funds


def _num(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _rows(response: requests.Response) -> list[dict[str, Any]]:
    """A list reply (holdings, positions, orders). Dhan answers 'nothing there' with an error, which means []."""
    if response.status_code < 400:
        try:
            body = response.json()
        except ValueError as exc:
            raise DhanError("Dhan returned an unreadable response") from exc
        if isinstance(body, list):
            return [row for row in body if isinstance(row, dict)]
        if isinstance(body, dict) and not (body.get("errorCode") or body.get("status") == "failure"):
            data = body.get("data")
            return [row for row in data if isinstance(row, dict)] if isinstance(data, list) else []
    try:
        body = response.json()
    except ValueError:
        body = {}
    text = str(body.get("errorMessage") or "") if isinstance(body, dict) else ""
    if isinstance(body, dict) and (body.get("errorCode") == "DH-1111" or "no holding" in text.lower() or "no data" in text.lower()):
        return []
    raise DhanError(_error_text(response))


def _get_rows(path: str, access_token: str, session: requests.Session | None) -> list[dict[str, Any]]:
    http = session or requests
    return _rows(http.get(f"{API_URL}/{path}", headers={"access-token": access_token, "Accept": "application/json"}, timeout=TIMEOUT))


def holdings(access_token: str, session: requests.Session | None = None) -> list[dict[str, Any]]:
    """Demat holdings with cost, last price, value and P&L (P&L worked out here: Dhan does not send it)."""
    result = []
    for row in _get_rows("holdings", access_token, session):
        quantity = int(_num(row.get("totalQty")))
        average, ltp = _num(row.get("avgCostPrice")), _num(row.get("lastTradedPrice"))
        result.append({
            "symbol": str(row.get("tradingSymbol") or ""), "isin": str(row.get("isin") or ""),
            "exchange": str(row.get("exchange") or ""), "securityId": str(row.get("securityId") or ""),
            "quantity": quantity, "dpQuantity": int(_num(row.get("dpQty"))), "t1Quantity": int(_num(row.get("t1Qty"))),
            "availableQuantity": int(_num(row.get("availableQty"))), "collateralQuantity": int(_num(row.get("collateralQty"))),
            "averagePrice": average, "ltp": ltp, "invested": average * quantity, "value": ltp * quantity,
            "pnl": (ltp - average) * quantity if ltp else 0.0,
        })
    return sorted(result, key=lambda row: row["symbol"])


def positions(access_token: str, session: requests.Session | None = None) -> list[dict[str, Any]]:
    """Today's positions (open and closed), every segment."""
    result = []
    for row in _get_rows("positions", access_token, session):
        result.append({
            "symbol": str(row.get("tradingSymbol") or ""), "securityId": str(row.get("securityId") or ""),
            "segment": str(row.get("exchangeSegment") or ""), "product": str(row.get("productType") or ""),
            "positionType": str(row.get("positionType") or ""), "netQuantity": int(_num(row.get("netQty"))),
            "buyQuantity": int(_num(row.get("buyQty"))), "sellQuantity": int(_num(row.get("sellQty"))),
            "buyAverage": _num(row.get("buyAvg")), "sellAverage": _num(row.get("sellAvg")), "costPrice": _num(row.get("costPrice")),
            "carryForwardQuantity": int(_num(row.get("carryForwardBuyQty")) - _num(row.get("carryForwardSellQty"))),
            "dayBuyQuantity": int(_num(row.get("dayBuyQty"))), "daySellQuantity": int(_num(row.get("daySellQty"))),
            "realized": _num(row.get("realizedProfit")), "unrealized": _num(row.get("unrealizedProfit")),
            "pnl": _num(row.get("realizedProfit")) + _num(row.get("unrealizedProfit")),
            "expiry": str(row.get("drvExpiryDate") or "") if str(row.get("drvExpiryDate") or "") not in ("", "0001-01-01") else "",
            "optionType": str(row.get("drvOptionType") or ""), "strike": _num(row.get("drvStrikePrice")),
        })
    return sorted(result, key=lambda row: (row["netQuantity"] == 0, row["segment"], row["symbol"]))


def orders(access_token: str, session: requests.Session | None = None) -> list[dict[str, Any]]:
    """Today's order book, newest first (Dhan keeps only the current day)."""
    result = []
    for row in _get_rows("orders", access_token, session):
        result.append({
            "orderId": str(row.get("orderId") or ""), "time": str(row.get("updateTime") or row.get("createTime") or ""),
            "symbol": str(row.get("tradingSymbol") or ""), "segment": str(row.get("exchangeSegment") or ""),
            "product": str(row.get("productType") or ""), "side": str(row.get("transactionType") or ""),
            "orderType": str(row.get("orderType") or ""), "quantity": int(_num(row.get("quantity"))),
            "filledQuantity": int(_num(row.get("filledQty"))), "price": _num(row.get("price")),
            "averagePrice": _num(row.get("averageTradedPrice")), "status": str(row.get("orderStatus") or ""),
            "remark": str(row.get("omsErrorDescription") or ""),
        })
    return sorted(result, key=lambda row: row["time"], reverse=True)


def profile(access_token: str, session: requests.Session | None = None) -> dict[str, Any]:
    """Token validity, active segments, DDPI / MTF / data plan status."""
    http = session or requests
    body = _check(http.get(f"{API_URL}/profile", headers={"access-token": access_token, "Accept": "application/json"}, timeout=TIMEOUT))
    return {
        "clientId": str(body.get("dhanClientId") or ""), "tokenValidity": str(body.get("tokenValidity") or ""),
        "segments": [part.strip() for part in str(body.get("activeSegment") or "").split(",") if part.strip()],
        "ddpi": str(body.get("ddpi") or ""), "mtf": str(body.get("mtf") or ""), "dataPlan": str(body.get("dataPlan") or ""),
    }


def _token_result(body: dict[str, Any]) -> dict[str, Any]:
    token = str(body.get("accessToken") or "")
    if not token:
        raise DhanError("Dhan did not return an access token")
    return {
        "accessToken": token,
        "expiryTime": body.get("expiryTime") or token_expiry(token),
        "clientId": str(body.get("dhanClientId") or ""),
        "clientName": str(body.get("dhanClientName") or ""),
        "ucc": str(body.get("dhanClientUcc") or ""),
        "ddpi": body.get("givenPowerOfAttorney"),
    }


def renew_token(access_token: str, client_id: str, session: requests.Session | None = None) -> dict[str, Any]:
    """Extend an active token by another 24 hours (an expired token cannot be renewed)."""
    http = session or requests
    response = http.get(f"{API_URL}/RenewToken", headers={"access-token": access_token, "dhanClientId": client_id}, timeout=TIMEOUT)
    return _token_result(_check(response))


def generate_token(client_id: str, pin: str, totp: str, session: requests.Session | None = None) -> dict[str, Any]:
    """Log in with client ID, PIN and a current TOTP code: a fresh 24-hour token."""
    http = session or requests
    response = http.post(f"{AUTH_URL}/app/generateAccessToken",
                         params={"dhanClientId": client_id, "pin": pin, "totp": totp}, timeout=TIMEOUT)
    return _token_result(_check(response))


# ---- Login with API key + secret ("consent" flow, valid 12 months; Dhan allows 25 consents a day):
#   1. generate_consent()  -> consentAppId
#   2. browser: consent_login_url(consentAppId); the user logs in at Dhan (PIN / OTP)
#   3. Dhan redirects to the app's Redirect URL with ?tokenId=...; consume_consent(tokenId) -> 24-hour access token

def generate_consent(client_id: str, api_key: str, api_secret: str, session: requests.Session | None = None) -> str:
    http = session or requests
    response = http.post(f"{AUTH_URL}/app/generate-consent", params={"client_id": client_id},
                         headers={"app_id": api_key, "app_secret": api_secret, "Accept": "application/json"}, timeout=TIMEOUT)
    consent = str(_check(response).get("consentAppId") or "")
    if not consent:
        raise DhanError("Dhan did not start a login. Check the API key and secret.")
    return consent


def consent_login_url(consent_app_id: str) -> str:
    return f"{AUTH_URL}/login/consentApp-login?consentAppId={consent_app_id}"


def consume_consent(token_id: str, api_key: str, api_secret: str, session: requests.Session | None = None) -> dict[str, Any]:
    http = session or requests
    response = http.post(f"{AUTH_URL}/app/consumeApp-consent", params={"tokenId": token_id},
                         headers={"app_id": api_key, "app_secret": api_secret, "Accept": "application/json"}, timeout=TIMEOUT)
    return _token_result(_check(response))


def clean_token_id(text: str) -> str:
    """Accept the bare tokenId or the whole address Dhan redirected to (…?tokenId=…)."""
    text = (text or "").strip()
    if "tokenid=" in text.lower():
        from urllib.parse import parse_qs, urlparse
        query = parse_qs(urlparse(text).query if "://" in text else text.split("?", 1)[-1])
        for name, values in query.items():
            if name.lower() == "tokenid" and values and values[0].strip():
                return values[0].strip()
        raise DhanError("No tokenId found in that address. Log in at Dhan again.")
    return text


def totp_secret_valid(secret: str) -> bool:
    """A TOTP secret is Base32 (letters A-Z, digits 2-7), usually 16-32+ characters - not the 6-digit code."""
    cleaned = (secret or "").replace(" ", "").rstrip("=").upper()
    return len(cleaned) >= 16 and all(ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567" for ch in cleaned)


def token_expiry(access_token: str) -> str | None:
    """Expiry of a Dhan JWT access token as ISO time (UTC), read from its `exp` claim without verifying it."""
    try:
        payload = access_token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return datetime.fromtimestamp(int(claims["exp"]), tz=timezone.utc).isoformat()
    except (IndexError, KeyError, TypeError, ValueError):
        return None


def token_client_id(access_token: str) -> str | None:
    """The Dhan client ID inside a JWT access token, if present."""
    try:
        payload = access_token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        value = claims.get("dhanClientId")
        return str(value) if value else None
    except (IndexError, KeyError, TypeError, ValueError, AttributeError):
        return None
