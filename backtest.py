"""Historical simulator for the Shiv EMA crossover strategy.

The live F&O strategy trades a futures/options basket whose historical quotes are
not available from the spot candle request.  F&O results produced here are
therefore explicitly a directional *underlying-price proxy*.  Equity results
model the live long-only entry/exit rules directly.  Brokerage, taxes, spread,
slippage, and option premium P&L are intentionally excluded.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
from math import isfinite
from typing import Any, Iterable


SUPPORTED_TIMEFRAMES = {1, 2, 3, 5, 10, 15, 30, 45, 60, 1440}
NATIVE_INTERVALS = {
    1: "minute",
    3: "3minute",
    5: "5minute",
    10: "10minute",
    15: "15minute",
    30: "30minute",
    60: "60minute",
    1440: "day",
}


@dataclass(frozen=True)
class Candle:
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


@dataclass(frozen=True)
class BacktestTrade:
    entry_time: str
    exit_time: str
    direction: str
    entry_price: float
    exit_price: float
    stop_price: float
    exit_reason: str
    points: float
    pnl: float
    bars_held: int


def _timestamp(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, time())
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def normalize_candles(rows: Iterable[Any]) -> list[Candle]:
    """Normalize Kite dictionaries or OHLCV sequences and remove duplicates."""
    candles: dict[datetime, Candle] = {}
    for row in rows:
        if isinstance(row, dict):
            candle = Candle(
                _timestamp(row.get("date") or row.get("timestamp")),
                float(row["open"]), float(row["high"]), float(row["low"]),
                float(row["close"]), float(row.get("volume") or 0),
            )
        else:
            candle = Candle(
                _timestamp(row[0]), float(row[1]), float(row[2]),
                float(row[3]), float(row[4]), float(row[5] if len(row) > 5 else 0),
            )
        if all(isfinite(value) for value in (candle.open, candle.high, candle.low, candle.close)):
            candles[candle.timestamp] = candle
    return sorted(candles.values(), key=lambda item: item.timestamp)


def _aggregate(candles: list[Candle], timeframe: int) -> list[Candle]:
    if timeframe in NATIVE_INTERVALS or timeframe == 1:
        return candles
    buckets: dict[datetime, Candle] = {}
    for candle in candles:
        session_open = candle.timestamp.replace(hour=9, minute=15, second=0, microsecond=0)
        elapsed = int((candle.timestamp - session_open).total_seconds() // 60)
        if elapsed < 0:
            continue
        bucket = session_open + timedelta(minutes=(elapsed // timeframe) * timeframe)
        previous = buckets.get(bucket)
        buckets[bucket] = Candle(
            bucket,
            previous.open if previous else candle.open,
            max(previous.high, candle.high) if previous else candle.high,
            min(previous.low, candle.low) if previous else candle.low,
            candle.close,
            (previous.volume if previous else 0) + candle.volume,
        )
    return list(buckets.values())


def fetch_historical_candles(
    kite: Any,
    instrument_token: int,
    start: date,
    end: date,
    timeframe: int,
    *,
    warmup_candles: int = 500,
) -> list[Candle]:
    """Fetch chunked Zerodha history, including enough data to seed the EMA."""
    if timeframe not in SUPPORTED_TIMEFRAMES:
        raise ValueError(f"Unsupported timeframe: {timeframe}")
    if start > end:
        raise ValueError("Start date must not be after end date")
    fetch_interval = NATIVE_INTERVALS.get(timeframe, "minute")
    calendar_warmup = max(14, int(warmup_candles * max(timeframe, 1) / 375 * 2) + 7)
    if timeframe == 1440:
        calendar_warmup = max(warmup_candles * 2, 365)
    cursor = datetime.combine(start - timedelta(days=calendar_warmup), time(9, 15))
    finish = datetime.combine(end, time(15, 30))
    chunk_days = 55 if fetch_interval != "day" else 1500
    rows: list[Any] = []
    while cursor <= finish:
        chunk_end = min(cursor + timedelta(days=chunk_days), finish)
        rows.extend(kite.historical_data(instrument_token, cursor, chunk_end, fetch_interval))
        cursor = chunk_end + timedelta(seconds=1)
    return _aggregate(normalize_candles(rows), timeframe)


def run_backtest(
    candles: Iterable[Any],
    *,
    start_date: date,
    end_date: date,
    scope: str = "FNO",
    ema_length: int = 50,
    stop_loss_percent: float = 2.0,
    quantity: int = 1,
    start_time: time = time(9, 15),
    entry_cutoff: time = time(15, 0),
) -> dict[str, Any]:
    """Simulate completed-candle EMA crosses with conservative stop fills."""
    scope = str(scope).upper()
    if scope not in {"FNO", "EQUITY"}:
        raise ValueError("scope must be FNO or EQUITY")
    if not 2 <= int(ema_length) <= 500:
        raise ValueError("EMA length must be between 2 and 500")
    if not 0 < float(stop_loss_percent) <= 100:
        raise ValueError("Stop-loss percent must be greater than 0 and at most 100")
    if int(quantity) <= 0:
        raise ValueError("Quantity must be positive")

    series = normalize_candles(candles)
    multiplier = 2.0 / (int(ema_length) + 1)
    ema: float | None = None
    previous_relation: float | None = None
    position: dict[str, Any] | None = None
    traded_dates: set[date] = set()
    trades: list[BacktestTrade] = []
    bars_in_range = 0
    observed_candles = 0

    def close_position(candle: Candle, price: float, reason: str) -> None:
        nonlocal position
        assert position is not None
        sign = 1 if position["direction"] == "LONG" else -1
        points = (price - position["entry_price"]) * sign
        trades.append(BacktestTrade(
            entry_time=position["entry_time"].isoformat(),
            exit_time=candle.timestamp.isoformat(),
            direction=position["direction"],
            entry_price=round(position["entry_price"], 4),
            exit_price=round(price, 4),
            stop_price=round(position["stop_price"], 4),
            exit_reason=reason,
            points=round(points, 4),
            pnl=round(points * int(quantity), 2),
            bars_held=position["bars_held"],
        ))
        position = None

    for candle in series:
        observed_candles += 1
        ema = candle.close if ema is None else candle.close * multiplier + ema * (1 - multiplier)
        relation = candle.close - ema
        day_in_range = start_date <= candle.timestamp.date() <= end_date
        warmed_up = observed_candles >= int(ema_length)
        signal = None
        if previous_relation is not None:
            if previous_relation <= 0 < relation:
                signal = "CROSS_ABOVE"
            elif previous_relation >= 0 > relation:
                signal = "CROSS_BELOW"

        if day_in_range:
            bars_in_range += 1
            if position is not None:
                position["bars_held"] += 1
                stop_hit = (
                    position["direction"] == "LONG" and candle.low <= position["stop_price"]
                ) or (
                    position["direction"] == "SHORT" and candle.high >= position["stop_price"]
                )
                if stop_hit:
                    close_position(candle, position["stop_price"], "STOP_LOSS")
                elif (position["direction"] == "LONG" and signal == "CROSS_BELOW") or (
                    position["direction"] == "SHORT" and signal == "CROSS_ABOVE"
                ):
                    close_position(candle, candle.close, "EMA_CROSS")

            candle_time = candle.timestamp.time().replace(tzinfo=None)
            # Zerodha daily candles are stamped at midnight even though the
            # signal represents that session. Keep daily backtests usable with
            # the configured session gate.
            if candle_time == time():
                candle_time = start_time
            can_enter = (
                position is None
                and warmed_up
                and candle.timestamp.date() not in traded_dates
                and start_time <= candle_time < entry_cutoff
            )
            direction = "LONG" if signal == "CROSS_ABOVE" else (
                "SHORT" if signal == "CROSS_BELOW" and scope == "FNO" else None
            )
            if can_enter and direction:
                stop_factor = 1 - stop_loss_percent / 100 if direction == "LONG" else 1 + stop_loss_percent / 100
                position = {
                    "direction": direction,
                    "entry_time": candle.timestamp,
                    "entry_price": candle.close,
                    "stop_price": candle.close * stop_factor,
                    "bars_held": 0,
                }
                traded_dates.add(candle.timestamp.date())
        previous_relation = relation

    in_range = [item for item in series if start_date <= item.timestamp.date() <= end_date]
    if position is not None and in_range:
        close_position(in_range[-1], in_range[-1].close, "END_OF_TEST")

    total_pnl = round(sum(item.pnl for item in trades), 2)
    total_points = round(sum(item.points for item in trades), 4)
    wins = sum(item.pnl > 0 for item in trades)
    losses = sum(item.pnl < 0 for item in trades)
    gross_profit = sum(max(item.pnl, 0) for item in trades)
    gross_loss = abs(sum(min(item.pnl, 0) for item in trades))
    equity = peak = max_drawdown = 0.0
    for item in trades:
        equity += item.pnl
        peak = max(peak, equity)
        max_drawdown = max(max_drawdown, peak - equity)
    note = (
        "Directional underlying-price proxy; option/futures basket premium P&L is not included."
        if scope == "FNO" else
        "Equity close-price simulation; brokerage, taxes, spread and slippage are not included."
    )
    return {
        "summary": {
            "trades": len(trades), "wins": wins, "losses": losses,
            "winRate": round(wins / len(trades) * 100, 2) if trades else 0.0,
            "netPoints": total_points, "netPnl": total_pnl,
            "maxDrawdown": round(max_drawdown, 2),
            "profitFactor": round(gross_profit / gross_loss, 2) if gross_loss else None,
            "candles": bars_in_range,
        },
        "trades": [asdict(item) for item in trades],
        "note": note,
    }
