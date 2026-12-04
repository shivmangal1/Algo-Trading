"""Account routing over isolated instances of the existing dashboard.

The legacy account keeps its original files. Additional accounts execute the
dashboard in separate module namespaces: no query filters can accidentally expose
another account's brokers, orders, strategies, credentials, or in-memory state.
Only public instrument catalogues and application code are shared.
"""
from __future__ import annotations

import importlib.util
import io
import os
import secrets
import sys
from types import ModuleType

from werkzeug.wrappers import Request


def load_account(source: ModuleType, *, username: str, password: str,
                 instance_dir, trades_dir) -> ModuleType:
    name = f"dashboard_backend._account_{username}"
    spec = importlib.util.spec_from_file_location(name, source.__file__)
    module = importlib.util.module_from_spec(spec)
    module._TENANT_CONFIG = {
        "username": username, "password": password,
        "instance_dir": instance_dir, "trades_dir": trades_dir,
    }
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return module


class AccountRouter:
    def __init__(self, accounts):
        self.accounts = tuple(accounts)
        self.handlers = {account.ADMIN_USER: account.app.wsgi_app for account in accounts}

    def __call__(self, environ, start_response):
        request = Request(environ)
        selected = self.accounts[0]
        if request.path == "/login" and request.method == "POST":
            # Reading a form consumes wsgi.input; replay it for Flask's handler.
            body = request.get_data()
            username = str(request.form.get("username") or "").strip().lower()
            environ["wsgi.input"] = io.BytesIO(body)
            for account in self.accounts:
                if username == account.ADMIN_USER.lower():
                    selected = account
                    break
        elif request.path == "/api/internal/market-feed":
            # Strategy subprocesses have no browser cookie. Their per-account
            # secret selects their own feed, including when broker IDs overlap.
            token = request.headers.get("X-Deepak-Feed-Token", "")
            for account in self.accounts:
                if secrets.compare_digest(token, account.MARKET_FEED_INTERNAL_TOKEN):
                    selected = account
                    break
        else:
            for account in self.accounts:
                session = account.app.session_interface.open_session(account.app, request)
                if session and session.get("admin") and session.get("username", account.ADMIN_USER) == account.ADMIN_USER:
                    selected = account
                    break
        return self.handlers[selected.ADMIN_USER](environ, start_response)


def install_account_router(primary: ModuleType) -> AccountRouter:
    if primary.ADMIN_USER.lower() == "admin2":
        raise ValueError("The original dashboard account cannot be named admin2")
    secondary = load_account(
        primary, username="admin2",
        password=os.getenv("DASHBOARD_ADMIN2_PASSWORD", "1234"),
        instance_dir=primary.INSTANCE_DIR / "accounts" / "admin2",
        trades_dir=primary.TRADES_DIR / "accounts" / "admin2",
    )
    router = AccountRouter([primary, secondary])
    primary.app.wsgi_app = router
    return router
