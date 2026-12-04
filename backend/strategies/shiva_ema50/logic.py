from __future__ import annotations

import csv
import fcntl
import json
import os
import queue
import threading
import time
from math import ceil, isfinite
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time as dt_time, timedelta
from pathlib import Path
from typing import Any

import historicaldata
from indian_time import configure_process_timezone
from livedatafeed import SharedMarketDataFeed, ZerodhaWebSocketLTPFeed
from option_chain import ZerodhaOptionChainClient
from order import OrderManger


EMA_LENGTH = 50
# Use a long warm-up so the recursive EMA converges to the value shown on
# Zerodha's chart.  With only 120 candles, an EMA-50 still retains roughly
# 0.8% of its initial seed error, which is material for an index.
EMA_HISTORY_CANDLES = 500
EMA_MIN_CANDLES = EMA_LENGTH
EMA_MULTIPLIER = 2.0 / (EMA_LENGTH + 1)
DAY_TIMEFRAME_MINUTES = 1440
SUPPORTED_TIMEFRAMES = {1, 2, 3, 5, 10, 15, 30, 45, 60, DAY_TIMEFRAME_MINUTES}
DEFAULT_SCOPE = "FNO"
DEFAULT_UNDERLYING = "NIFTY"
DEFAULT_SPOT_TOKEN = 256265
DEFAULT_EXCHANGE = "NFO"
DEFAULT_LOTS = 1
DEFAULT_PRODUCT = "NRML"
DEFAULT_HEDGE_PREMIUM_RATIO = 0.10
STOPLOSS_HEDGE_PREMIUM_RATIO = 0.40
DEFAULT_POLL_SECONDS = 0.25
TRADE_COLUMNS = [
    "logged_at", "trade_date", "event", "trade_id", "strategy_key",
    "execution_broker", "underlying", "timeframe", "side",
    "transaction_type", "option_type", "option_symbol", "option_exchange",
    "strike", "quantity", "product", "entry_time", "entry_price",
    "entry_option_ltp", "stoploss", "target", "exit_time", "exit_price",
    "exit_option_ltp", "exit_reason", "entry_order_id", "exit_order_id",
    "paper_mode", "order_payload",
]


def _truthy(value: str | None, default: bool = False) -> bool:
    if value in (None, ""):
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def _parse_time(value: str | None, default: dt_time) -> dt_time:
    try:
        return dt_time.fromisoformat(str(value or "").strip())
    except ValueError:
        return default


def _parse_timestamp(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return None
    return None


def _candle_close(candle: Any) -> float:
    if isinstance(candle, dict):
        return float(candle["close"])
    return float(candle[4])


def _candle_timestamp(candle: Any) -> datetime | None:
    if isinstance(candle, dict):
        return _parse_timestamp(candle.get("timestamp"))
    return _parse_timestamp(candle[0]) if isinstance(candle, (list, tuple)) and candle else None


def calculate_ema(closes: list[float], length: int = EMA_LENGTH) -> list[float]:
    if length <= 0:
        raise ValueError("EMA length must be positive")
    multiplier = 2.0 / (length + 1)
    values: list[float] = []
    current: float | None = None
    for close in closes:
        price = float(close)
        current = price if current is None else price * multiplier + current * (1.0 - multiplier)
        values.append(current)
    return values


def _timeframe_label(timeframe_minutes: int) -> str:
    return "DAY" if timeframe_minutes == DAY_TIMEFRAME_MINUTES else f"{timeframe_minutes}m"


def _candle_bucket(timestamp: datetime, timeframe_minutes: int) -> datetime:
    if timeframe_minutes == DAY_TIMEFRAME_MINUTES:
        return timestamp.replace(hour=0, minute=0, second=0, microsecond=0)
    session_open = timestamp.replace(hour=9, minute=15, second=0, microsecond=0)
    elapsed = max(int((timestamp - session_open).total_seconds() // 60), 0)
    return session_open + timedelta(minutes=(elapsed // timeframe_minutes) * timeframe_minutes)


def fetch_completed_candles(
    instrument_token: str | int,
    *,
    timeframe_minutes: int,
    current_time: datetime | None = None,
    limit: int = EMA_HISTORY_CANDLES,
) -> list[Any]:
    if timeframe_minutes not in SUPPORTED_TIMEFRAMES:
        raise ValueError(f"Unsupported EMA timeframe: {timeframe_minutes} minutes")
    selected_time = current_time or datetime.now()
    query_time = selected_time.replace(tzinfo=None)
    old_unit, old_frame = historicaldata.time_unit, historicaldata.time_frame
    try:
        if timeframe_minutes == DAY_TIMEFRAME_MINUTES:
            historicaldata.time_unit = "day"
            historicaldata.time_frame = "1"
            start = datetime.combine(
                query_time.date() - timedelta(days=max(limit * 2, 240)), dt_time(9, 15),
            )
            ranges = [(start, datetime.combine(query_time.date(), dt_time(15, 30)))]
        else:
            historicaldata.time_unit = "minutes"
            historicaldata.time_frame = str(timeframe_minutes)
            # Minute-history API requests are chunked to stay inside Zerodha's
            # date-range limits. The generous lookback also covers holidays.
            market_days = ceil(limit * timeframe_minutes / 375)
            start = datetime.combine(
                query_time.date() - timedelta(days=max(market_days * 2 + 10, 12)),
                dt_time(9, 15),
            )
            ranges = []
            chunk_start = start
            while chunk_start < query_time:
                chunk_end = min(chunk_start + timedelta(days=55), query_time)
                ranges.append((chunk_start, chunk_end))
                chunk_start = chunk_end
        candles = []
        for start_dt, end_dt in ranges:
            candles.extend(historicaldata.fetch_candles_range(
                start_dt,
                end_dt,
                instrument_token_override=instrument_token,
            ))
    finally:
        historicaldata.time_unit, historicaldata.time_frame = old_unit, old_frame
    current_bucket = _candle_bucket(selected_time, timeframe_minutes).replace(tzinfo=None)
    unique: dict[str, Any] = {}
    for candle in candles:
        timestamp = _candle_timestamp(candle)
        if timestamp is None:
            continue
        bucket = _candle_bucket(timestamp, timeframe_minutes).replace(tzinfo=None)
        if bucket < current_bucket:
            unique[timestamp.isoformat()] = candle
    completed = list(unique.values())
    completed.sort(key=lambda candle: _candle_timestamp(candle) or datetime.min)
    return completed[-limit:]


class LiveEMA50:
    """EMA whose live tick replaces the close of the current selected candle."""

    def __init__(
        self,
        completed_candles: list[Any],
        timeframe_minutes: int = DAY_TIMEFRAME_MINUTES,
        length: int = EMA_LENGTH,
    ) -> None:
        if timeframe_minutes not in SUPPORTED_TIMEFRAMES:
            raise ValueError(f"Unsupported EMA timeframe: {timeframe_minutes} minutes")
        if length < 2:
            raise ValueError("EMA length must be at least 2")
        candles = completed_candles[-EMA_HISTORY_CANDLES:]
        if len(candles) < length:
            raise ValueError(
                f"EMA-{length} requires at least {length} completed candles; "
                f"got {len(candles)}"
            )
        closes = [_candle_close(candle) for candle in candles]
        values = calculate_ema(closes, length=length)
        self.length = length
        self.multiplier = 2.0 / (length + 1)
        self.timeframe_minutes = timeframe_minutes
        self.history_candles = len(candles)
        self.previous_close = closes[-1]
        self.previous_ema = values[-1]
        self.current_price: float | None = None
        self.current_ema: float | None = None
        self.last_relation = self.previous_close - self.previous_ema
        self.updated_at: Any = None
        self.current_candle_start: datetime | None = None
        self._lock = threading.Lock()

    def update(self, price: float, timestamp: Any = None) -> tuple[float, str | None]:
        with self._lock:
            current_price = float(price)
            tick_time = _parse_timestamp(timestamp) or datetime.now()
            candle_start = _candle_bucket(tick_time, self.timeframe_minutes)
            if self.current_candle_start is not None and candle_start > self.current_candle_start:
                # Commit the just-closed candle exactly once. Subsequent ticks
                # in the new candle continue replacing, not appending, its close.
                if self.current_price is not None and self.current_ema is not None:
                    self.previous_close = self.current_price
                    self.previous_ema = self.current_ema
            elif self.current_candle_start is not None and candle_start < self.current_candle_start:
                return self.current_ema or self.previous_ema, None
            current_ema = (
                current_price * self.multiplier
                + self.previous_ema * (1.0 - self.multiplier)
            )
            relation = current_price - current_ema
            signal: str | None = None
            if self.last_relation <= 0 < relation:
                signal = "CROSS_ABOVE"
            elif self.last_relation >= 0 > relation:
                signal = "CROSS_BELOW"
            self.current_price = current_price
            self.current_ema = current_ema
            self.last_relation = relation
            self.current_candle_start = candle_start
            self.updated_at = timestamp or tick_time
            return current_ema, signal

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "length": self.length,
                "timeframe_minutes": self.timeframe_minutes,
                "timeframe": _timeframe_label(self.timeframe_minutes),
                "history_candles": self.history_candles,
                "previous_close": self.previous_close,
                "previous_ema": self.previous_ema,
                "current_price": self.current_price,
                "current_ema": self.current_ema,
                "relation": self.last_relation,
                "updated_at": self.updated_at,
                "current_candle_start": self.current_candle_start,
            }


# Backwards-compatible import name for callers created before timeframes were configurable.
LiveDailyEMA50 = LiveEMA50


@dataclass
class Config:
    scope: str
    underlying: str
    spot_token: int
    option_exchange: str
    lots: int
    product: str
    option_expiry: str | None
    hedge_ratio: float
    paper_mode: bool
    place_orders: bool
    force_refresh: bool
    entry_cutoff: dt_time
    strategy_key: str
    state_path: Path | None
    equity_symbol: str | None
    equity_exchange: str
    equity_product: str
    poll_seconds: float
    timeframe_minutes: int = DAY_TIMEFRAME_MINUTES
    ema_length: int = EMA_LENGTH
    stop_loss_percent: float = 0.0
    strike_selection: str = "ATM"
    strike_steps: int = 1
    strike_price: float | None = None
    hedge_selection: str | None = None
    stoploss_hedge_ratio: float = STOPLOSS_HEDGE_PREMIUM_RATIO
    stop_loss_amount_enabled: bool = False
    stop_loss_amount: float = 0.0

    def __post_init__(self) -> None:
        if not isfinite(self.stop_loss_amount) or self.stop_loss_amount < 0:
            raise ValueError("SHIV_STOP_LOSS_AMOUNT must be a non-negative finite number")
        if self.stop_loss_amount_enabled and self.stop_loss_amount <= 0:
            raise ValueError("SHIV_STOP_LOSS_AMOUNT must be greater than 0 when enabled")
        if not isfinite(self.stoploss_hedge_ratio) or not 0 < self.stoploss_hedge_ratio <= 1:
            raise ValueError("SHIV_STOPLOSS_HEDGE_PREMIUM_RATIO must be greater than 0 and at most 1")
        self.scope = str(self.scope).strip().upper()
        self.product = str(self.product).strip().upper()
        self.equity_product = str(self.equity_product).strip().upper()
        if self.scope == "FNO" and self.product not in {"NRML", "MIS"}:
            raise ValueError("F&O product must be NRML or MIS")
        if self.scope == "EQUITY" and self.equity_product not in {"CNC", "MIS"}:
            raise ValueError("Equity product must be CNC or MIS")
        self.strike_selection = str(self.strike_selection).strip().upper()
        if self.strike_selection not in {"ATM", "ITM", "OTM", "SPECIFIC"}:
            raise ValueError("SHIV_STRIKE_SELECTION must be ATM, ITM, OTM, or SPECIFIC")
        if isinstance(self.strike_steps, bool) or not isinstance(self.strike_steps, int) or self.strike_steps < 1:
            raise ValueError("SHIV_STRIKE_STEPS must be a positive integer")
        if self.strike_price is not None:
            if isinstance(self.strike_price, bool):
                raise ValueError("SHIV_STRIKE_PRICE must be a positive finite number")
            try:
                self.strike_price = float(self.strike_price)
            except (TypeError, ValueError):
                raise ValueError("SHIV_STRIKE_PRICE must be a positive finite number") from None
            if not isfinite(self.strike_price) or self.strike_price <= 0:
                raise ValueError("SHIV_STRIKE_PRICE must be a positive finite number")
        if self.strike_selection == "SPECIFIC" and self.strike_price is None:
            raise ValueError("SHIV_STRIKE_PRICE is required for SPECIFIC strike selection")
        self.hedge_selection = str(self.hedge_selection or "").strip().upper() or None
        allowed_hedges = {"ATM"} | {
            f"{step}{direction}" for step in range(1, 11) for direction in ("OTM", "ITM")
        }
        if self.hedge_selection is not None and self.hedge_selection not in allowed_hedges:
            raise ValueError("SHIV_BUY_OPTION_SELECTION must be ATM or 1–10 ITM/OTM")

    @classmethod
    def from_env(cls) -> "Config":
        scope = str(os.getenv("SHIV_INSTRUMENT_SCOPE") or DEFAULT_SCOPE).strip().upper()
        if scope not in {"FNO", "EQUITY"}:
            raise ValueError("SHIV_INSTRUMENT_SCOPE must be FNO or EQUITY")
        broker = str(os.getenv("SHIV_ORDER_BROKER") or "zerodha").strip().lower()
        if broker != "zerodha":
            raise ValueError("The EMA basket strategy currently supports Zerodha execution only")
        state_value = str(os.getenv("SHIV_LEVELS_PATH") or "").strip()
        timeframe_value = str(os.getenv("SHIV_TIMEFRAMES") or DAY_TIMEFRAME_MINUTES).split(",", 1)[0]
        timeframe_minutes = int(timeframe_value)
        if timeframe_minutes not in SUPPORTED_TIMEFRAMES:
            raise ValueError(
                f"SHIV_TIMEFRAMES must start with one of {sorted(SUPPORTED_TIMEFRAMES)}"
            )
        try:
            strike_steps = int(os.getenv("SHIV_STRIKE_STEPS") or "1")
        except ValueError:
            raise ValueError("SHIV_STRIKE_STEPS must be a positive integer") from None
        strike_price_value = str(os.getenv("SHIV_STRIKE_PRICE") or "").strip()
        try:
            strike_price = float(strike_price_value) if strike_price_value else None
        except ValueError:
            raise ValueError("SHIV_STRIKE_PRICE must be a positive finite number") from None
        return cls(
            scope=scope,
            underlying=str(os.getenv("SHIV_UNDERLYING") or DEFAULT_UNDERLYING).strip().upper(),
            spot_token=int(os.getenv("SHIV_UNDERLYING_TOKEN") or DEFAULT_SPOT_TOKEN),
            option_exchange=str(os.getenv("SHIV_OPTION_EXCHANGE") or DEFAULT_EXCHANGE).strip().upper(),
            lots=max(int(os.getenv("SHIV_ORDER_QTY") or DEFAULT_LOTS), 1),
            product=str(os.getenv("SHIV_ORDER_PRODUCT") or DEFAULT_PRODUCT).strip().upper(),
            option_expiry=str(os.getenv("SHIV_EXPIRY") or "").strip().upper() or None,
            hedge_ratio=max(float(os.getenv("SHIV_HEDGE_PREMIUM_RATIO") or DEFAULT_HEDGE_PREMIUM_RATIO), 0.0),
            paper_mode=not _truthy(os.getenv("SHIV_LIVE_TRADING")),
            place_orders=_truthy(os.getenv("SHIV_PLACE_ORDER"), default=True),
            force_refresh=_truthy(os.getenv("ZERODHA_FORCE_REFRESH")),
            entry_cutoff=_parse_time(os.getenv("SHIV_ENTRY_CUTOFF_TIME"), dt_time(15, 0)),
            strategy_key=str(os.getenv("SHIV_STRATEGY_KEY") or "NIFTY50").strip().upper(),
            state_path=Path(state_value) if state_value else None,
            equity_symbol=str(os.getenv("SHIV_EQUITY_SYMBOL") or "").strip().upper() or None,
            equity_exchange=str(os.getenv("SHIV_EQUITY_EXCHANGE") or "NSE").strip().upper(),
            equity_product=str(os.getenv("SHIV_EQUITY_PRODUCT") or "CNC").strip().upper(),
            poll_seconds=max(float(os.getenv("SHIV_POLL_SECONDS") or DEFAULT_POLL_SECONDS), 0.1),
            timeframe_minutes=timeframe_minutes,
            ema_length=max(int(os.getenv("SHIV_EMA_LENGTH") or EMA_LENGTH), 2),
            stop_loss_percent=max(float(os.getenv("SHIV_STOP_LOSS_PERCENT") or 0), 0.0),
            stop_loss_amount_enabled=_truthy(os.getenv("SHIV_STOP_LOSS_AMOUNT_ENABLED")),
            stop_loss_amount=float(os.getenv("SHIV_STOP_LOSS_AMOUNT") or 0),
            strike_selection=os.getenv("SHIV_STRIKE_SELECTION") or "ATM",
            strike_steps=strike_steps,
            strike_price=strike_price,
            hedge_selection=os.getenv("SHIV_BUY_OPTION_SELECTION"),
            stoploss_hedge_ratio=float(os.getenv("SHIV_STOPLOSS_HEDGE_PREMIUM_RATIO") or STOPLOSS_HEDGE_PREMIUM_RATIO),
        )


@dataclass
class Leg:
    role: str
    symbol: str
    exchange: str
    instrument_token: int
    transaction_type: str
    quantity: int
    lots: int
    product: str
    instrument_type: str
    strike: float | None = None
    entry_quote: float | None = None
    entry_fill: float | None = None
    entry_order_id: str | None = None
    exit_fill: float | None = None
    exit_order_id: str | None = None


@dataclass
class Position:
    trade_id: str
    direction: str
    opened_at: str
    future_entry: float | None
    sold_premium: float | None
    stop_price: float | None
    legs: list[Leg] = field(default_factory=list)
    kind: str = "DIRECTIONAL"


def _log(message: str) -> None:
    print(f"[{datetime.now().isoformat(sep=' ', timespec='seconds')}] {message}", flush=True)


def _quote_key(instrument: dict[str, Any] | Leg) -> str:
    if isinstance(instrument, Leg):
        return f"{instrument.exchange}:{instrument.symbol}"
    return f"{instrument['exchange']}:{instrument['tradingsymbol']}"


def _quote_price(client: ZerodhaOptionChainClient, instrument: dict[str, Any] | Leg) -> float:
    key = _quote_key(instrument)
    quote = client.get_quotes([key]).get(key) or {}
    value = quote.get("last_price")
    if value is None:
        raise ValueError(f"No live quote available for {key}")
    return float(value)


def _future_contract(client: ZerodhaOptionChainClient, config: Config) -> dict[str, Any]:
    today = date.today()
    candidates = []
    for row in client.get_instrument_master(config.option_exchange, force_refresh=config.force_refresh):
        if str(row.get("name") or "").upper() != config.underlying:
            continue
        if str(row.get("instrument_type") or "").upper() != "FUT":
            continue
        expiry = str(row.get("expiry") or "")
        try:
            expiry_day = datetime.strptime(expiry, "%d%b%Y").date()
        except ValueError:
            continue
        if expiry_day >= today:
            candidates.append((expiry_day, row))
    if not candidates:
        raise ValueError(f"No current {config.underlying} future found")
    return min(candidates, key=lambda item: item[0])[1]


def _option_contracts(
    client: ZerodhaOptionChainClient,
    config: Config,
) -> tuple[str, list[dict[str, Any]]]:
    expiry = config.option_expiry or client.get_current_or_next_expiry(
        config.underlying,
        exchange=config.option_exchange,
        force_refresh=config.force_refresh,
    )
    contracts = client.get_option_contracts(
        config.underlying,
        exchange=config.option_exchange,
        expiry=expiry,
        force_refresh=config.force_refresh,
    )
    if not contracts:
        raise ValueError(f"No options found for {config.underlying} {expiry}")
    return expiry, contracts


def _nearest_atm(
    contracts: list[dict[str, Any]],
    option_type: str,
    reference_price: float,
) -> dict[str, Any]:
    matches = [row for row in contracts if str(row.get("instrument_type")) == option_type]
    if not matches:
        raise ValueError(f"No {option_type} contracts available")
    return min(matches, key=lambda row: abs(float(row["strike"]) - reference_price))


def _selected_option(
    contracts: list[dict[str, Any]],
    option_type: str,
    reference_price: float,
    config: Config,
) -> dict[str, Any]:
    """Select an exact strike or walk listed strikes from the nearest ATM."""
    if option_type not in {"CE", "PE"}:
        raise ValueError("Option type must be CE or PE")
    if config.strike_selection == "ATM":
        return _nearest_atm(contracts, option_type, reference_price)
    matches = [row for row in contracts if str(row.get("instrument_type")) == option_type]
    if config.strike_selection == "SPECIFIC":
        for row in matches:
            if float(row["strike"]) == config.strike_price:
                return row
        raise ValueError(f"No {option_type} contract available at requested strike {config.strike_price:g}")
    atm = _nearest_atm(matches, option_type, reference_price)
    strikes = sorted({float(row["strike"]) for row in matches})
    # Calls become OTM at higher strikes; puts become OTM at lower strikes.
    step_direction = 1 if option_type == "CE" else -1
    if config.strike_selection == "ITM":
        step_direction *= -1
    selected_index = strikes.index(float(atm["strike"])) + step_direction * config.strike_steps
    if selected_index < 0 or selected_index >= len(strikes):
        raise ValueError(
            f"No {config.strike_selection} {option_type} contract available "
            f"{config.strike_steps} strike step(s) from ATM {float(atm['strike']):g}"
        )
    selected_strike = strikes[selected_index]
    return next(row for row in matches if float(row["strike"]) == selected_strike)


def _selected_compact_option(
    contracts: list[dict[str, Any]],
    option_type: str,
    reference_price: float,
    selection: str,
) -> dict[str, Any]:
    """Resolve an ATM or 1–10 ITM/OTM dashboard selection."""
    normalized = str(selection).strip().upper()
    if normalized == "ATM":
        return _nearest_atm(contracts, option_type, reference_price)
    direction = normalized[-3:]
    try:
        steps = int(normalized[:-3])
    except ValueError:
        raise ValueError("Option selection must be ATM or 1–10 ITM/OTM") from None
    if direction not in {"ITM", "OTM"} or not 1 <= steps <= 10:
        raise ValueError("Option selection must be ATM or 1–10 ITM/OTM")
    matches = [row for row in contracts if str(row.get("instrument_type")) == option_type]
    atm = _nearest_atm(matches, option_type, reference_price)
    strikes = sorted({float(row["strike"]) for row in matches})
    step_direction = 1 if option_type == "CE" else -1
    if direction == "ITM":
        step_direction *= -1
    selected_index = strikes.index(float(atm["strike"])) + step_direction * steps
    if selected_index < 0 or selected_index >= len(strikes):
        raise ValueError(f"No {normalized} {option_type} contract available from ATM {float(atm['strike']):g}")
    selected_strike = strikes[selected_index]
    return next(row for row in matches if float(row["strike"]) == selected_strike)


def _hedge_contract(
    client: ZerodhaOptionChainClient,
    contracts: list[dict[str, Any]],
    option_type: str,
    sold_strike: float,
    target_premium: float,
) -> tuple[dict[str, Any], float]:
    if option_type == "CE":
        candidates = sorted(
            (row for row in contracts if row.get("instrument_type") == "CE" and float(row["strike"]) > sold_strike),
            key=lambda row: float(row["strike"]),
        )[:30]
    else:
        candidates = sorted(
            (row for row in contracts if row.get("instrument_type") == "PE" and float(row["strike"]) < sold_strike),
            key=lambda row: float(row["strike"]),
            reverse=True,
        )[:30]
    if not candidates:
        raise ValueError(f"No OTM {option_type} hedge contracts available")
    keys = [_quote_key(row) for row in candidates]
    quotes = client.get_quotes(keys)
    priced = [
        (row, float((quotes.get(key) or {}).get("last_price")))
        for row, key in zip(candidates, keys)
        if (quotes.get(key) or {}).get("last_price") is not None
    ]
    if not priced:
        raise ValueError(f"No OTM {option_type} hedge quotes available")
    return min(priced, key=lambda item: abs(item[1] - target_premium))


def _stoploss_hedge_pair(
    client: ZerodhaOptionChainClient,
    contracts: list[dict[str, Any]],
    sold_strike: float,
    premium_budget: float,
) -> tuple[tuple[dict[str, Any], float], tuple[dict[str, Any], float]]:
    """Choose the richest OTM call/put pair whose combined premium fits the budget."""
    call_candidates = [
        row for row in contracts
        if str(row.get("instrument_type")) == "CE" and float(row["strike"]) > sold_strike
    ]
    put_candidates = [
        row for row in contracts
        if str(row.get("instrument_type")) == "PE" and float(row["strike"]) < sold_strike
    ]
    if not call_candidates or not put_candidates:
        raise ValueError("No OTM call/put hedge contracts available after futures stop")

    candidates = call_candidates + put_candidates
    keys = [_quote_key(row) for row in candidates]
    quotes = client.get_quotes(keys)
    calls: list[tuple[dict[str, Any], float]] = []
    puts: list[tuple[dict[str, Any], float]] = []
    for row, key in zip(candidates, keys):
        value = (quotes.get(key) or {}).get("last_price")
        if value is None:
            continue
        premium = float(value)
        if not isfinite(premium) or premium < 0:
            continue
        (calls if str(row.get("instrument_type")) == "CE" else puts).append((row, premium))
    if not calls or not puts:
        raise ValueError("No quoted OTM call/put hedge contracts available after futures stop")

    eligible = [
        (call, put)
        for call in calls
        for put in puts
        if call[1] + put[1] <= premium_budget
    ]
    if not eligible:
        raise ValueError(
            f"No OTM call/put hedge pair fits the premium budget {premium_budget:.2f}"
        )

    # Highest combined premium gives the strongest available protection while
    # remaining inside the cap. Prefer nearer strikes when totals are equal.
    return max(
        eligible,
        key=lambda pair: (
            pair[0][1] + pair[1][1],
            -(float(pair[0][0]["strike"]) - sold_strike),
            -(sold_strike - float(pair[1][0]["strike"])),
        ),
    )


def _leg_from_contract(
    role: str,
    contract: dict[str, Any],
    transaction_type: str,
    lots: int,
    product: str,
    quote: float | None = None,
) -> Leg:
    lot_size = max(int(float(contract.get("lot_size") or 1)), 1)
    return Leg(
        role=role,
        symbol=str(contract["tradingsymbol"]),
        exchange=str(contract["exchange"]),
        instrument_token=int(contract["instrument_token"]),
        transaction_type=transaction_type,
        quantity=lots * lot_size,
        lots=lots,
        product=product,
        instrument_type=str(contract.get("instrument_type") or ""),
        strike=float(contract["strike"]) if contract.get("strike") is not None else None,
        entry_quote=quote,
    )


def _order_payload(leg: Leg, *, exit_order: bool = False) -> dict[str, Any]:
    side = leg.transaction_type
    if exit_order:
        side = "SELL" if side == "BUY" else "BUY"
    return {
        "tradingsymbol": leg.symbol,
        "exchange": leg.exchange,
        "transaction_type": side,
        "order_type": "MARKET",
        "quantity": leg.quantity,
        "product": leg.product,
        "validity": "DAY",
        "variety": "regular",
        "tag": f"s50_{leg.role[:10]}",
    }


def _fill_price(manager: OrderManger, order_id: str | None, fallback: float | None) -> float | None:
    if manager.paper_mode or not order_id:
        return fallback
    for _ in range(12):
        history = manager.get_order_history(order_id).get("history") or []
        completed = [row for row in history if str(row.get("status") or "").upper() == "COMPLETE"]
        if completed:
            value = completed[-1].get("average_price")
            return float(value) if value is not None else fallback
        time.sleep(0.25)
    return fallback


def _place_leg(
    manager: OrderManger,
    leg: Leg,
    *,
    place_orders: bool,
    exit_order: bool = False,
) -> dict[str, Any]:
    payload = _order_payload(leg, exit_order=exit_order)
    if not place_orders:
        return {"ok": True, "order_id": None, "payload": payload, "paper_mode": manager.paper_mode}
    result = manager.place_order(payload)
    if not result.get("ok"):
        raise RuntimeError(f"Order rejected for {leg.exchange}:{leg.symbol}")
    return result


def _fno_stop_distance(config: Config, future_entry: float, sold_premium: float) -> float:
    """Return the futures price distance, using the fixed amount when enabled."""
    if config.stop_loss_amount_enabled:
        return config.stop_loss_amount
    if config.stop_loss_percent > 0:
        return future_entry * config.stop_loss_percent / 100.0
    return sold_premium


def _build_fno_position(
    direction: str,
    spot_price: float,
    config: Config,
    client: ZerodhaOptionChainClient,
    feed: SharedMarketDataFeed | ZerodhaWebSocketLTPFeed,
) -> Position:
    future = _future_contract(client, config)
    feed.add_tokens([int(future["instrument_token"])])
    future_price = feed.get_ltp(future["instrument_token"], max_age_seconds=5) or _quote_price(client, future)
    expiry, contracts = _option_contracts(client, config)
    sold_type = "CE" if direction == "BULLISH" else "PE"
    sold = _selected_option(contracts, sold_type, future_price, config)
    sold_premium = _quote_price(client, sold)
    if config.hedge_selection:
        ce_hedge = _selected_compact_option(
            contracts, "CE", future_price, config.hedge_selection,
        )
        pe_hedge = _selected_compact_option(
            contracts, "PE", future_price, config.hedge_selection,
        )
        ce_quote = _quote_price(client, ce_hedge)
        pe_quote = _quote_price(client, pe_hedge)
    else:
        target_hedge_premium = sold_premium * config.hedge_ratio
        ce_hedge, ce_quote = _hedge_contract(
            client, contracts, "CE", float(sold["strike"]), target_hedge_premium,
        )
        pe_hedge, pe_quote = _hedge_contract(
            client, contracts, "PE", float(sold["strike"]), target_hedge_premium,
        )
    core_side = "BUY" if direction == "BULLISH" else "SELL"
    legs = [
        _leg_from_contract("HEDGE_CE", ce_hedge, "BUY", config.lots, config.product, ce_quote),
        _leg_from_contract("HEDGE_PE", pe_hedge, "BUY", config.lots, config.product, pe_quote),
        _leg_from_contract("FUTURE", future, core_side, config.lots, config.product, future_price),
        _leg_from_contract("SOLD_OPTION", sold, "SELL", config.lots, config.product, sold_premium),
    ]
    _log(
        f"{direction} basket selected expiry={expiry} future={future['tradingsymbol']} "
        f"strike_selection={config.strike_selection} sold={sold['tradingsymbol']} premium={sold_premium:.2f} "
        f"hedge_selection={config.hedge_selection or 'PREMIUM'} "
        f"CE-hedge={ce_hedge['tradingsymbol']}@{ce_quote:.2f} "
        f"PE-hedge={pe_hedge['tradingsymbol']}@{pe_quote:.2f}"
    )
    stop_distance = _fno_stop_distance(config, future_price, sold_premium)
    return Position(
        trade_id=f"S50-{config.underlying}-{date.today().isoformat()}-{time.time_ns()}",
        direction=direction,
        opened_at=datetime.now().isoformat(),
        future_entry=future_price,
        sold_premium=sold_premium,
        stop_price=(future_price - stop_distance if direction == "BULLISH" else future_price + stop_distance),
        legs=legs,
    )


def _build_stoploss_additions(
    reference_price: float,
    config: Config,
    client: ZerodhaOptionChainClient,
) -> list[Leg]:
    """Build a current-ATM short pair and premium-budgeted OTM hedges."""
    expiry, contracts = _option_contracts(client, config)
    common_strikes = {
        float(row["strike"])
        for row in contracts
        if str(row.get("instrument_type")) == "CE"
    } & {
        float(row["strike"])
        for row in contracts
        if str(row.get("instrument_type")) == "PE"
    }
    if not common_strikes:
        raise ValueError("No common call/put strike available for the stop-loss ATM pair")
    sold_strike = min(common_strikes, key=lambda strike: abs(strike - reference_price))
    sold_ce = next(
        row for row in contracts
        if str(row.get("instrument_type")) == "CE" and float(row["strike"]) == sold_strike
    )
    sold_pe = next(
        row for row in contracts
        if str(row.get("instrument_type")) == "PE" and float(row["strike"]) == sold_strike
    )
    sold_ce_quote = _quote_price(client, sold_ce)
    sold_pe_quote = _quote_price(client, sold_pe)
    combined_sold_premium = sold_ce_quote + sold_pe_quote
    premium_budget = combined_sold_premium * config.stoploss_hedge_ratio
    (hedge_ce, hedge_ce_quote), (hedge_pe, hedge_pe_quote) = _stoploss_hedge_pair(
        client, contracts, sold_strike, premium_budget,
    )
    additions = [
        _leg_from_contract(
            "STOP_HEDGE_CE", hedge_ce, "BUY", config.lots, config.product, hedge_ce_quote,
        ),
        _leg_from_contract(
            "STOP_HEDGE_PE", hedge_pe, "BUY", config.lots, config.product, hedge_pe_quote,
        ),
        _leg_from_contract("SOLD_CE", sold_ce, "SELL", config.lots, config.product, sold_ce_quote),
        _leg_from_contract("SOLD_PE", sold_pe, "SELL", config.lots, config.product, sold_pe_quote),
    ]
    _log(
        f"STOPLOSS additions selected expiry={expiry} ATM={sold_strike:g} "
        f"sold-CE={sold_ce['tradingsymbol']}@{sold_ce_quote:.2f} "
        f"sold-PE={sold_pe['tradingsymbol']}@{sold_pe_quote:.2f} "
        f"hedge-budget={premium_budget:.2f} "
        f"buy-CE={hedge_ce['tradingsymbol']}@{hedge_ce_quote:.2f} "
        f"buy-PE={hedge_pe['tradingsymbol']}@{hedge_pe_quote:.2f} "
        "while retaining the original sold option and both hedges"
    )
    return additions


def _build_equity_position(
    config: Config,
    client: ZerodhaOptionChainClient,
    price: float,
) -> Position:
    if not config.equity_symbol:
        raise ValueError("SHIV_EQUITY_SYMBOL is required for EQUITY scope")
    matches = [
        row for row in client.get_instrument_master(config.equity_exchange, force_refresh=config.force_refresh)
        if str(row.get("tradingsymbol") or "").upper() == config.equity_symbol
    ]
    if not matches:
        raise ValueError(f"Equity instrument not found: {config.equity_exchange}:{config.equity_symbol}")
    contract = matches[0]
    leg = _leg_from_contract(
        "EQUITY", contract, "BUY", config.lots, config.equity_product, price,
    )
    return Position(
        trade_id=f"S50-{config.underlying}-{date.today().isoformat()}-{time.time_ns()}",
        direction="BULLISH",
        opened_at=datetime.now().isoformat(),
        future_entry=price,
        sold_premium=None,
        stop_price=(
            price * (1.0 - config.stop_loss_percent / 100.0)
            if config.stop_loss_percent > 0 else None
        ),
        legs=[leg],
    )


def _trade_csv_path() -> Path:
    trades_dir = Path(os.getenv("SHIV_TRADES_DIR") or Path(__file__).resolve().parents[3] / "trades")
    return trades_dir / f"shiv_live_{date.today().isoformat()}.csv"


def _position_fully_exited_in_ledger(position: Position) -> bool:
    """Return true only when every saved basket leg has a recorded final EXIT."""
    expected_trade_ids = {
        f"{position.trade_id}-{leg.role}"
        for leg in position.legs
    }
    if not expected_trade_ids:
        return False
    latest_events: dict[str, str] = {}
    trade_dir = _trade_csv_path().parent
    try:
        for path in sorted(trade_dir.glob("shiv_live_*.csv")):
            if path.stat().st_size == 0:
                continue
            with path.open(newline="", encoding="utf-8") as handle:
                for row in csv.DictReader(handle):
                    trade_id = str(row.get("trade_id") or "").strip()
                    if trade_id in expected_trade_ids:
                        latest_events[trade_id] = str(row.get("event") or "").strip().upper()
    except (OSError, csv.Error) as exc:
        _log(f"Could not reconcile saved position with trade ledger: {exc}")
        return False
    return all(latest_events.get(trade_id) == "EXIT" for trade_id in expected_trade_ids)


def _write_trade_rows(
    position: Position,
    config: Config,
    event: str,
    reason: str = "",
    legs: list[Leg] | None = None,
) -> None:
    path = _trade_csv_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    now = datetime.now().isoformat()
    with path.open("a+", newline="", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            handle.seek(0, os.SEEK_END)
            writer = csv.DictWriter(handle, fieldnames=TRADE_COLUMNS, extrasaction="ignore")
            if handle.tell() == 0:
                writer.writeheader()
            for leg in position.legs if legs is None else legs:
                writer.writerow({
                    "logged_at": now,
                    "trade_date": date.today().isoformat(),
                    "event": event,
                    "trade_id": f"{position.trade_id}-{leg.role}",
                    "strategy_key": config.strategy_key,
                    "execution_broker": "zerodha",
                    "underlying": config.underlying,
                    "timeframe": _timeframe_label(config.timeframe_minutes),
                    "side": position.direction,
                    "transaction_type": leg.transaction_type,
                    "option_type": leg.instrument_type,
                    "option_symbol": leg.symbol,
                    "option_exchange": leg.exchange,
                    "strike": leg.strike,
                    "quantity": leg.lots,
                    "product": leg.product,
                    "entry_time": position.opened_at,
                    "entry_price": position.future_entry,
                    "entry_option_ltp": leg.entry_fill,
                    "stoploss": position.stop_price,
                    "exit_time": now if event == "EXIT" else "",
                    "exit_price": leg.exit_fill if event == "EXIT" else "",
                    "exit_option_ltp": leg.exit_fill if event == "EXIT" else "",
                    "exit_reason": reason,
                    "entry_order_id": leg.entry_order_id,
                    "exit_order_id": leg.exit_order_id,
                    "paper_mode": config.paper_mode,
                    "order_payload": json.dumps(_order_payload(leg, exit_order=event == "EXIT")),
                })
            handle.flush()
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _save_state(
    config: Config,
    ema: LiveEMA50,
    *,
    traded_today: bool,
    position: Position | None,
) -> None:
    if config.state_path is None:
        return
    payload = {
        "strategy": "50_EMA_TREND",
        "trade_date": date.today().isoformat(),
        "traded_today": traded_today,
        "daily_ema50": ema.snapshot(),
        "position": asdict(position) if position else None,
        "updated_at": datetime.now().isoformat(),
    }
    try:
        config.state_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = config.state_path.with_suffix(config.state_path.suffix + ".tmp")
        temporary.write_text(json.dumps(payload, default=str), encoding="utf-8")
        temporary.replace(config.state_path)
    except OSError as exc:
        _log(f"State snapshot unavailable: {exc}")


def _load_today_state(config: Config) -> tuple[bool, Position | None]:
    if config.state_path is None or not config.state_path.exists():
        return False, None
    try:
        payload = json.loads(config.state_path.read_text(encoding="utf-8"))
        position_data = payload.get("position")
        position = None
        if isinstance(position_data, dict):
            position = Position(
                **{**position_data, "legs": [Leg(**leg) for leg in position_data.get("legs", [])]}
            )
            if _position_fully_exited_in_ledger(position):
                _log(f"Ignoring fully exited saved position {position.trade_id}")
                position = None
        same_day = payload.get("trade_date") == date.today().isoformat()
        # Never forget a carried position merely because the process starts on
        # a later date. This is especially important for the multi-day equity
        # strategy and for recovering an interrupted F&O basket.
        return bool(payload.get("traded_today")) if same_day else False, position
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
        _log(f"Could not restore strategy state: {exc}")
        return False, None


def _enter_position(
    position: Position,
    manager: OrderManger,
    client: ZerodhaOptionChainClient,
    config: Config,
) -> None:
    accepted: list[Leg] = []
    try:
        for leg in position.legs:
            result = _place_leg(manager, leg, place_orders=config.place_orders)
            leg.entry_order_id = result.get("order_id")
            leg.entry_fill = _fill_price(manager, leg.entry_order_id, leg.entry_quote)
            accepted.append(leg)
            _log(
                f"ENTRY {leg.transaction_type} {leg.exchange}:{leg.symbol} "
                f"qty={leg.quantity} fill={leg.entry_fill} order={leg.entry_order_id or 'disabled'}"
            )
        future_leg = next((leg for leg in position.legs if leg.role == "FUTURE"), None)
        sold_legs = [
            leg for leg in position.legs
            if leg.role in {"SOLD_OPTION", "SOLD_CE", "SOLD_PE"}
        ]
        if future_leg and future_leg.entry_fill is not None:
            position.future_entry = future_leg.entry_fill
        if sold_legs and all(leg.entry_fill is not None for leg in sold_legs):
            position.sold_premium = sum(float(leg.entry_fill) for leg in sold_legs)
        if future_leg and sold_legs and position.sold_premium is not None and position.future_entry is not None:
            stop_distance = _fno_stop_distance(config, position.future_entry, position.sold_premium)
            position.stop_price = (
                position.future_entry - stop_distance
                if position.direction == "BULLISH"
                else position.future_entry + stop_distance
            )
    except Exception:
        for leg in reversed(accepted):
            try:
                _place_leg(manager, leg, place_orders=config.place_orders, exit_order=True)
            except Exception as unwind_error:
                _log(f"EMERGENCY UNWIND FAILED {leg.symbol}: {unwind_error}")
        raise
    _write_trade_rows(position, config, "ENTRY")


def _exit_position(
    position: Position,
    manager: OrderManger,
    client: ZerodhaOptionChainClient,
    config: Config,
    reason: str,
) -> None:
    priority = {
        "SOLD_OPTION": 0, "SOLD_CE": 0, "SOLD_PE": 0,
        "FUTURE": 1, "EQUITY": 1, "HEDGE_CE": 2, "HEDGE_PE": 3,
    }
    for leg in sorted(position.legs, key=lambda item: priority.get(item.role, 9)):
        fallback = None
        try:
            fallback = _quote_price(client, leg)
        except Exception:
            pass
        result = _place_leg(manager, leg, place_orders=config.place_orders, exit_order=True)
        leg.exit_order_id = result.get("order_id")
        leg.exit_fill = _fill_price(manager, leg.exit_order_id, fallback)
        _log(
            f"EXIT {reason} {_order_payload(leg, exit_order=True)['transaction_type']} "
            f"{leg.exchange}:{leg.symbol} qty={leg.quantity} fill={leg.exit_fill}"
        )
    _write_trade_rows(position, config, "EXIT", reason=reason)


def _convert_stopped_fno_position(
    position: Position,
    reference_price: float,
    manager: OrderManger,
    client: ZerodhaOptionChainClient,
    config: Config,
) -> Position:
    """Close only the future and add the protected ATM short pair to retained legs."""
    future_leg = next((leg for leg in position.legs if leg.role == "FUTURE"), None)
    if future_leg is None:
        raise RuntimeError("Directional position has no futures leg")

    fallback = None
    try:
        fallback = _quote_price(client, future_leg)
    except Exception:
        pass
    result = _place_leg(
        manager, future_leg, place_orders=config.place_orders, exit_order=True,
    )
    future_leg.exit_order_id = result.get("order_id")
    future_leg.exit_fill = _fill_price(manager, future_leg.exit_order_id, fallback)
    _log(
        f"EXIT FUTURES_STOP {_order_payload(future_leg, exit_order=True)['transaction_type']} "
        f"{future_leg.exchange}:{future_leg.symbol} qty={future_leg.quantity} "
        f"fill={future_leg.exit_fill}"
    )
    _write_trade_rows(
        position, config, "EXIT", reason="FUTURES_STOP", legs=[future_leg],
    )

    # The original sold option and both original hedges remain open. Removing
    # the closed future before placing additions also ensures a partial failure
    # cannot restore or exit that future a second time.
    position.legs = [leg for leg in position.legs if leg is not future_leg]
    position.future_entry = None
    position.stop_price = None
    position.kind = "STOPLOSS_STRADDLE"

    additions = _build_stoploss_additions(reference_price, config, client)
    accepted: list[Leg] = []
    try:
        for leg in additions:
            result = _place_leg(manager, leg, place_orders=config.place_orders)
            leg.entry_order_id = result.get("order_id")
            leg.entry_fill = _fill_price(manager, leg.entry_order_id, leg.entry_quote)
            accepted.append(leg)
            _log(
                f"ENTRY STOPLOSS_ADD {leg.transaction_type} {leg.exchange}:{leg.symbol} "
                f"qty={leg.quantity} fill={leg.entry_fill} order={leg.entry_order_id or 'disabled'}"
            )
    except Exception:
        for leg in reversed(accepted):
            try:
                _place_leg(manager, leg, place_orders=config.place_orders, exit_order=True)
            except Exception as unwind_error:
                _log(f"EMERGENCY UNWIND FAILED {leg.symbol} error={unwind_error}")
        raise

    position.legs.extend(additions)
    sold_legs = [
        leg for leg in position.legs
        if leg.role in {"SOLD_OPTION", "SOLD_CE", "SOLD_PE"}
    ]
    if sold_legs and all(leg.entry_fill is not None for leg in sold_legs):
        position.sold_premium = sum(float(leg.entry_fill) for leg in sold_legs)
    _write_trade_rows(position, config, "ENTRY", legs=additions)
    call_shorts = sum(
        leg.lots for leg in sold_legs
        if leg.instrument_type == "CE" and leg.transaction_type == "SELL"
    )
    put_shorts = sum(
        leg.lots for leg in sold_legs
        if leg.instrument_type == "PE" and leg.transaction_type == "SELL"
    )
    _log(
        f"Futures stop conversion complete: call shorts={call_shorts} "
        f"put shorts={put_shorts}; original hedges retained; "
        "new OTM hedge pair has no automatic exit"
    )
    return position


def _start_feed(config: Config, callback: Any) -> SharedMarketDataFeed | ZerodhaWebSocketLTPFeed:
    shared_url = str(os.getenv("SHIV_SHARED_FEED_URL") or "").strip()
    if shared_url:
        feed: SharedMarketDataFeed | ZerodhaWebSocketLTPFeed = SharedMarketDataFeed(
            base_url=shared_url,
            auth_token=str(os.getenv("SHIV_SHARED_FEED_TOKEN") or ""),
            broker_id=int(os.getenv("SHIV_MARKET_DATA_BROKER_ID") or 0),
            tokens=[config.spot_token],
            tick_callback=callback,
        )
    else:
        feed = ZerodhaWebSocketLTPFeed(
            tokens=[config.spot_token], feed_mode="ltp", tick_callback=callback,
        )
    feed.start()
    if not feed.wait_connected(timeout=8):
        raise RuntimeError(f"Websocket did not connect: {feed.last_error or 'unknown error'}")
    return feed


def run() -> None:
    configure_process_timezone()
    config = Config.from_env()
    candles = fetch_completed_candles(
        config.spot_token,
        timeframe_minutes=config.timeframe_minutes,
        limit=max(EMA_HISTORY_CANDLES, config.ema_length),
    )
    ema = LiveEMA50(
        candles,
        timeframe_minutes=config.timeframe_minutes,
        length=config.ema_length,
    )
    client = ZerodhaOptionChainClient()
    manager = OrderManger(
        broker="zerodha",
        api_key=str(os.getenv("ZERODHA_API_KEY") or ""),
        access_token=str(os.getenv("ZERODHA_ACCESS_TOKEN") or ""),
        paper_mode=config.paper_mode,
        cooldown_seconds=0,
    )
    traded_today, position = _load_today_state(config)
    equity_close_exit_due = bool(
        position is not None
        and config.scope == "EQUITY"
        and ema.previous_close < ema.previous_ema
    )
    trading_day = date.today()
    signals: queue.Queue[str] = queue.Queue()
    state_lock = threading.Lock()

    def on_tick(tick: dict[str, Any]) -> None:
        if int(tick.get("instrument_token") or -1) != config.spot_token:
            return
        price = tick.get("last_price")
        if price is None:
            return
        _, signal = ema.update(
            float(price),
            tick.get("exchange_timestamp") or tick.get("received_at") or tick.get("_received_at"),
        )
        with state_lock:
            may_enter = not traded_today and position is None
            may_exit_equity = (
                position is not None
                and config.scope == "EQUITY"
                and signal == "CROSS_BELOW"
            )
        if signal and (may_enter or may_exit_equity):
            signals.put(signal)

    feed = _start_feed(config, on_tick)
    _log(
        f"EMA-{config.ema_length} strategy ready scope={config.scope} "
        f"timeframe={_timeframe_label(config.timeframe_minutes)} "
        f"history={ema.history_candles} "
        f"previous_close={ema.previous_close:.2f} previous_ema={ema.previous_ema:.2f} "
        f"mode={'PAPER' if config.paper_mode else 'LIVE'}"
    )
    last_snapshot = 0.0
    try:
        while True:
            now = datetime.now()
            if now.date() != trading_day:
                # The process stays alive across sessions so open positions can
                # continue to be managed. Reset only the daily entry guard.
                trading_day = now.date()
                traded_today = False
                equity_close_exit_due = bool(
                    position is not None
                    and config.scope == "EQUITY"
                    and ema.current_price is not None
                    and ema.current_ema is not None
                    and ema.current_price < ema.current_ema
                )
            spot = feed.get_ltp(config.spot_token, max_age_seconds=5)
            if spot is None:
                time.sleep(config.poll_seconds)
                continue

            if position is not None and equity_close_exit_due:
                _exit_position(position, manager, client, config, "PRIOR_CANDLE_CLOSE_BELOW_EMA")
                position = None
                equity_close_exit_due = False
                traded_today = True

            if (
                position is not None
                and config.scope == "EQUITY"
                and position.stop_price is not None
                and spot <= position.stop_price
            ):
                _exit_position(position, manager, client, config, "EQUITY_PERCENT_STOP")
                position = None
                equity_close_exit_due = False
                traded_today = True

            if position is not None and config.scope == "FNO" and position.kind == "DIRECTIONAL":
                future_leg = next(
                    (leg for leg in position.legs if leg.role == "FUTURE"), None,
                )
                if future_leg is None:
                    _log("Directional position has no futures leg; automatic stop monitoring skipped")
                    position.kind = "STOPLOSS_STRADDLE"
                    continue
                feed.add_tokens([future_leg.instrument_token])
                future_price = feed.get_ltp(future_leg.instrument_token, max_age_seconds=5)
                if future_price is not None and position.stop_price is not None:
                    stopped = (
                        position.direction == "BULLISH" and future_price <= position.stop_price
                    ) or (
                        position.direction == "BEARISH" and future_price >= position.stop_price
                    )
                    if stopped:
                        try:
                            position = _convert_stopped_fno_position(
                                position, future_price, manager, client, config,
                            )
                        except Exception as exc:
                            _log(f"FUTURES STOP CONVERSION INCOMPLETE error={exc}")

            try:
                signal = signals.get_nowait()
            except queue.Empty:
                signal = None
            if signal == "CROSS_BELOW" and position is not None and config.scope == "EQUITY":
                _exit_position(position, manager, client, config, "PRICE_CROSS_BELOW_EMA")
                position = None
                equity_close_exit_due = False
                traded_today = True
                signal = None
            if (
                signal is not None
                and now.time() < config.entry_cutoff
                and not traded_today
                and position is None
            ):
                if config.scope == "EQUITY" and signal != "CROSS_ABOVE":
                    signal = None
                if signal is not None:
                    direction = "BULLISH" if signal == "CROSS_ABOVE" else "BEARISH"
                    try:
                        if config.scope == "FNO":
                            candidate = _build_fno_position(direction, spot, config, client, feed)
                        else:
                            candidate = _build_equity_position(config, client, spot)
                        _enter_position(candidate, manager, client, config)
                        position = candidate
                        traded_today = True
                        _log(
                            f"{signal} accepted spot={spot:.2f} live_ema={ema.snapshot()['current_ema']:.2f} "
                            f"stop={position.stop_price}"
                        )
                    except Exception as exc:
                        traded_today = True
                        _log(f"ORDER NOT PLACED signal={signal} error={exc}")

            if time.monotonic() - last_snapshot >= 1.0:
                _save_state(config, ema, traded_today=traded_today, position=position)
                last_snapshot = time.monotonic()
            time.sleep(config.poll_seconds)
    finally:
        feed.stop()


def main() -> None:
    run()


if __name__ == "__main__":
    main()
