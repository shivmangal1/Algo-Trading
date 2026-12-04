from __future__ import annotations

import os
from datetime import date, datetime, time, timedelta
from typing import Any

import historicaldata


DEFAULT_PIVOT_LOOKBACK_DAYS = 100
INDEX_INSTRUMENT_TOKENS = {
    "NIFTY": "256265",
    "NIFTY50": "256265",
    "NIFTY 50": "256265",
}


def _parse_timestamp(value: Any) -> Any:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return value
    return value


def _extract_candle(candle: Any) -> dict[str, Any]:
    """
    Convert a Zerodha candle to a dict.

    Zerodha candle format:
        [timestamp, open, high, low, close, volume]
    """
    if isinstance(candle, dict):
        return {
            "timestamp": _parse_timestamp(candle.get("timestamp")),
            "open": float(candle["open"]),
            "high": float(candle["high"]),
            "low": float(candle["low"]),
            "close": float(candle["close"]),
            "volume": float(candle.get("volume", 0)),
        }

    if isinstance(candle, (list, tuple)) and len(candle) >= 6:
        return {
            "timestamp": _parse_timestamp(candle[0]),
            "open": float(candle[1]),
            "high": float(candle[2]),
            "low": float(candle[3]),
            "close": float(candle[4]),
            "volume": float(candle[5]),
        }

    raise ValueError("Candle must be dict or [timestamp, open, high, low, close, volume].")


def _clean_env_value(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = value.split("#", 1)[0].strip()
    return cleaned or None


def resolve_index_instrument_token(
    underlying: str | None = None,
    instrument_token: str | int | None = None,
) -> str | int | None:
    cleaned_token = _clean_env_value(str(instrument_token)) if instrument_token is not None else None
    if cleaned_token:
        return cleaned_token

    normalized_underlying = (underlying or "").strip().upper()
    return INDEX_INSTRUMENT_TOKENS.get(normalized_underlying)


def traditional_pivots(high: float, low: float, close: float) -> dict[str, float]:
    """
    Calculate Traditional Daily Pivot levels from previous day's H/L/C.

    Returns PP, 4 resistance levels (R1-R4), and 4 support levels (S1-S4).
    """
    high = float(high)
    low = float(low)
    close = float(close)

    pp = (high + low + close) / 3
    price_range = high - low

    r1 = (2 * pp) - low
    r2 = pp + price_range
    r3 = high + 2 * (pp - low)
    # TradingView/Kite "Traditional" fourth levels. These deliberately differ
    # from the Classic formula and from variants that extend R3/S3 by an inner
    # pivot gap.
    r4 = (3 * pp) + (high - 3 * low)
    r5 = (4 * pp) + (high - 4 * low)

    s1 = (2 * pp) - high
    s2 = pp - price_range
    s3 = low - 2 * (high - pp)
    s4 = (3 * pp) - (3 * high - low)
    s5 = (4 * pp) - (4 * high -low)

    return {
        "PP": round(pp, 2),
        "R1": round(r1, 2),
        "R2": round(r2, 2),
        "R3": round(r3, 2),
        "R4": round(r4, 2),
        "R5": round(r5, 2),
        "S1": round(s1, 2),
        "S2": round(s2, 2),
        "S3": round(s3, 2),
        "S4": round(s4, 2),
        "S5": round(s5, 2),
    }


def get_completed_day_candles(candles: list[Any], current_day: date | None = None) -> list[dict[str, Any]]:
    """Return daily candles before current_day, newest first."""
    normalized = [_extract_candle(candle) for candle in candles]
    dated = [row for row in normalized if isinstance(row["timestamp"], datetime)]
    if not dated:
        return normalized

    selected_day = current_day or date.today()
    completed = [row for row in dated if row["timestamp"].date() < selected_day]
    return sorted(completed, key=lambda row: row["timestamp"], reverse=True)


def calculate_daily_pivots(
    candles: list[Any],
    current_day: date | None = None,
) -> dict[str, Any]:
    """
    Calculate fixed intraday pivot levels from the previous completed daily candle.
    """
    day_candles = get_completed_day_candles(candles, current_day=current_day)
    if not day_candles:
        raise ValueError("At least one completed previous daily candle is required.")

    previous_day = day_candles[0]
    levels = traditional_pivots(
        high=previous_day["high"],
        low=previous_day["low"],
        close=previous_day["close"],
    )

    return {
        "current_day": current_day or date.today(),
        "base_day": previous_day["timestamp"].date() if isinstance(previous_day["timestamp"], datetime) else None,
        "previous_day": previous_day,
        "levels": levels,
        "pivot_point": levels["PP"],
        "resistance": {
            "R1": levels["R1"],
            "R2": levels["R2"],
            "R3": levels["R3"],
            "R4": levels["R4"],
            "R5": levels["R5"],
        },
        "support": {
            "S1": levels["S1"],
            "S2": levels["S2"],
            "S3": levels["S3"],
            "S4": levels["S4"],
            "S5": levels["S5"],
        },
    }


def fetch_daily_candles(
    lookback_days: int = DEFAULT_PIVOT_LOOKBACK_DAYS,
    instrument_token: str | int | None = None,
) -> list[Any]:
    old_time_unit = historicaldata.time_unit
    old_time_frame = historicaldata.time_frame
    try:
        historicaldata.time_unit = "day"
        historicaldata.time_frame = "1"
        start_dt = datetime.combine(date.today() - timedelta(days=lookback_days), time(9, 15))
        end_dt = datetime.combine(date.today(), time(15, 30))
        return historicaldata.fetch_candles_range(
            start_dt,
            end_dt,
            instrument_token_override=instrument_token,
        )
    finally:
        historicaldata.time_unit = old_time_unit
        historicaldata.time_frame = old_time_frame


def fetch_daily_pivots(
    lookback_days: int = DEFAULT_PIVOT_LOOKBACK_DAYS,
    instrument_token: str | int | None = None,
    underlying: str | None = None,
) -> dict[str, Any]:
    resolved_token = resolve_index_instrument_token(
        underlying=underlying,
        instrument_token=instrument_token,
    )
    candles = fetch_daily_candles(lookback_days=lookback_days, instrument_token=resolved_token)
    result = calculate_daily_pivots(candles)
    result["candles"] = candles
    result["instrument_token"] = resolved_token
    result["lookback_days_used"] = lookback_days
    return result


def _print_levels(result: dict[str, Any]) -> None:
    previous_day = result["previous_day"]

    print("Traditional Daily Pivot Levels")
    print(f"Current day        : {result['current_day']}")
    print(f"Instrument token   : {result['instrument_token']}")
    print(f"Previous/base day  : {result['base_day']}")
    print(f"Previous high      : {previous_day['high']:.2f}")
    print(f"Previous low       : {previous_day['low']:.2f}")
    print(f"Previous close     : {previous_day['close']:.2f}")
    print()
    print(f"Pivot Point (PP)   : {result['pivot_point']:.2f}")
    print()
    print("Resistance")
    for name, value in result["resistance"].items():
        print(f"{name:<2}: {value:.2f}")
    print()
    print("Support")
    for name, value in result["support"].items():
        print(f"{name:<2}: {value:.2f}")


if __name__ == "__main__":
    lookback_days = int((os.getenv("PIVOT_LOOKBACK_DAYS") or str(DEFAULT_PIVOT_LOOKBACK_DAYS)).strip())
    underlying = (os.getenv("ZERODHA_UNDERLYING") or "NIFTY").strip().upper()
    instrument_token = _clean_env_value(os.getenv("ZERODHA_INSTRUMENT_TOKEN"))

    pivot_result = fetch_daily_pivots(
        lookback_days=lookback_days,
        instrument_token=instrument_token,
        underlying=underlying,
    )
    _print_levels(pivot_result)
