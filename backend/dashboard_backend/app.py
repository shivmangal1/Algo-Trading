from __future__ import annotations

import csv
import base64
import binascii
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import signal
import subprocess
import sys
import threading
import time
import struct
from types import SimpleNamespace
from collections import deque
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import lru_cache, wraps
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

# Layout: <project>/backend/dashboard_backend/app.py, <project>/frontend/,
# and runtime data (instance/, cache/, trades/, .env) at <project>/.
# Support ``python run.py``, ``python -m dashboard_backend.app`` (from
# backend/) and ``python app.py``: put backend/ on sys.path so modules such
# as ``indian_time`` can always be imported.
BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_DIR.parent
FRONTEND_DIR = PROJECT_ROOT / "frontend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from cryptography.fernet import Fernet
from flask import Flask, abort, jsonify, redirect, render_template, request, send_file, session, url_for
from flask_sqlalchemy import SQLAlchemy
from kiteconnect import KiteConnect
import requests
from sqlalchemy import inspect, text

from indian_time import configure_process_timezone
from livedatafeed import ZerodhaWebSocketLTPFeed
from option_chain import ZerodhaOptionChainClient
from unified_option_chain import enrich_leg_with_calculated_greeks
from broker.dhan import dhan_client as dhan
from broker.icici import breeze_client as icici
from broker.icici import live_feed as icici_live
from broker.instrument_master import start_daily_master_scheduler
from backtest import fetch_historical_candles, run_backtest
from dashboard_backend.instrument_catalog import InstrumentCatalog, CATEGORY_LABELS
from dashboard_backend.book_timing import book_timestamp
from dashboard_backend.paper_record import RecordSource, build_record
from dashboard_backend.zerodha_login import login_redirect, callback_broker_id, clear_login_cookie
from networking import build_user_requests_session as _build_user_requests_session, configure_kite_client


configure_process_timezone()
ROOT_DIR = PROJECT_ROOT
# Each account is loaded into its own module namespace, with its own Flask app,
# database, encryption key, registries and background workers (see tenants.py).
TENANT_CONFIG = globals().get("_TENANT_CONFIG", {})
INSTANCE_DIR = Path(TENANT_CONFIG.get("instance_dir") or os.getenv("SHIV_INSTANCE_DIR") or ROOT_DIR / "instance")
INSTANCE_DIR.mkdir(parents=True, exist_ok=True)
DASHBOARD_PORT = int(os.getenv("PORT", "5094"))


def _load_or_create_secret(path: Path, factory) -> bytes:
    if path.exists():
        return path.read_bytes().strip()
    value = factory()
    path.write_bytes(value)
    path.chmod(0o600)
    return value


APP_SECRET = _load_or_create_secret(INSTANCE_DIR / "flask.secret", lambda: secrets.token_bytes(48))
FERNET_KEY = _load_or_create_secret(INSTANCE_DIR / "credentials.key", Fernet.generate_key)
CIPHER = Fernet(FERNET_KEY)
MARKET_FEED_INTERNAL_TOKEN = hmac.new(
    APP_SECRET,
    b"deepak-shared-market-feed",
    hashlib.sha256,
).hexdigest()

app = Flask(
    __name__,
    template_folder=str(FRONTEND_DIR / "templates"),
    static_folder=str(FRONTEND_DIR / "static"),
)
app.config.update(
    SECRET_KEY=APP_SECRET,
    SQLALCHEMY_DATABASE_URI=f"sqlite:///{INSTANCE_DIR / 'deepak.db'}",
    SQLALCHEMY_TRACK_MODIFICATIONS=False,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.getenv("DASHBOARD_COOKIE_SECURE", "1") == "1",
    PERMANENT_SESSION_LIFETIME=60 * 60 * 12,
)
db = SQLAlchemy(app)

ADMIN_USER = TENANT_CONFIG.get("username") or os.getenv("DASHBOARD_ADMIN_USER", "admin")
ADMIN_PASSWORD = TENANT_CONFIG.get("password") or os.getenv("DASHBOARD_ADMIN_PASSWORD", "1234")
app.config["DASHBOARD_USER"] = ADMIN_USER
# A frontend rebuild renames the JS/CSS files in dashboard.html: re-read the template when it changes, or the
# running server keeps pointing at deleted files and the page stays blank.
app.config["TEMPLATES_AUTO_RELOAD"] = True
app.jinja_env.auto_reload = True


def build_user_requests_session(user_id=None, broker=None):
    return _build_user_requests_session(user_id, broker, username=ADMIN_USER)


def _configure_kite(client):
    return configure_kite_client(client, username=ADMIN_USER)


EXCHANGE_TZ = ZoneInfo(os.getenv("SHIV_EXCHANGE_TIMEZONE", "Asia/Kolkata"))

INDEX_DEFAULTS = {
    "NIFTY50": {"label": "Nifty 50", "underlying": "NIFTY", "token": "256265", "exchange": "NFO"},
    "BANKNIFTY": {"label": "Bank Nifty", "underlying": "BANKNIFTY", "token": "260105", "exchange": "NFO"},
    "FINNIFTY": {"label": "Fin Nifty", "underlying": "FINNIFTY", "token": "257801", "exchange": "NFO"},
    "MIDCPNIFTY": {"label": "Midcap Nifty", "underlying": "MIDCPNIFTY", "token": "288009", "exchange": "NFO"},
    "BANKEX": {"label": "Bankex", "underlying": "BANKEX", "token": "274441", "exchange": "BFO"},
    "NIFTYNXT50": {"label": "Nifty Next 50", "underlying": "NIFTYNXT50", "token": "270857", "exchange": "NFO"},
    "SENSEX": {"label": "Sensex", "underlying": "SENSEX", "token": "265", "exchange": "BFO"},
}
STRATEGY_SLOTS = {
    "NIFTY50": {
        **INDEX_DEFAULTS["NIFTY50"],
        "label": "F&O EMA 50",
        "scope": "FNO",
        "strategyFolder": "shiva_ema50",
    },
    "EQUITY": {
        **INDEX_DEFAULTS["NIFTY50"],
        "label": "Equity EMA 50",
        "scope": "EQUITY",
        "strategyFolder": "shiva_ema50_equity",
    },
}
TRADES_DIR = Path(TENANT_CONFIG.get("trades_dir") or os.getenv("SHIV_TRADES_DIR") or ROOT_DIR / "trades")
MARKET_TICK_BUFFER = 150
TRADE_CSV_RETENTION_DAYS = 30
STRATEGY_TRADE_COLUMNS = [
    "logged_at", "trade_date", "event", "trade_id", "strategy_key",
    "execution_broker", "underlying", "timeframe", "side",
    "transaction_type", "option_type", "option_symbol", "option_exchange",
    "strike", "quantity", "product", "entry_time", "entry_price",
    "entry_option_ltp", "stoploss", "target", "exit_time", "exit_price",
    "exit_option_ltp", "exit_reason", "entry_order_id", "exit_order_id",
    "paper_mode", "order_payload",
]
MAX_EQUITY_INSTRUMENTS = max(1, int(os.getenv("SHIV_MAX_EQUITY_INSTRUMENTS", "200")))
EMA_LENGTH = 50
EMA_MULTIPLIER = 2.0 / (EMA_LENGTH + 1)


def _live_ema_snapshot(
    key: str,
    latest_tick: dict[str, Any] | None,
    script_key: str | None = None,
) -> dict[str, Any] | None:
    """Combine the strategy's completed-candle EMA with the freshest market tick."""
    if key not in STRATEGY_SLOTS:
        return None
    suffix = f"_{script_key}" if script_key else ""
    path = INSTANCE_DIR / f"levels_{key}{suffix}.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("trade_date") != date.today().isoformat():
            return None
        saved = payload.get("daily_ema50")
        if not isinstance(saved, dict):
            return None
        previous_ema = float(saved["previous_ema"])
        ema_length = int(saved.get("length") or EMA_LENGTH)
        ema_multiplier = 2.0 / (ema_length + 1)
        price_value = (latest_tick or {}).get("last_price")
        price = float(price_value) if price_value is not None else None
        current_ema = (
            price * ema_multiplier + previous_ema * (1.0 - ema_multiplier)
            if price is not None
            else saved.get("current_ema")
        )
        relation = price - float(current_ema) if price is not None and current_ema is not None else None
        return {
            "length": ema_length,
            "timeframeMinutes": int(saved.get("timeframe_minutes") or 1440),
            "timeframe": str(saved.get("timeframe") or "DAY"),
            "previousEma": previous_ema,
            "currentEma": current_ema,
            "price": price,
            "relation": relation,
            "position": "ABOVE" if relation is not None and relation >= 0 else ("BELOW" if relation is not None else None),
            "updatedAt": (latest_tick or {}).get("received_at") or (latest_tick or {}).get("exchange_timestamp") or saved.get("updated_at"),
        }
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return None


@dataclass
class MarketFeedState:
    broker_id: int
    token: int
    underlying: str
    label: str
    exchange: str
    feed: ZerodhaWebSocketLTPFeed
    ticks: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=MARKET_TICK_BUFFER))
    latest_tick: dict[str, Any] | None = None
    last_error: str | None = None
    last_accessed: float = field(default_factory=time.time)


class MarketFeedRegistry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._feeds: dict[int, ZerodhaWebSocketLTPFeed] = {}
        self._states: dict[tuple[int, int], MarketFeedState] = {}

    def get_or_create(
        self,
        *,
        broker: "Broker",
        token: int,
        underlying: str,
        label: str,
        exchange: str,
    ) -> MarketFeedState:
        key = (broker.id, token)
        with self._lock:
            feed = self._feeds.get(broker.id)
            credentials_changed = bool(
                feed
                and (feed.api_key != broker.api_key or feed.access_token != broker.access_token)
            )
            if feed is None or credentials_changed:
                if feed is not None:
                    feed.stop()
                feed = ZerodhaWebSocketLTPFeed(
                    tokens=[token],
                    feed_mode="full",
                    api_key_override=broker.api_key,
                    access_token_override=broker.access_token,
                    tick_history_seconds=180.0,
                )
                self._feeds[broker.id] = feed
                for existing_key, existing_state in self._states.items():
                    if existing_key[0] == broker.id:
                        existing_state.feed = feed
                        feed.add_tokens([existing_state.token])
                feed.start()
            else:
                feed.add_tokens([token])

            state = self._states.get(key)
            if state is None:
                state = MarketFeedState(
                    broker_id=broker.id,
                    token=token,
                    underlying=underlying,
                    label=label,
                    exchange=exchange,
                    feed=feed,
                )
                self._states[key] = state
            else:
                state.underlying = underlying
                state.label = label
                state.exchange = exchange
                state.feed = feed
                state.last_accessed = time.time()
            return state

    def snapshot(
        self,
        state: MarketFeedState,
        *,
        since: float | None = None,
        limit: int = MARKET_TICK_BUFFER,
    ) -> dict[str, Any]:
        with self._lock:
            state.last_accessed = time.time()
            feed = state.feed
        latest_tick = feed.latest_tick(state.token)
        if since is None:
            ticks = feed.recent_ticks(state.token, limit=limit)
        else:
            normalized_limit = max(int(limit), 0)
            ticks = (
                feed.ticks_since(state.token, since)[-normalized_limit:]
                if normalized_limit
                else []
            )
        ticks = [self._display_tick(tick) for tick in reversed(ticks)]
        latest_tick = self._display_tick(latest_tick) if latest_tick else None
        last_error = feed.last_error or state.last_error
        connected = feed.wait_connected(timeout=0.0)
        return {
            "brokerId": state.broker_id,
            "token": state.token,
            "underlying": state.underlying,
            "label": state.label,
            "exchange": state.exchange,
            "connected": connected,
            "lastError": last_error,
            "latestTick": _json_safe(latest_tick),
            "ticks": _json_safe(ticks),
        }

    def latest_prices(self, broker_id: int, *, max_age_seconds: float = 10.0) -> dict[str, dict[str, Any]]:
        with self._lock:
            states = [
                state for (state_broker_id, _), state in self._states.items()
                if state_broker_id == broker_id
            ]
        prices: dict[str, dict[str, Any]] = {}
        now = time.time()
        for state in states:
            tick = state.feed.latest_tick(state.token)
            if not tick:
                continue
            received_at = _safe_float(tick.get("_received_at"))
            last_price = tick.get("last_price")
            if last_price is None or not received_at or now - received_at > max_age_seconds:
                continue
            prices[str(state.token)] = {
                "last_price": float(last_price),
                "received_at": received_at,
                "exchange_timestamp": tick.get("exchange_timestamp"),
            }
        return prices

    @staticmethod
    def _display_tick(tick: dict[str, Any]) -> dict[str, Any]:
        payload = dict(tick)
        received_at = float(payload.get("_received_at") or 0.0)
        if received_at:
            payload["received_at"] = datetime.fromtimestamp(received_at, EXCHANGE_TZ)
        return payload


class Broker(db.Model):
    @property
    def dashboard_user(self) -> str:
        return ADMIN_USER

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    broker = db.Column(db.String(30), nullable=False, default="zerodha")
    api_key_enc = db.Column(db.Text, nullable=False)
    secret_key_enc = db.Column(db.Text, nullable=False)
    access_token_enc = db.Column(db.Text)
    credentials_enc = db.Column(db.Text)
    zerodha_user_id = db.Column(db.String(80))
    initialized_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    @property
    def api_key(self) -> str:
        return _decrypt(self.api_key_enc)

    @property
    def secret_key(self) -> str:
        return _decrypt(self.secret_key_enc)

    @property
    def access_token(self) -> str:
        return _decrypt(self.access_token_enc)

    @property
    def credentials(self) -> dict[str, str]:
        if not self.credentials_enc:
            return {}
        try:
            return json.loads(_decrypt(self.credentials_enc))
        except (TypeError, ValueError, json.JSONDecodeError):
            return {}

    def public(self) -> dict[str, Any]:
        if self.broker == "dhan":
            initialized = bool(self.credentials.get("accessToken"))
        elif self.broker == "icici":
            initialized = bool(self.credentials.get("sessionToken"))
        else:
            initialized = bool(self.access_token_enc) if self.broker == "zerodha" else bool(self.credentials_enc)
        return {
            "id": self.id,
            "name": self.name,
            "broker": self.broker,
            "initialized": initialized,
            "userId": self.zerodha_user_id,
            "initializedAt": _iso(self.initialized_at),
            "createdAt": _iso(self.created_at),
            "apiKeyHint": f"{self.api_key[:4]}••••" if self.api_key else "",
        }


class StrategyRun(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    strategy_key = db.Column(db.String(30), nullable=False)
    broker_id = db.Column(db.Integer, db.ForeignKey("broker.id"), nullable=False)
    status = db.Column(db.String(30), nullable=False, default="starting")
    config_json = db.Column(db.Text, nullable=False)
    pid = db.Column(db.Integer)
    started_at = db.Column(db.DateTime)
    stopped_at = db.Column(db.DateTime)
    exit_code = db.Column(db.Integer)
    last_order_error = db.Column(db.Text)
    last_order_error_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    @property
    def config(self) -> dict[str, Any]:
        return json.loads(self.config_json)


def _encrypt(value: str) -> str:
    return CIPHER.encrypt(value.strip().encode()).decode()


def _decrypt(value: str | None) -> str:
    if not value:
        return ""
    return CIPHER.decrypt(value.encode()).decode()


def _iso(value: datetime | None) -> str | None:
    return value.isoformat(timespec="seconds") if value else None


def _json_safe(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def _paper_books_path(run_day: date | None = None) -> Path:
    selected_day = run_day or datetime.now(EXCHANGE_TZ).date()
    return TRADES_DIR / f"shiv_live_{selected_day.isoformat()}.csv"


def _strategy_trade_paths(through_day: date | None = None) -> list[Path]:
    """Return strategy ledgers in chronological order, including carried trades."""
    selected_day = through_day or datetime.now(EXCHANGE_TZ).date()
    if not TRADES_DIR.exists():
        return []
    paths = [
        path
        for path in TRADES_DIR.glob("shiv_live_*.csv")
        if (_trade_csv_date(path) or date.max) <= selected_day
    ]
    return sorted(paths, key=lambda path: (_trade_csv_date(path) or date.min, path.name))


def _trade_csv_path(kind: str, run_day: date | None = None) -> Path:
    selected_day = run_day or datetime.now(EXCHANGE_TZ).date()
    normalized_kind = str(kind or "live").strip().lower()
    if normalized_kind == "paper":
        return TRADES_DIR / f"shiv_paper_{selected_day.isoformat()}.csv"
    return TRADES_DIR / f"shiv_live_{selected_day.isoformat()}.csv"


def _trade_csv_retention_window() -> tuple[date, date]:
    today = datetime.now(EXCHANGE_TZ).date()
    return today - timedelta(days=TRADE_CSV_RETENTION_DAYS), today


def _trade_csv_date(path: Path) -> date | None:
    stem = path.stem
    for prefix in ("shiv_live_", "shiv_paper_"):
        if stem.startswith(prefix):
            return _parse_run_day_arg(stem.removeprefix(prefix))
    return None


def _cleanup_old_trade_csvs() -> int:
    cutoff, _ = _trade_csv_retention_window()
    deleted = 0
    if not TRADES_DIR.exists():
        return deleted
    paths = sorted(TRADES_DIR.glob("shiv_*_*.csv"), key=lambda item: item.name)
    open_entry_paths: dict[str, Path] = {}
    for path in paths:
        try:
            with path.open(newline="", encoding="utf-8") as handle:
                for row in csv.DictReader(handle):
                    trade_id = str(row.get("trade_id") or "").strip()
                    if not trade_id:
                        continue
                    if str(row.get("event") or "").strip().upper() == "EXIT":
                        open_entry_paths.pop(trade_id, None)
                    elif str(row.get("event") or "").strip().upper() == "ENTRY":
                        open_entry_paths[trade_id] = path
        except OSError:
            continue
    protected_paths = set(open_entry_paths.values())
    for path in paths:
        run_day = _trade_csv_date(path)
        if run_day is not None and run_day < cutoff and path not in protected_paths:
            try:
                path.unlink()
                deleted += 1
            except OSError:
                continue
    return deleted


def _parse_run_day_arg(value: str | None) -> date | None:
    cleaned = str(value or "").strip()
    if not cleaned:
        return None
    try:
        return date.fromisoformat(cleaned)
    except ValueError:
        return None


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


@lru_cache(maxsize=1)
def _option_lot_sizes() -> dict[tuple[str, str], int]:
    lot_sizes: dict[tuple[str, str], int] = {}
    for exchange in ("NFO", "BFO"):
        path = ROOT_DIR / "cache" / f"{exchange.lower()}.cache.json"
        try:
            instruments = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        for instrument in instruments:
            symbol = str(instrument.get("tradingsymbol") or "").strip()
            lot_size = _safe_int(instrument.get("lot_size"), 1)
            if symbol and lot_size > 0:
                lot_sizes[(exchange, symbol)] = lot_size
    return lot_sizes


def _paper_trade_units(row: dict[str, Any]) -> tuple[int, int, int]:
    lots = abs(_safe_int(row.get("quantity"), 0))
    exchange = str(row.get("option_exchange") or "").strip().upper()
    symbol = str(row.get("option_symbol") or "").strip()
    lot_size = _option_lot_sizes().get((exchange, symbol), 1)
    return lots, lot_size, lots * lot_size


def _paper_exit_pnl(row: dict[str, Any]) -> float:
    _, _, units = _paper_trade_units(row)
    entry_price = _safe_float(row.get("entry_option_ltp"))
    exit_price = _safe_float(row.get("exit_option_ltp"))
    entry_side = str(row.get("transaction_type") or "SELL").upper()
    direction = 1.0 if entry_side == "BUY" else -1.0
    return (exit_price - entry_price) * units * direction


def _load_paper_books(
    run_day: date | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], float]:
    selected_day = run_day or datetime.now(EXCHANGE_TZ).date()
    paths = _strategy_trade_paths(selected_day)
    if not paths:
        return [], [], [], 0.0

    orders: list[dict[str, Any]] = []
    trades: list[dict[str, Any]] = []
    open_entries: dict[str, dict[str, Any]] = {}
    realized_pnl = 0.0
    for path in paths:
        row_day = _trade_csv_date(path)
        with path.open(newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        for row in rows:
            if str(row.get("paper_mode") or "").strip().lower() not in {"1", "true", "yes"}:
                continue

            event = str(row.get("event") or "").upper()
            trade_id = str(row.get("trade_id") or "")
            order_id = row.get("entry_order_id") if event == "ENTRY" else row.get("exit_order_id")
            entry_transaction_type = str(row.get("transaction_type") or "SELL").upper()
            transaction_type = (
                entry_transaction_type
                if event == "ENTRY"
                else ("SELL" if entry_transaction_type == "BUY" else "BUY")
            )
            time_value = row.get("entry_time") if event == "ENTRY" else row.get("exit_time")
            option_symbol = row.get("option_symbol") or ""
            exchange = row.get("option_exchange") or ""
            lots, lot_size, quantity = _paper_trade_units(row)
            product = row.get("product") or ""
            average_price = row.get("entry_option_ltp") if event == "ENTRY" else row.get("exit_option_ltp")
            status = "COMPLETE" if event == "EXIT" else "PAPER_FILLED"

            # Orders and trades are a daily activity view, while net positions
            # must include entries carried from an earlier ledger file.
            if row_day == selected_day:
                orders.append({
                    "order_id": order_id or row.get("trade_id"),
                    "order_timestamp": time_value,
                    "tradingsymbol": option_symbol,
                    "exchange": exchange,
                    "transaction_type": transaction_type,
                    "quantity": quantity,
                    "lots": lots,
                    "lot_size": lot_size,
                    "order_type": "MARKET",
                    "average_price": average_price,
                    "status": status,
                    "product": product,
                    "source": "Paper",
                })
                trades.append({
                    "fill_timestamp": time_value,
                    "tradingsymbol": option_symbol,
                    "exchange": exchange,
                    "transaction_type": transaction_type,
                    "quantity": quantity,
                    "lots": lots,
                    "lot_size": lot_size,
                    "average_price": average_price,
                    "trade_id": row.get("trade_id"),
                    "order_id": order_id or row.get("trade_id"),
                    "product": product,
                    **({"realized_pnl": _paper_exit_pnl(row)} if event == "EXIT" and trade_id else {}),
                    "source": "Paper",
                })

            if event == "ENTRY" and trade_id:
                open_entries[trade_id] = row
            elif event == "EXIT" and trade_id:
                open_entries.pop(trade_id, None)
                if row_day == selected_day:
                    realized_pnl += _paper_exit_pnl(row)

    orders.sort(key=lambda item: str(item.get("order_timestamp") or ""), reverse=True)
    trades.sort(key=lambda item: str(item.get("fill_timestamp") or ""), reverse=True)
    positions: list[dict[str, Any]] = []
    for trade_id, row in open_entries.items():
        lots, lot_size, quantity = _paper_trade_units(row)
        entry_option_ltp = _safe_float(row.get("entry_option_ltp"))
        entry_transaction_type = str(row.get("transaction_type") or "SELL").upper()
        signed_quantity = quantity if entry_transaction_type == "BUY" else -quantity
        positions.append(
            {
                "trade_id": trade_id,
                "tradingsymbol": row.get("option_symbol") or "",
                "exchange": row.get("option_exchange") or "",
                "product": row.get("product") or "",
                "quantity": signed_quantity,
                "lots": lots,
                "lot_size": lot_size,
                "average_price": entry_option_ltp,
                "last_price": entry_option_ltp,
                "pnl": 0.0,
                "source": "Paper",
                "opened_at": row.get("entry_time"),
                "fills": [{"fill_timestamp": row.get("entry_time"), "transaction_type": entry_transaction_type,
                           "quantity": quantity, "average_price": entry_option_ltp,
                           "order_id": row.get("entry_order_id"), "trade_id": trade_id}],
                "position_origin": "strategy",
            }
        )
    return orders, trades, positions, round(realized_pnl, 2)


def _kotak_live_books() -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Fetch and normalize Kotak's live books for Account Activity."""
    profile = Broker.query.filter_by(broker="kotak").order_by(Broker.created_at.desc()).first()
    if not profile or not _kotak_session_initialized(profile):
        return [], [], []
    credentials = profile.credentials
    base_url = str(credentials.get("baseUrl") or "").rstrip("/")
    headers = {
        "Auth": credentials.get("finalToken", ""),
        "Sid": credentials.get("sid", ""),
        "neo-fin-key": "neotradeapi",
        "Content-Type": "application/x-www-form-urlencoded",
    }
    http = build_user_requests_session(profile.id, broker="kotak")

    def exchange_code(value: Any) -> str:
        segment = str(value or "").strip().upper()
        return {
            "NSE_FO": "NFO",
            "BSE_FO": "BFO",
            "NSE_CM": "NSE",
            "BSE_CM": "BSE",
            "MCX_FO": "MCX",
        }.get(segment, segment)

    def rows_for(path: str) -> list[dict[str, Any]]:
        response = http.get(f"{base_url}{path}", headers=headers, timeout=15)
        body = response.json()
        if response.status_code not in (200, 201) or not isinstance(body, dict):
            return []
        rows = body.get("data") if str(body.get("stat") or "").lower() == "ok" else []
        return rows if isinstance(rows, list) else []

    orders = []
    for row in rows_for("/quick/user/orders"):
        side = "BUY" if str(row.get("trnsTp") or "").upper() == "B" else "SELL"
        status = str(row.get("ordSt") or row.get("stat") or "UNKNOWN").upper()
        orders.append({
            "order_id": str(row.get("nOrdNo") or ""),
            "order_timestamp": row.get("ordDtTm") or row.get("flDtTm") or row.get("exTm"),
            "tradingsymbol": row.get("trdSym") or row.get("sym") or "",
            "exchange": exchange_code(row.get("exSeg")),
            "transaction_type": side,
            "quantity": _safe_int(row.get("qty")),
            "order_type": row.get("prcTp") or "",
            "price": _safe_float(row.get("prc")),
            "trigger_price": _safe_float(row.get("trgPrc") or row.get("trgprc")),
            "filled_quantity": _safe_int(row.get("fldQty")),
            "pending_quantity": max(_safe_int(row.get("qty")) - _safe_int(row.get("fldQty")), 0)
                if status in {"OPEN", "TRIGGER PENDING", "PENDING", "AFTER MARKET ORDER REQ RECEIVED"} else 0,
            "validity": row.get("vldt"),
            "exchange_timestamp": row.get("exTm") or row.get("flDt"),
            "exchange_update_timestamp": row.get("updtDtTm") or row.get("flDtTm"),
            "fill_timestamp": row.get("flDtTm") if _safe_int(row.get("fldQty")) else None,
            "status_message": row.get("rejRsn") or row.get("msg"),
            "variety": "regular",
            "broker_id": profile.id,
            "average_price": _safe_float(row.get("avgPrc")),
            "status": status,
            "product": row.get("prod") or "",
            "source": "Kotak Live",
        })

    trades = []
    for row in rows_for("/quick/user/trades"):
        side = "BUY" if str(row.get("trnsTp") or "").upper() == "B" else "SELL"
        trades.append({
            "fill_timestamp": row.get("exTm") or row.get("flDtTm") or row.get("flDt"),
            "tradingsymbol": row.get("trdSym") or row.get("sym") or "",
            "exchange": exchange_code(row.get("exSeg")),
            "transaction_type": side,
            "quantity": _safe_int(row.get("fldQty") or row.get("qty")),
            "average_price": _safe_float(row.get("avgPrc")),
            "trade_id": str(row.get("exOrdId") or row.get("nOrdNo") or ""),
            "order_id": str(row.get("nOrdNo") or ""),
            "broker_id": profile.id,
            "source": "Kotak Live",
        })

    positions = []
    for row in rows_for("/quick/user/positions"):
        # Kotak commonly omits `qty` and exposes only carry-forward and
        # filled buy/sell quantities. Derive the signed net position from
        # those fields so short option positions are not discarded as zero.
        net_qty = _kotak_net_quantity(row)
        if net_qty == 0:
            continue
        buy_qty = _safe_int(row.get("flBuyQty"))
        sell_qty = _safe_int(row.get("flSellQty"))
        buy_amount = _safe_float(row.get("buyAmt"))
        sell_amount = _safe_float(row.get("sellAmt"))
        buy_average = buy_amount / buy_qty if buy_qty else 0.0
        sell_average = sell_amount / sell_qty if sell_qty else 0.0
        average_price = buy_average if net_qty > 0 else sell_average
        last_price = _safe_float(row.get("ltp") or row.get("lastPrice"), average_price)
        pnl = (last_price - average_price) * net_qty if average_price and last_price else 0.0
        positions.append({
            "tradingsymbol": row.get("trdSym") or row.get("sym") or "",
            "exchange": exchange_code(row.get("exSeg")),
            "product": row.get("prod") or "",
            "quantity": net_qty,
            "average_price": round(average_price, 4),
            "last_price": round(last_price, 4),
            "pnl": round(pnl, 2),
            "source": "Kotak Live",
            "broker_id": profile.id,
            "position_origin": "broker",
        })
    return orders, trades, positions


def _realized_pnl_from_trades(trades: list[dict[str, Any]]) -> float:
    """Calculate closed P&L while retaining the average cost of any open quantity."""
    books: dict[tuple[str, str], tuple[int, float]] = {}
    realized = 0.0
    ordered = sorted(
        trades,
        key=lambda row: (
            str(row.get("fill_timestamp") or ""),
            str(row.get("trade_id") or ""),
            str(row.get("order_id") or ""),
        ),
    )
    for trade in ordered:
        key = (str(trade.get("exchange") or ""), str(trade.get("tradingsymbol") or ""))
        quantity = abs(_safe_int(trade.get("quantity")))
        if quantity == 0:
            continue
        signed = quantity if str(trade.get("transaction_type") or "").upper() == "BUY" else -quantity
        price = _safe_float(trade.get("average_price"))
        open_quantity, average_price = books.get(key, (0, 0.0))
        if open_quantity == 0 or (open_quantity > 0) == (signed > 0):
            combined = abs(open_quantity) + abs(signed)
            average_price = (
                (abs(open_quantity) * average_price + abs(signed) * price) / combined
                if combined else 0.0
            )
            books[key] = (open_quantity + signed, average_price)
            continue
        closed_quantity = min(abs(open_quantity), abs(signed))
        realized += (
            (price - average_price) * closed_quantity
            if open_quantity > 0 else (average_price - price) * closed_quantity
        )
        remaining = open_quantity + signed
        books[key] = (
            remaining,
            price if remaining and (remaining > 0) == (signed > 0) else average_price,
        )
    return round(realized, 2)


def _unmatched_csv_entries(
    underlying: str | None,
    *,
    paper_mode: bool,
    strategy_key: str | None = None,
) -> list[dict[str, str]]:
    open_rows: dict[str, dict[str, str]] = {}
    for path in _strategy_trade_paths():
        if path.stat().st_size == 0:
            continue
        with path.open(newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        for row in rows:
            trade_id = str(row.get("trade_id") or "").strip()
            if not trade_id:
                continue
            event = str(row.get("event") or "").strip().upper()
            if event == "EXIT":
                open_rows.pop(trade_id, None)
                continue
            row_is_paper = str(row.get("paper_mode") or "").strip().lower() in {"1", "true", "yes"}
            row_underlying = str(row.get("underlying") or "").upper()
            wanted_underlying = str(underlying or "").upper()
            row_strategy = str(row.get("strategy_key") or "").upper()
            wanted_strategy = str(strategy_key or "").upper()
            underlying_matches = not wanted_underlying or row_underlying == wanted_underlying
            strategy_matches = not wanted_strategy or row_strategy == wanted_strategy or (
                not row_strategy and underlying_matches
            )
            if event == "ENTRY" and underlying_matches and strategy_matches and row_is_paper == paper_mode:
                open_rows[trade_id] = row
    return list(open_rows.values())


def _record_csv_dashboard_exits(
    entries: list[dict[str, str]],
    results: list[dict[str, Any]],
    *,
    missing_is_closed: bool = False,
    missing_reason: str = "DASHBOARD_EXIT_POSITION_MISSING",
) -> int:
    if not entries:
        return 0
    path = _paper_books_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = list(STRATEGY_TRADE_COLUMNS)
    if path.exists() and path.stat().st_size:
        with path.open(newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            fieldnames = list(reader.fieldnames or STRATEGY_TRADE_COLUMNS)
    successful = {
        str(item.get("symbol") or "").upper(): item
        for item in results
        if item.get("ok")
    }
    failed_symbols = {
        str(item.get("symbol") or "").upper()
        for item in results
        if not item.get("ok")
    }
    rows: list[dict[str, Any]] = []
    exit_time = datetime.now(EXCHANGE_TZ).isoformat()
    for entry in entries:
        symbol = str(entry.get("option_symbol") or "").upper()
        result = successful.get(symbol)
        if symbol in failed_symbols:
            continue
        if result is None and not missing_is_closed:
            continue
        row = dict(entry)
        row.update({
            "logged_at": exit_time,
            "event": "EXIT",
            "exit_time": exit_time,
            "exit_price": entry.get("entry_price") or "",
            "exit_option_ltp": (result or {}).get("exitPrice") or entry.get("entry_option_ltp") or "",
            "exit_reason": "DASHBOARD_EXIT" if result else missing_reason,
            "exit_order_id": (result or {}).get("orderId") or "",
        })
        rows.append(row)
    if rows:
        with path.open("a", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
            if handle.tell() == 0:
                writer.writeheader()
            writer.writerows(rows)
    return len(rows)


def _mark_paper_positions_with_quotes(
    broker: Broker | None,
    positions: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], float]:
    if not positions:
        return positions, 0.0

    position_keys = {
        f"{position['exchange']}:{position['tradingsymbol']}": position
        for position in positions
        if position.get("exchange") and position.get("tradingsymbol")
    }
    quotes: dict[str, Any] = {}
    feed_states: dict[str, MarketFeedState] = {}
    if broker is not None:
        for quote_key, position in position_keys.items():
            exchange, symbol = quote_key.split(":", 1)
            token = _safe_int(position.get("instrument_token"))
            if token <= 0:
                with position_token_lock:
                    token = position_token_cache.get((broker.id, exchange.upper(), symbol.upper()), 0)
            if token > 0:
                position["instrument_token"] = token
                feed_states[quote_key] = market_feed_registry.get_or_create(
                    broker=broker,
                    token=token,
                    underlying=symbol,
                    label=symbol,
                    exchange=exchange,
                )

        missing_or_stale = [
            quote_key for quote_key, position in position_keys.items()
            if quote_key not in feed_states
            or feed_states[quote_key].feed.get_ltp(
                position.get("instrument_token"), max_age_seconds=10.0,
            ) is None
        ]
        if missing_or_stale:
            try:
                quotes = _kite_for(broker).quote(missing_or_stale)
            except Exception:
                quotes = {}
            for quote_key in missing_or_stale:
                quote = quotes.get(quote_key) or {}
                token = _safe_int(quote.get("instrument_token"))
                if token <= 0:
                    continue
                exchange, symbol = quote_key.split(":", 1)
                position = position_keys[quote_key]
                position["instrument_token"] = token
                with position_token_lock:
                    position_token_cache[(broker.id, exchange.upper(), symbol.upper())] = token
                feed_states[quote_key] = market_feed_registry.get_or_create(
                    broker=broker,
                    token=token,
                    underlying=symbol,
                    label=symbol,
                    exchange=exchange,
                )

    total_pnl = 0.0
    for position in positions:
        quote_key = f"{position.get('exchange')}:{position.get('tradingsymbol')}"
        state = feed_states.get(quote_key)
        websocket_price = (
            state.feed.get_ltp(position.get("instrument_token"), max_age_seconds=10.0)
            if state is not None else None
        )
        quote_price = (quotes.get(quote_key) or {}).get("last_price")
        last_price = _safe_float(
            websocket_price if websocket_price is not None else quote_price,
            _safe_float(position.get("last_price")),
        )
        average_price = _safe_float(position.get("average_price"))
        quantity = _safe_int(position.get("quantity"))
        pnl = (last_price - average_price) * quantity
        position["last_price"] = round(last_price, 2)
        position["pnl"] = round(pnl, 2)
        position["ltp_source"] = "WebSocket" if websocket_price is not None else "REST fallback"
        total_pnl += pnl
    return positions, round(total_pnl, 2)


def _missing_tracked_live_positions(
    reported_positions: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Keep accepted strategy entries visible until their EXIT is journalled."""
    reported = {
        (
            str(position.get("exchange") or "").upper(),
            str(position.get("tradingsymbol") or "").upper(),
        )
        for position in reported_positions
        if _safe_int(position.get("quantity")) != 0
    }
    tracked_by_symbol: dict[tuple[str, str], dict[str, Any]] = {}
    for row in _unmatched_csv_entries(None, paper_mode=False):
        exchange = str(row.get("option_exchange") or "").upper()
        symbol = str(row.get("option_symbol") or "").upper()
        if not symbol or (exchange, symbol) in reported:
            continue
        lots, lot_size, quantity = _paper_trade_units(row)
        side = str(row.get("transaction_type") or "SELL").upper()
        signed_quantity = quantity if side == "BUY" else -quantity
        existing = tracked_by_symbol.get((exchange, symbol))
        if existing is not None:
            times = [book_timestamp(value) for value in (existing.get("opened_at"), row.get("entry_time"))]
            existing["opened_at"] = min((value for value in times if value), default=None)
            old_quantity = _safe_int(existing.get("quantity"))
            combined_quantity = old_quantity + signed_quantity
            old_value = abs(old_quantity) * _safe_float(existing.get("average_price"))
            new_value = abs(signed_quantity) * _safe_float(row.get("entry_option_ltp"))
            existing["quantity"] = combined_quantity
            existing["lots"] = _safe_int(existing.get("lots")) + lots
            if combined_quantity:
                existing["average_price"] = round(
                    (old_value + new_value) / (abs(old_quantity) + abs(signed_quantity)), 4
                )
                existing["last_price"] = existing["average_price"]
            continue
        tracked_by_symbol[(exchange, symbol)] = {
            "trade_id": row.get("trade_id"),
            "tradingsymbol": symbol,
            "exchange": exchange,
            "product": row.get("product") or "",
            "quantity": signed_quantity,
            "lots": lots,
            "lot_size": lot_size,
            "average_price": _safe_float(row.get("entry_option_ltp")),
            "last_price": _safe_float(row.get("entry_option_ltp")),
            "pnl": 0.0,
            "source": "Strategy Pending",
            "opened_at": row.get("entry_time"),
        }
    return [position for position in tracked_by_symbol.values() if position["quantity"]]


def _reconcile_broker_closed_strategy_entries(
    reported_positions: list[dict[str, Any]],
    execution_broker: str,
) -> int:
    """Journal externally closed legs after two successful flat broker snapshots."""
    broker_name = str(execution_broker or "").strip().lower()
    reported = {
        (
            str(position.get("exchange") or "").upper(),
            str(position.get("tradingsymbol") or "").upper(),
        )
        for position in reported_positions
        if _safe_int(position.get("quantity")) != 0
    }
    entries = [
        row for row in _unmatched_csv_entries(None, paper_mode=False)
        if str(row.get("execution_broker") or "zerodha").strip().lower() == broker_name
    ]
    entries_by_key: dict[tuple[str, str], list[dict[str, str]]] = {}
    for entry in entries:
        key = (
            str(entry.get("option_exchange") or "").upper(),
            str(entry.get("option_symbol") or "").upper(),
        )
        if key[1]:
            entries_by_key.setdefault(key, []).append(entry)

    confirmed: list[dict[str, str]] = []
    with missing_live_position_lock:
        active_checks = {
            (broker_name, exchange, symbol)
            for exchange, symbol in entries_by_key
        }
        for cache_key in list(missing_live_position_checks):
            if cache_key[0] == broker_name and cache_key not in active_checks:
                missing_live_position_checks.pop(cache_key, None)
        for key, tracked_entries in entries_by_key.items():
            cache_key = (broker_name, *key)
            if key in reported:
                missing_live_position_checks.pop(cache_key, None)
                continue
            checks = missing_live_position_checks.get(cache_key, 0) + 1
            missing_live_position_checks[cache_key] = checks
            if checks >= 2:
                confirmed.extend(tracked_entries)
                missing_live_position_checks.pop(cache_key, None)
    if not confirmed:
        return 0
    return _record_csv_dashboard_exits(
        confirmed,
        [],
        missing_is_closed=True,
        missing_reason="BROKER_MANUAL_EXIT",
    )


def login_required(handler):
    @wraps(handler)
    def wrapped(*args, **kwargs):
        if not session.get("admin") or session.get("username", ADMIN_USER) != ADMIN_USER:
            if request.path.startswith("/api/"):
                return jsonify({"error": "unauthorized"}), 401
            return redirect(url_for("login"))
        return handler(*args, **kwargs)

    return wrapped


@app.before_request
def check_dashboard_account():
    # An old tab must not place orders using the account signed in in another tab.
    expected = request.headers.get("X-Dashboard-User")
    if expected and expected != ADMIN_USER:
        return jsonify({"error": "Account changed. Reload this dashboard."}), 409


@app.after_request
def private_dashboard_response(response):
    if not request.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store"
    return response


def _kite_for(broker: Broker) -> KiteConnect:
    if not broker.access_token:
        raise ValueError("Broker initialization required")
    kite = _configure_kite(KiteConnect(api_key=broker.api_key))
    kite.set_access_token(broker.access_token)
    return kite


class StrategyProcess:
    def __init__(
        self,
        run: StrategyRun,
        broker: Broker,
        execution_env: dict[str, str] | None = None,
        *,
        resume_immediately: bool = False,
    ) -> None:
        self.run_id = run.id
        self.run_broker_id = broker.id
        self.key = run.strategy_key
        self.config = run.config
        self.broker_credentials = {
            "ZERODHA_API_KEY": broker.api_key,
            "ZERODHA_SECRET_KEY": broker.secret_key,
            "ZERODHA_ACCESS_TOKEN": broker.access_token,
        }
        self.execution_env = execution_env or {}
        self.resume_immediately = resume_immediately
        self.logs: deque[str] = deque(maxlen=600)
        self.process: subprocess.Popen[str] | None = None
        self.children: list[tuple[str, subprocess.Popen[str]]] = []
        self.stop_requested = threading.Event()
        self.resetting_workers = threading.Event()
        self.worker_lock = threading.Lock()
        self.last_risk_check = 0.0
        self.risk_limit_handled_day: date | None = None
        self.thread = threading.Thread(target=self._run, daemon=True, name=f"strategy-{self.key}-{run.id}")
        self.thread.start()

    def _start_epoch(self) -> float:
        if self.resume_immediately:
            return time.time()
        start_time = self.config.get("startTime")
        if not start_time:
            return time.time()
        try:
            exchange_today = datetime.now(EXCHANGE_TZ).date()
            start = datetime.combine(
                exchange_today,
                datetime.strptime(start_time, "%H:%M").time(),
                tzinfo=EXCHANGE_TZ,
            )
            return start.timestamp()
        except ValueError:
            return time.time()

    def _append(self, message: str) -> None:
        self.logs.append(f"[{datetime.now().strftime('%H:%M:%S')}] {message}")

    def _update_run(self, **values: Any) -> None:
        with app.app_context():
            run = db.session.get(StrategyRun, self.run_id)
            if run:
                for key, value in values.items():
                    setattr(run, key, value)
                db.session.commit()

    def _environment(
        self,
        instrument: dict[str, Any] | None = None,
        *,
        instrument_count: int = 1,
    ) -> dict[str, str]:
        selected = {**self.config, **(instrument or {})}
        script_key = str(selected.get("scriptKey") or self.config.get("scriptKey") or self.key).upper()
        state_suffix = "" if instrument_count == 1 else f"_{script_key}"
        env = os.environ.copy()
        env["DASHBOARD_ACCOUNT_USERNAME"] = ADMIN_USER
        env.update(self.broker_credentials)
        env.update(self.execution_env)
        env.update(
            {
                "PYTHONUNBUFFERED": "1",
                "SHIV_INSTANCE_DIR": str(INSTANCE_DIR),
                "SHIV_TRADES_DIR": str(TRADES_DIR),
                "TRADING_STRATEGY_FOLDER": str(
                    STRATEGY_SLOTS[self.key]["strategyFolder"]
                ),
                "SHIV_UNDERLYING": str(selected["underlying"]),
                "SHIV_UNDERLYING_TOKEN": str(selected["token"]),
                "SHIV_OPTION_EXCHANGE": str(selected["optionExchange"]),
                "SHIV_STRATEGY_TYPE": str(self.config.get("strategyType", "sell")).upper(),
                "SHIV_BUY_OPTION_SELECTION": str(self.config.get("buyOptionSelection") or ""),
                "SHIV_HEDGE_PREMIUM_RATIO": str(self.config.get("hedgePremiumPercent", 10) / 100),
                "SHIV_STOPLOSS_HEDGE_PREMIUM_RATIO": str(self.config.get("stoplossHedgePremiumPercent", 40) / 100),
                "SHIV_SELL_OPTION_SELECTION": str(
                    self.config.get("sellOptionSelection", self.config.get("optionSelection", "ATM"))
                ),
                "SHIV_OPTION_SELECTION": str(
                    self.config.get("sellOptionSelection", self.config.get("optionSelection", "ATM"))
                ),
                "SHIV_EXPIRY": str(selected.get("expiry") or ""),
                "SHIV_TIMEFRAMES": ",".join(str(item) for item in self.config["timeframes"]),
                "SHIV_EMA_LENGTH": str(self.config.get("emaLength", 50)),
                "SHIV_STOP_LOSS_PERCENT": str(self.config.get("stopLossPercent", 0)),
                "SHIV_STOP_LOSS_AMOUNT_ENABLED": "1" if self.config.get("stopLossAmountEnabled", False) else "0",
                "SHIV_STOP_LOSS_AMOUNT": str(self.config.get("stopLossAmount", 0)),
                "SHIV_STRIKE_SELECTION": str(selected.get("strikeSelection", "ATM")),
                "SHIV_STRIKE_STEPS": str(selected.get("strikeSteps", 1)),
                "SHIV_STRIKE_PRICE": str(selected.get("strikePrice") or ""),
                "SHIV_ORDER_QTY": str(selected["quantity"]),
                "SHIV_ORDER_PRODUCT": str(selected["product"]),
                "SHIV_ORDER_BROKER": str(self.config.get("executionBroker", "zerodha")),
                "SHIV_STRATEGY_KEY": self.key,
                "SHIV_INTRADAY_LIMIT": str(self.config.get("intradayLimit", 500)),
                "SHIV_LEVEL_COUNT": str(self.config.get("levelCount", 6)),
                "SHIV_SUPPORT_TOLERANCE_PCT": str(self.config.get("supportTolerancePct", 0.2)),
                "SHIV_RISK_REWARD_RATIO": str(self.config.get("riskRewardRatio", 4)),
                "SHIV_MAX_ENTRY_STOPLOSS_POINTS": str(self.config.get("maxEntryStoplossPoints", 100)),
                "SHIV_PENDING_RISK_EXPIRY_CANDLES": str(self.config.get("pendingRiskExpiryCandles", 2)),
                "SHIV_MAX_TRADES": str(self.config.get("maxTrades", 10)),
                "SHIV_STOPLOSS_BUFFER_NIFTY": str(self.config.get("stoplossBufferNifty", 10)),
                "SHIV_STOPLOSS_BUFFER_BNF": str(self.config.get("stoplossBufferBnf", 35)),
                "SHIV_STOPLOSS_BUFFER_SENSEX": str(self.config.get("stoplossBufferSensex", 30)),
                "SHIV_STOPLOSS_BUFFER_FINNIFTY": str(self.config.get("stoplossBufferFinnifty", 10)),
                "SHIV_STOPLOSS_BUFFER_MIDCPNIFTY": str(self.config.get("stoplossBufferMidcpnifty", 10)),
                "SHIV_STOPLOSS_BUFFER_BANKEX": str(self.config.get("stoplossBufferBankex", 35)),
                "SHIV_STOPLOSS_BUFFER_NIFTYNXT50": str(self.config.get("stoplossBufferNiftynxt50", 10)),
                "SHIV_TRAILING_ENABLED": "1" if self.config.get("trailingEnabled", True) else "0",
                "SHIV_TRAILING_START_RR": str(self.config.get("trailingStartRR", 3)),
                "SHIV_PLACE_ORDER": "1" if self.config.get("placeOrder") else "0",
                "SHIV_LIVE_TRADING": "1" if self.config.get("mode") == "live" else "0",
                "SHIV_LIVE_CATCHUP": "1",
                "ZERODHA_FORCE_REFRESH": "1" if self.config.get("forceRefresh") else "0",
                "SHIV_MAX_PROFIT": str(self.config.get("maxProfit", 0)),
                "SHIV_MAX_LOSS": str(self.config.get("maxLoss", 0)),
                "SHIV_START_TIME": str(self.config.get("startTime", "")),
                "SHIV_ENTRY_CUTOFF_TIME": str(self.config.get("entryCutoffTime", "15:00")),
                "SHIV_LEVELS_PATH": str(INSTANCE_DIR / f"levels_{self.key}{state_suffix}.json"),
                "SHIV_SHARED_FEED_URL": (
                    f"http://127.0.0.1:{DASHBOARD_PORT}"
                    "/api/internal/market-feed"
                ),
                "SHIV_SHARED_FEED_TOKEN": MARKET_FEED_INTERNAL_TOKEN,
                "SHIV_MARKET_DATA_BROKER_ID": str(self.run_broker_id),
                "SHIV_INSTRUMENT_SCOPE": str(self.config.get("scope", "FNO")),
                "SHIV_EQUITY_SYMBOL": str(selected.get("equitySymbol") or selected.get("underlying") or ""),
                "SHIV_EQUITY_EXCHANGE": str(selected.get("equityExchange") or selected.get("optionExchange") or "NSE"),
                "SHIV_EQUITY_PRODUCT": str(selected.get("equityProduct") or selected.get("product") or "CNC"),
            }
        )
        return env

    def _run(self) -> None:
        start_epoch = self._start_epoch()
        while time.time() < start_epoch and not self.stop_requested.is_set():
            self._update_run(status="scheduled")
            time.sleep(min(5, max(1, start_epoch - time.time())))
        if self.stop_requested.is_set():
            return

        instruments = self.config.get("instruments") or [self.config]
        self._append(f"Starting {len(instruments)} instrument worker(s)")
        for instrument in instruments:
            self._spawn_worker(instrument, len(instruments))
        self._update_run(
            status="running",
            pid=self.process.pid if self.process else None,
            started_at=datetime.now(),
            stopped_at=None,
        )

        while not self.stop_requested.is_set():
            if self._check_risk_limits():
                self._append("Risk exit completed; strategy remains active")
                self.reset_position_state()
            if not self.resetting_workers.is_set():
                with self.worker_lock:
                    alive_labels = {
                        label for label, child in self.children if child.poll() is None
                    }
                for instrument in instruments:
                    label = str(instrument.get("symbol") or instrument.get("underlying") or "Instrument")
                    if label not in alive_labels and not self.stop_requested.is_set():
                        self._append(f"Worker {label} ended unexpectedly; restarting")
                        time.sleep(2)
                        self._spawn_worker(instrument, len(instruments))
            time.sleep(1)

        with self.worker_lock:
            exit_codes = [child.poll() for _, child in self.children]
        self._update_run(status="stopped", exit_code=0, stopped_at=datetime.now())
        self._append(f"Strategy stopped manually; worker codes {exit_codes}")

    def _spawn_worker(self, instrument: dict[str, Any], instrument_count: int) -> None:
        if self.stop_requested.is_set() or self.resetting_workers.is_set():
            return
        label = str(instrument.get("symbol") or instrument.get("underlying") or "Instrument")
        try:
            child = subprocess.Popen(
                [sys.executable, str(BACKEND_DIR / "strategy_runner.py")],
                cwd=str(ROOT_DIR),
                env=self._environment(instrument, instrument_count=instrument_count),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
        except Exception as exc:
            self._append(f"Worker {label} could not start; retrying: {exc}")
            return
        with self.worker_lock:
            self.children = [item for item in self.children if item[0] != label]
            self.children.append((label, child))
            self.process = next(
                (item for _, item in self.children if item.poll() is None), child
            )
        threading.Thread(
            target=self._read_output, args=(child, label), daemon=True,
        ).start()

    def _terminate_workers(self) -> None:
        with self.worker_lock:
            running = [child for _, child in self.children if child.poll() is None]
        for child in running:
            child.terminate()
        for child in running:
            try:
                child.wait(timeout=8)
            except subprocess.TimeoutExpired:
                child.send_signal(signal.SIGKILL)

    def reset_position_state(self) -> None:
        """Reload workers with an empty position without stopping the strategy."""
        self.resetting_workers.set()
        try:
            self._terminate_workers()
            _clear_saved_strategy_positions(self.key, self.config)
        finally:
            self.resetting_workers.clear()

    def _read_output(self, process: subprocess.Popen[str], label: str) -> None:
        if not process.stdout:
            return
        for line in process.stdout:
            message = line.rstrip()
            self._append(f"[{label}] {message}")
            if "ORDER NOT PLACED" in message:
                reason = message.split("error=", 1)[1].strip() if "error=" in message else message
                self._update_run(
                    last_order_error=reason,
                    last_order_error_at=datetime.now(),
                )

    def _check_risk_limits(self) -> bool:
        if self.config.get("mode") != "live":
            return False
        today = datetime.now(EXCHANGE_TZ).date()
        if self.risk_limit_handled_day == today:
            return False
        if time.time() - self.last_risk_check < 5:
            return False
        self.last_risk_check = time.time()
        max_profit = float(self.config.get("maxProfit") or 0)
        max_loss = float(self.config.get("maxLoss") or 0)
        if max_profit <= 0 and max_loss <= 0:
            return False
        try:
            kite = _configure_kite(KiteConnect(api_key=self.broker_credentials["ZERODHA_API_KEY"]))
            kite.set_access_token(self.broker_credentials["ZERODHA_ACCESS_TOKEN"])
            positions = kite.positions().get("net", [])
            pnl = sum(float(item.get("pnl") or 0) for item in positions)
            breached = (max_profit > 0 and pnl >= max_profit) or (max_loss > 0 and pnl <= -max_loss)
            if not breached:
                return False
            self._append(f"Risk limit reached at P&L {pnl:.2f}; exiting all open positions")
            for position in positions:
                quantity = int(position.get("quantity") or 0)
                if quantity == 0:
                    continue
                kite.place_order(
                    variety=kite.VARIETY_REGULAR,
                    exchange=position["exchange"],
                    tradingsymbol=position["tradingsymbol"],
                    transaction_type=kite.TRANSACTION_TYPE_SELL if quantity > 0 else kite.TRANSACTION_TYPE_BUY,
                    quantity=abs(quantity),
                    product=position["product"],
                    order_type=kite.ORDER_TYPE_MARKET,
                    market_protection=-1,
                )
            self.risk_limit_handled_day = today
            return True
        except Exception as exc:
            self._append(f"Risk monitor error: {exc}")
            return False

    def stop(self) -> None:
        self.stop_requested.set()
        self._terminate_workers()
        self._update_run(status="stopped", stopped_at=datetime.now())


process_lock = threading.Lock()
processes: dict[str, StrategyProcess] = {}
broker_health_lock = threading.Lock()
broker_health: dict[int, dict[str, Any]] = {}
BROKER_HEALTH_TTL = 20 * 60
KOTAK_HEALTH_TTL = 20
market_feed_registry = MarketFeedRegistry()
position_token_cache: dict[tuple[int, str, str], int] = {}
position_token_lock = threading.Lock()
missing_live_position_checks: dict[tuple[str, str, str], int] = {}
missing_live_position_lock = threading.Lock()
instrument_catalog = InstrumentCatalog(ROOT_DIR / "cache" / "instrument_catalogs")


def _strategy_state_paths(key: str, config: dict[str, Any]) -> list[Path]:
    instruments = config.get("instruments") or [config]
    return [
        INSTANCE_DIR / f"levels_{key}{'' if len(instruments) == 1 else '_' + str(item.get('scriptKey') or '')}.json"
        for item in instruments
    ]


def _clear_saved_strategy_positions(key: str, config: dict[str, Any]) -> None:
    for path in _strategy_state_paths(key, config):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload["position"] = None
            payload["traded_today"] = True
            payload["updated_at"] = datetime.now().isoformat()
            temporary = path.with_suffix(path.suffix + ".tmp")
            temporary.write_text(json.dumps(payload, default=str), encoding="utf-8")
            temporary.replace(path)
        except (OSError, TypeError, ValueError, json.JSONDecodeError):
            continue


def _restart_strategies_for_refreshed_broker(broker: Broker) -> None:
    """Refresh child-process credentials without closing carried positions."""
    with process_lock:
        active = [
            (key, process)
            for key, process in processes.items()
            if process.run_broker_id == broker.id and process.thread.is_alive()
        ]
        for key, process in active:
            config = dict(process.config)
            process.stop()
            run = StrategyRun(
                strategy_key=key,
                broker_id=broker.id,
                status="starting",
                config_json=json.dumps(config),
                last_order_error=None,
                last_order_error_at=None,
            )
            db.session.add(run)
            db.session.commit()
            replacement = StrategyProcess(
                run,
                broker,
                execution_env=_execution_environment(config.get("executionBroker", "zerodha")),
            )
            replacement._append("Broker session refreshed; restored carried strategy state")
            processes[key] = replacement


def _kotak_health_response_error(status_code: int, body: Any) -> str | None:
    """Return an error only when Kotak explicitly reports a failed session."""
    if status_code not in (200, 201):
        if isinstance(body, dict):
            return str(body.get("emsg") or body.get("message") or f"Kotak session check returned HTTP {status_code}")
        return f"Kotak session check returned HTTP {status_code}"

    # Successful position-book responses vary between API versions: they may
    # have stat=Ok, contain data directly, or be an empty object/list when the
    # account has no positions. Only an explicit failure marker invalidates the
    # otherwise successful authenticated request.
    if isinstance(body, dict):
        stat = str(body.get("stat") or "").strip().lower()
        message = str(body.get("emsg") or body.get("errMsg") or body.get("message") or "").strip()
        # Kotak represents an authenticated empty position book as
        # {stat: "Not_Ok", errMsg: "No Data"}. This is not a session error.
        if status_code in (200, 201) and message.lower() in {"no data", "no records", "no record"}:
            return None
        if stat in {"not_ok", "not ok", "error", "failed", "failure"}:
            return message or "Kotak session check failed"
        if body.get("emsg") and stat not in {"ok", "success"}:
            return str(body["emsg"])
    return None


def _kotak_session_initialized(broker: Broker) -> bool:
    credentials = broker.credentials
    return bool(
        broker.credentials_enc
        and credentials.get("finalToken")
        and credentials.get("sid")
        and credentials.get("baseUrl")
    )


def _refresh_saved_kotak_session(broker: Broker) -> dict[str, str]:
    """Create and persist a fresh Kotak session from the saved login secrets."""
    credentials = broker.credentials
    required = ("consumerKey", "ucc", "mobileNumber", "mpin", "totpSecret", "baseUrl")
    if any(not credentials.get(key) for key in required):
        raise RuntimeError("Saved Kotak credentials are incomplete; reconnect the broker")
    credentials.update(_initialize_kotak_session(credentials))
    broker.credentials_enc = _encrypt(json.dumps(credentials))
    broker.initialized_at = datetime.now()
    db.session.commit()
    return credentials


def _check_kotak_session(broker_id: int, credentials: dict[str, str]) -> str | None:
    response = build_user_requests_session(broker_id, broker="kotak").get(
        f"{credentials['baseUrl'].rstrip('/')}/quick/user/positions",
        headers={
            "Auth": credentials["finalToken"],
            "Sid": credentials["sid"],
            "neo-fin-key": "neotradeapi",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        timeout=10,
    )
    try:
        body = response.json()
    except ValueError:
        body = {}
    return _kotak_health_response_error(response.status_code, body)


def _broker_health(broker: Broker) -> dict[str, Any]:
    if broker.broker == "kotak":
        credentials = broker.credentials
        configured = _kotak_session_initialized(broker)
        if not configured:
            return {"valid": False, "checkedAt": None, "error": "Initialization required", "userName": None}
        now = time.time()
        with broker_health_lock:
            cached = broker_health.get(broker.id)
            if cached and now - cached["checkedEpoch"] < KOTAK_HEALTH_TTL:
                return {key: value for key, value in cached.items() if key != "checkedEpoch"}
        try:
            health_error = _check_kotak_session(broker.id, credentials)
            if health_error:
                # Kotak trading sessions expire regularly. Renew from the
                # encrypted saved TOTP/MPIN credentials, persist the new
                # token/SID, and verify it once before reporting an error.
                credentials = _refresh_saved_kotak_session(broker)
                health_error = _check_kotak_session(broker.id, credentials)
                if health_error:
                    raise RuntimeError(health_error)
            result = {
                "valid": True,
                "checkedAt": datetime.now().isoformat(timespec="seconds"),
                "error": None,
                "userName": broker.name,
                "checkedEpoch": now,
            }
        except (requests.RequestException, RuntimeError) as exc:
            result = {
                "valid": False,
                "checkedAt": datetime.now().isoformat(timespec="seconds"),
                "error": str(exc),
                "userName": None,
                "checkedEpoch": now,
            }
        with broker_health_lock:
            broker_health[broker.id] = result
        return {key: value for key, value in result.items() if key != "checkedEpoch"}
    if broker.broker == "dhan":
        return _dhan_health(broker)
    if broker.broker == "icici":
        return _icici_health(broker)
    if broker.broker != "zerodha":
        return {"valid": False, "checkedAt": None, "error": "Unsupported broker", "userName": None}
    if not broker.access_token_enc:
        return {"valid": False, "checkedAt": None, "error": "Initialization required"}
    now = time.time()
    with broker_health_lock:
        cached = broker_health.get(broker.id)
        if cached and now - cached["checkedEpoch"] < BROKER_HEALTH_TTL:
            return {key: value for key, value in cached.items() if key != "checkedEpoch"}
    try:
        profile = _kite_for(broker).profile()
        result = {
            "valid": True,
            "checkedAt": datetime.now().isoformat(timespec="seconds"),
            "error": None,
            "userName": profile.get("user_name"),
            "checkedEpoch": now,
        }
    except Exception as exc:
        result = {
            "valid": False,
            "checkedAt": datetime.now().isoformat(timespec="seconds"),
            "error": str(exc),
            "userName": None,
            "checkedEpoch": now,
        }
    with broker_health_lock:
        broker_health[broker.id] = result
    return {key: value for key, value in result.items() if key != "checkedEpoch"}


@app.get("/login")
def login():
    if session.get("admin"):
        return redirect(url_for("dashboard"))
    return render_template("login.html")


@app.post("/login")
def login_post():
    username = str(request.form.get("username") or "").strip()
    password = str(request.form.get("password") or "")
    if username.lower() == ADMIN_USER.lower() and secrets.compare_digest(password, ADMIN_PASSWORD):
        session.clear()
        session["admin"] = True
        session["username"] = ADMIN_USER
        session.permanent = True
        return redirect(url_for("dashboard"))
    return render_template("login.html", error="Invalid username or password"), 401


@app.post("/logout")
@login_required
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.get("/")
@login_required
def dashboard():
    return render_template(
        "dashboard.html",
        username=ADMIN_USER,
        indexes=STRATEGY_SLOTS,
        scripts=INDEX_DEFAULTS,
        max_equity_instruments=MAX_EQUITY_INSTRUMENTS,
    )


@app.get("/api/dashboard")
@login_required
def dashboard_data():
    _cleanup_old_trade_csvs()
    brokers = Broker.query.order_by(Broker.created_at.desc()).all()
    latest_runs: dict[str, StrategyRun] = {}
    for run in StrategyRun.query.order_by(StrategyRun.created_at.desc()).all():
        latest_runs.setdefault(run.strategy_key, run)

    states = {}
    with process_lock:
        for key, run in latest_runs.items():
            process = processes.get(key)
            states[key] = {
                "id": run.id,
                "status": run.status,
                "active": bool(process and process.thread.is_alive() and run.status in {"scheduled", "running", "starting"}),
                "pid": run.pid,
                "config": run.config,
                "startedAt": _iso(run.started_at),
                "stoppedAt": _iso(run.stopped_at),
                "lastOrderError": run.last_order_error,
                "lastOrderErrorAt": _iso(run.last_order_error_at),
                "logs": list(process.logs)[-100:] if process else [],
            }
    for key, state in states.items():
        config = state.get("config") or {}
        underlyings = {
            str(item.get("underlying") or "")
            for item in (config.get("instruments") or [config])
            if str(item.get("underlying") or "")
        }
        state["recoverableExit"] = bool(
            any(
                _unmatched_csv_entries(
                    underlying,
                    paper_mode=str(config.get("mode") or "paper") != "live",
                    strategy_key=key,
                )
                for underlying in underlyings
            )
        )
    broker_rows = []
    for item in brokers:
        row = item.public()
        row["health"] = _broker_health(item)
        # Kotak initialization is established by the saved trading token and
        # SID. A transient position-book/DNS probe must not turn an initialized
        # order broker back into an "Initialize" action in the dashboard.
        if item.broker == "kotak":
            row["initialized"] = _kotak_session_initialized(item)
        else:
            row["initialized"] = bool(row["initialized"] and row["health"]["valid"])
        broker_rows.append(row)
    min_trade_day, max_trade_day = _trade_csv_retention_window()
    level_snapshots: dict[str, dict[str, Any] | None] = {}
    for key in STRATEGY_SLOTS:
        state = states.get(key)
        config = (state or {}).get("config") or {}
        instruments = config.get("instruments") or ([config] if config else [])
        snapshots = []
        for instrument in instruments:
            suffix = "" if len(instruments) == 1 else f"_{instrument.get('scriptKey')}"
            path = INSTANCE_DIR / f"levels_{key}{suffix}.json"
            try:
                snapshot = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
            except (OSError, ValueError, TypeError):
                snapshot = None
            snapshots.append({"instrument": instrument, "state": snapshot})
        level_snapshots[key] = snapshots[0]["state"] if snapshots else None
        if state is not None:
            state["instrumentStates"] = snapshots
            state["stopLosses"] = [
                {
                    "symbol": item["instrument"].get("symbol"),
                    "value": float(position["stop_price"]) if position.get("stop_price") is not None else None,
                    "kind": str(position.get("kind") or "DIRECTIONAL"),
                    "direction": position.get("direction"),
                    "active": True,
                }
                for item in snapshots
                for position in [(item.get("state") or {}).get("position")]
                if isinstance(position, dict) and (state.get("active") or state.get("recoverableExit"))
            ]
    return jsonify(
        {
            "brokers": broker_rows,
            "strategies": states,
            "indexes": STRATEGY_SLOTS,
            "levels": level_snapshots,
            "tradeCsv": {
                "minDate": min_trade_day.isoformat(),
                "maxDate": max_trade_day.isoformat(),
                "retentionDays": TRADE_CSV_RETENTION_DAYS,
                "message": "It stores only one month of data.",
            },
        }
    )


@app.get("/api/instruments/search")
@login_required
def search_instruments():
    exchange = str(request.args.get("exchange") or "NSE").strip().upper()
    if exchange not in {"NSE", "BSE", "NFO", "BFO"}:
        return jsonify({"error": "Select NSE, BSE, NFO, or BFO"}), 400
    query = str(request.args.get("q") or "").strip().upper()[:100]
    category = str(request.args.get("category") or "ALL").strip().upper()
    if category not in {*CATEGORY_LABELS, "ALL", "OPTIONS"}:
        return jsonify({"error": "Select a valid instrument category"}), 400
    try:
        instruments = instrument_catalog.get(exchange)
    except Exception as exc:
        return jsonify({"error": f"Could not load {exchange} symbols: {exc}"}), 502

    tokens = query.split()
    matches = [item for item in instruments if
               (category == "ALL" or item["category"] == category
                or category == "OPTIONS" and item["category"] in {"CE", "PE"})
               and all(token in f'{item["symbol"]} {item["name"]} {item["type"]} {item["expiry"]} {item["strike"]}'.upper()
                       for token in tokens)]
    if query:
        matches.sort(key=lambda item: (not item["symbol"].startswith(query), item["symbol"]))
    categories = [{"value": value, "label": label,
                   "count": sum(item["category"] == value for item in instruments)}
                  for value, label in CATEGORY_LABELS.items()]
    catalog = request.args.get("catalog") == "1"
    return jsonify({"exchange": exchange, "query": query, "categories": categories,
                    "symbols": matches if catalog else matches[:80]})


@app.post("/api/brokers")
@login_required
def add_broker():
    payload = request.get_json(silent=True) or {}
    name = str(payload.get("name") or "").strip()
    broker_type = str(payload.get("broker") or "zerodha").strip().lower()
    if broker_type not in {"zerodha", "kotak", "dhan", "icici"}:
        return jsonify({"error": "Unsupported broker"}), 400
    if not name:
        return jsonify({"error": "Profile name is required"}), 400

    if broker_type == "icici":
        credentials, error = _icici_credentials_from_payload(payload)
        if error:
            return jsonify({"error": error}), 400
        broker = Broker(
            name=name, broker="icici",
            api_key_enc=_encrypt(credentials["apiKey"]), secret_key_enc=_encrypt(credentials["secretKey"]),
            credentials_enc=_encrypt(json.dumps(credentials)),
            initialized_at=datetime.now() if credentials.get("sessionToken") else None,
        )
    elif broker_type == "dhan":
        credentials, error = _dhan_credentials_from_payload(payload)
        if error:
            return jsonify({"error": error}), 400
        broker = Broker(
            name=name, broker="dhan",
            api_key_enc=_encrypt(credentials["clientId"]), secret_key_enc=_encrypt("dhan"),
            credentials_enc=_encrypt(json.dumps(credentials)), initialized_at=datetime.now(),
        )
    elif broker_type == "zerodha":
        api_key = str(payload.get("apiKey") or "").strip()
        secret_key = str(payload.get("secretKey") or "").strip()
        if not api_key or not secret_key:
            return jsonify({"error": "API key and secret key are required"}), 400
        broker = Broker(
            name=name, broker=broker_type,
            api_key_enc=_encrypt(api_key), secret_key_enc=_encrypt(secret_key),
        )
    else:
        credentials, error = _execution_credentials_from_payload(broker_type, payload)
        if error:
            return jsonify({"error": error}), 400
        broker = Broker(
            name=name,
            broker=broker_type,
            api_key_enc=_encrypt(credentials.get("apiKey", broker_type)),
            secret_key_enc=_encrypt("execution-only"),
            credentials_enc=_encrypt(json.dumps(credentials)),
            initialized_at=datetime.now(),
        )
    db.session.add(broker)
    db.session.commit()
    return jsonify({"broker": broker.public(), "requiresInitialization": broker_type == "zerodha"}), 201


@app.post("/api/brokers/<int:broker_id>/initialize")
@login_required
def reinitialize_broker(broker_id: int):
    broker = db.get_or_404(Broker, broker_id)
    if broker.broker != "kotak":
        return jsonify({"error": "This initialization endpoint is only for Kotak"}), 400
    credentials = broker.credentials
    required = ("consumerKey", "ucc", "mobileNumber", "mpin", "totpSecret", "baseUrl")
    if any(not credentials.get(key) for key in required):
        return jsonify({"error": "Saved Kotak credentials are incomplete; reconnect the broker"}), 400
    try:
        credentials.update(_initialize_kotak_session(credentials))
    except (ValueError, RuntimeError, requests.RequestException) as exc:
        with broker_health_lock:
            broker_health.pop(broker.id, None)
        return jsonify({"error": f"Kotak initialization failed: {exc}"}), 400
    broker.credentials_enc = _encrypt(json.dumps(credentials))
    broker.initialized_at = datetime.now()
    db.session.commit()
    with broker_health_lock:
        broker_health.pop(broker.id, None)
    return jsonify({"broker": broker.public(), "message": "Kotak initialized successfully"})


def _execution_credentials_from_payload(
    broker_type: str, payload: dict[str, Any]
) -> tuple[dict[str, str], str | None]:
    credentials = {
        "consumerKey": str(payload.get("consumerKey") or "").strip(),
        "ucc": str(payload.get("ucc") or "").strip().upper(),
        "mobileNumber": _kotak_mobile(str(payload.get("mobileNumber") or "")),
        "mpin": str(payload.get("mpin") or "").strip(),
        "totpSecret": str(payload.get("totpSecret") or "").strip().replace(" ", ""),
        "baseUrl": str(payload.get("baseUrl") or "https://mis.kotaksecurities.com").strip(),
    }
    required = ("consumerKey", "ucc", "mobileNumber", "mpin", "totpSecret")
    missing = [key for key in required if not credentials[key]]
    if missing:
        return {}, f"Missing {broker_type.title()} credentials: {', '.join(missing)}"
    try:
        credentials.update(_initialize_kotak_session(credentials))
    except (ValueError, RuntimeError, requests.RequestException) as exc:
        return {}, f"Kotak authentication failed: {exc}"
    return credentials, None


def _kotak_mobile(value: str) -> str:
    """Kotak's login wants the number with the country code: 9876543210 / 91 9876543210 / +91-98765 43210 -> +919876543210."""
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    if len(digits) == 10:
        return f"+91{digits}"
    if len(digits) == 12 and digits.startswith("91"):
        return f"+{digits}"
    if len(digits) == 11 and digits.startswith("0"):
        return f"+91{digits[1:]}"
    return str(value or "").strip()


def _totp_now(secret: str, period: int = 30, digits: int = 6) -> str:
    try:
        key = base64.b32decode(secret.upper() + "=" * ((8 - len(secret) % 8) % 8), casefold=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("TOTP secret is not valid Base32") from exc
    counter = int(time.time()) // period
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(code).zfill(digits)


def _initialize_kotak_session(credentials: dict[str, str]) -> dict[str, str]:
    base_url = credentials["baseUrl"].rstrip("/")
    # Kotak binds the generated trading session to the request's public IP.
    # Authentication and all later order calls must therefore use the same
    # configured source address.
    http_client = build_user_requests_session(broker="kotak")
    common_headers = {
        "Authorization": credentials["consumerKey"],
        "neo-fin-key": "neotradeapi",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    login = http_client.post(
        f"{base_url}/login/1.0/tradeApiLogin",
        headers=common_headers,
        json={
            "mobileNumber": _kotak_mobile(credentials["mobileNumber"]),   # also fixes profiles saved without +91
            "ucc": credentials["ucc"],
            "totp": _totp_now(credentials["totpSecret"]),
        },
        timeout=30,
    )
    try:
        login_body = login.json()
    except ValueError as exc:
        raise RuntimeError(f"TOTP login returned HTTP {login.status_code}") from exc
    if not isinstance(login_body, dict):
        raise RuntimeError("TOTP login returned an unexpected response")
    login_data = login_body.get("data") if isinstance(login_body, dict) else None
    login_data = login_data if isinstance(login_data, dict) else {}
    view_token = login_data.get("token") or login_body.get("token")
    sid = login_data.get("sid") or login_body.get("sid")
    if login.status_code not in (200, 201) or not view_token or not sid:
        message = login_body.get("message") or login_body.get("error") or "TOTP login was rejected"
        raise RuntimeError(str(message))

    validation_headers = {**common_headers, "sid": str(sid), "Auth": str(view_token)}
    validation = http_client.post(
        f"{base_url}/login/1.0/tradeApiValidate",
        headers=validation_headers,
        json={"mpin": credentials["mpin"]},
        timeout=30,
    )
    try:
        validation_body = validation.json()
    except ValueError as exc:
        raise RuntimeError(f"MPIN validation returned HTTP {validation.status_code}") from exc
    if not isinstance(validation_body, dict):
        raise RuntimeError("MPIN validation returned an unexpected response")
    validation_data = validation_body.get("data") if isinstance(validation_body, dict) else None
    validation_data = validation_data if isinstance(validation_data, dict) else {}
    final_token = validation_data.get("token") or validation_body.get("token")
    final_sid = validation_data.get("sid") or validation_body.get("sid") or sid
    order_base_url = validation_data.get("baseUrl") or validation_body.get("baseUrl") or base_url
    if validation.status_code not in (200, 201) or not final_token:
        message = validation_body.get("message") or validation_body.get("error") or "MPIN validation was rejected"
        raise RuntimeError(str(message))
    return {"finalToken": str(final_token), "sid": str(final_sid), "baseUrl": str(order_base_url)}


@app.delete("/api/brokers/<int:broker_id>")
@login_required
def delete_broker(broker_id: int):
    broker = db.get_or_404(Broker, broker_id)
    active = StrategyRun.query.filter_by(broker_id=broker.id).filter(StrategyRun.status.in_(["running", "scheduled"])).first()
    if active:
        return jsonify({"error": "Stop the active strategy before deleting this broker"}), 409
    db.session.delete(broker)
    db.session.commit()
    with broker_health_lock:
        broker_health.pop(broker_id, None)
    return jsonify({"ok": True})


# ------------------------------------------------------------------ Dhan account (margin, token)
# Credentials (encrypted): clientId, accessToken (24-hour JWT), expiryTime, optional pin + totpSecret
# for automatic daily login, and the account name/UCC/DDPI Dhan reports. Nothing here places orders.

DHAN_HEALTH_TTL = 60
DHAN_RENEW_BEFORE_SECONDS = 2 * 3600       # renew an active token when it has less than 2 hours left


def _dhan_expiry_seconds(credentials: dict[str, Any]) -> float | None:
    """Seconds until the saved token expires (negative = expired), or None when unknown."""
    raw = credentials.get("expiryTime") or dhan.token_expiry(str(credentials.get("accessToken") or ""))
    if not raw:
        return None
    try:
        expiry = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=EXCHANGE_TZ)      # Dhan writes local (IST) times without an offset
    return (expiry - datetime.now(EXCHANGE_TZ)).total_seconds()


def _dhan_save(broker: Broker, credentials: dict[str, Any]) -> None:
    broker.credentials_enc = _encrypt(json.dumps(credentials))
    broker.initialized_at = datetime.now()
    db.session.commit()
    with broker_health_lock:
        broker_health.pop(broker.id, None)


def _dhan_apply_token(credentials: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    credentials = {**credentials, "accessToken": result["accessToken"], "expiryTime": result.get("expiryTime")}
    for key in ("clientName", "ucc"):
        if result.get(key):
            credentials[key] = result[key]
    if result.get("ddpi") is not None:
        credentials["ddpi"] = result["ddpi"]
    credentials.pop("disconnected", None)
    return credentials


def _dhan_new_token(credentials: dict[str, Any]) -> dict[str, Any]:
    """Renew the active token, or log in again with the saved PIN + TOTP when it has expired."""
    token = str(credentials.get("accessToken") or "")
    left = _dhan_expiry_seconds(credentials) if token else None
    if token and (left is None or left > 60):
        try:
            return _dhan_apply_token(credentials, dhan.renew_token(token, credentials["clientId"]))
        except (dhan.DhanError, requests.RequestException):
            if not _dhan_auto_login(credentials):
                raise
    if _dhan_auto_login(credentials):
        result = dhan.generate_token(credentials["clientId"], credentials["pin"], _totp_now(credentials["totpSecret"]))
        return _dhan_apply_token(credentials, result)
    if credentials.get("totpSecret") and not dhan.totp_secret_valid(credentials["totpSecret"]):
        raise dhan.DhanError("The saved TOTP secret is not a TOTP secret (it should be the long letters-and-digits code from "
                             "Dhan's 'Setup TOTP' page, not the 6-digit number). Use 'Log in at Dhan' or 'PIN + code' below.")
    raise dhan.DhanError(("The access token has expired." if token else "There is no access token.")
                         + " Use 'Log in at Dhan' or 'PIN + code' below.")


def _dhan_auto_login(credentials: dict[str, Any]) -> bool:
    """Daily login by itself needs the PIN and a real TOTP secret (not the 6-digit code)."""
    return bool(credentials.get("pin") and dhan.totp_secret_valid(str(credentials.get("totpSecret") or "")))


def _dhan_credentials_from_payload(payload: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    token = str(payload.get("accessToken") or "").strip()
    credentials: dict[str, Any] = {
        "clientId": str(payload.get("clientId") or "").strip() or (dhan.token_client_id(token) or ""),
        "accessToken": token,
        "expiryTime": dhan.token_expiry(token) if token else None,
        "pin": str(payload.get("pin") or "").strip(),
        "totpSecret": str(payload.get("totpSecret") or "").strip().replace(" ", ""),
        "apiKey": str(payload.get("dhanApiKey") or "").strip(),
        "apiSecret": str(payload.get("dhanApiSecret") or "").strip(),
    }
    if not credentials["clientId"]:
        return {}, "Dhan client ID is required"
    if credentials["totpSecret"] and not dhan.totp_secret_valid(credentials["totpSecret"]):
        return {}, ("That is not a TOTP secret: it should be the long letters-and-digits code from Dhan's 'Setup TOTP' "
                    "page, not the 6-digit number from the app. Leave it empty and use 'Log in at Dhan' instead.")
    if not token and credentials["apiKey"] and credentials["apiSecret"]:
        return credentials, None          # saved; the user logs in at Dhan next (consent flow)
    if not token and not (credentials["pin"] and credentials["totpSecret"]):
        return {}, "Give your Dhan API key and secret (then log in at Dhan), or paste an access token"
    try:
        if not token:
            credentials = _dhan_apply_token(credentials, dhan.generate_token(
                credentials["clientId"], credentials["pin"], _totp_now(credentials["totpSecret"])))
        dhan.fund_limit(credentials["accessToken"])        # proves the token works
    except (dhan.DhanError, ValueError) as exc:
        return {}, f"Dhan connection failed: {exc}"
    except requests.RequestException as exc:
        return {}, f"Could not reach Dhan: {exc}"
    return credentials, None


def _dhan_health(broker: Broker, force: bool = False) -> dict[str, Any]:
    """Connection state plus margin, cached for a minute. Renews the token when it is about to expire."""
    now = time.time()
    with broker_health_lock:
        cached = broker_health.get(broker.id)
        if cached and not force and now - cached["checkedEpoch"] < DHAN_HEALTH_TTL:
            return {key: value for key, value in cached.items() if key != "checkedEpoch"}
    credentials = broker.credentials
    base = {"checkedAt": datetime.now().isoformat(timespec="seconds"), "userName": credentials.get("clientName") or None}
    if credentials.get("disconnected") or not credentials.get("accessToken"):
        return {**base, "valid": False, "error": "Disconnected", "funds": None, "expiryTime": None}
    try:
        left = _dhan_expiry_seconds(credentials)
        if left is not None and left < DHAN_RENEW_BEFORE_SECONDS:
            try:
                credentials = _dhan_new_token(credentials)
                _dhan_save(broker, credentials)
            except (dhan.DhanError, requests.RequestException):
                if left <= 0:
                    raise
        funds = dhan.fund_limit(credentials["accessToken"])
        result = {**base, "valid": True, "error": None, "funds": funds, "expiryTime": credentials.get("expiryTime")}
    except (dhan.DhanError, requests.RequestException, ValueError) as exc:
        result = {**base, "valid": False, "error": str(exc), "funds": None, "expiryTime": credentials.get("expiryTime")}
    with broker_health_lock:
        broker_health[broker.id] = {**result, "checkedEpoch": now}
    return result


def _dhan_broker_or_404(broker_id: int) -> Broker:
    broker = db.get_or_404(Broker, broker_id)
    if broker.broker != "dhan":
        abort(404)
    return broker


def _dhan_details(broker: Broker, health: dict[str, Any]) -> dict[str, Any]:
    credentials = broker.credentials
    left = _dhan_expiry_seconds(credentials) if credentials.get("accessToken") else None
    return {
        "broker": {**broker.public(), "initialized": bool(health.get("valid"))},
        "clientId": credentials.get("clientId"),
        "clientName": credentials.get("clientName"),
        "ucc": credentials.get("ucc"),
        "ddpi": credentials.get("ddpi"),
        "expiryTime": credentials.get("expiryTime"),
        "expiresInSeconds": round(left) if left is not None else None,
        "autoLogin": _dhan_auto_login(credentials),
        "badTotpSecret": bool(credentials.get("totpSecret")) and not dhan.totp_secret_valid(str(credentials.get("totpSecret"))),
        "apiKeySaved": bool(credentials.get("apiKey") and credentials.get("apiSecret")),
        "loginUrl": url_for("dhan_login_start", broker_id=broker.id),
        "redirectUrl": url_for("dhan_callback", _external=True),
        "connected": bool(health.get("valid")),
        "funds": health.get("funds"),
        "error": health.get("error"),
        "checkedAt": health.get("checkedAt"),
    }


@app.get("/api/brokers/<int:broker_id>/dhan")
@login_required
def dhan_account(broker_id: int):
    broker = _dhan_broker_or_404(broker_id)
    health = _dhan_health(broker, force=request.args.get("refresh") == "1")
    return jsonify(_dhan_details(broker, health))


@app.post("/api/brokers/<int:broker_id>/dhan/renew")
@login_required
def dhan_renew(broker_id: int):
    broker = _dhan_broker_or_404(broker_id)
    try:
        credentials = _dhan_new_token({**broker.credentials, "disconnected": False})
    except (dhan.DhanError, ValueError) as exc:
        return jsonify({"error": str(exc)}), 400
    except requests.RequestException as exc:
        return jsonify({"error": f"Could not reach Dhan: {exc}"}), 502
    _dhan_save(broker, credentials)
    return jsonify({**_dhan_details(broker, _dhan_health(broker, force=True)), "message": "Dhan token regenerated for 24 hours."})


@app.post("/api/brokers/<int:broker_id>/dhan/token")
@login_required
def dhan_set_token(broker_id: int):
    broker = _dhan_broker_or_404(broker_id)
    token = str((request.get_json(silent=True) or {}).get("accessToken") or "").strip()
    if not token:
        return jsonify({"error": "Paste the access token from web.dhan.co"}), 400
    owner = dhan.token_client_id(token)
    if owner and owner != broker.credentials.get("clientId"):
        return jsonify({"error": f"This token belongs to Dhan client {owner}, not {broker.credentials.get('clientId')}"}), 400
    try:
        dhan.fund_limit(token)
    except dhan.DhanError as exc:
        return jsonify({"error": str(exc)}), 400
    except requests.RequestException as exc:
        return jsonify({"error": f"Could not reach Dhan: {exc}"}), 502
    credentials = {**broker.credentials, "accessToken": token, "expiryTime": dhan.token_expiry(token)}
    credentials.pop("disconnected", None)
    _dhan_save(broker, credentials)
    return jsonify({**_dhan_details(broker, _dhan_health(broker, force=True)), "message": "Dhan connected."})


@app.post("/api/brokers/<int:broker_id>/dhan/disconnect")
@login_required
def dhan_disconnect(broker_id: int):
    """Forget the access token (and stop automatic login). The client ID stays so reconnecting is one paste."""
    broker = _dhan_broker_or_404(broker_id)
    credentials = {**broker.credentials, "accessToken": "", "expiryTime": None, "disconnected": True}
    _dhan_save(broker, credentials)
    return jsonify({**_dhan_details(broker, _dhan_health(broker, force=True)), "message": "Dhan disconnected."})


def _dhan_connected_reply(broker: Broker, credentials: dict[str, Any], message: str):
    _dhan_save(broker, credentials)
    return jsonify({**_dhan_details(broker, _dhan_health(broker, force=True)), "message": message})


@app.post("/api/brokers/<int:broker_id>/dhan/apikey")
@login_required
def dhan_set_api_key(broker_id: int):
    """Save the Dhan API key + secret (12 months) for 'Log in at Dhan'. Also clears a wrong TOTP secret if asked."""
    broker = _dhan_broker_or_404(broker_id)
    payload = request.get_json(silent=True) or {}
    api_key, api_secret = str(payload.get("apiKey") or "").strip(), str(payload.get("apiSecret") or "").strip()
    if not api_key or not api_secret:
        return jsonify({"error": "Enter both the API key and the API secret from web.dhan.co"}), 400
    credentials = {**broker.credentials, "apiKey": api_key, "apiSecret": api_secret}
    try:      # proves the key works (a consent is cheap: Dhan allows 25 a day)
        dhan.generate_consent(credentials["clientId"], api_key, api_secret)
    except dhan.DhanError as exc:
        return jsonify({"error": f"Dhan did not accept the API key: {exc}"}), 400
    except requests.RequestException as exc:
        return jsonify({"error": f"Could not reach Dhan: {exc}"}), 502
    _dhan_save(broker, credentials)
    return jsonify({**_dhan_details(broker, _dhan_health(broker, force=True)), "message": "API key saved. Now click Log in at Dhan."})


@app.post("/api/brokers/<int:broker_id>/dhan/code")
@login_required
def dhan_connect_with_code(broker_id: int):
    """Connect now with the PIN and the current 6-digit code from the authenticator app (nothing extra is saved)."""
    broker = _dhan_broker_or_404(broker_id)
    payload = request.get_json(silent=True) or {}
    pin, code = str(payload.get("pin") or "").strip(), str(payload.get("code") or "").strip().replace(" ", "")
    if not pin or not (code.isdigit() and len(code) == 6):
        return jsonify({"error": "Enter your Dhan PIN and the 6-digit code shown in your authenticator app"}), 400
    try:
        result = dhan.generate_token(broker.credentials["clientId"], pin, code)
    except dhan.DhanError as exc:
        return jsonify({"error": f"{exc}. Check the PIN, and use a fresh code (it changes every 30 seconds)."}), 400
    except requests.RequestException as exc:
        return jsonify({"error": f"Could not reach Dhan: {exc}"}), 502
    return _dhan_connected_reply(broker, _dhan_apply_token(broker.credentials, result), "Dhan connected for 24 hours.")


@app.post("/api/brokers/<int:broker_id>/dhan/consent")
@login_required
def dhan_paste_consent(broker_id: int):
    """Finish 'Log in at Dhan' by hand: paste the address Dhan opened after login (…?tokenId=…)."""
    broker = _dhan_broker_or_404(broker_id)
    credentials = broker.credentials
    if not (credentials.get("apiKey") and credentials.get("apiSecret")):
        return jsonify({"error": "Save the Dhan API key and secret first"}), 400
    try:
        token_id = dhan.clean_token_id(str((request.get_json(silent=True) or {}).get("tokenId") or ""))
        if not token_id:
            raise dhan.DhanError("Paste the address Dhan opened after login")
        result = dhan.consume_consent(token_id, credentials["apiKey"], credentials["apiSecret"])
    except dhan.DhanError as exc:
        return jsonify({"error": str(exc)}), 400
    except requests.RequestException as exc:
        return jsonify({"error": f"Could not reach Dhan: {exc}"}), 502
    return _dhan_connected_reply(broker, _dhan_apply_token(credentials, result), "Dhan connected.")


@app.get("/brokers/<int:broker_id>/dhan/login")
@login_required
def dhan_login_start(broker_id: int):
    """Start 'Log in at Dhan': Dhan's own login page (PIN / OTP), which returns to /broker/dhan/callback."""
    broker = _dhan_broker_or_404(broker_id)
    credentials = broker.credentials
    if not (credentials.get("apiKey") and credentials.get("apiSecret")):
        return redirect(url_for("dashboard", broker_error="Save your Dhan API key and secret first (Dhan card → Broker details)."))
    try:
        consent = dhan.generate_consent(credentials["clientId"], credentials["apiKey"], credentials["apiSecret"])
    except (dhan.DhanError, requests.RequestException) as exc:
        return redirect(url_for("dashboard", broker_error=f"Dhan login could not start: {exc}"))
    session["dhan_broker_id"] = broker.id
    return redirect(dhan.consent_login_url(consent))


@app.get("/broker/dhan/callback")
@login_required
def dhan_callback():
    token_id = next((value for key, value in request.args.items() if key.lower() == "tokenid"), "").strip()
    if not token_id:
        return redirect(url_for("dashboard", broker_error="Dhan did not return a login. Try Log in at Dhan again."))
    broker_id = session.pop("dhan_broker_id", None)
    broker = db.session.get(Broker, int(broker_id)) if broker_id else None
    if broker is None:
        profiles = Broker.query.filter_by(broker="dhan").all()
        broker = profiles[0] if len(profiles) == 1 else None
    if broker is None or broker.broker != "dhan":
        return redirect(url_for("dashboard", broker_error="Dhan profile not found."))
    credentials = broker.credentials
    try:
        result = dhan.consume_consent(token_id, credentials["apiKey"], credentials["apiSecret"])
    except (dhan.DhanError, requests.RequestException, KeyError) as exc:
        return redirect(url_for("dashboard", broker_error=f"Dhan login failed: {exc}"))
    _dhan_save(broker, _dhan_apply_token(credentials, result))
    return redirect(url_for("dashboard", broker_ready="1"))


@app.get("/api/dhan/account")
@login_required
def dhan_account_page():
    """The Dhan page: funds in full, demat holdings, today's positions and orders. Read-only (4 calls)."""
    broker = Broker.query.filter_by(broker="dhan").order_by(Broker.created_at).first()
    if broker is None:
        return jsonify({"connected": False, "brokerId": None, "error": "No Dhan account. Connect it from the top bar."})
    health = _dhan_health(broker, force=request.args.get("refresh") == "1")
    credentials = broker.credentials
    base = {"brokerId": broker.id, "name": broker.name, "clientId": credentials.get("clientId"),
            "clientName": credentials.get("clientName"), "funds": health.get("funds"), "expiryTime": credentials.get("expiryTime"),
            "checkedAt": datetime.now(EXCHANGE_TZ).isoformat(timespec="seconds")}
    if not health.get("valid"):
        return jsonify({**base, "connected": False, "error": health.get("error") or "Connect Dhan from the top bar"})
    token = credentials["accessToken"]
    try:
        holdings = dhan.holdings(token)
        positions = dhan.positions(token)
        orders = dhan.orders(token)
        try:
            profile = dhan.profile(token)
        except dhan.DhanError:
            profile = None
    except (dhan.DhanError, requests.RequestException) as exc:
        return jsonify({**base, "connected": False, "error": str(exc)})
    return jsonify({**base, "connected": True, "error": None, "holdings": holdings, "positions": positions,
                    "orders": orders, "profile": profile})


# ------------------------------------------------------------------ ICICI Direct account (Breeze API: funds, holdings)
# Credentials (encrypted): apiKey, secretKey, sessionToken (from the daily login), userId, userName, loggedInAt.
# ICICI needs a browser login (with OTP) once a day; there is no token renewal. Nothing here places orders.

ICICI_HEALTH_TTL = 300        # funds = 2 calls; ICICI allows 5000 a day (also used by data downloads)


def _icici_save(broker: Broker, credentials: dict[str, Any]) -> None:
    broker.credentials_enc = _encrypt(json.dumps(credentials))
    broker.initialized_at = datetime.now()
    db.session.commit()
    with broker_health_lock:
        broker_health.pop(broker.id, None)


def _icici_login(credentials: dict[str, Any], api_session: str) -> dict[str, Any]:
    """Turn the API session from ICICI's login redirect into a session token, and prove it works."""
    details = icici.customer_details(credentials["apiKey"], icici.clean_session(api_session))
    icici.funds(credentials["apiKey"], credentials["secretKey"], details["sessionToken"])
    credentials = {**credentials, **details, "loggedInAt": datetime.now(EXCHANGE_TZ).isoformat(timespec="seconds")}
    credentials.pop("disconnected", None)
    return credentials


def _icici_credentials_from_payload(payload: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    credentials: dict[str, Any] = {
        "apiKey": str(payload.get("apiKey") or "").strip(),
        "secretKey": str(payload.get("secretKey") or "").strip(),
    }
    if not credentials["apiKey"] or not credentials["secretKey"]:
        return {}, "ICICI API key and secret key are required"
    api_session = str(payload.get("apiSession") or "").strip()
    if not api_session:
        return credentials, None          # saved; the user logs in at ICICI next
    try:
        return _icici_login(credentials, api_session), None
    except icici.IciciError as exc:
        return {}, f"ICICI login failed: {exc}"
    except requests.RequestException as exc:
        return {}, f"Could not reach ICICI Direct: {exc}"


def _icici_health(broker: Broker, force: bool = False) -> dict[str, Any]:
    """Connection state plus funds, cached for five minutes."""
    now = time.time()
    with broker_health_lock:
        cached = broker_health.get(broker.id)
        # a failure is kept only 30 s, so a new login (saved by another request or process) shows up quickly
        if cached and not force and now - cached["checkedEpoch"] < (ICICI_HEALTH_TTL if cached.get("valid") else 30):
            return {key: value for key, value in cached.items() if key != "checkedEpoch"}
    credentials = broker.credentials
    base = {"checkedAt": datetime.now().isoformat(timespec="seconds"), "userName": credentials.get("userName") or None}
    if credentials.get("disconnected"):
        return {**base, "valid": False, "error": "Disconnected", "funds": None}
    if not credentials.get("sessionToken"):
        return {**base, "valid": False, "error": "Log in at ICICI Direct", "funds": None}
    try:
        funds = icici.funds(credentials["apiKey"], credentials["secretKey"], credentials["sessionToken"])
        result = {**base, "valid": True, "error": None, "funds": funds}
    except (icici.IciciError, requests.RequestException) as exc:
        result = {**base, "valid": False, "error": str(exc), "funds": None}
    with broker_health_lock:
        broker_health[broker.id] = {**result, "checkedEpoch": now}
    return result


def _icici_broker_or_404(broker_id: int) -> Broker:
    broker = db.get_or_404(Broker, broker_id)
    if broker.broker != "icici":
        abort(404)
    return broker


def _icici_details(broker: Broker, health: dict[str, Any], with_holdings: bool = False) -> dict[str, Any]:
    credentials = broker.credentials
    details: dict[str, Any] = {
        "broker": {**broker.public(), "initialized": bool(health.get("valid"))},
        "userId": credentials.get("userId"),
        "userName": credentials.get("userName"),
        "segments": credentials.get("segments") or [],
        "loggedInAt": credentials.get("loggedInAt"),
        "connected": bool(health.get("valid")),
        "funds": health.get("funds"),
        "error": health.get("error"),
        "checkedAt": health.get("checkedAt"),
        "loginUrl": url_for("icici_login_start", broker_id=broker.id),
        "redirectUrl": url_for("icici_callback", _external=True),
        "holdings": None,
        "positions": None,
    }
    if with_holdings and health.get("valid"):
        keys = (credentials["apiKey"], credentials["secretKey"], credentials["sessionToken"])
        try:
            details["holdings"] = icici.demat_holdings(*keys)
            details["positions"] = icici.positions(*keys)
        except (icici.IciciError, requests.RequestException) as exc:
            details["holdingsError"] = str(exc)
    return details


@app.get("/api/brokers/<int:broker_id>/icici")
@login_required
def icici_account(broker_id: int):
    broker = _icici_broker_or_404(broker_id)
    health = _icici_health(broker, force=request.args.get("refresh") == "1")
    return jsonify(_icici_details(broker, health, with_holdings=request.args.get("holdings") == "1"))


@app.post("/api/brokers/<int:broker_id>/icici/session")
@login_required
def icici_set_session(broker_id: int):
    """Finish the daily login by hand: paste the apisession value (or the whole redirected address)."""
    broker = _icici_broker_or_404(broker_id)
    api_session = str((request.get_json(silent=True) or {}).get("apiSession") or "").strip()
    if not api_session:
        return jsonify({"error": "Paste the apisession value from the address bar after logging in at ICICI"}), 400
    try:
        credentials = _icici_login(broker.credentials, api_session)
    except icici.IciciError as exc:
        return jsonify({"error": str(exc)}), 400
    except requests.RequestException as exc:
        return jsonify({"error": f"Could not reach ICICI Direct: {exc}"}), 502
    _icici_save(broker, credentials)
    return jsonify({**_icici_details(broker, _icici_health(broker, force=True)), "message": "ICICI Direct connected."})


@app.post("/api/brokers/<int:broker_id>/icici/disconnect")
@login_required
def icici_disconnect(broker_id: int):
    """Forget today's session token. The API key and secret stay, so reconnecting is one login."""
    broker = _icici_broker_or_404(broker_id)
    credentials = {**broker.credentials, "sessionToken": "", "disconnected": True}
    _icici_save(broker, credentials)
    global _icici_feed
    with _icici_feed_lock:
        if _icici_feed is not None:
            _icici_feed.stop()
            _icici_feed = None
    return jsonify({**_icici_details(broker, _icici_health(broker, force=True)), "message": "ICICI Direct disconnected."})


_icici_feed: icici_live.LiveFeed | None = None
_icici_feed_lock = threading.Lock()
_icici_contracts = icici_live.ContractTokens(ROOT_DIR / "cache")


def _icici_live_feed(session_token: str) -> icici_live.LiveFeed:
    """The one Breeze WebSocket of the dashboard; a new day's login replaces it. It closes itself when unused."""
    global _icici_feed
    with _icici_feed_lock:
        _icici_feed = icici_live.follow(_icici_feed, session_token, _icici_contracts)
        return _icici_feed


@app.get("/api/icici/live")
@login_required
def icici_live_prices():
    """Latest ICICI WebSocket ticks of the spot and open legs that /api/icici/fno asked to follow. Asks ICICI nothing."""
    with _icici_feed_lock:
        feed = _icici_feed
    if feed is None or not feed.running:
        return jsonify({"connected": False, "error": None, "ticks": {}})
    return jsonify(feed.snapshot())


@app.get("/api/icici/fno")
@login_required
def icici_fno():
    """The ICICI Direct page: open F&O positions, recent F&O orders, NIFTY spot and F&O margin. Read-only."""
    broker = Broker.query.filter_by(broker="icici").order_by(Broker.created_at).first()
    if broker is None:
        return jsonify({"connected": False, "brokerId": None, "error": "No ICICI Direct account. Connect it from the top bar."})
    health = _icici_health(broker)
    base = {"brokerId": broker.id, "name": broker.name, "userId": broker.credentials.get("userId"),
            "funds": health.get("funds"), "checkedAt": datetime.now(EXCHANGE_TZ).isoformat(timespec="seconds")}
    if not health.get("valid"):
        return jsonify({**base, "connected": False, "error": health.get("error") or "Log in at ICICI Direct"})
    credentials = broker.credentials
    keys = (credentials["apiKey"], credentials["secretKey"], credentials["sessionToken"])
    days = max(1, min(request.args.get("days", default=7, type=int) or 7, 30))
    today = datetime.now(EXCHANGE_TZ)
    try:
        positions = [row for row in icici.positions(*keys) if row["segment"].lower() == "fno" and row["quantity"]]
        orders = icici.orders(*keys, today - timedelta(days=days - 1), today)
        underlying = positions[0]["symbol"] if positions else "NIFTY"
        spot = icici.index_quote(*keys, underlying)
        # Option chains of the expiries held (2 calls each): previous close for Day's P&L, open interest for the chart.
        chains: dict[tuple[str, str, str], dict[str, Any]] = {}
        for symbol, expiry in sorted({(row["symbol"], row["expiryDate"]) for row in positions
                                      if row["expiryDate"] and row["right"].lower() in ("call", "put")}):
            for right in ("call", "put"):
                chains[(symbol, expiry, right)] = icici.option_chain(*keys, symbol, expiry, right)
    except (icici.IciciError, requests.RequestException) as exc:
        return jsonify({**base, "connected": False, "error": str(exc)})

    for row in positions:
        quote = chains.get((row["symbol"], row["expiryDate"], row["right"].lower()), {}).get("strikes", {}).get(row["strike"])
        sign = -1 if row["action"].lower() == "sell" else 1
        row["previousClose"] = quote["previousClose"] if quote else None
        # Held from before today (ICICI gives no open time): day P&L = move since yesterday's close.
        row["dayPnl"] = (row["ltp"] - quote["previousClose"]) * row["quantity"] * sign if quote and quote["previousClose"] and row["ltp"] else None
    # Live prices: the Breeze WebSocket follows the spot and every open leg; /api/icici/live hands out the ticks.
    feed = _icici_live_feed(credentials["sessionToken"])
    spot["stream"] = feed.watch_spot(underlying)
    for row in positions:
        row["stream"] = feed.watch_contract(row["symbol"], row["expiryDate"], row["strike"], row["right"]) if row["expiryDate"] else None
    oi: list[dict[str, Any]] = []
    nearest = min((key[1] for key in chains if key[0] == underlying), default=None)
    if nearest:
        calls = chains[(underlying, nearest, "call")]["strikes"]
        puts = chains[(underlying, nearest, "put")]["strikes"]
        oi = [{"strike": strike, "callOi": calls.get(strike, {}).get("oi"), "putOi": puts.get(strike, {}).get("oi")}
              for strike in sorted(set(calls) | set(puts))]
    return jsonify({**base, "connected": True, "error": None, "positions": positions, "orders": orders, "spot": spot,
                    "days": days, "oi": oi, "oiExpiry": nearest})


@app.get("/api/option-investment/choices")
@login_required
def option_investment_choices():
    """The Option investment page's dropdowns: every NIFTY expiry since July 2024, each with its trading days."""
    import option_investment

    return jsonify({"expiries": option_investment.choices(datetime.now(EXCHANGE_TZ))})


@app.get("/api/option-investment")
@login_required
def option_investment_day():
    """Put and call investment of one NIFTY expiry on one day (option_investment.py). Read-only: from the files
    option_history.py saved, else from ICICI Direct."""
    import option_history
    import option_investment

    expiry, day = str(request.args.get("expiry") or ""), str(request.args.get("date") or "")
    now = datetime.now(EXCHANGE_TZ)
    if not any(row["expiry"] == expiry and day in row["dates"] for row in option_investment.choices(now)):
        return jsonify({"error": "Choose an expiry and a date from the lists"}), 400
    broker = Broker.query.filter_by(broker="icici").order_by(Broker.created_at).first()
    credentials = broker.credentials if broker else {}
    http = requests.Session()

    def fetch(product: str, contract: str, right: str, strike: float, start: str, end: str) -> list[dict[str, Any]]:
        if not credentials.get("sessionToken"):         # saved days open without a login
            raise icici.IciciError("Log in at ICICI Direct (top bar) to fetch this day.")
        return icici.candles(credentials["apiKey"], credentials["sessionToken"], product, contract, right, strike,
                             start, end, session=http)

    try:
        return jsonify(option_investment.load_day(expiry, day, option_history.saved_first(fetch), now, refresh=request.args.get("refresh") == "1"))
    except LookupError as exc:
        return jsonify({"error": str(exc).strip("'")}), 404
    except (icici.IciciError, requests.RequestException) as exc:
        return jsonify({"error": f"ICICI Direct: {exc}"}), 502


@app.get("/brokers/<int:broker_id>/icici/login")
@login_required
def icici_login_start(broker_id: int):
    """Send the browser to ICICI's login page; ICICI comes back to /broker/icici/callback (if that is the app's redirect URL)."""
    broker = _icici_broker_or_404(broker_id)
    session["icici_broker_id"] = broker.id
    return redirect(icici.login_url(broker.credentials.get("apiKey") or broker.api_key))


@app.get("/broker/icici/callback")
@login_required
def icici_callback():
    api_session = next((value for key, value in request.args.items() if key.lower() in ("apisession", "api_session")), "")
    if not api_session.strip():
        return redirect(url_for("dashboard", broker_error="ICICI did not return an API session. Log in at ICICI Direct again."))
    broker_id = session.pop("icici_broker_id", None)
    broker = db.session.get(Broker, int(broker_id)) if broker_id else None
    if broker is None:       # login started outside the dashboard: use the only ICICI profile, if there is one
        profiles = Broker.query.filter_by(broker="icici").all()
        broker = profiles[0] if len(profiles) == 1 else None
    if broker is None or broker.broker != "icici":
        return redirect(url_for("dashboard", broker_error="ICICI profile not found. Use 'Log in at ICICI' on the ICICI card."))
    try:
        _icici_save(broker, _icici_login(broker.credentials, api_session))
    except (icici.IciciError, requests.RequestException) as exc:
        return redirect(url_for("dashboard", broker_error=f"ICICI login failed: {exc}"))
    return redirect(url_for("dashboard", broker_ready="1"))


@app.get("/brokers/<int:broker_id>/initialize")
@login_required
def initialize_broker(broker_id: int):
    broker = db.get_or_404(Broker, broker_id)
    if broker.broker != "zerodha":
        return redirect(url_for("dashboard", broker_ready="1"))
    kite = _configure_kite(KiteConnect(api_key=broker.api_key))
    return login_redirect(kite.login_url(), broker.id, app.secret_key,
                          secure=app.config["SESSION_COOKIE_SECURE"])


@app.get("/broker/callback")
@login_required
def broker_callback():
    request_token = str(request.args.get("request_token") or "").strip()
    if not request_token:
        return redirect(url_for("dashboard", broker_error="Zerodha did not return a request token. Click Initialize and complete login again."))
    auth_state = request.args.get("auth_state")
    if auth_state:
        try:
            broker_id = callback_broker_id(auth_state, request.cookies, app.secret_key)
        except ValueError as exc:
            return redirect(url_for("dashboard", broker_error=str(exc)))
    else:
        # Allow an already-started login to finish during deployment.
        broker_id = session.get("zerodha_broker_id")
    if not broker_id:
        return redirect(url_for("dashboard", broker_error="Zerodha login session was lost. Click Initialize on your broker profile and log in again."))
    broker = db.session.get(Broker, int(broker_id))
    if not broker or broker.broker != "zerodha":
        return redirect(url_for("dashboard", broker_error="Broker profile not found"))
    try:
        kite = _configure_kite(KiteConnect(api_key=broker.api_key))
        data = kite.generate_session(request_token, api_secret=broker.secret_key)
        broker.access_token_enc = _encrypt(data["access_token"])
        broker.zerodha_user_id = data.get("user_id")
        broker.initialized_at = datetime.now()
        db.session.commit()
        with broker_health_lock:
            broker_health.pop(broker.id, None)
        _restart_strategies_for_refreshed_broker(broker)
    except Exception as exc:
        return redirect(url_for("dashboard", broker_error=str(exc)))
    session.pop("zerodha_broker_id", None)
    return clear_login_cookie(redirect(url_for("dashboard", broker_ready="1")), broker.id,
                              secure=app.config["SESSION_COOKIE_SECURE"])


@app.get("/api/books")
@login_required
def books():
    broker_id = request.args.get("brokerId", type=int)
    broker = db.session.get(Broker, broker_id) if broker_id else Broker.query.filter(Broker.access_token_enc.isnot(None)).first()
    paper_orders, paper_trades, paper_positions, paper_realized_pnl = _load_paper_books()
    kotak_profile = Broker.query.filter_by(broker="kotak").order_by(Broker.created_at.desc()).first()
    kotak_books_ok = False
    try:
        kotak_orders, kotak_trades, kotak_positions = _kotak_live_books()
        kotak_books_ok = bool(kotak_profile and _kotak_session_initialized(kotak_profile))
    except (requests.RequestException, RuntimeError, ValueError):
        kotak_orders, kotak_trades, kotak_positions = [], [], []
    if kotak_books_ok:
        _reconcile_broker_closed_strategy_entries(kotak_positions, "kotak")
    # Kotak's position response does not reliably include a changing LTP.
    # Use the initialized Zerodha market-data account for live quotes while
    # retaining Kotak as the execution venue for both entry and exit orders.
    kotak_positions, kotak_unrealized_pnl = _mark_paper_positions_with_quotes(
        broker, kotak_positions
    )
    kotak_realized_pnl = _realized_pnl_from_trades(kotak_trades)
    paper_positions, paper_unrealized_pnl = _mark_paper_positions_with_quotes(broker, paper_positions)
    paper_total_pnl = round(paper_realized_pnl + paper_unrealized_pnl, 2)
    if not broker:
        tracked_positions, tracked_unrealized_pnl = _mark_paper_positions_with_quotes(
            None, _missing_tracked_live_positions(kotak_positions)
        )
        return jsonify(
            _json_safe(
                {
                    "orders": [*kotak_orders, *paper_orders],
                    "trades": [*kotak_trades, *paper_trades],
                    "positions": [*kotak_positions, *tracked_positions, *paper_positions],
                    "totalPnl": round(kotak_realized_pnl + kotak_unrealized_pnl + tracked_unrealized_pnl + paper_total_pnl, 2),
                    "realizedPnl": round(kotak_realized_pnl + paper_realized_pnl, 2),
                    "unrealizedPnl": round(kotak_unrealized_pnl + tracked_unrealized_pnl + paper_unrealized_pnl, 2),
                    "liveRealizedPnl": kotak_realized_pnl,
                    "liveUnrealizedPnl": round(kotak_unrealized_pnl + tracked_unrealized_pnl, 2),
                    "paperRealizedPnl": paper_realized_pnl,
                    "paperUnrealizedPnl": paper_unrealized_pnl,
                    "kotakRealizedPnl": kotak_realized_pnl,
                    "kotakUnrealizedPnl": kotak_unrealized_pnl,
                    "kotakConnected": kotak_books_ok,
                    "broker": None,
                    "error": "Initialize a broker first",
                }
            )
        )
    try:
        kite = _kite_for(broker)
        orders = kite.orders()
        trades = kite.trades()
        position_payload = kite.positions()
        positions = position_payload.get("net", [])
        _reconcile_broker_closed_strategy_entries(positions, "zerodha")
        positions, _ = _mark_paper_positions_with_quotes(broker, positions)
        for position in positions:
            position.setdefault("broker_id", broker.id)
            position.setdefault("source", "Zerodha Live")
            position.setdefault("position_origin", "broker")
            realized = _safe_float(position.get("realised") or position.get("realized"))
            unrealized = (
                _safe_float(position.get("last_price")) - _safe_float(position.get("average_price"))
            ) * _safe_int(position.get("quantity"))
            position["unrealised"] = round(unrealized, 2)
            position["pnl"] = round(realized + unrealized, 2)
        total_pnl = sum(float(item.get("pnl") or 0) for item in positions)
        live_realized_pnl = sum(
            float(item.get("realised") or item.get("realized") or 0)
            for item in positions
        )
        live_unrealized_pnl = sum(
            float(item.get("unrealised") or item.get("unrealized") or 0)
            for item in positions
        )
        tracked_positions, tracked_unrealized_pnl = _mark_paper_positions_with_quotes(
            broker, _missing_tracked_live_positions([*kotak_positions, *positions])
        )
        return jsonify(
            _json_safe(
                {
                    "orders": [*kotak_orders, *paper_orders, *orders],
                    "trades": [*kotak_trades, *paper_trades, *trades],
                    "positions": [*kotak_positions, *tracked_positions, *paper_positions, *positions],
                    "totalPnl": round(kotak_realized_pnl + kotak_unrealized_pnl + tracked_unrealized_pnl + total_pnl + paper_total_pnl, 2),
                    "realizedPnl": round(kotak_realized_pnl + live_realized_pnl + paper_realized_pnl, 2),
                    "unrealizedPnl": round(kotak_unrealized_pnl + tracked_unrealized_pnl + live_unrealized_pnl + paper_unrealized_pnl, 2),
                    "liveRealizedPnl": round(kotak_realized_pnl + live_realized_pnl, 2),
                    "liveUnrealizedPnl": round(kotak_unrealized_pnl + tracked_unrealized_pnl + live_unrealized_pnl, 2),
                    "paperRealizedPnl": paper_realized_pnl,
                    "paperUnrealizedPnl": paper_unrealized_pnl,
                    "kotakRealizedPnl": kotak_realized_pnl,
                    "kotakUnrealizedPnl": kotak_unrealized_pnl,
                    "kotakConnected": kotak_books_ok,
                    "broker": broker.public(),
                }
            )
        )
    except Exception as exc:
        tracked_positions, tracked_unrealized_pnl = _mark_paper_positions_with_quotes(
            broker, _missing_tracked_live_positions(kotak_positions)
        )
        return jsonify(
            _json_safe(
                {
                    "orders": [*kotak_orders, *paper_orders],
                    "trades": [*kotak_trades, *paper_trades],
                    "positions": [*kotak_positions, *tracked_positions, *paper_positions],
                    "totalPnl": round(kotak_realized_pnl + kotak_unrealized_pnl + tracked_unrealized_pnl + paper_total_pnl, 2),
                    "realizedPnl": round(kotak_realized_pnl + paper_realized_pnl, 2),
                    "unrealizedPnl": round(kotak_unrealized_pnl + tracked_unrealized_pnl + paper_unrealized_pnl, 2),
                    "liveRealizedPnl": kotak_realized_pnl,
                    "liveUnrealizedPnl": round(kotak_unrealized_pnl + tracked_unrealized_pnl, 2),
                    "paperRealizedPnl": paper_realized_pnl,
                    "paperUnrealizedPnl": paper_unrealized_pnl,
                    "kotakRealizedPnl": kotak_realized_pnl,
                    "kotakUnrealizedPnl": kotak_unrealized_pnl,
                    "kotakConnected": kotak_books_ok,
                    "broker": broker.public() if broker else None,
                    "error": str(exc),
                }
            )
        )


@app.get("/api/position-ltps")
@login_required
def position_ltps():
    broker_id = request.args.get("brokerId", type=int)
    if not broker_id:
        return jsonify({"error": "brokerId is required"}), 400
    broker = db.session.get(Broker, broker_id)
    if broker is None or broker.broker != "zerodha" or not broker.access_token:
        return jsonify({"error": "Zerodha market-data broker is unavailable"}), 404
    return jsonify({
        "brokerId": broker_id,
        "prices": market_feed_registry.latest_prices(broker_id),
    })


@app.get("/api/internal/market-feed")
def internal_market_feed():
    supplied_token = request.headers.get("X-Deepak-Feed-Token", "")
    if not hmac.compare_digest(supplied_token, MARKET_FEED_INTERNAL_TOKEN):
        return jsonify({"error": "forbidden"}), 403

    broker_id = request.args.get("brokerId", type=int)
    token = request.args.get("token", type=int)
    since = request.args.get("since", type=float)
    limit = request.args.get("limit", default=MARKET_TICK_BUFFER, type=int)
    if not broker_id or not token or token <= 0:
        return jsonify({"error": "brokerId and a valid token are required"}), 400
    broker = db.session.get(Broker, broker_id)
    if broker is None or broker.broker != "zerodha" or not broker.access_token:
        return jsonify({"error": "Zerodha market-data broker is unavailable"}), 404

    state = market_feed_registry.get_or_create(
        broker=broker,
        token=token,
        underlying=f"TOKEN-{token}",
        label=f"Token {token}",
        exchange="",
    )
    return jsonify(
        market_feed_registry.snapshot(
            state,
            since=since,
            limit=max(min(limit, 1000), 0),
        )
    )


# Index strip on the dashboard: label -> Kite quote key.
MARKET_OVERVIEW_QUOTES = {
    "NIFTY 50": "NSE:NIFTY 50",
    "BANK NIFTY": "NSE:NIFTY BANK",
    "MIDCAP SELECT": "NSE:NIFTY MID SELECT",
    "FIN NIFTY": "NSE:NIFTY FIN SERVICE",
    "INDIA VIX": "NSE:INDIA VIX",
}
MARKET_OVERVIEW_TTL = 4.0       # seconds: several open tabs share one Kite call
_market_overview_cache: dict[int, tuple[float, dict[str, Any]]] = {}


@app.get("/api/market-overview")
@login_required
def market_overview():
    """Last price and change from the previous close of the main indices and India VIX."""
    broker_id = request.args.get("brokerId", type=int)
    broker = db.session.get(Broker, broker_id) if broker_id else None
    if broker is None or broker.broker != "zerodha" or not broker.access_token:
        return jsonify({"error": "Log in to Zerodha to see index prices"}), 400
    cached = _market_overview_cache.get(broker_id)
    if cached and time.time() - cached[0] < MARKET_OVERVIEW_TTL:
        return jsonify(cached[1])
    try:
        quotes = _kite_for(broker).ohlc(list(MARKET_OVERVIEW_QUOTES.values()))
    except Exception as exc:
        return jsonify({"error": f"Index prices are unavailable: {exc}"}), 502
    indices = []
    for label, quote_key in MARKET_OVERVIEW_QUOTES.items():
        quote = quotes.get(quote_key) or {}
        last = quote.get("last_price")
        close = (quote.get("ohlc") or {}).get("close")
        change = round(last - close, 2) if last and close else None
        indices.append({
            "label": label, "last": last, "change": change,
            "changePct": round(change / close * 100, 2) if change is not None else None,
        })
    payload = {"indices": indices, "time": datetime.now(EXCHANGE_TZ).isoformat(timespec="seconds")}
    _market_overview_cache[broker_id] = (time.time(), payload)
    return jsonify(payload)


@app.get("/api/market-feed")
@login_required
def market_feed():
    broker_id = request.args.get("brokerId", type=int)
    token = request.args.get("token", type=int)
    key = str(request.args.get("key") or "").upper()

    broker = db.session.get(Broker, broker_id) if broker_id else Broker.query.filter(Broker.access_token_enc.isnot(None)).first()
    if not broker:
        return jsonify({"error": "Initialize a broker first"}), 400
    if not broker.access_token or not _broker_health(broker)["valid"]:
        return jsonify({"error": "Selected broker is not initialized"}), 400

    latest_run = (
        StrategyRun.query.filter_by(strategy_key=key).order_by(StrategyRun.created_at.desc()).first()
        if key else None
    )
    run_config = latest_run.config if latest_run else {}
    defaults = INDEX_DEFAULTS.get(key) if key else None
    token = token or _safe_int((defaults or {}).get("token"), 0)
    if token <= 0:
        return jsonify({"error": "A valid instrument token is required"}), 400

    underlying = str(request.args.get("underlying") or (defaults or {}).get("underlying") or key or f"TOKEN-{token}")
    label = str(request.args.get("label") or (defaults or {}).get("label") or underlying)
    exchange = str(request.args.get("exchange") or (defaults or {}).get("exchange") or "")
    state = market_feed_registry.get_or_create(
        broker=broker,
        token=token,
        underlying=underlying,
        label=label,
        exchange=exchange,
    )
    snapshot = market_feed_registry.snapshot(state)
    instruments = run_config.get("instruments") or []
    state_script_key = str(run_config.get("scriptKey") or "") if len(instruments) > 1 else None
    snapshot["liveEma"] = _live_ema_snapshot(
        key, snapshot.get("latestTick"), state_script_key,
    )
    return jsonify(snapshot)


def _instrument_defaults(value: Any) -> tuple[str, dict[str, Any]] | None:
    wanted = str(value or "").strip().upper().replace(" ", "")
    for script_key, defaults in INDEX_DEFAULTS.items():
        aliases = {
            script_key.upper().replace(" ", ""),
            str(defaults["underlying"]).upper().replace(" ", ""),
            str(defaults["label"]).upper().replace(" ", ""),
        }
        if wanted in aliases:
            return script_key, defaults
    return None


def _display_strike(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{value:g}"


def _strike_selection_choices(
    contracts: list[dict[str, Any]], reference_price: float,
) -> list[dict[str, Any]]:
    """Build 10 OTM through 10 ITM choices with direction-specific strikes."""
    ce_strikes = {
        float(row["strike"])
        for row in contracts
        if str(row.get("instrument_type") or "").upper() == "CE" and row.get("strike") is not None
    }
    pe_strikes = {
        float(row["strike"])
        for row in contracts
        if str(row.get("instrument_type") or "").upper() == "PE" and row.get("strike") is not None
    }
    strikes = sorted(ce_strikes & pe_strikes)
    if not strikes:
        raise ValueError("No common CE/PE strikes are available for the selected expiry")
    atm_index = min(range(len(strikes)), key=lambda index: abs(strikes[index] - reference_price))

    def choice(value: str, ce_index: int, pe_index: int) -> dict[str, Any] | None:
        if ce_index < 0 or ce_index >= len(strikes) or pe_index < 0 or pe_index >= len(strikes):
            return None
        ce_strike, pe_strike = strikes[ce_index], strikes[pe_index]
        strike_label = _display_strike(ce_strike)
        if ce_strike != pe_strike:
            strike_label = f"CE {strike_label} / PE {_display_strike(pe_strike)}"
        return {
            "value": value,
            "label": f"{value} · {strike_label}",
            "ceStrike": ce_strike,
            "peStrike": pe_strike,
        }

    choices = []
    for step in range(10, 0, -1):
        item = choice(f"{step}OTM", atm_index + step, atm_index - step)
        if item:
            choices.append(item)
    choices.append(choice("ATM", atm_index, atm_index))
    for step in range(1, 11):
        item = choice(f"{step}ITM", atm_index - step, atm_index + step)
        if item:
            choices.append(item)
    return [item for item in choices if item is not None]


def _strategy_payload(
    payload: dict[str, Any],
    key: str,
    broker: Broker | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    scope = str(payload.get("scope") or "FNO").strip().upper()
    if scope not in {"FNO", "EQUITY"}:
        return None, "Trading segment must be F&O or Equity"
    slot_scope = str(STRATEGY_SLOTS.get(key, {}).get("scope") or "FNO").upper()
    if scope != slot_scope:
        return None, f"{key} is reserved for {slot_scope} strategy runs"
    script_key = str(payload.get("selectedScript") or key).upper()
    defaults = INDEX_DEFAULTS.get(script_key)
    if defaults is None and scope == "FNO":
        return None, "Unknown script"
    defaults = defaults or INDEX_DEFAULTS.get(key) or INDEX_DEFAULTS["NIFTY50"]
    timeframes = payload.get("timeframes") or []
    try:
        timeframes = sorted({int(item) for item in timeframes if int(item) > 0})
        config = {
            "key": key,
            "scope": scope,
            "scriptKey": script_key,
            "symbol": defaults["label"],
            "underlying": defaults["underlying"],
            # Script metadata is server-owned so a symbol change always updates
            # both its spot token and derivatives exchange atomically.
            "token": str(defaults["token"]),
            "optionExchange": str(defaults["exchange"]),
            "expiry": str(payload.get("expiry") or "").strip().upper() or None,
            "strategyType": str(payload.get("strategyType") or "sell").strip().lower(),
            "soldOptionType": str(payload.get("soldOptionType") or "CE").strip().upper(),
            "soldOptionAction": str(payload.get("soldOptionAction") or "SELL").strip().upper(),
            "buyOptionSelection": "" if "hedgePremiumPercent" in payload else str(payload.get("buyOptionSelection") or "").upper(),
            "hedgePremiumPercent": float(payload.get("hedgePremiumPercent", 10)),
            "stoplossHedgePremiumPercent": float(payload.get("stoplossHedgePremiumPercent", 40)),
            "sellOptionSelection": str(
                payload.get("sellOptionSelection") or payload.get("optionSelection") or "ATM"
            ).upper(),
            # Retain the former field while saved runs and API clients migrate.
            "optionSelection": str(
                payload.get("sellOptionSelection") or payload.get("optionSelection") or "ATM"
            ).upper(),
            "startTime": str(payload.get("startTime") or "09:15"),
            "entryCutoffTime": str(payload.get("entryCutoffTime") or "15:00"),
            "timeframes": timeframes,
            "emaLength": int(payload.get("emaLength") or 50),
            "stopLossPercent": float(payload.get("stopLossPercent") or 0),
            "stopLossAmountEnabled": str(payload.get("stopLossAmountEnabled", False)).lower() in {"true", "1", "on"},
            "stopLossAmount": float(payload.get("stopLossAmount") or 0),
            "strikeSelection": str(payload.get("strikeSelection") or "ATM").strip().upper(),
            "strikeSteps": int(payload.get("strikeSteps") or 1),
            "strikePrice": float(payload["strikePrice"]) if payload.get("strikePrice") not in (None, "") else None,
            "maxProfit": float(payload.get("maxProfit") or 0),
            "maxLoss": float(payload.get("maxLoss") or 0),
            "quantity": int(payload.get("quantity") or 1),
            "product": str(
                payload.get("product") or ("CNC" if scope == "EQUITY" else "NRML")
            ).strip().upper(),
            "mode": "live" if payload.get("mode") == "live" else "paper",
            "executionBroker": str(payload.get("executionBroker") or "zerodha").strip().lower(),
            "placeOrder": bool(payload.get("placeOrder", True)),
            "forceRefresh": bool(payload.get("forceRefresh", False)),
            "intradayLimit": int(payload.get("intradayLimit") or 500),
            "levelCount": int(payload.get("levelCount") or 6),
            "supportTolerancePct": float(payload.get("supportTolerancePct") or 0.2),
            "riskRewardRatio": float(payload.get("riskRewardRatio") or 4),
            "maxEntryStoplossPoints": float(payload.get("maxEntryStoplossPoints", 100)),
            "pendingRiskExpiryCandles": int(payload.get("pendingRiskExpiryCandles", 2)),
            "maxTrades": int(payload.get("maxTrades", 10)),
            "stoplossBufferNifty": float(payload.get("stoplossBufferNifty", 10)),
            "stoplossBufferBnf": float(payload.get("stoplossBufferBnf", 35)),
            "stoplossBufferSensex": float(payload.get("stoplossBufferSensex", 30)),
            "stoplossBufferFinnifty": float(payload.get("stoplossBufferFinnifty", 10)),
            "stoplossBufferMidcpnifty": float(payload.get("stoplossBufferMidcpnifty", 10)),
            "stoplossBufferBankex": float(payload.get("stoplossBufferBankex", 35)),
            "stoplossBufferNiftynxt50": float(payload.get("stoplossBufferNiftynxt50", 10)),
            "trailingEnabled": bool(payload.get("trailingEnabled", True)),
            "trailingStartRR": float(payload.get("trailingStartRR") or 3),
        }
        raw_instruments = payload.get("instruments")
        if raw_instruments is None and scope == "FNO":
            raw_instruments = [{"symbol": script_key}]
        elif raw_instruments is None:
            raw_instruments = []
        if not isinstance(raw_instruments, list) or not raw_instruments:
            return None, "Add at least one enabled CSV instrument"
        instrument_limit = len(INDEX_DEFAULTS) if scope == "FNO" else MAX_EQUITY_INSTRUMENTS
        if len(raw_instruments) > instrument_limit:
            return None, f"A maximum of {instrument_limit} instruments is supported"
        instruments: list[dict[str, Any]] = []
        skipped_instruments: list[dict[str, Any]] = []
        seen: set[str] = set()
        equity_masters: dict[str, list[dict[str, Any]]] = {}
        for row_number, row in enumerate(raw_instruments, start=2):
            if not isinstance(row, dict):
                return None, f"CSV row {row_number} is invalid"
            if str(row.get("enabled", "true")).strip().lower() in {"0", "false", "no", "off"}:
                continue
            raw_symbol = str(row.get("symbol") or row.get("scriptKey") or "").strip().upper()
            if scope == "EQUITY":
                exchange = str(row.get("exchange") or "NSE").strip().upper()
                if exchange not in {"NSE", "BSE"}:
                    return None, f"Equity CSV row {row_number}: exchange must be NSE or BSE"
                if broker is None:
                    return None, "Initialize a Zerodha broker to resolve equity symbols"
                if exchange not in equity_masters:
                    try:
                        equity_masters[exchange] = _kite_for(broker).instruments(exchange)
                    except Exception as exc:
                        return None, f"Could not load {exchange} equity symbols: {exc}"
                contract = next((
                    item for item in equity_masters[exchange]
                    if str(item.get("tradingsymbol") or "").upper() == raw_symbol
                ), None)
                if contract is None:
                    skipped_instruments.append({
                        "row": row_number,
                        "symbol": raw_symbol,
                        "exchange": exchange,
                        "reason": "not found in the current broker instrument list",
                    })
                    continue
                row_key = f"EQ_{exchange}_{raw_symbol}"
                row_defaults = {
                    "label": raw_symbol,
                    "underlying": raw_symbol,
                    "token": str(contract.get("instrument_token") or ""),
                    "exchange": exchange,
                }
            else:
                resolved = _instrument_defaults(raw_symbol)
                if resolved is None:
                    return None, f"Unknown instrument on CSV row {row_number}"
                row_key, row_defaults = resolved
            if row_key in seen:
                return None, f"Duplicate instrument {row_key}"
            seen.add(row_key)
            quantity = int(row.get("lots") or row.get("quantity") or config["quantity"])
            product = str(row.get("product") or config["product"]).strip().upper()
            if quantity <= 0:
                return None, f"Lots must be positive for {row_key}"
            allowed_products = {"CNC", "MIS"} if scope == "EQUITY" else {"NRML", "MIS"}
            if product not in allowed_products:
                return None, f"{row_key} product must be {' or '.join(sorted(allowed_products))}"
            expiry = None if scope == "EQUITY" else str(
                row.get("expiry") or config["expiry"] or ""
            ).strip().upper() or None
            if expiry:
                datetime.strptime(expiry, "%d%b%Y")
            instrument = {
                "scriptKey": row_key,
                "symbol": row_defaults["label"],
                "underlying": row_defaults["underlying"],
                "token": str(row_defaults["token"]),
                "optionExchange": str(row_defaults["exchange"]),
                "quantity": quantity,
                "product": product,
                "expiry": expiry,
            }
            if scope == "EQUITY":
                instrument.update({
                    "equitySymbol": raw_symbol,
                    "equityExchange": row_defaults["exchange"],
                    "equityProduct": product,
                })
            instruments.append(instrument)
        if not instruments:
            if skipped_instruments:
                return None, "None of the equity CSV symbols were found in the current broker instrument list"
            return None, "Add at least one enabled CSV instrument"
        config["instruments"] = instruments
        if skipped_instruments:
            config["skippedInstruments"] = skipped_instruments
        config.update(instruments[0])
    except (TypeError, ValueError):
        return None, "Invalid numeric strategy or CSV instrument setting"
    if not config["token"]:
        return None, "Instrument token is required"
    if config["scope"] == "FNO":
        if config["strikeSelection"] not in {"ATM", "ITM", "OTM", "SPECIFIC"}:
            return None, "Strike selection must be ATM, ITM, OTM, or SPECIFIC"
        if isinstance(payload.get("strikeSteps"), bool) or str(payload.get("strikeSteps", 1)) != str(config["strikeSteps"]) or config["strikeSteps"] <= 0:
            return None, "Strike offset must be a positive whole number"
        if config["strikeSelection"] == "SPECIFIC" and (
            config["strikePrice"] is None or not math.isfinite(config["strikePrice"]) or config["strikePrice"] <= 0
        ):
            return None, "Enter a positive exact strike price"
        if config["strikeSelection"] != "SPECIFIC":
            config["strikePrice"] = None
    else:
        config.update(strikeSelection="ATM", strikeSteps=1, strikePrice=None)
    if not config["timeframes"]:
        return None, "Select at least one timeframe"
    if not 2 <= config["emaLength"] <= 500:
        return None, "EMA length must be between 2 and 500"
    if not 0 <= config["stopLossPercent"] <= 100:
        return None, "Stop-loss percent must be between 0 and 100"
    if not math.isfinite(config["stopLossAmount"]) or config["stopLossAmount"] < 0:
        return None, "Stop-loss amount must be a non-negative finite number"
    if config["stopLossAmountEnabled"]:
        if scope != "FNO":
            return None, "Fixed amount stop loss is available for F&O only"
        if config["stopLossAmount"] <= 0:
            return None, "Enter a stop-loss amount greater than 0"
    if not 0 < config["hedgePremiumPercent"] <= 100:
        return None, "Hedge premium percent must be greater than 0 and at most 100"
    if not 0 < config["stoplossHedgePremiumPercent"] <= 100:
        return None, "Post-exit hedge budget percent must be greater than 0 and at most 100"
    try:
        start_time = datetime.strptime(config["startTime"], "%H:%M").time()
        cutoff_time = datetime.strptime(config["entryCutoffTime"], "%H:%M").time()
    except ValueError:
        return None, "Start and entry cut-off times must be valid"
    if start_time > cutoff_time:
        return None, "Entry cut-off must be at or after start time"
    if config["executionBroker"] not in {"zerodha", "kotak"}:
        return None, "Order broker must be Zerodha or Kotak Neo"
    if config["mode"] == "live" and config["placeOrder"]:
        broker_error = _execution_broker_error(config["executionBroker"])
        if broker_error:
            return None, broker_error
    allowed_option_selections = {"ATM", "SPECIFIC"} | {
        f"{step}{direction}"
        for step in range(1, 11)
        for direction in ("OTM", "ITM")
    }
    if config["scope"] == "EQUITY" and config["executionBroker"] != "zerodha":
        return None, "Equity execution currently requires Zerodha"
    if config["strategyType"] not in {"buy", "sell", "both"}:
        return None, "Strategy type must be Buy, Sell, or Both"
    if any(
        config[name] not in allowed_option_selections
        for name in ("buyOptionSelection", "sellOptionSelection")
        if name != "buyOptionSelection" or config[name]
    ):
        return None, "Buy and sell option selections must be ATM or 1–10 ITM/OTM"
    if payload.get("sellOptionSelection") is not None or payload.get("optionSelection") is not None:
        sold_selection = config["sellOptionSelection"]
        if sold_selection == "ATM":
            config.update(strikeSelection="ATM", strikeSteps=1, strikePrice=None)
        elif sold_selection == "SPECIFIC":
            config.update(strikeSelection="SPECIFIC", strikeSteps=1)
        else:
            config.update(
                strikeSelection=sold_selection[-3:],
                strikeSteps=int(sold_selection[:-3]),
                strikePrice=None,
            )
    if config["riskRewardRatio"] <= 0:
        return None, "Risk-reward ratio must be greater than 0"
    if config["maxEntryStoplossPoints"] <= 0:
        return None, "Maximum pattern stop-loss points must be greater than 0"
    if config["pendingRiskExpiryCandles"] <= 0:
        return None, "Pending risk expiry candles must be greater than 0"
    if config["maxTrades"] < 0:
        return None, "Maximum trades cannot be negative"
    buffer_fields = (
        "stoplossBufferNifty", "stoplossBufferBnf", "stoplossBufferSensex",
        "stoplossBufferFinnifty", "stoplossBufferMidcpnifty",
        "stoplossBufferBankex", "stoplossBufferNiftynxt50",
    )
    if any(config[name] < 0 for name in buffer_fields):
        return None, "Stop-loss buffers cannot be negative"
    if config["trailingStartRR"] <= 0:
        return None, "Trailing start RR must be greater than 0"
    return config, None


def _execution_broker_error(broker: str) -> str | None:
    if broker == "zerodha":
        return None
    profile = Broker.query.filter_by(broker=broker).order_by(Broker.created_at.desc()).first()
    if not profile or not profile.credentials:
        return f"Add and configure a {broker.title()} broker profile first"
    if broker == "kotak" and not _kotak_session_initialized(profile):
        return "Kotak is not initialized: trading token or SID is missing"
    return None


def _execution_environment(broker: str) -> dict[str, str]:
    if broker == "zerodha":
        return {}
    profile = Broker.query.filter_by(broker=broker).order_by(Broker.created_at.desc()).first()
    if not profile:
        raise ValueError(f"No {broker.title()} broker profile is configured")
    values = profile.credentials
    return {
        "KOTAK_CONSUMER_KEY": values.get("consumerKey", ""),
        "KOTAK_UCC": values.get("ucc", ""),
        "KOTAK_MOBILE_NUMBER": _kotak_mobile(values.get("mobileNumber", "")),
        "KOTAK_MPIN": values.get("mpin", ""),
        "KOTAK_TOTP_SECRET": values.get("totpSecret", ""),
        "KOTAK_FINAL_TOKEN": values.get("finalToken", ""),
        "KOTAK_SID": values.get("sid", ""),
        "KOTAK_ACCESS_TOKEN": values.get("consumerKey", ""),
        "KOTAK_BASE_URL": values.get("baseUrl", ""),
    }


@app.get("/api/equity-lab/universes")
@login_required
def equity_lab_universes():
    """Ready-made stock lists for the strategy lab: the latest Cash scanner result and NIFTY 50."""
    from strategies.alpha.entry_study import UNIVERSE as NIFTY50

    scan = _scanner_saved_result("cash") or {}
    matches = scan.get("matches") or []
    return jsonify({
        "scanner": {"symbols": [m["symbol"] for m in matches if m.get("symbol")],
                    "superBullish": [m["symbol"] for m in matches if m.get("symbol") and m.get("zone") == "Super Bullish"],
                    "session": scan.get("session") or str(scan.get("scannedAt") or "")[:10]},
        "nifty50": NIFTY50,
    })


@app.post("/api/equity-lab")
@login_required
def equity_lab():
    """Backtest any mix of entry conditions and exits on NSE daily candles (strategies/alpha/lab.py)."""
    from strategies.alpha.lab import run_lab

    try:
        return jsonify(run_lab(request.get_json(silent=True) or {}))
    except (TypeError, ValueError) as exc:
        return jsonify({"error": str(exc) or "Invalid lab settings"}), 400


@app.get("/api/backtest/blaze-butterfly")
@login_required
def blaze_butterfly_backtest_info():
    """Dates with NSE option prices on disk and the default settings, for the Backtest page."""
    from strategies.blaze_butterfly import backtest as bb_test

    span = bb_test.data_range()
    return jsonify({"dataStart": span[0] if span else None, "dataEnd": span[1] if span else None,
                    "capital": 1_000_000, "margin": bb_test.MARGIN_PER_LOT, "slippage": 0.25})


@app.post("/api/backtest/blaze-butterfly")
@login_required
def blaze_butterfly_backtest():
    """Blaze Butterfly on NSE end-of-day option prices (strategies/blaze_butterfly/backtest.py), in memory."""
    from strategies.blaze_butterfly import backtest as bb_test

    payload = request.get_json(silent=True) or {}
    try:
        start_day = datetime.strptime(str(payload.get("startDate") or ""), "%Y-%m-%d").date()
        end_day = datetime.strptime(str(payload.get("endDate") or ""), "%Y-%m-%d").date()
        if start_day > end_day:
            raise ValueError("Start date must not be after end date")
        capital = float(payload.get("capital") or 1_000_000)
        margin = float(payload.get("margin") or bb_test.MARGIN_PER_LOT)
        slippage = float(payload.get("slippage") if payload.get("slippage") not in (None, "") else 0.25)
        if margin <= 0 or capital <= 0 or not 0 <= slippage <= 20:
            raise ValueError("Capital and margin must be above 0; slippage 0-20 points")
        settings = bb_test.Settings(capital=capital, margin=margin, slippage=slippage, start=start_day, end=end_day)
        bt = bb_test.simulate(settings)
    except (TypeError, ValueError) as exc:
        return jsonify({"error": str(exc) or "Invalid backtest settings"}), 400
    return jsonify({
        "summary": bb_test.summarize(bt),
        "trades": bt.trades,
        "weeks": bt.weeks,
        "daily": [{"date": row["date"], "equity": row["equity"], "nifty": row["nifty"]} for row in bt.daily],
    })


@app.post("/api/backtest")
@login_required
def backtest_strategy():
    payload = request.get_json(silent=True) or {}
    try:
        scope = str(payload.get("scope") or "FNO").strip().upper()
        if scope not in {"FNO", "EQUITY"}:
            raise ValueError("Trading segment must be F&O or Equity")
        start_day = datetime.strptime(str(payload.get("startDate") or ""), "%Y-%m-%d").date()
        end_day = datetime.strptime(str(payload.get("endDate") or ""), "%Y-%m-%d").date()
        today = datetime.now(EXCHANGE_TZ).date()
        if start_day > end_day:
            raise ValueError("Start date must not be after end date")
        if end_day > today:
            raise ValueError("End date cannot be in the future")
        if (end_day - start_day).days > 365:
            raise ValueError("A backtest can cover at most 365 days")
        timeframe = int(payload.get("timeframe") or 5)
        ema_length = int(payload.get("emaLength") or 50)
        stop_loss_percent = float(payload.get("stopLossPercent") or 2)
        quantity = int(payload.get("quantity") or 1)
        strategy_start = datetime.strptime(str(payload.get("startTime") or "09:15"), "%H:%M").time()
        entry_cutoff = datetime.strptime(str(payload.get("entryCutoffTime") or "15:00"), "%H:%M").time()
        if strategy_start > entry_cutoff:
            raise ValueError("Entry cut-off must be at or after start time")
    except (TypeError, ValueError) as exc:
        return jsonify({"error": str(exc) or "Invalid backtest settings"}), 400

    broker_id = _safe_int(payload.get("activeBrokerId"), 0)
    broker = db.session.get(Broker, broker_id) if broker_id else None
    if broker is None or broker.broker != "zerodha" or not broker.access_token:
        broker = Broker.query.filter(
            Broker.broker == "zerodha", Broker.access_token_enc.isnot(None)
        ).order_by(Broker.created_at.desc()).first()
    if broker is None or not broker.access_token:
        return jsonify({"error": "Initialize Zerodha before running a backtest"}), 400

    try:
        kite = _kite_for(broker)
        if scope == "FNO":
            script_key = str(payload.get("selectedScript") or "NIFTY50").strip().upper()
            instrument = INDEX_DEFAULTS.get(script_key)
            if instrument is None:
                raise ValueError("Unknown index instrument")
            symbol = instrument["label"]
            token = int(instrument["token"])
        else:
            exchange = str(payload.get("exchange") or "NSE").strip().upper()
            symbol = str(payload.get("symbol") or "").strip().upper()
            if exchange not in {"NSE", "BSE"}:
                raise ValueError("Equity exchange must be NSE or BSE")
            if not symbol:
                raise ValueError("Enter an equity trading symbol")
            contract = next((
                row for row in kite.instruments(exchange)
                if str(row.get("tradingsymbol") or "").strip().upper() == symbol
            ), None)
            if contract is None:
                raise ValueError(f"{exchange}:{symbol} was not found")
            token = int(contract["instrument_token"])

        candles = fetch_historical_candles(
            kite, token, start_day, end_day, timeframe,
            warmup_candles=max(500, ema_length),
        )
        result = run_backtest(
            candles,
            start_date=start_day,
            end_date=end_day,
            scope=scope,
            ema_length=ema_length,
            stop_loss_percent=stop_loss_percent,
            quantity=quantity,
            start_time=strategy_start,
            entry_cutoff=entry_cutoff,
        )
        result["config"] = {
            "scope": scope, "symbol": symbol, "token": token,
            "startDate": start_day.isoformat(), "endDate": end_day.isoformat(),
            "timeframe": timeframe, "emaLength": ema_length,
            "stopLossPercent": stop_loss_percent, "quantity": quantity,
        }
        return jsonify(result)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        app.logger.exception("Backtest failed")
        return jsonify({"error": f"Could not run backtest: {exc}"}), 502


@app.get("/api/strategies/<key>/strikes")
@login_required
def strategy_strikes(key: str):
    key = key.upper()
    defaults = INDEX_DEFAULTS.get(key)
    if defaults is None:
        return jsonify({"error": "Unknown index"}), 404
    broker_id = request.args.get("brokerId", type=int)
    broker = db.session.get(Broker, broker_id) if broker_id else None
    if broker is None:
        broker = Broker.query.filter(Broker.access_token_enc.isnot(None)).order_by(Broker.created_at.desc()).first()
    if not broker or not broker.access_token:
        return jsonify({"error": "Initialize a Zerodha broker first"}), 400
    try:
        client = ZerodhaOptionChainClient(api_key=broker.api_key, access_token=broker.access_token)
        all_contracts = client.get_option_contracts(
            underlying=defaults["underlying"], exchange=defaults["exchange"],
        )
        expiries = client.upcoming_expiries(all_contracts, datetime.now(EXCHANGE_TZ).date())
        if not expiries:
            raise ValueError("No upcoming option expiries found for this index")
        requested_expiry = str(request.args.get("expiry") or "").strip()
        expiry = client._normalize_expiry(requested_expiry) if requested_expiry else expiries[0]
        if expiry not in expiries:
            raise ValueError("Select one of the available option expiries")
        contracts = [row for row in all_contracts if row.get("expiry") == expiry]
        quote_key = ZerodhaOptionChainClient.UNDERLYING_QUOTE_MAP.get(defaults["underlying"])
        if not quote_key:
            raise ValueError("No underlying quote mapping is configured for this index")
        quote = client.get_quotes([quote_key]).get(quote_key) or {}
        reference_price = _safe_float(quote.get("last_price"))
        if reference_price <= 0:
            raise ValueError("The selected index does not have a current reference price")
        ce_strikes = {
            float(row["strike"])
            for row in contracts
            if str(row.get("instrument_type") or "").upper() == "CE" and row.get("strike") is not None
        }
        pe_strikes = {
            float(row["strike"])
            for row in contracts
            if str(row.get("instrument_type") or "").upper() == "PE" and row.get("strike") is not None
        }
        common_strikes = sorted(ce_strikes & pe_strikes)
        atm_index = min(range(len(common_strikes)), key=lambda index: abs(common_strikes[index] - reference_price)) if common_strikes else 0
        visible_strikes = common_strikes[max(0, atm_index - 10): atm_index + 11]
        contracts_by_key = {
            (str(row.get("instrument_type") or "").upper(), float(row["strike"])): row
            for row in contracts
            if row.get("strike") is not None
        }
        option_queries = [
            f"{defaults['exchange']}:{contracts_by_key[(option_type, strike)]['tradingsymbol']}"
            for strike in visible_strikes
            for option_type in ("CE", "PE")
            if contracts_by_key.get((option_type, strike), {}).get("tradingsymbol")
        ]
        option_quotes = client.get_quotes(option_queries)
        option_rows = []
        atm_strike = common_strikes[atm_index] if common_strikes else None
        for strike in visible_strikes:
            legs = {}
            for option_type in ("CE", "PE"):
                contract = contracts_by_key[(option_type, strike)]
                query = f"{defaults['exchange']}:{contract['tradingsymbol']}"
                quote = option_quotes.get(query) or {}
                legs[option_type] = {
                    "symbol": contract.get("tradingsymbol"),
                    "ltp": _safe_float(quote.get("last_price")) if quote.get("last_price") is not None else None,
                }
            option_rows.append({"strike": strike, "atm": strike == atm_strike, "call": legs["CE"], "put": legs["PE"]})
        return jsonify({
            "instrument": defaults["label"],
            "expiry": expiry,
            "expiries": expiries,
            "referencePrice": reference_price,
            "strikes": common_strikes,
            "rows": option_rows,
            "choices": _strike_selection_choices(contracts, reference_price),
        })
    except (OSError, ValueError, KeyError, requests.RequestException) as exc:
        return jsonify({"error": str(exc)}), 400


@app.get("/api/manual-option-chain")
@login_required
def manual_option_chain():
    """Return an option chain for the symbol searched in the manual order ticket."""
    requested_symbol = str(request.args.get("symbol") or "").strip().upper()
    source_exchange = str(request.args.get("exchange") or "").strip().upper()
    if not requested_symbol or source_exchange not in {"NSE", "BSE", "NFO", "BFO"}:
        return jsonify({"error": "Enter a valid NSE, BSE, NFO, or BFO trading symbol."}), 400
    broker_id = request.args.get("brokerId", type=int)
    broker = db.session.get(Broker, broker_id) if broker_id else None
    if broker is None:
        broker = Broker.query.filter(Broker.access_token_enc.isnot(None)).order_by(Broker.created_at.desc()).first()
    if not broker or not broker.access_token:
        return jsonify({"error": "Initialize a Zerodha broker first"}), 400
    try:
        client = ZerodhaOptionChainClient(api_key=broker.api_key, access_token=broker.access_token)
        source_contract = next(
            (row for row in client.get_instrument_master(exchange=source_exchange)
             if str(row.get("tradingsymbol") or "").upper() == requested_symbol),
            None,
        )
        parsed = client._parse_option_symbol(requested_symbol)
        underlying = ZerodhaOptionChainClient.resolve_underlying(str(
            requested_symbol if source_exchange in {"NSE", "BSE"}
            else (source_contract or {}).get("name") or parsed.get("underlying") or requested_symbol
        ))
        derivative_exchange = "NFO" if source_exchange in {"NSE", "NFO"} else "BFO"
        quote_exchange = "BSE" if derivative_exchange == "BFO" else "NSE"
        all_contracts = client.get_option_contracts(underlying, exchange=derivative_exchange)
        expiries = client.upcoming_expiries(all_contracts, datetime.now(EXCHANGE_TZ).date())
        if not expiries:
            raise ValueError(f"No upcoming option expiries found for {underlying} on {derivative_exchange}")
        requested_expiry = str(request.args.get("expiry") or "").strip()
        expiry = client._normalize_expiry(requested_expiry) if requested_expiry else expiries[0]
        if expiry not in expiries:
            raise ValueError("Select one of the available option expiries")
        contracts = [row for row in all_contracts if row.get("expiry") == expiry]
        if not contracts:
            raise ValueError(f"No option contracts found for {requested_symbol} on {derivative_exchange}")
        quote_key = ZerodhaOptionChainClient.UNDERLYING_QUOTE_MAP.get(underlying) or f"{quote_exchange}:{underlying}"
        quote = client.get_quotes([quote_key]).get(quote_key) or {}
        reference_price = _safe_float(quote.get("last_price"))
        if not reference_price or reference_price <= 0:
            raise ValueError(f"No live underlying quote found for {underlying}")
        contracts_by_key = {
            (str(row.get("instrument_type") or "").upper(), float(row["strike"])): row
            for row in contracts if row.get("strike") is not None
        }
        ce_strikes = {strike for option_type, strike in contracts_by_key if option_type == "CE"}
        pe_strikes = {strike for option_type, strike in contracts_by_key if option_type == "PE"}
        common_strikes = sorted(ce_strikes & pe_strikes)
        atm_index = min(range(len(common_strikes)), key=lambda index: abs(common_strikes[index] - reference_price)) if common_strikes else 0
        visible_strikes = common_strikes[max(0, atm_index - 10): atm_index + 11]
        option_queries = [
            f"{derivative_exchange}:{contracts_by_key[(option_type, strike)]['tradingsymbol']}"
            for strike in visible_strikes for option_type in ("CE", "PE")
        ]
        option_quotes = client.get_quotes(option_queries)
        atm_strike = common_strikes[atm_index] if common_strikes else None
        rows = []
        for strike in visible_strikes:
            legs = {}
            for option_type in ("CE", "PE"):
                contract = contracts_by_key[(option_type, strike)]
                query = f"{derivative_exchange}:{contract['tradingsymbol']}"
                legs[option_type] = {
                    "symbol": contract.get("tradingsymbol"),
                    "lotSize": int(contract.get("lot_size") or 1),
                    "ltp": _safe_float((option_quotes.get(query) or {}).get("last_price")),
                }
            rows.append({"strike": strike, "atm": strike == atm_strike, "call": legs["CE"], "put": legs["PE"]})
        return jsonify({
            "instrument": requested_symbol,
            "underlying": underlying,
            "exchange": derivative_exchange,
            "expiry": expiry,
            "expiries": expiries,
            "referencePrice": reference_price,
            "rows": rows,
        })
    except (OSError, ValueError, KeyError, requests.RequestException) as exc:
        return jsonify({"error": str(exc)}), 400


OPTION_CHAIN_VIX_QUOTE = "NSE:INDIA VIX"


def _quote_change(quote: dict[str, Any]) -> dict[str, float] | None:
    """Change from the previous close, as points and percent, or None when either price is missing."""
    last = _safe_float(quote.get("last_price"), None)
    close = _safe_float((quote.get("ohlc") or {}).get("close"), None)
    if last is None or not close:
        return None
    return {"points": round(last - close, 2), "percent": round((last - close) / close * 100, 2)}


OPTION_UNDERLYINGS_CACHE: dict[str, Any] = {"at": 0.0, "rows": []}
OPTION_UNDERLYINGS_TTL_SECONDS = 1800


def _option_chain_broker():
    broker_id = request.args.get("brokerId", type=int)
    broker = db.session.get(Broker, broker_id) if broker_id else None
    if broker is None:
        broker = Broker.query.filter(Broker.access_token_enc.isnot(None)).order_by(Broker.created_at.desc()).first()
    return broker if broker and broker.access_token else None


@app.get("/api/option-chain/underlyings")
@login_required
def option_chain_underlyings():
    """Every underlying with listed options on NFO and BFO: indices first, then stocks A to Z."""
    broker = _option_chain_broker()
    if broker is None:
        return jsonify({"error": "Initialize a Zerodha broker first"}), 400
    cache = OPTION_UNDERLYINGS_CACHE
    if cache["rows"] and time.monotonic() - cache["at"] < OPTION_UNDERLYINGS_TTL_SECONDS:
        return jsonify({"underlyings": cache["rows"]})
    try:
        client = ZerodhaOptionChainClient(api_key=broker.api_key, access_token=broker.access_token)
        index_labels = {item["underlying"]: item["label"] for item in INDEX_DEFAULTS.values()}
        found: dict[tuple[str, str], dict[str, Any]] = {}
        for exchange in ("NFO", "BFO"):
            for row in client.get_instrument_master(exchange=exchange):
                name = str(row.get("name") or "").strip().upper()
                if not name or str(row.get("instrument_type") or "").upper() not in {"CE", "PE"}:
                    continue
                if (name, exchange) not in found:
                    is_index = name in index_labels or name in ZerodhaOptionChainClient.UNDERLYING_QUOTE_MAP
                    found[(name, exchange)] = {
                        "symbol": name, "exchange": exchange,
                        "label": index_labels.get(name, name), "kind": "index" if is_index else "stock",
                    }
        index_order = {item["underlying"]: position for position, item in enumerate(INDEX_DEFAULTS.values())}
        rows = sorted(found.values(), key=lambda item: (
            item["kind"] != "index", index_order.get(item["symbol"], len(index_order)), item["symbol"], item["exchange"],
        ))
        cache.update(at=time.monotonic(), rows=rows)
        return jsonify({"underlyings": rows})
    except (OSError, ValueError, KeyError, requests.RequestException) as exc:
        return jsonify({"error": str(exc)}), 400


@app.get("/api/option-chain")
@login_required
def option_chain_view():
    """Read-only option chain for the Option chain page: LTP, OI, volume, IV and Greeks per strike.

    Pick the underlying with `underlying` and `exchange` (any F&O index or stock), or with `index`
    (an INDEX_DEFAULTS key such as NIFTY50).
    """
    requested_underlying = re.sub(r"\s+", "", str(request.args.get("underlying") or "")).upper()
    if requested_underlying:
        exchange = str(request.args.get("exchange") or "NFO").strip().upper()
        if exchange not in {"NFO", "BFO"} or not re.fullmatch(r"[A-Z0-9&_-]{1,30}", requested_underlying):
            return jsonify({"error": "Choose an F&O underlying on NFO or BFO"}), 400
        key = next((name for name, item in INDEX_DEFAULTS.items()
                    if item["underlying"] == requested_underlying and item["exchange"] == exchange), requested_underlying)
        defaults = INDEX_DEFAULTS.get(key) or {"label": requested_underlying, "underlying": requested_underlying, "exchange": exchange}
    else:
        key = str(request.args.get("index") or "NIFTY50").strip().upper()
        defaults = INDEX_DEFAULTS.get(key)
        if defaults is None:
            return jsonify({"error": "Unknown index"}), 404
    width = max(5, min(request.args.get("strikes", default=15, type=int) or 15, 40))
    broker = _option_chain_broker()
    if broker is None:
        return jsonify({"error": "Initialize a Zerodha broker first"}), 400
    try:
        client = ZerodhaOptionChainClient(api_key=broker.api_key, access_token=broker.access_token)
        underlying, exchange = defaults["underlying"], defaults["exchange"]
        all_contracts = client.get_option_contracts(underlying=underlying, exchange=exchange)
        expiries = client.upcoming_expiries(all_contracts, datetime.now(EXCHANGE_TZ).date())
        if not expiries:
            raise ValueError(f"No upcoming option expiries found for {underlying} on {exchange}")
        requested_expiry = str(request.args.get("expiry") or "").strip()
        expiry = client._normalize_expiry(requested_expiry) if requested_expiry else expiries[0]
        if expiry not in expiries:
            raise ValueError("Select one of the available option expiries")
        contracts_by_key = {
            (str(row.get("instrument_type") or "").upper(), float(row["strike"])): row
            for row in all_contracts if row.get("expiry") == expiry and row.get("strike") is not None
        }
        common_strikes = sorted(
            {strike for option_type, strike in contracts_by_key if option_type == "CE"}
            & {strike for option_type, strike in contracts_by_key if option_type == "PE"}
        )
        if not common_strikes:
            raise ValueError(f"No option strikes found for {underlying} {expiry}")
        # Indices use their index quote; a stock's spot is its cash-market price.
        quote_key = (ZerodhaOptionChainClient.UNDERLYING_QUOTE_MAP.get(underlying)
                     or f"{'BSE' if exchange == 'BFO' else 'NSE'}:{underlying}")
        index_quotes = client.get_quotes([quote_key, OPTION_CHAIN_VIX_QUOTE])
        spot_quote = index_quotes.get(quote_key) or {}
        spot = _safe_float(spot_quote.get("last_price"))
        if spot <= 0:
            raise ValueError(f"No live underlying quote found for {underlying}")
        atm_index = min(range(len(common_strikes)), key=lambda index: abs(common_strikes[index] - spot))
        visible_strikes = common_strikes[max(0, atm_index - width): atm_index + width + 1]
        option_quotes = client.get_quotes([
            f"{exchange}:{contracts_by_key[(option_type, strike)]['tradingsymbol']}"
            for strike in visible_strikes for option_type in ("CE", "PE")
        ])
        rows = []
        for strike in visible_strikes:
            legs = {}
            for option_type in ("CE", "PE"):
                contract = contracts_by_key[(option_type, strike)]
                quote = option_quotes.get(f"{exchange}:{contract['tradingsymbol']}") or {}
                leg = {
                    "symbol": contract.get("tradingsymbol"),
                    "lotSize": int(contract.get("lot_size") or 1),
                    "ltp": _safe_float(quote.get("last_price"), None),
                    "change": _quote_change(quote),
                    "oi": _safe_float(quote.get("oi"), None),
                    "volume": _safe_float(quote.get("volume"), None),
                    "iv": None, "delta": None, "gamma": None, "theta": None, "vega": None,
                }
                enrich_leg_with_calculated_greeks(
                    leg, underlying_ltp=spot, strike=strike, expiry=expiry, option_type=option_type,
                )
                legs[option_type] = leg
            rows.append({"strike": strike, "atm": strike == common_strikes[atm_index], "call": legs["CE"], "put": legs["PE"]})
        vix_quote = index_quotes.get(OPTION_CHAIN_VIX_QUOTE) or {}
        return jsonify({
            "index": key,
            "label": defaults["label"],
            "underlying": underlying,
            "exchange": exchange,
            "expiry": expiry,
            "expiries": expiries,
            "spot": spot,
            "spotChange": _quote_change(spot_quote),
            "vix": _safe_float(vix_quote.get("last_price"), None),
            "vixChange": _quote_change(vix_quote),
            "rows": rows,
        })
    except (OSError, ValueError, KeyError, requests.RequestException) as exc:
        return jsonify({"error": str(exc)}), 400


# ------------------------------------------------------------------ position analyzer
# Everything the browser needs to draw a payoff for one underlying's positions: what each contract
# is (future/option, strike, expiry, lot size), its live price, the spot, and open interest by strike.
# The payoff, breakevens, POP and Greeks are computed in the browser (frontend/react/src/lib/analyzer.ts).

POSITION_ANALYZER_MAX_LEGS = 40
POSITION_ANALYZER_OI_STRIKES = 20   # strikes on each side of the spot


@app.get("/api/position-analyzer")
@login_required
def position_analyzer():
    underlying = re.sub(r"\s+", "", str(request.args.get("underlying") or "")).upper()
    exchange = str(request.args.get("exchange") or "NFO").strip().upper()
    symbols = list(dict.fromkeys(
        symbol.strip().upper() for symbol in str(request.args.get("symbols") or "").split(",") if symbol.strip()
    ))[:POSITION_ANALYZER_MAX_LEGS]
    if exchange not in {"NFO", "BFO"} or not re.fullmatch(r"[A-Z0-9&_-]{1,30}", underlying):
        return jsonify({"error": "Choose an F&O underlying on NFO or BFO"}), 400
    if not symbols or any(not re.fullmatch(r"[A-Z0-9&_-]{1,40}", symbol) for symbol in symbols):
        return jsonify({"error": "No F&O contracts to analyze"}), 400
    broker = _option_chain_broker()
    if broker is None:
        return jsonify({"error": "Log in to Zerodha to analyze positions"}), 400
    try:
        client = ZerodhaOptionChainClient(api_key=broker.api_key, access_token=broker.access_token)
        by_symbol = {str(row.get("tradingsymbol") or "").upper(): row for row in client.get_instrument_master(exchange=exchange)}

        def iso_day(value: Any) -> str | None:
            try:
                return datetime.strptime(str(value), "%d%b%Y").date().isoformat()
            except (TypeError, ValueError):
                return None

        instruments: dict[str, dict[str, Any]] = {}
        for symbol in symbols:
            row = by_symbol.get(symbol)
            kind = str((row or {}).get("instrument_type") or "").upper()
            if row is None or kind not in {"FUT", "CE", "PE"}:
                continue
            instruments[symbol] = {
                "type": kind,
                "strike": _safe_float(row.get("strike"), None) if kind != "FUT" else None,
                "expiry": iso_day(row.get("expiry")),
                "lotSize": max(int(_safe_float(row.get("lot_size"), 1) or 1), 1),
                "ltp": None,
            }
        if not instruments:
            raise ValueError(f"None of these contracts were found on {exchange}")
        name = next((str(by_symbol[symbol].get("name") or "").upper() for symbol in instruments if by_symbol[symbol].get("name")), underlying)
        quote_key = (ZerodhaOptionChainClient.UNDERLYING_QUOTE_MAP.get(name)
                     or f"{'BSE' if exchange == 'BFO' else 'NSE'}:{name}")
        quotes = client.get_quotes([quote_key] + [f"{exchange}:{symbol}" for symbol in instruments])
        spot_quote = quotes.get(quote_key) or {}
        spot = _safe_float(spot_quote.get("last_price"), None)
        if not spot or spot <= 0:
            raise ValueError(f"No live price for {name}")
        for symbol, item in instruments.items():
            item["ltp"] = _safe_float((quotes.get(f"{exchange}:{symbol}") or {}).get("last_price"), None)

        # Open interest around the spot for the nearest option expiry the positions hold.
        oi_rows: list[dict[str, Any]] = []
        option_expiries = sorted({item["expiry"] for item in instruments.values() if item["type"] != "FUT" and item["expiry"]})
        oi_expiry = option_expiries[0] if option_expiries else None
        try:
            if oi_expiry:
                contracts = [row for row in client.get_option_contracts(underlying=name, exchange=exchange)
                             if iso_day(row.get("expiry")) == oi_expiry and row.get("strike") is not None]
                by_key = {(str(row.get("instrument_type") or "").upper(), float(row["strike"])): row for row in contracts}
                strikes = sorted({strike for kind, strike in by_key if kind == "CE"} & {strike for kind, strike in by_key if kind == "PE"})
                if strikes:
                    atm = min(range(len(strikes)), key=lambda index: abs(strikes[index] - spot))
                    visible = strikes[max(0, atm - POSITION_ANALYZER_OI_STRIKES): atm + POSITION_ANALYZER_OI_STRIKES + 1]
                    oi_quotes = client.get_quotes([f"{exchange}:{by_key[(kind, strike)]['tradingsymbol']}"
                                                   for strike in visible for kind in ("CE", "PE")])
                    for strike in visible:
                        oi = {kind: _safe_float((oi_quotes.get(f"{exchange}:{by_key[(kind, strike)]['tradingsymbol']}") or {}).get("oi"), None)
                              for kind in ("CE", "PE")}
                        oi_rows.append({"strike": strike, "callOi": oi["CE"], "putOi": oi["PE"]})
        except (OSError, ValueError, KeyError, requests.RequestException):
            oi_rows = []   # open interest is a nice-to-have; the payoff still works without it

        return jsonify({
            "underlying": name,
            "exchange": exchange,
            "spot": spot,
            "spotChange": _quote_change(spot_quote),
            "asOf": datetime.now(EXCHANGE_TZ).isoformat(),
            "instruments": instruments,
            "oiExpiry": oi_expiry,
            "oi": oi_rows,
        })
    except (OSError, ValueError, KeyError, requests.RequestException) as exc:
        return jsonify({"error": str(exc)}), 400


# ------------------------------------------------------------------ scanner (indicator/fno_screener.py)
# Two segments with the same conditions: "fno" (stocks with futures) and "cash" (every NSE stock).

# alpha: the ALPHA green strategy (strategies/alpha/scanner.py); intraday: the Advisory page's 15-minute option-buying
# scanner (strategies/trade_advisor/scanner.py); swing: its Daily and Weekly tabs (strategies/alpha/swing_advisory.py)
SCANNER_SEGMENTS = ("fno", "cash", "alpha", "intraday", "swing")
SCANNER_RESULT_PATHS = {segment: ROOT_DIR / "cache" / f"{segment}_scanner.json" for segment in SCANNER_SEGMENTS}
SCANNER_LOCK = threading.Lock()
SCANNER_STATE: dict[str, dict[str, Any]] = {
    segment: {"running": False, "stopping": False, "done": 0, "total": 0, "phase": None, "error": None, "startedAt": None}
    for segment in SCANNER_SEGMENTS
}


def _scanner_segment(value: Any) -> str | None:
    """The requested segment; F&O when none is given (the original scanner)."""
    segment = str(value or "fno").strip().lower()
    return segment if segment in SCANNER_SEGMENTS else None


def _scanner_saved_result(segment: str = "fno") -> dict[str, Any] | None:
    try:
        return json.loads(SCANNER_RESULT_PATHS[segment].read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _scanner_busy(segment: str) -> str | None:
    """The running scan that `segment` has to wait for (call with SCANNER_LOCK held). Scans run one at a time because
    they share Zerodha's historical-data rate limit. The swing scan makes no historical-data requests, so it may
    overlap the Advisory's 15-minute scan and never delays its signals."""
    return next((name for name, state in SCANNER_STATE.items()
                 if state["running"] and {name, segment} != {"intraday", "swing"}), None)


def _scanner_worker(api_key: str, access_token: str, segment: str = "fno") -> None:
    from indicator.fno_screener import run_scan

    def progress(done: int, total: int, phase: str = "history") -> None:
        with SCANNER_LOCK:
            SCANNER_STATE[segment].update(done=done, total=total, phase=phase)

    def should_stop() -> bool:
        with SCANNER_LOCK:
            return bool(SCANNER_STATE[segment]["stopping"])

    try:
        kite = KiteConnect(api_key=api_key)
        kite.set_access_token(access_token)
        if segment == "alpha":
            from strategies.alpha.scanner import run_alpha_scan

            outcome = run_alpha_scan(kite, progress=progress, should_stop=should_stop)
        elif segment == "swing":
            from strategies.alpha.swing_advisory import run_swing_scan

            outcome = run_swing_scan(kite, progress=progress, should_stop=should_stop)
        elif segment == "intraday":
            from dashboard_backend.alerts import notify
            from strategies.trade_advisor.scanner import run_intraday_scan

            outcome = run_intraday_scan(kite, progress=progress, should_stop=should_stop,
                                        notify=lambda text: notify(text, "option"))
        else:
            outcome = run_scan(kite, progress=progress, should_stop=should_stop, segment=segment)
        outcome["matches"] = [{key: value for key, value in item.items() if key != "failed"} for item in outcome["matches"]]
        outcome.pop("failures", None)
        outcome["scannedAt"] = datetime.now().isoformat(timespec="seconds")
        path = SCANNER_RESULT_PATHS[segment]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(outcome), encoding="utf-8")
        error = None
    except Exception as exc:  # report any failure to the page instead of losing the thread silently
        error = str(exc) or exc.__class__.__name__
    with SCANNER_LOCK:
        SCANNER_STATE[segment].update(running=False, stopping=False, error=error)


@app.get("/api/scanner")
@login_required
def scanner_status():
    """Progress of the segment's running scan, if any, its last finished result, and a summary of every segment."""
    segment = _scanner_segment(request.args.get("segment"))
    if segment is None:
        return jsonify({"error": "Unknown scanner segment"}), 400
    with SCANNER_LOCK:
        states = {name: dict(state) for name, state in SCANNER_STATE.items()}
    summary = {}
    for name in SCANNER_SEGMENTS:
        saved = _scanner_saved_result(name) if name != segment else None
        summary[name] = {"running": states[name]["running"]}
        if saved is not None:
            summary[name].update(matches=len(saved.get("matches") or []), scannedAt=saved.get("scannedAt"),
                                 session=saved.get("session"))
    result = _scanner_saved_result(segment)
    if result is not None:
        summary[segment].update(matches=len(result.get("matches") or []), scannedAt=result.get("scannedAt"),
                                session=result.get("session"))
    return jsonify({**states[segment], "segment": segment, "result": result, "segments": summary})


@app.post("/api/scanner/stop")
@login_required
def scanner_stop():
    """Ask the running scan of a segment to stop; the last finished result is kept."""
    segment = _scanner_segment((request.get_json(silent=True) or {}).get("segment"))
    if segment is None:
        return jsonify({"error": "Unknown scanner segment"}), 400
    with SCANNER_LOCK:
        if not SCANNER_STATE[segment]["running"]:
            return jsonify({"error": "No scan is running"}), 409
        SCANNER_STATE[segment]["stopping"] = True
    return jsonify({"stopping": True})


# Paper-trading bots (virtual money, no orders) and the folder each one writes to.
PAPER_BOT_DIRS = {
    "trishul": Path(PROJECT_ROOT) / "paper_trading" / "trishul_nifty",
    "future-rollover": Path(PROJECT_ROOT) / "paper_trading" / "future_rollover",
    "alpha-green": Path(PROJECT_ROOT) / "paper_trading" / "alpha_green",
    # NIFTY intraday option selling on 5-minute candles (started by hand for now).
    "nifty-intraday": Path(PROJECT_ROOT) / "paper_trading" / "nifty_intraday",
    # Blaze Butterfly: weekly NIFTY put butterfly entered on Monday at 3:20 pm (started by hand for now).
    "blaze-butterfly": Path(PROJECT_ROOT) / "paper_trading" / "blaze_butterfly",
    # OM: trend-filtered NIFTY weekly credit spread, Monday 3:15 pm (started by hand for now).
    "om": Path(PROJECT_ROOT) / "paper_trading" / "om",
    # Gann Buying: buys the NIFTY ATM call/put on a GANN level regain with the 4 ALPHA boxes (started by hand for now).
    "gann-buying": Path(PROJECT_ROOT) / "paper_trading" / "gann_buying",
    # Delta Calendar: six NIFTY options over two expiries, strikes picked by delta, held to expiry (started by hand for now).
    "delta-calendar": Path(PROJECT_ROOT) / "paper_trading" / "delta_calendar",
    # Straddle Trend: positional NIFTY iron fly, rolled then hedged in a one-way trend (auto-starts at 9:00).
    "straddle-trend": Path(PROJECT_ROOT) / "paper_trading" / "straddle_trend",
    # Straddle Trend LIVE: the same rules with REAL Zerodha orders (started by hand from its page).
    "straddle-trend-live": Path(PROJECT_ROOT) / "paper_trading" / "straddle_trend_live",
    # Weekly Earning: credit spread + broken-wing put butterfly + double calendar, entered weekly at 3:15 pm.
    "weekly-earning": Path(PROJECT_ROOT) / "paper_trading" / "weekly_earning",
    # Weekly Earning LIVE: the same rules with REAL Zerodha orders (started by hand from its page).
    "weekly-earning-live": Path(PROJECT_ROOT) / "paper_trading" / "weekly_earning_live",
    # Advisory Trader: buys the Advisory page's signals (F&O stock and NIFTY options), sells at their stop or target.
    "advisory-trader": Path(PROJECT_ROOT) / "paper_trading" / "advisory_trader",
}
# Windows Task Scheduler entries that start each bot at 9:00 on weekdays.
PAPER_BOT_TASKS = {"trishul": "Trishul Paper Bot", "future-rollover": "Future Rollover Paper Bot",
                   "alpha-green": "ALPHA Green Paper Bot", "straddle-trend": "Straddle Trend Paper Bot",
                   "gann-buying": "Gann Buying Paper Bot", "weekly-earning": "Weekly Earning Paper Bot",
                   "advisory-trader": "Advisory Trader Paper Bot"}
# The script each auto-started bot runs (from the project root), and its line in Task Scheduler.
PAPER_BOT_SCRIPTS = {
    "trishul": ("backend/strategies/trishul_nifty/paper_bot.py", "Trishul (NIFTY) paper trading with virtual Rs 3 lakh."),
    "future-rollover": ("backend/strategies/future_rollover/paper_bot.py", "Future Rollover paper trading with virtual money."),
    "alpha-green": ("backend/strategies/alpha/paper_bot.py", "ALPHA green stocks paper trading with virtual Rs 10 lakh."),
    "straddle-trend": ("backend/strategies/straddle_trend/paper_bot.py", "Straddle Trend (NIFTY iron fly) paper trading with virtual Rs 5 lakh."),
    "gann-buying": ("backend/strategies/gann_buying/paper_bot.py", "Gann Buying (NIFTY option buying) paper trading with virtual Rs 1 lakh."),
    "weekly-earning": ("backend/strategies/weekly_earning/paper_bot.py", "Weekly Earning (NIFTY credit spread, broken wing, calendar) paper trading with virtual Rs 5 lakh."),
    "advisory-trader": ("backend/strategies/advisory_trader/paper_bot.py", "Advisory Trader (options from the Advisory signals) paper trading with virtual Rs 5 lakh."),
}
_PAPER_BOT_SCHEDULE_CACHE: dict[str, tuple[float, dict]] = {}


def paper_bot_task_xml(bot: str, python_dir: Path, start_day: date) -> str:
    """Task Scheduler definition: pythonw runs the bot at 9:00 on weekdays, as the existing bot tasks do."""
    from xml.sax.saxutils import escape

    script, description = PAPER_BOT_SCRIPTS[bot]
    root = Path(PROJECT_ROOT)
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.3" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>{escape(description)} No real orders.</Description></RegistrationInfo>
  <Principals><Principal id="Author"><LogonType>InteractiveToken</LogonType></Principal></Principals>
  <Settings>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>PT8H</ExecutionTimeLimit>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <StartWhenAvailable>true</StartWhenAvailable>
    <WakeToRun>true</WakeToRun>
  </Settings>
  <Triggers>
    <CalendarTrigger>
      <StartBoundary>{start_day.isoformat()}T09:00:00+05:30</StartBoundary>
      <ScheduleByWeek><WeeksInterval>1</WeeksInterval>
        <DaysOfWeek><Monday /><Tuesday /><Wednesday /><Thursday /><Friday /></DaysOfWeek>
      </ScheduleByWeek>
    </CalendarTrigger>
  </Triggers>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(str(python_dir / "pythonw.exe"))}</Command>
      <Arguments>"{escape(str(root / script))}"</Arguments>
      <WorkingDirectory>{escape(str(root))}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def _paper_bot_schedule(bot: str) -> dict:
    """Whether the bot's daily auto-start exists, and its next/last run (Windows only, cached 60 s)."""
    cached = _PAPER_BOT_SCHEDULE_CACHE.get(bot)
    if cached and time.time() - cached[0] < 60:
        return cached[1]
    if bot not in PAPER_BOT_TASKS:          # a bot that is only started by hand
        return {"supported": False, "enabled": False}
    info: dict = {"supported": os.name == "nt", "enabled": False, "exists": False}
    if os.name == "nt":
        try:
            result = subprocess.run(
                ["schtasks", "/Query", "/TN", PAPER_BOT_TASKS[bot], "/FO", "LIST", "/V"],
                capture_output=True, text=True, timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if result.returncode == 0:
                fields = {}
                for line in result.stdout.splitlines():
                    key, _, value = line.partition(":")
                    if value and key.strip() not in fields:
                        fields[key.strip()] = value.strip()
                info.update(
                    exists=True, enabled=fields.get("Scheduled Task State", "Enabled").lower() == "enabled",
                    status=fields.get("Status", ""), next_run=fields.get("Next Run Time", ""),
                    last_run=fields.get("Last Run Time", ""), last_result=fields.get("Last Result", ""),
                )
        except (OSError, subprocess.SubprocessError):
            pass
    _PAPER_BOT_SCHEDULE_CACHE[bot] = (time.time(), info)
    return info


@app.get("/api/paper-bot/<bot>")
@login_required
def paper_bot_files(bot: str):
    """Read-only view of a paper bot's files: state, live marks, daily values, trades, log."""
    folder = PAPER_BOT_DIRS.get(bot)
    if folder is None:
        return jsonify({"error": "Unknown paper bot"}), 404

    def read_json(name: str):
        path = folder / name
        try:
            return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
        except (OSError, ValueError):
            return None

    def read_csv(name: str) -> list[dict]:
        path = folder / name
        if not path.exists():
            return []
        with path.open(newline="", encoding="utf-8") as handle:
            return list(csv.DictReader(handle))

    log_path = folder / "bot.log"
    log_lines: list[str] = []
    if log_path.exists():
        log_lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-80:]
    return jsonify({
        "state": read_json("state.json"),
        "live": read_json("live.json"),
        "daily": read_csv("daily.csv"),
        "trades": read_csv("trades.csv")[-300:],
        "log": log_lines,
        "signals": read_json("signals.json"),
        "schedule": _paper_bot_schedule(bot),
        "process": _paper_bot_process(bot) if bot in PAPER_BOT_CONTROLS else None,
    })


@app.post("/api/paper-bot/<bot>/schedule")
@login_required
def paper_bot_create_schedule(bot: str):
    """Create a bot's missing 9:00 weekday auto-start task (Windows). An existing task is left as it is."""
    if bot not in PAPER_BOT_TASKS or bot not in PAPER_BOT_SCRIPTS:
        return jsonify({"error": "This bot is started by hand"}), 404
    if os.name != "nt":
        return jsonify({"error": "Auto-start needs Windows Task Scheduler"}), 400
    _PAPER_BOT_SCHEDULE_CACHE.pop(bot, None)
    if _paper_bot_schedule(bot).get("exists"):
        return jsonify({"error": "The auto-start task already exists. Enable it in Task Scheduler if it is off."}), 409
    python_dir = Path(sys.executable).parent
    if not (python_dir / "pythonw.exe").exists():
        return jsonify({"error": f"pythonw.exe not found next to {sys.executable}"}), 500
    import tempfile

    with tempfile.TemporaryDirectory() as folder:
        xml_path = Path(folder) / "task.xml"
        xml_path.write_text(paper_bot_task_xml(bot, python_dir, date.today()), encoding="utf-16")
        result = subprocess.run(["schtasks", "/Create", "/TN", PAPER_BOT_TASKS[bot], "/XML", str(xml_path)],
                                capture_output=True, text=True, timeout=20,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    _PAPER_BOT_SCHEDULE_CACHE.pop(bot, None)
    if result.returncode != 0:
        return jsonify({"error": (result.stderr or result.stdout).strip() or "schtasks failed"}), 500
    return jsonify({"created": PAPER_BOT_TASKS[bot], "schedule": _paper_bot_schedule(bot)})


# ---------------------------------------------------------------- start / stop / exit from the dashboard
# Every bot can be started, stopped and exited from the dashboard, the same way. "paper" = virtual money;
# "live" = REAL Zerodha orders. script: run with no arguments = today's session (what the 9:00 task runs).
# exit: the command that closes every open leg (close_all.py for paper, the live bot's own --exit for live).
# Stop: the bot reads STOP_FILE every poll (strategies/session_control.py); after 15 s it is killed.
def _paper_control(bot: str, folder: str) -> dict:
    return {"script": f"backend/strategies/{folder}/paper_bot.py", "mode": "paper",
            "exit": ["backend/strategies/close_all.py", bot], "exit_timeout": 120}


def _live_control(folder: str, exit_timeout: int) -> dict:
    script = f"backend/strategies/{folder}/live_bot.py"
    return {"script": script, "mode": "live", "exit": [script, "--exit"], "exit_timeout": exit_timeout}


PAPER_BOT_CONTROLS = {
    **{bot: _paper_control(bot, folder) for bot, folder in {
        "trishul": "trishul_nifty", "future-rollover": "future_rollover", "alpha-green": "alpha",
        "nifty-intraday": "nifty_intraday", "blaze-butterfly": "blaze_butterfly", "om": "om",
        "gann-buying": "gann_buying", "delta-calendar": "delta_calendar", "straddle-trend": "straddle_trend",
        "weekly-earning": "weekly_earning", "advisory-trader": "advisory_trader",
    }.items()},
    "straddle-trend-live": _live_control("straddle_trend", 420),
    "weekly-earning-live": _live_control("weekly_earning", 600),
}
assert set(PAPER_BOT_CONTROLS) == set(PAPER_BOT_DIRS), "every bot needs a start/stop control"
PAPER_BOT_STOP_FILE = "stop.request"         # = strategies/session_control.py STOP_FILE, read by every bot each poll
PAPER_BOT_HALT_FILE = "halt.json"            # written by a live bot after a failed order (strategies/straddle_trend/live_bot.py)
_PYTHON_PROCESSES: tuple[float, list[dict]] = (0.0, [])
_PYTHON_PROCESSES_LOCK = threading.Lock()


def _python_processes(max_age: float = 5.0) -> list[dict]:
    """Running python processes with their command lines (Windows, cached a few seconds)."""
    global _PYTHON_PROCESSES
    with _PYTHON_PROCESSES_LOCK:
        if time.time() - _PYTHON_PROCESSES[0] < max_age:
            return _PYTHON_PROCESSES[1]
        rows: list[dict] = []
        if os.name == "nt":
            script = ("Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | "
                      "Select-Object ProcessId, ParentProcessId, CommandLine, "
                      "@{n='Started';e={$_.CreationDate.ToString('s')}} | ConvertTo-Json -Compress")
            try:
                result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                                        capture_output=True, text=True, timeout=15,
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                parsed = json.loads(result.stdout or "[]") if result.returncode == 0 else []
                rows = parsed if isinstance(parsed, list) else [parsed]
            except (OSError, subprocess.SubprocessError, ValueError):
                rows = []
        _PYTHON_PROCESSES = (time.time(), rows)
        return rows


def _paper_bot_process(bot: str, max_age: float = 5.0) -> dict:
    """Is the bot's session running (started by the 9:00 task or from the dashboard)? Top-level PIDs only:
    a venv pythonw starts a child interpreter with the same command line."""
    control = PAPER_BOT_CONTROLS[bot]
    needle = control["script"].replace("/", "\\").lower()
    matches = [row for row in _python_processes(max_age)
               if needle in str(row.get("CommandLine") or "").replace("/", "\\").lower()
               and not re.search(r"--(check|report|sim|replay|exit|scan|test-now|restore|buy)\b", str(row.get("CommandLine") or ""))]   # one-off commands, not a session
    ids = {row.get("ProcessId") for row in matches}
    top = [row for row in matches if row.get("ParentProcessId") not in ids]
    started = min((str(row.get("Started") or "") for row in top), default="") or None
    halt = None
    halt_path = PAPER_BOT_DIRS[bot] / PAPER_BOT_HALT_FILE
    if halt_path.exists():
        try:
            halt = json.loads(halt_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            halt = {"time": "", "reason": "halt.json could not be read"}
    return {"supported": os.name == "nt", "running": bool(top), "pids": [row.get("ProcessId") for row in top],
            "started": started, "mode": control["mode"], "halt": halt}


def _paper_bot_note(bot: str, message: str) -> None:
    folder = PAPER_BOT_DIRS[bot]
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%Y-%m-%d %H:%M:%S")
    with (folder / "bot.log").open("a", encoding="utf-8") as handle:
        handle.write(f"[{stamp}] {message}\n")


def _paper_bot_stop(bot: str) -> dict:
    """Ask the bot to stop at its next poll; force it after 15 s (e.g. while it waits for the Zerodha login)."""
    process = _paper_bot_process(bot, max_age=0)
    if not process["running"]:
        return {"stopped": False, "forced": False}
    (PAPER_BOT_DIRS[bot] / PAPER_BOT_STOP_FILE).write_text(datetime.now().isoformat(), encoding="utf-8")
    deadline = time.time() + 15
    while time.time() < deadline:
        time.sleep(1.5)
        if not _paper_bot_process(bot, max_age=0)["running"]:
            return {"stopped": True, "forced": False}
    for pid in _paper_bot_process(bot, max_age=0)["pids"]:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=15,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    (PAPER_BOT_DIRS[bot] / PAPER_BOT_STOP_FILE).unlink(missing_ok=True)
    _paper_bot_note(bot, "STOPPED from the dashboard (forced: the bot did not answer within 15 s). "
                         "Open positions are kept.")
    return {"stopped": True, "forced": True}


def _paper_bot_control(bot: str):
    if bot not in PAPER_BOT_CONTROLS:
        return None, (jsonify({"error": "This bot cannot be started or stopped from the dashboard yet"}), 404)
    if os.name != "nt":
        return None, (jsonify({"error": "Start and stop need Windows"}), 400)
    return PAPER_BOT_CONTROLS[bot], None


@app.post("/api/paper-bot/<bot>/start")
@login_required
def paper_bot_start(bot: str):
    """Start today's session of a bot in the background (the same command the 9:00 task runs)."""
    control, failure = _paper_bot_control(bot)
    if failure:
        return failure
    payload = request.get_json(silent=True) or {}
    mode = str(payload.get("mode") or "paper").lower()
    if mode != control["mode"]:
        return jsonify({"error": f"This page runs the {control['mode']} bot; nothing was started."}), 400
    if mode == "live" and payload.get("confirm") != "LIVE":
        return jsonify({"error": "Live start needs the confirmation LIVE. Nothing was started."}), 400
    process = _paper_bot_process(bot, max_age=0)
    if process["running"]:
        return jsonify({"error": "The bot is already running"}), 409
    if process["halt"]:
        return jsonify({"error": "The bot is halted after a failed order. Check the positions in Kite, "
                                 "then clear the halt before starting it."}), 409
    python_dir = Path(sys.executable).parent
    interpreter = python_dir / "pythonw.exe"
    if not interpreter.exists():
        interpreter = Path(sys.executable)
    (PAPER_BOT_DIRS[bot] / PAPER_BOT_STOP_FILE).unlink(missing_ok=True)
    _paper_bot_note(bot, "STARTED from the dashboard (LIVE: real Zerodha orders)." if mode == "live"
                    else "STARTED from the dashboard (paper trading).")
    flags = (getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
             | getattr(subprocess, "CREATE_NO_WINDOW", 0))
    subprocess.Popen([str(interpreter), str(Path(PROJECT_ROOT) / control["script"])], cwd=str(PROJECT_ROOT),
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=flags, close_fds=True)
    time.sleep(1.5)
    return jsonify({"started": True, "process": _paper_bot_process(bot, max_age=0)})


@app.post("/api/paper-bot/<bot>/stop")
@login_required
def paper_bot_stop(bot: str):
    """Stop today's session. Open positions stay open; the 9:00 auto-start runs the bot again next weekday."""
    _, failure = _paper_bot_control(bot)
    if failure:
        return failure
    result = _paper_bot_stop(bot)
    return jsonify({**result, "process": _paper_bot_process(bot, max_age=0)})


@app.post("/api/paper-bot/<bot>/exit")
@login_required
def paper_bot_exit(bot: str):
    """Stop the bot, then close every open position with the bot's own exit code: paper fills for the paper bot
    (close_all.py), REAL orders for the live bot (live_bot.py --exit)."""
    control, failure = _paper_bot_control(bot)
    if failure:
        return failure
    if control["mode"] == "live" and (request.get_json(silent=True) or {}).get("confirm") != "LIVE":
        return jsonify({"error": "Live exit needs the confirmation LIVE. Nothing was closed."}), 400
    stop = _paper_bot_stop(bot)
    script, *args = control["exit"]
    try:
        result = subprocess.run([sys.executable, str(Path(PROJECT_ROOT) / script), *args],
                                cwd=str(PROJECT_ROOT), capture_output=True, text=True, encoding="utf-8",
                                timeout=control["exit_timeout"], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        lines = [line for line in (result.stdout or "").splitlines() if line.strip().startswith("{")]
        closed = json.loads(lines[-1]) if lines else {"ok": False, "error": (result.stderr or "the exit gave no answer").strip()[-400:]}
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        closed = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    status = 200 if closed.get("ok") else 500
    return jsonify({**closed, "stopped": stop["stopped"], "process": _paper_bot_process(bot, max_age=0)}), status


@app.post("/api/paper-bot/<bot>/clear-halt")
@login_required
def paper_bot_clear_halt(bot: str):
    """Remove a live bot's halt after the user checked the positions in Kite. The bot is not started."""
    control, failure = _paper_bot_control(bot)
    if failure:
        return failure
    halt_path = PAPER_BOT_DIRS[bot] / PAPER_BOT_HALT_FILE
    if not halt_path.exists():
        return jsonify({"error": "The bot is not halted"}), 409
    reason = halt_path.read_text(encoding="utf-8", errors="replace")
    halt_path.unlink()
    _paper_bot_note(bot, f"HALT CLEARED from the dashboard (the positions in Kite were checked). Was: {reason}")
    return jsonify({"cleared": True, "process": _paper_bot_process(bot, max_age=0)})


@app.get("/api/paper-bots/risk")
@login_required
def paper_bots_risk():
    """All bots' open NIFTY options and futures together: P&L if NIFTY gaps -3% .. +3%, and net delta."""
    from dashboard_backend.paper_risk import account_risk

    return jsonify(account_risk(PAPER_BOT_DIRS))


# The backtest run that matches each bot's current rules, and how its P&L is grouped.
PAPER_BOT_RECORDS = {
    "trishul": RecordSource(
        capital=300000.0, backtest_dir=Path(PROJECT_ROOT) / "backtest_results" / "trishul_nifty" / "base",
        periods_file="cycles.csv", period_pnl="cycle_pnl", period_name="monthly cycle",
        paper_dir=PAPER_BOT_DIRS["trishul"],
    ),
    "future-rollover": RecordSource(
        capital=1500000.0, backtest_dir=Path(PROJECT_ROOT) / "backtest_results" / "future_rollover" / "sl35_tgt45",
        periods_file="weekly.csv", period_pnl="week_pnl", period_name="week",
        paper_dir=PAPER_BOT_DIRS["future-rollover"],
    ),
    "alpha-green": RecordSource(
        capital=1000000.0, backtest_dir=Path(PROJECT_ROOT) / "backtest_results" / "alpha_green" / "fno_10slots",
        periods_file="trades.csv", period_pnl="trade_pnl", period_name="trade",
        paper_dir=PAPER_BOT_DIRS["alpha-green"],
    ),
    "nifty-intraday": RecordSource(         # no backtest (no intraday option history): paper days only
        capital=200000.0, backtest_dir=Path(PROJECT_ROOT) / "backtest_results" / "nifty_intraday" / "none",
        periods_file="trades.csv", period_pnl="realized_pnl", period_name="trade",
        paper_dir=PAPER_BOT_DIRS["nifty-intraday"],
    ),
    "blaze-butterfly": RecordSource(        # Rs 10 lakh, 12 butterflies at Rs 80,000 margin, 0.25-point slippage
        capital=1000000.0, backtest_dir=Path(PROJECT_ROOT) / "backtest_results" / "blaze_butterfly" / "cap1000k_m80_slip0.25",
        periods_file="trades.csv", period_pnl="realized_pnl", period_name="trade",
        paper_dir=PAPER_BOT_DIRS["blaze-butterfly"],
    ),
    "om": RecordSource(                     # Rs 10 lakh, 0.25-point slippage per option
        capital=1000000.0, backtest_dir=Path(PROJECT_ROOT) / "backtest_results" / "om" / "cap1000k_slip0.25",
        periods_file="trades.csv", period_pnl="trade_pnl", period_name="trade",
        paper_dir=PAPER_BOT_DIRS["om"],
    ),
    "gann-buying": RecordSource(            # no option backtest (no intraday option history): paper days only
        capital=100000.0, backtest_dir=Path(PROJECT_ROOT) / "backtest_results" / "gann_buying" / "none",
        periods_file="trades.csv", period_pnl="realized_pnl", period_name="trade",
        paper_dir=PAPER_BOT_DIRS["gann-buying"],
    ),
    "delta-calendar": RecordSource(         # one lot of each leg, 0.5-point slippage
        capital=300000.0, backtest_dir=Path(PROJECT_ROOT) / "backtest_results" / "delta_calendar" / "base",
        periods_file="trades.csv", period_pnl="trade_pnl", period_name="trade",
        paper_dir=PAPER_BOT_DIRS["delta-calendar"],
    ),
    "straddle-trend": RecordSource(         # NSE end-of-day prices from Jul 2024, 1000-point wings, lot 65, 0.5-point slippage
        capital=500000.0, backtest_dir=Path(PROJECT_ROOT) / "backtest_results" / "straddle_trend" / "from_2024_07_lot65_wings1000",
        periods_file="trades.csv", period_pnl="trade_pnl", period_name="trade",
        paper_dir=PAPER_BOT_DIRS["straddle-trend"],
    ),
    "straddle-trend-live": RecordSource(    # the same backtest, then the live account's days
        capital=500000.0, backtest_dir=Path(PROJECT_ROOT) / "backtest_results" / "straddle_trend" / "from_2024_07_lot65_wings1000",
        periods_file="trades.csv", period_pnl="trade_pnl", period_name="trade",
        paper_dir=PAPER_BOT_DIRS["straddle-trend-live"],
    ),
    "weekly-earning": RecordSource(         # NSE end-of-day prices from Jul 2024, 1 lot each, 0.5-point slippage
        capital=500000.0, backtest_dir=Path(PROJECT_ROOT) / "backtest_results" / "weekly_trio" / "weekly_earning",
        periods_file="trades.csv", period_pnl="trade_pnl", period_name="trade",
        paper_dir=PAPER_BOT_DIRS["weekly-earning"],
    ),
    "weekly-earning-live": RecordSource(    # the same backtest, then the live account's days
        capital=500000.0, backtest_dir=Path(PROJECT_ROOT) / "backtest_results" / "weekly_trio" / "weekly_earning",
        periods_file="trades.csv", period_pnl="trade_pnl", period_name="trade",
        paper_dir=PAPER_BOT_DIRS["weekly-earning-live"],
    ),
    "advisory-trader": RecordSource(        # no backtest (no intraday option history): paper days only
        capital=500000.0, backtest_dir=Path(PROJECT_ROOT) / "backtest_results" / "advisory_trader" / "none",
        periods_file="trades.csv", period_pnl="realized_pnl", period_name="trade",
        paper_dir=PAPER_BOT_DIRS["advisory-trader"],
    ),
}


@app.get("/api/paper-bot/<bot>/record")
@login_required
def paper_bot_record(bot: str):
    """Backtest + paper-trading record of a bot: equity curve, months, win rate, drawdown, trailing returns."""
    source = PAPER_BOT_RECORDS.get(bot)
    if source is None:
        return jsonify({"error": "Unknown paper bot"}), 404
    return jsonify(build_record(source))


@app.post("/api/scanner/run")
@login_required
def scanner_run():
    """Start a scan on daily candles: every F&O stock, every NSE cash stock, or the ALPHA green strategy's signals."""
    payload = request.get_json(silent=True) or {}
    segment = _scanner_segment(payload.get("segment"))
    if segment is None:
        return jsonify({"error": "Unknown scanner segment"}), 400
    broker_id = payload.get("brokerId")
    broker = db.session.get(Broker, int(broker_id)) if str(broker_id or "").isdigit() else None
    if broker is None:
        broker = Broker.query.filter(Broker.access_token_enc.isnot(None)).order_by(Broker.created_at.desc()).first()
    if broker is None or not broker.access_token:
        return jsonify({"error": "Initialize a Zerodha broker first"}), 400
    with SCANNER_LOCK:
        busy = _scanner_busy(segment)
        if busy:
            label = {"fno": "F&O", "cash": "cash", "alpha": "Alpha", "intraday": "Advisory",
                     "swing": "Advisory daily/weekly"}[busy]
            return jsonify({"error": f"The {label} scan is still running. Wait for it to finish or stop it."}), 409
        SCANNER_STATE[segment].update(running=True, stopping=False, done=0, total=0, phase="prices", error=None,
                                      startedAt=datetime.now().isoformat(timespec="seconds"))
    threading.Thread(target=_scanner_worker, args=(broker.api_key, broker.access_token, segment),
                     name=f"{segment}-scanner", daemon=True).start()
    return jsonify({"started": True}), 202


@app.get("/api/advisory/chart")
@login_required
def advisory_chart():
    """One stock's daily or weekly candles with the ALPHA lines, for the Advisory page's Daily and Weekly tabs."""
    from strategies.alpha.swing_advisory import FRAMES, chart

    symbol = str(request.args.get("symbol") or "").strip().upper()
    timeframe = request.args.get("timeframe")
    if not re.fullmatch(r"[A-Z0-9&-]{1,30}", symbol) or timeframe not in FRAMES:
        return jsonify({"error": "Unknown stock or timeframe"}), 400
    broker_id = request.args.get("brokerId", type=int)
    broker = db.session.get(Broker, broker_id) if broker_id else None
    if broker is None or not broker.access_token:
        return jsonify({"error": "Connect Zerodha to see the chart"}), 400
    kite = KiteConnect(api_key=broker.api_key)
    kite.set_access_token(broker.access_token)
    try:
        return jsonify(chart(kite, symbol, timeframe))
    except (Exception, SystemExit) as exc:      # SystemExit: no price history for this name
        return jsonify({"error": f"Chart not available: {exc}"}), 502


@app.get("/api/strategies/<key>/expiries")
@login_required
def strategy_expiries(key: str):
    key = key.upper()
    defaults = INDEX_DEFAULTS.get(key)
    if defaults is None:
        return jsonify({"error": "Unknown index"}), 404
    broker_id = request.args.get("brokerId", type=int)
    broker = db.session.get(Broker, broker_id) if broker_id else None
    if broker is None:
        broker = Broker.query.filter(Broker.access_token_enc.isnot(None)).order_by(Broker.created_at.desc()).first()
    if not broker or not broker.access_token:
        return jsonify({"error": "Initialize a broker first"}), 400
    try:
        client = ZerodhaOptionChainClient(api_key=broker.api_key, access_token=broker.access_token)
        contracts = client.get_option_contracts(
            underlying=defaults["underlying"], exchange=defaults["exchange"]
        )
        values = client.upcoming_expiries(contracts, datetime.now(EXCHANGE_TZ).date())
        return jsonify({"expiries": values})
    except (OSError, ValueError, KeyError) as exc:
        return jsonify({"error": str(exc)}), 400


@app.post("/api/strategies/<key>/start")
@login_required
def start_strategy(key: str):
    key = key.upper()
    if key not in STRATEGY_SLOTS:
        return jsonify({"error": "Unknown strategy slot"}), 404
    payload = request.get_json(silent=True) or {}
    broker = db.session.get(Broker, int(payload.get("activeBrokerId") or 0))
    if broker is None:
        broker = Broker.query.filter(Broker.access_token_enc.isnot(None)).order_by(Broker.created_at.desc()).first()
    if not broker or not broker.access_token or not _broker_health(broker)["valid"]:
        return jsonify({"error": "No active initialized broker is available"}), 400
    config, error = _strategy_payload(payload, key, broker)
    if error:
        return jsonify({"error": error}), 400
    allowed_underlyings = {
        str(instrument.get("underlying") or "").strip().upper()
        for instrument in config.get("instruments") or [config]
    }
    requested_paper_mode = str(config.get("mode") or "paper") != "live"
    incompatible_entries: list[dict[str, str]] = []
    for paper_mode in (False, True):
        for entry in _unmatched_csv_entries(None, paper_mode=paper_mode, strategy_key=key):
            entry_underlying = str(entry.get("underlying") or "").strip().upper()
            if paper_mode != requested_paper_mode or entry_underlying not in allowed_underlyings:
                incompatible_entries.append(entry)
    if incompatible_entries:
        symbols = sorted({
            str(entry.get("option_symbol") or entry.get("underlying") or "position").strip()
            for entry in incompatible_entries
        })
        preview = ", ".join(symbols[:6])
        if len(symbols) > 6:
            preview += f", and {len(symbols) - 6} more"
        return jsonify({
            "error": (
                "Exit the existing carried strategy position before starting a different "
                f"instrument set or trading mode: {preview}"
            )
        }), 409
    with process_lock:
        current = processes.get(key)
        if current and current.thread.is_alive():
            return jsonify({"error": "Strategy is already active"}), 409
        run = StrategyRun(
            strategy_key=key,
            broker_id=broker.id,
            status="starting",
            config_json=json.dumps(config),
            last_order_error=None,
            last_order_error_at=None,
        )
        db.session.add(run)
        db.session.commit()
        execution_env = _execution_environment(config["executionBroker"])
        processes[key] = StrategyProcess(run, broker, execution_env=execution_env)
    return jsonify({
        "ok": True,
        "runId": run.id,
        "skippedInstruments": config.get("skippedInstruments", []),
    })


@app.post("/api/strategies/<key>/stop")
@login_required
def stop_strategy(key: str):
    key = key.upper()
    with process_lock:
        process = processes.get(key)
    if not process:
        return jsonify({"error": "Strategy is not active"}), 404
    process.stop()
    return jsonify({"ok": True})


def _position_belongs_to_script(symbol: Any, underlying: str) -> bool:
    normalized = str(symbol or "").upper().replace(" ", "")
    wanted = str(underlying or "").upper().replace(" ", "")
    known = sorted(
        {str(item["underlying"]).upper().replace(" ", "") for item in INDEX_DEFAULTS.values()},
        key=len,
        reverse=True,
    )
    owner = next((name for name in known if normalized.startswith(name)), None)
    return owner == wanted


def _csv_exit_targets(entries: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    targets: dict[str, dict[str, Any]] = {}
    for entry in entries:
        symbol = str(entry.get("option_symbol") or "").strip()
        quantity = abs(_safe_int(entry.get("quantity"), 0))
        if not symbol or quantity <= 0:
            continue
        key = symbol.upper()
        target = targets.setdefault(key, {
            "symbol": symbol,
            "quantity": 0,
            "exchange": str(entry.get("option_exchange") or "").upper(),
            "product": str(entry.get("product") or "NRML").upper(),
        })
        target["quantity"] += quantity
    return targets


def _kotak_net_quantity(position: dict[str, Any]) -> int:
    """Return Kotak's signed net quantity across both response formats."""
    explicit = position.get("qty")
    if explicit in (None, ""):
        explicit = position.get("netQty")
    if explicit not in (None, ""):
        return _safe_int(explicit)
    return (
        _safe_int(position.get("cfBuyQty"))
        + _safe_int(position.get("flBuyQty"))
        - _safe_int(position.get("cfSellQty"))
        - _safe_int(position.get("flSellQty"))
    )


def _zerodha_exit_quantity(position: dict[str, Any], target: dict[str, Any]) -> int:
    available = abs(_safe_int(position.get("quantity"), 0))
    requested_lots = max(_safe_int(target.get("quantity")), 0)
    exchange = str(position.get("exchange") or target.get("exchange") or "").upper()
    symbol = str(position.get("tradingsymbol") or target.get("symbol") or "")
    lot_size = _option_lot_sizes().get((exchange, symbol), 1)
    return min(available, requested_lots * lot_size)


def _kotak_exit_quantity(position: dict[str, Any], target: dict[str, Any]) -> int:
    """Convert the strategy's CSV lot count to Kotak contract units."""
    available = abs(_kotak_net_quantity(position))
    requested = max(_safe_int(target.get("quantity")), 0)
    segment = str(position.get("exSeg") or "").strip().lower()
    if segment.endswith("_fo"):
        lot_size = max(
            _safe_int(position.get("lotSz") or position.get("brdLtQty"), 1),
            1,
        )
        requested *= lot_size
    return min(available, requested)


def _kotak_open_positions(credentials: dict[str, str]) -> list[dict[str, Any]]:
    base_url = str(credentials.get("baseUrl") or "").rstrip("/")
    response = build_user_requests_session(broker="kotak").get(
        f"{base_url}/quick/user/positions",
        headers={
            "Auth": credentials.get("finalToken", ""),
            "Sid": credentials.get("sid", ""),
            "neo-fin-key": "neotradeapi",
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        timeout=25,
    )
    try:
        body = response.json()
    except ValueError as exc:
        raise RuntimeError(f"Kotak position book returned HTTP {response.status_code}") from exc
    if response.status_code not in (200, 201) or str(body.get("stat")).lower() != "ok":
        message = body.get("errMsg") or body.get("message") or body
        raise RuntimeError(f"Kotak position book failed: {message}")
    rows = body.get("data") or []
    return rows if isinstance(rows, list) else []


def _exit_kotak_script_positions(
    run: StrategyRun,
    entries: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    from orderengine.kotak_order import place_kotak_order_for_user

    profile = Broker.query.filter_by(broker="kotak").order_by(Broker.created_at.desc()).first()
    if not profile or not profile.credentials:
        raise RuntimeError("Kotak broker is not initialized")
    credentials = profile.credentials
    auth_state = SimpleNamespace(
        final_token=credentials.get("finalToken", ""),
        sid=credentials.get("sid", ""),
        rid=credentials.get("baseUrl", ""),
    )
    targets = _csv_exit_targets(entries)
    results: list[dict[str, Any]] = []
    for position in _kotak_open_positions(credentials):
        quantity = _kotak_net_quantity(position)
        symbol = position.get("trdSym") or position.get("sym")
        target = targets.get(str(symbol or "").upper())
        if quantity == 0 or target is None:
            continue
        exit_quantity = _kotak_exit_quantity(position, target)
        if exit_quantity <= 0:
            continue
        segment = str(position.get("exSeg") or "").upper()
        token = position.get("tok") or position.get("exchangeIdentifier") or symbol
        result = place_kotak_order_for_user(
            user_id=0,
            instrument_key=f"{segment}|{token}",
            side="SELL" if quantity > 0 else "BUY",
            qty=exit_quantity,
            product=str(position.get("prod") or run.config.get("product") or "NRML"),
            order_type="MARKET",
            validity="DAY",
            symbol=str(symbol or ""),
            extra_fields={"ts": symbol, "es": segment.lower(), "tag": f"shiv_{run.strategy_key.lower()}_exit"[:20]},
            trade_mode="LIVE",
            strategy_name=run.strategy_key,
            auth_state=auth_state,
            http_client=build_user_requests_session(broker="kotak"),
        )
        results.append({
            "symbol": symbol,
            "ok": bool(result.get("ok")),
            "orderId": result.get("order_id"),
            "error": result.get("error"),
        })
    return results


def _exit_all_kotak_positions(
    profile: Broker,
    entries: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    from orderengine.kotak_order import place_kotak_order_for_user

    if not profile.credentials:
        raise RuntimeError("Kotak broker is not initialized")
    credentials = profile.credentials
    auth_state = SimpleNamespace(
        final_token=credentials.get("finalToken", ""),
        sid=credentials.get("sid", ""),
        rid=credentials.get("baseUrl", ""),
    )
    targets = _csv_exit_targets(entries)
    results: list[dict[str, Any]] = []
    for position in _kotak_open_positions(credentials):
        quantity = _kotak_net_quantity(position)
        symbol = position.get("trdSym") or position.get("sym")
        target = targets.get(str(symbol or "").upper())
        if quantity == 0 or target is None:
            continue
        exit_quantity = _kotak_exit_quantity(position, target)
        if exit_quantity <= 0:
            continue
        segment = str(position.get("exSeg") or "").upper()
        token = position.get("tok") or position.get("exchangeIdentifier") or symbol
        try:
            result = place_kotak_order_for_user(
                user_id=0,
                instrument_key=f"{segment}|{token}",
                side="SELL" if quantity > 0 else "BUY",
                qty=exit_quantity,
                product=str(position.get("prod") or "NRML"),
                order_type="MARKET",
                validity="DAY",
                symbol=str(symbol or ""),
                extra_fields={"ts": symbol, "es": segment.lower(), "tag": "shiv_emergency_exit"[:20]},
                trade_mode="LIVE",
                strategy_name="EMERGENCY_EXIT",
                auth_state=auth_state,
                http_client=build_user_requests_session(profile.id, broker="kotak"),
            )
            results.append({
                "broker": "kotak", "symbol": symbol, "ok": bool(result.get("ok")),
                "orderId": result.get("order_id"), "error": result.get("error"),
            })
        except Exception as exc:
            results.append({"broker": "kotak", "symbol": symbol, "ok": False, "error": str(exc)})
    return results


def _exit_all_zerodha_positions(
    profile: Broker,
    entries: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    kite = _kite_for(profile)
    targets = _csv_exit_targets(entries)
    results: list[dict[str, Any]] = []
    for position in kite.positions().get("net", []):
        quantity = int(position.get("quantity") or 0)
        symbol = str(position.get("tradingsymbol") or "").upper()
        target = targets.get(symbol)
        if quantity == 0 or target is None:
            continue
        exit_quantity = _zerodha_exit_quantity(position, target)
        if exit_quantity <= 0:
            continue
        try:
            order_id = kite.place_order(
                variety=kite.VARIETY_REGULAR,
                exchange=position["exchange"],
                tradingsymbol=position["tradingsymbol"],
                transaction_type=kite.TRANSACTION_TYPE_SELL if quantity > 0 else kite.TRANSACTION_TYPE_BUY,
                quantity=exit_quantity,
                product=position["product"],
                order_type=kite.ORDER_TYPE_MARKET,
                market_protection=-1,
            )
            results.append({
                "broker": "zerodha", "symbol": position["tradingsymbol"],
                "ok": True, "orderId": order_id,
            })
        except Exception as exc:
            results.append({
                "broker": "zerodha", "symbol": position.get("tradingsymbol"),
                "ok": False, "error": str(exc),
            })
    return results


@app.post("/api/strategies/<key>/exit")
@login_required
def exit_strategy(key: str):
    key = key.upper()
    if key not in STRATEGY_SLOTS:
        return jsonify({"error": "Unknown strategy slot"}), 404
    with process_lock:
        process = processes.get(key)
    run = db.session.get(StrategyRun, process.run_id) if process else (
        StrategyRun.query.filter_by(strategy_key=key).order_by(StrategyRun.created_at.desc()).first()
    )
    if not run:
        return jsonify({"error": "No saved strategy run is available"}), 404
    csv_entries = []
    for instrument in run.config.get("instruments") or [run.config]:
        csv_entries.extend(_unmatched_csv_entries(
            str(instrument.get("underlying") or ""),
            paper_mode=str(run.config.get("mode") or "paper") != "live",
            strategy_key=key,
        ))
    if (not process or not process.thread.is_alive()) and not csv_entries:
        return jsonify({"error": "Strategy has no active or recoverable trades"}), 404
    broker = db.session.get(Broker, run.broker_id) if run else None
    if not broker:
        return jsonify({"error": "Strategy broker is unavailable"}), 400
    results: list[dict[str, Any]] = []
    try:
        if str(run.config.get("mode") or "paper") != "live":
            paper_results = [
                {"symbol": row.get("option_symbol"), "ok": True, "orderId": f"PAPER-EXIT-{secrets.token_hex(5)}"}
                for row in csv_entries
            ]
            _record_csv_dashboard_exits(csv_entries, paper_results)
            if process and process.thread.is_alive():
                process.reset_position_state()
            else:
                _clear_saved_strategy_positions(key, run.config)
            return jsonify({"ok": True, "results": paper_results, "recoveredFromCsv": True})
        execution_broker = str(run.config.get("executionBroker") or "zerodha").lower()
        if execution_broker == "kotak":
            results = _exit_kotak_script_positions(run, csv_entries)
            recorded = _record_csv_dashboard_exits(csv_entries, results)
            ok = all(item["ok"] for item in results) and recorded == len(csv_entries)
            if ok and process and process.thread.is_alive():
                process.reset_position_state()
            elif ok:
                _clear_saved_strategy_positions(key, run.config)
            return jsonify({"ok": ok, "results": results})
        kite = _kite_for(broker)
        targets = _csv_exit_targets(csv_entries)
        for position in kite.positions().get("net", []):
            symbol = str(position.get("tradingsymbol") or "").upper()
            quantity = int(position.get("quantity") or 0)
            target = targets.get(symbol)
            if quantity == 0 or target is None:
                continue
            exit_quantity = _zerodha_exit_quantity(position, target)
            if exit_quantity <= 0:
                continue
            try:
                order_id = kite.place_order(
                    variety=kite.VARIETY_REGULAR,
                    exchange=position["exchange"],
                    tradingsymbol=position["tradingsymbol"],
                    transaction_type=kite.TRANSACTION_TYPE_SELL if quantity > 0 else kite.TRANSACTION_TYPE_BUY,
                    quantity=exit_quantity,
                    product=position["product"],
                    order_type=kite.ORDER_TYPE_MARKET,
                    market_protection=-1,
                )
                results.append({"symbol": position["tradingsymbol"], "ok": True, "orderId": order_id})
            except Exception as exc:
                results.append({"symbol": position.get("tradingsymbol"), "ok": False, "error": str(exc)})
        recorded = _record_csv_dashboard_exits(csv_entries, results)
    except Exception as exc:
        return jsonify({"error": str(exc), "results": results}), 502
    ok = all(item["ok"] for item in results) and recorded == len(csv_entries)
    if ok and process and process.thread.is_alive():
        process.reset_position_state()
    elif ok:
        _clear_saved_strategy_positions(key, run.config)
    return jsonify({"ok": ok, "results": results})


@app.post("/api/net-positions/exit")
@login_required
def exit_net_position():
    """Close one displayed net position; live rows remain until the broker reports flat."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A position is required"}), 400
    try:
        broker_id = int(payload.get("brokerId"))
    except (TypeError, ValueError):
        return jsonify({"error": "Select an initialized broker"}), 400
    broker = db.session.get(Broker, broker_id)
    if not broker:
        return jsonify({"error": "Broker profile not found"}), 404

    mode = str(payload.get("mode") or "live").strip().lower()
    symbol = str(payload.get("tradingsymbol") or "").strip().upper()
    exchange = str(payload.get("exchange") or "").strip().upper()
    product = str(payload.get("product") or "").strip().upper()
    if mode not in {"paper", "live"} or not symbol or not exchange or not product:
        return jsonify({"error": "Position identity is incomplete"}), 400

    try:
        app.extensions["manual_protection"].prepare_exit(broker, mode, exchange, symbol, product)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 409
    except Exception:
        return jsonify({"error": "Could not confirm stop-loss cancellation. Check the order book before exiting."}), 502

    if mode == "paper":
        if broker.broker != "zerodha" or not broker.access_token:
            return jsonify({"error": "Paper exits require an initialized Zerodha quote connection"}), 400
        quote_key = f"{exchange}:{symbol}"
        try:
            quote = _kite_for(broker).ltp([quote_key]).get(quote_key) or {}
            exit_price = _safe_float(quote.get("last_price"))
        except Exception as exc:
            return jsonify({"error": f"Could not obtain an exit quote: {exc}"}), 502
        if exit_price <= 0:
            return jsonify({"error": "No valid exit quote is available"}), 409

        trade_id = str(payload.get("tradeId") or "").strip()
        if str(payload.get("positionOrigin") or "") == "strategy" and trade_id:
            entry = next((
                row for row in _unmatched_csv_entries(None, paper_mode=True)
                if str(row.get("trade_id") or "") == trade_id
            ), None)
            if entry is None:
                return jsonify({"error": "Strategy position is already closed"}), 409
            order_id = f"PAPER-EXIT-{secrets.token_hex(5)}"
            result = {"symbol": symbol, "ok": True, "orderId": order_id, "exitPrice": exit_price}
            _record_csv_dashboard_exits([entry], [result])
            return jsonify({"ok": True, "orderId": order_id, "message": "Paper position exited"})

        from dashboard_backend.manual_orders import normalize_order
        from dashboard_backend.manual_trading import paper_positions

        tickets = ManualTicket.query.filter_by(
            mode="paper", broker_id=broker.id, state="accepted",
        ).order_by(ManualTicket.id).all()
        completed_orders = []
        for ticket in tickets:
            row = json.loads(ticket.order_json)
            row["broker_id"] = ticket.broker_id
            if row.get("status") == "COMPLETE":
                completed_orders.append(row)
        current = next((
            row for row in paper_positions(completed_orders, datetime.now(EXCHANGE_TZ).date().isoformat())[0]
            if str(row.get("exchange") or "").upper() == exchange
            and str(row.get("tradingsymbol") or "").upper() == symbol
            and str(row.get("product") or "").upper() == product
        ), None)
        if current is None or _safe_int(current.get("quantity")) == 0:
            return jsonify({"error": "Paper position is already closed"}), 409
        quantity = _safe_int(current["quantity"])
        order = normalize_order({
            "tradingsymbol": symbol,
            "exchange": exchange,
            "transaction_type": "SELL" if quantity > 0 else "BUY",
            "quantity": abs(quantity),
            "product": product,
            "order_type": "MARKET",
        })
        now_value = datetime.now(EXCHANGE_TZ).isoformat(timespec="seconds")
        order_id = f"MANUAL-PAPER-{secrets.token_hex(16)}"
        order.update({
            "order_id": order_id,
            "order_timestamp": now_value,
            "fill_timestamp": now_value,
            "status": "COMPLETE",
            "average_price": exit_price,
            "filled_quantity": abs(quantity),
        })
        intent = json.dumps(normalize_order(order), sort_keys=True)
        ticket = ManualTicket(
            request_id=f"POSITION-EXIT-{secrets.token_hex(16)}",
            mode="paper",
            broker_id=broker.id,
            intent_json=intent,
            order_json=json.dumps(order),
            order_id=order_id,
            state="accepted",
        )
        db.session.add(ticket)
        db.session.commit()
        return jsonify({"ok": True, "orderId": order_id, "message": "Paper position exited"})

    from dashboard_backend import manual_orders as execution

    try:
        if broker.broker == "zerodha":
            kite = _kite_for(broker)
            positions = kite.positions().get("net", [])
            current = next((
                row for row in positions
                if str(row.get("exchange") or "").upper() == exchange
                and str(row.get("tradingsymbol") or "").upper() == symbol
                and str(row.get("product") or "").upper() == product
                and _safe_int(row.get("quantity")) != 0
            ), None)
        elif broker.broker == "kotak":
            raw_positions = _kotak_open_positions(broker.credentials)
            segment_map = {
                "NSE_FO": "NFO", "BSE_FO": "BFO", "NSE_CM": "NSE",
                "BSE_CM": "BSE", "MCX_FO": "MCX",
            }
            current = next((
                row for row in raw_positions
                if str(row.get("trdSym") or row.get("sym") or "").upper() == symbol
                and segment_map.get(str(row.get("exSeg") or "").upper(), str(row.get("exSeg") or "").upper()) == exchange
                and str(row.get("prod") or "").upper() == product
                and _kotak_net_quantity(row) != 0
            ), None)
            kite = None
        else:
            return jsonify({"error": "Position exits support Zerodha and Kotak only"}), 400
        if current is None:
            return jsonify({"error": "Broker reports that this position is already closed"}), 409
        quantity = (
            _safe_int(current.get("quantity"))
            if broker.broker == "zerodha" else _kotak_net_quantity(current)
        )
        order_id = execution.place_order(broker, {
            "tradingsymbol": symbol,
            "exchange": exchange,
            "transaction_type": "SELL" if quantity > 0 else "BUY",
            "quantity": abs(quantity),
            "product": product,
            "order_type": "MARKET",
        }, kite=kite)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"error": str(exc)}), 502
    return jsonify({
        "ok": True,
        "orderId": order_id,
        "message": "Exit order submitted; the row will remain until the broker confirms it is flat",
    }), 202


@app.post("/api/emergency-exit")
@login_required
def emergency_exit():
    with process_lock:
        active_processes = list(processes.values())

    results: list[dict[str, Any]] = []
    broker_errors: list[str] = []
    unresolved_entries = 0
    live_entries = _unmatched_csv_entries(None, paper_mode=False)
    recent_runs = StrategyRun.query.order_by(StrategyRun.created_at.desc()).all()
    entries_by_broker: dict[str, list[dict[str, Any]]] = {"zerodha": [], "kotak": []}
    for entry in live_entries:
        execution_broker = str(entry.get("execution_broker") or "").strip().lower()
        if execution_broker not in entries_by_broker:
            entry_underlying = str(entry.get("underlying") or "").upper()
            matching_run = next((
                run for run in recent_runs
                if str(run.config.get("mode") or "paper") == "live"
                and entry_underlying in {
                    str(item.get("underlying") or "").upper()
                    for item in (run.config.get("instruments") or [run.config])
                }
            ), None)
            execution_broker = str(
                (matching_run.config if matching_run else {}).get("executionBroker") or "zerodha"
            ).lower()
        entries_by_broker.setdefault(execution_broker, []).append(entry)

    profiles = {
        "zerodha": Broker.query.filter_by(broker="zerodha")
        .filter(Broker.access_token_enc.isnot(None)).order_by(Broker.created_at.desc()).first(),
        "kotak": Broker.query.filter_by(broker="kotak")
        .filter(Broker.credentials_enc.isnot(None)).order_by(Broker.created_at.desc()).first(),
    }
    for broker_type, broker_entries in entries_by_broker.items():
        if not broker_entries:
            continue
        profile = profiles.get(broker_type)
        if profile is None:
            broker_errors.append(f"{broker_type}: initialized broker profile is unavailable")
            continue
        initialized = bool(profile.credentials) if broker_type == "kotak" else bool(profile.access_token)
        if not initialized:
            broker_errors.append(f"{broker_type}: broker is not initialized")
            continue
        try:
            if broker_type == "kotak":
                broker_results = _exit_all_kotak_positions(profile, broker_entries)
            else:
                broker_results = _exit_all_zerodha_positions(profile, broker_entries)
            results.extend(broker_results)
            recorded = _record_csv_dashboard_exits(broker_entries, broker_results)
            unresolved_entries += len(broker_entries) - recorded
        except Exception as exc:
            broker_errors.append(f"{broker_type}: {exc}")

    if unresolved_entries:
        broker_errors.append(
            f"{unresolved_entries} tracked position(s) remain open or pending"
        )
    ok = not broker_errors and all(item["ok"] for item in results)
    if ok:
        for process in active_processes:
            process.reset_position_state()
    response = {"ok": ok, "results": results, "errors": broker_errors}
    if not ok:
        response["error"] = "; ".join(broker_errors) or "One or more emergency exit orders failed"
        return jsonify(response), 502
    return jsonify(response)


@app.get("/api/trades/download")
@login_required
def download_trades_csv():
    _cleanup_old_trade_csvs()
    kind = str(request.args.get("kind") or "live").strip().lower()
    if kind not in {"live", "paper"}:
        return jsonify({"error": "kind must be live or paper"}), 400
    run_day = _parse_run_day_arg(request.args.get("runDay"))
    if request.args.get("runDay") and run_day is None:
        return jsonify({"error": "runDay must be YYYY-MM-DD"}), 400
    min_trade_day, max_trade_day = _trade_csv_retention_window()
    selected_day = run_day or max_trade_day
    if selected_day < min_trade_day:
        return jsonify({"error": "It stores only one month of data."}), 400
    if selected_day > max_trade_day:
        return jsonify({"error": "Future trade CSV is not available."}), 400
    path = _trade_csv_path(kind, run_day=selected_day)
    if not path.exists():
        return jsonify({"error": f"{path.name} not found"}), 404
    return send_file(path, as_attachment=True, download_name=path.name, mimetype="text/csv")


SERVER_STARTED = time.time()


def code_changed_since_start(started: float = None) -> str | None:
    """When a file the running server imported (dashboard_backend/*.py, backend/*.py) was last changed, if after the
    server started: the server keeps running the old code until it is restarted."""
    backend = Path(__file__).resolve().parents[1]
    newest = max((path.stat().st_mtime for pattern in ("dashboard_backend/*.py", "*.py") for path in backend.glob(pattern)),
                 default=0.0)
    return datetime.fromtimestamp(newest).isoformat(timespec="seconds") if newest > (started or SERVER_STARTED) else None


@app.get("/api/health")
def health():
    return jsonify({"ok": True, "time": datetime.now().isoformat(timespec="seconds"),
                    "started": datetime.fromtimestamp(SERVER_STARTED).isoformat(timespec="seconds"),
                    "code_changed": code_changed_since_start()})


from dashboard_backend.manual_trading import register_manual_trading


def _manual_live_positions(profile):
    if profile.broker == "zerodha":
        return _kite_for(profile).positions()["net"]
    segments = {"NSE_FO": "NFO", "BSE_FO": "BFO", "NSE_CM": "NSE", "BSE_CM": "BSE", "MCX_FO": "MCX"}
    return [{"exchange": segments.get(str(row.get("exSeg") or "").upper(), str(row.get("exSeg") or "").upper()),
             "tradingsymbol": row.get("trdSym") or row.get("sym"), "product": str(row.get("prod") or "").upper(),
             "quantity": _kotak_net_quantity(row)} for row in _kotak_open_positions(profile.credentials)]


ManualTicket = register_manual_trading(
    app, db, Broker, _kite_for, login_required, EXCHANGE_TZ, _strategy_trade_paths,
    live_positions_for=_manual_live_positions,
)

from dashboard_backend.watchlist import register_watchlist

register_watchlist(app, db, Broker, _kite_for, login_required, EXCHANGE_TZ, INSTANCE_DIR / "watchlist.json")

with app.app_context():
    db.create_all()
    broker_columns = {column["name"] for column in inspect(db.engine).get_columns("broker")}
    if "credentials_enc" not in broker_columns:
        db.session.execute(text("ALTER TABLE broker ADD COLUMN credentials_enc TEXT"))
    strategy_run_columns = {
        column["name"] for column in inspect(db.engine).get_columns("strategy_run")
    }
    if "last_order_error" not in strategy_run_columns:
        db.session.execute(text("ALTER TABLE strategy_run ADD COLUMN last_order_error TEXT"))
    if "last_order_error_at" not in strategy_run_columns:
        db.session.execute(text("ALTER TABLE strategy_run ADD COLUMN last_order_error_at DATETIME"))
    db.session.commit()
    _cleanup_old_trade_csvs()
    # A dashboard/service restart is not a user-requested strategy stop. Resume
    # the newest active run for each slot; only the Stop endpoint persists a
    # stopped state.
    resumable = [] if os.getenv("SHIV_DISABLE_BACKGROUND_TASKS") == "1" else StrategyRun.query.filter(
        StrategyRun.status.in_(["running", "starting", "scheduled"])
    ).order_by(StrategyRun.created_at.desc()).all()
    resumed_keys: set[str] = set()
    for run in resumable:
        if run.strategy_key in resumed_keys:
            run.status = "interrupted"
            run.stopped_at = datetime.now()
            continue
        resumed_keys.add(run.strategy_key)
        broker = db.session.get(Broker, run.broker_id)
        initialized = bool(
            broker and (broker.credentials if broker.broker == "kotak" else broker.access_token)
        )
        if not initialized:
            run.status = "error"
            run.stopped_at = datetime.now()
            continue
        try:
            resume_immediately = run.status in {"running", "starting"}
            run.status = "starting"
            run.stopped_at = None
            process = StrategyProcess(
                run,
                broker,
                execution_env=_execution_environment(run.config.get("executionBroker", "zerodha")),
                resume_immediately=resume_immediately,
            )
            process._append("Dashboard restarted; active strategy resumed automatically")
            processes[run.strategy_key] = process
        except Exception as exc:
            run.status = "error"
            run.stopped_at = datetime.now()
            run.last_order_error = f"Automatic resume failed: {exc}"
            run.last_order_error_at = datetime.now()
    db.session.commit()

master_refresh_thread = None if os.getenv("SHIV_DISABLE_BACKGROUND_TASKS") == "1" or TENANT_CONFIG else start_daily_master_scheduler()
manual_protection_thread = None if os.getenv("SHIV_DISABLE_BACKGROUND_TASKS") == "1" else app.extensions["manual_protection"].start()


def _start_paper_bot_alerts():
    """Telegram alerts for the paper bots (only when TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are in .env)."""
    from dashboard_backend import alerts

    names = {"trishul": "Trishul", "future-rollover": "Future Rollover", "alpha-green": "ALPHA green",
             "nifty-intraday": "NIFTY Intraday", "blaze-butterfly": "Blaze Butterfly",
             "om": "OM", "gann-buying": "Gann Buying", "delta-calendar": "Delta Calendar", "straddle-trend": "Straddle Trend",
             "straddle-trend-live": "Straddle Trend LIVE (real orders)", "weekly-earning": "Weekly Earning",
             "weekly-earning-live": "Weekly Earning LIVE (real orders)", "advisory-trader": "Advisory Trader"}
    return alerts.start(PAPER_BOT_DIRS, names, set(PAPER_BOT_TASKS))


paper_bot_alerts_thread = None if os.getenv("SHIV_DISABLE_BACKGROUND_TASKS") == "1" or TENANT_CONFIG else _start_paper_bot_alerts()


# ------------------------------------------------------------------ Advisory auto-scan (+ Telegram alerts)
# When switched on from the Advisory page, the dashboard runs the 15-minute scan by itself 30 s after every candle
# closes (9:30 am - 3:15 pm, weekdays), so the signal log and Telegram alerts stay on time with the page closed.

ADVISORY_AUTO_PATH = ROOT_DIR / "cache" / "advisory_auto.json"
ADVISORY_SCAN_FROM, ADVISORY_SCAN_UNTIL = 9 * 60 + 30, 15 * 60 + 15


def _advisory_auto_enabled() -> bool:
    try:
        return bool(json.loads(ADVISORY_AUTO_PATH.read_text(encoding="utf-8")).get("enabled"))
    except (OSError, ValueError):
        return False


def _advisory_start_scan() -> str | None:
    """Start an intraday scan with the newest Zerodha session; an error text when it cannot start."""
    with app.app_context():
        broker = Broker.query.filter(Broker.broker == "zerodha", Broker.access_token_enc.isnot(None)) \
            .order_by(Broker.created_at.desc()).first()
        if broker is None or not broker.access_token:
            return "no Zerodha session"
        api_key, token = broker.api_key, broker.access_token
    with SCANNER_LOCK:
        if _scanner_busy("intraday"):
            return "another scan is running"
        SCANNER_STATE["intraday"].update(running=True, stopping=False, done=0, total=0, phase="prices", error=None,
                                         startedAt=datetime.now().isoformat(timespec="seconds"))
    threading.Thread(target=_scanner_worker, args=(api_key, token, "intraday"), name="intraday-scanner", daemon=True).start()
    return None


def _advisory_scheduler() -> None:
    done: set[str] = set()
    while True:
        try:
            now = datetime.now()
            minutes = now.hour * 60 + now.minute
            slot = f"{now:%Y-%m-%d} {minutes // 15 * 15}"
            if (now.weekday() < 5 and ADVISORY_SCAN_FROM <= minutes <= ADVISORY_SCAN_UNTIL and minutes % 15 == 0
                    and now.second >= 30 and slot not in done and _advisory_auto_enabled()):
                done.add(slot)
                problem = _advisory_start_scan()
                if problem:
                    print(f"[advisory] {now:%H:%M} auto-scan skipped: {problem}", flush=True)
        except Exception as exc:  # never let the scheduler die
            print(f"[advisory] scheduler error: {exc}", flush=True)
        time.sleep(10)


@app.get("/api/advisory/auto")
@login_required
def advisory_auto_get():
    from dashboard_backend.alerts import telegram_settings

    token, chat = telegram_settings()
    return jsonify({"enabled": _advisory_auto_enabled(), "telegram": bool(token and chat), "telegramToken": bool(token)})


@app.post("/api/advisory/auto")
@login_required
def advisory_auto_set():
    enabled = bool((request.get_json(silent=True) or {}).get("enabled"))
    ADVISORY_AUTO_PATH.parent.mkdir(parents=True, exist_ok=True)
    ADVISORY_AUTO_PATH.write_text(json.dumps({"enabled": enabled}), encoding="utf-8")
    return jsonify({"enabled": enabled})


advisory_scheduler_thread = None
if os.getenv("SHIV_DISABLE_BACKGROUND_TASKS") != "1" and not TENANT_CONFIG:
    advisory_scheduler_thread = threading.Thread(target=_advisory_scheduler, name="advisory-scheduler", daemon=True)
    advisory_scheduler_thread.start()


# ------------------------------------------------------------------ [EQUITY] Telegram alert: EMA 50 crosses
# dashboard_backend/ema50_alerts.py: a scanner stock crossing above its daily EMA 50, checked every 2 minutes
# in market hours with the newest Zerodha session. Runs only when Telegram is set up.

def _ema50_scheduler() -> None:
    from dashboard_backend.alerts import notify, telegram_settings
    from dashboard_backend.ema50_alerts import EVERY_MINUTES, Ema50CrossWatcher, in_market

    watcher = Ema50CrossWatcher(lambda text: notify(text, "equity"))
    done: set[str] = set()
    while True:
        try:
            now = datetime.now()
            slot = f"{now:%Y-%m-%d %H}:{now.minute // EVERY_MINUTES}"
            if in_market(now) and slot not in done and all(telegram_settings()):
                done.add(slot)
                with app.app_context():
                    broker = Broker.query.filter(Broker.broker == "zerodha", Broker.access_token_enc.isnot(None)) \
                        .order_by(Broker.created_at.desc()).first()
                    session_keys = (broker.api_key, broker.access_token) if broker and broker.access_token else None
                if session_keys:
                    kite = KiteConnect(api_key=session_keys[0])
                    kite.set_access_token(session_keys[1])
                    alerted = watcher.check(kite, now)
                    if alerted:
                        print(f"[ema50] {now:%H:%M} crossed above EMA 50: {', '.join(alerted)}", flush=True)
        except Exception as exc:  # never let the scheduler die (e.g. an expired Zerodha session)
            print(f"[ema50] {type(exc).__name__}: {exc}", flush=True)
        time.sleep(20)


ema50_scheduler_thread = None
if os.getenv("SHIV_DISABLE_BACKGROUND_TASKS") != "1" and not TENANT_CONFIG:
    ema50_scheduler_thread = threading.Thread(target=_ema50_scheduler, name="ema50-alerts", daemon=True)
    ema50_scheduler_thread.start()


if not TENANT_CONFIG:
    from dashboard_backend.tenants import install_account_router

    account_router = install_account_router(sys.modules[__name__])


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=DASHBOARD_PORT, debug=False, threaded=True)
