"""Small DhanHQ v2 client: account funds (margin), token renewal and TOTP login.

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
