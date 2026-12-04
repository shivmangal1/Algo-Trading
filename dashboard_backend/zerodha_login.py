"""Carry the selected broker through Kite login without mutable session state."""

import secrets
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from flask import redirect
from itsdangerous import BadData, URLSafeTimedSerializer

LOGIN_MAX_AGE = 600


def _serializer(secret):
    return URLSafeTimedSerializer(secret, salt="shiv-zerodha-login-v1")


def _cookie_name(broker_id):
    return f"shiv_zerodha_login_{broker_id}"


def login_redirect(login_url, broker_id, secret, secure=True):
    nonce = secrets.token_urlsafe(32)
    state = _serializer(secret).dumps({"broker_id": broker_id, "nonce": nonce})
    parts = urlsplit(login_url)
    params = dict(parse_qsl(parts.query))
    params["redirect_params"] = urlencode({"auth_state": state})
    response = redirect(urlunsplit(parts._replace(query=urlencode(params))))
    response.set_cookie(_cookie_name(broker_id), nonce, max_age=LOGIN_MAX_AGE,
                        secure=secure, httponly=True, samesite="Lax", path="/broker/callback")
    return response


def callback_broker_id(state, cookies, secret):
    try:
        payload = _serializer(secret).loads(state, max_age=LOGIN_MAX_AGE)
    except BadData as exc:
        raise ValueError("Zerodha login expired or was invalid. Click Initialize and log in again.") from exc
    if not isinstance(payload, dict):
        raise ValueError("Invalid Zerodha login state. Click Initialize and log in again.")
    broker_id, nonce = payload.get("broker_id"), payload.get("nonce")
    if type(broker_id) is not int or broker_id <= 0 or not isinstance(nonce, str) or not nonce:
        raise ValueError("Invalid Zerodha login state. Click Initialize and log in again.")
    expected = cookies.get(_cookie_name(broker_id), "")
    if not expected or not secrets.compare_digest(nonce, expected):
        raise ValueError("Zerodha login session was lost. Click Initialize and complete login in the same browser.")
    return broker_id


def clear_login_cookie(response, broker_id, secure=True):
    response.delete_cookie(_cookie_name(broker_id), path="/broker/callback",
                           secure=secure, httponly=True, samesite="Lax")
    return response
