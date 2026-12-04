from __future__ import annotations

import os
from collections.abc import Iterable, Sequence
from datetime import date, datetime
from typing import Any

try:
    from broker.zerodha.historicaldata import merge_latest_candles
    from broker.zerodha.option_chain import ZerodhaOptionChainClient
except ModuleNotFoundError:
    # Support running from this repository's current flat application layout.
    from historicaldata import merge_latest_candles
    from option_chain import ZerodhaOptionChainClient


DEFAULT_EMA_LENGTH       = 20
DEFAULT_EMA_CANDLE_LIMIT = 200


def _parse_timestamp(value: Any) -> Any:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return value
    return value


def _extract_candle_fields(candle: Any) -> tuple[Any, float, float, float, float, float]:
    if isinstance(candle, dict):
        timestamp  = _parse_timestamp(candle.get("timestamp"))
        open_price = float(candle["open"])
        high       = float(candle["high"])
        low        = float(candle["low"])
        close      = float(candle["close"])
        volume     = float(candle["volume"])
        return timestamp, open_price, high, low, close, volume

    if isinstance(candle, Sequence) and len(candle) >= 6:
        timestamp  = _parse_timestamp(candle[0])
        open_price = float(candle[1])
        high       = float(candle[2])
        low        = float(candle[3])
        close      = float(candle[4])
        volume     = float(candle[5])
        return timestamp, open_price, high, low, close, volume

    raise ValueError(
        "Each candle must be a dict with timestamp/open/high/low/close/volume "
        "or a Zerodha candle list like [timestamp, open, high, low, close, volume]."
    )


def calculate_ema(
    candles: Iterable[Any],
    length: int = DEFAULT_EMA_LENGTH,
) -> list[dict[str, Any]]:
    k    = 2.0 / (length + 1)
    ema  = None
    rows: list[dict[str, Any]] = []

    for candle in candles:
        timestamp, open_price, high, low, close, volume = _extract_candle_fields(candle)
        ema = close if ema is None else close * k + ema * (1 - k)
        rows.append({
            "timestamp":   timestamp,
            "open":        open_price,
            "high":        high,
            "low":         low,
            "close":       close,
            "volume":      volume,
            "ema":         ema,
            "ema_bullish": close > ema,
            "ema_bearish": close < ema,
        })

    return rows


def latest_ema(
    candles: Iterable[Any],
    length: int = DEFAULT_EMA_LENGTH,
) -> float | None:
    rows = calculate_ema(candles, length=length)
    return rows[-1]["ema"] if rows else None


def resolve_option_instrument(
    underlying: str,
    strike: float,
    option_type: str,
    expiry: str | None = None,
    exchange: str | None = None,
    force_refresh: bool = False,
) -> dict[str, Any]:
    client                 = ZerodhaOptionChainClient()
    normalized_underlying  = underlying.strip().upper()
    normalized_option_type = option_type.strip().upper()
    normalized_exchange    = (exchange or "").strip().upper() or (
        "BFO" if normalized_underlying in {"SENSEX", "BANKEX"} else "NFO"
    )

    if normalized_option_type not in {"CE", "PE"}:
        raise ValueError("option_type must be CE or PE.")

    selected_expiry = expiry.strip().upper() if expiry else client.get_current_or_next_expiry(
        underlying=normalized_underlying,
        exchange=normalized_exchange,
        force_refresh=force_refresh,
    )
    all_contracts      = client.get_option_contracts(
        underlying=normalized_underlying, exchange=normalized_exchange, force_refresh=force_refresh,
    )
    available_expiries = sorted({str(c.get("expiry")) for c in all_contracts if c.get("expiry")})
    contracts          = client.get_option_contracts(
        underlying=normalized_underlying, exchange=normalized_exchange,
        expiry=selected_expiry, force_refresh=force_refresh,
    )

    if not contracts:
        raise ValueError(
            f"No Zerodha option contracts found for {normalized_underlying} expiry {selected_expiry}. "
            f"Available expiries: {', '.join(available_expiries[:10])}"
            f"{' ...' if len(available_expiries) > 10 else ''}"
        )

    for contract in contracts:
        if (
            str(contract.get("instrument_type") or "").upper() == normalized_option_type
            and float(contract.get("strike") or 0) == float(strike)
        ):
            return contract

    matching = [c for c in contracts if str(c.get("instrument_type") or "").upper() == normalized_option_type]
    available_strikes = sorted({float(c.get("strike")) for c in matching if c.get("strike") not in (None, "")})
    nearby      = sorted(available_strikes, key=lambda v: abs(v - float(strike)))[:10]
    nearby_text = ", ".join(str(int(v)) if float(v).is_integer() else str(v) for v in nearby)

    raise ValueError(
        f"No Zerodha option instrument found for {normalized_underlying} {selected_expiry} "
        f"{int(strike) if float(strike).is_integer() else strike} {normalized_option_type}. "
        f"Nearby available strikes: {nearby_text or 'none'}."
    )


def fetch_option_ema(
    underlying: str,
    strike: float,
    option_type: str,
    expiry: str | None = None,
    exchange: str | None = None,
    limit: int = DEFAULT_EMA_CANDLE_LIMIT,
    length: int = DEFAULT_EMA_LENGTH,
    force_refresh: bool = False,
) -> dict[str, Any]:
    instrument       = resolve_option_instrument(
        underlying=underlying, strike=strike, option_type=option_type,
        expiry=expiry, exchange=exchange, force_refresh=force_refresh,
    )
    candles          = merge_latest_candles(limit=limit, instrument_token_override=instrument.get("instrument_token"))
    rows             = calculate_ema(candles, length=length)
    return {
        "instrument": instrument,
        "candles":    candles,
        "rows":       rows,
        "latest_ema": rows[-1]["ema"] if rows else None,
    }


def fetch_latest_ema(
    limit: int  = DEFAULT_EMA_CANDLE_LIMIT,
    length: int = DEFAULT_EMA_LENGTH,
) -> float | None:
    underlying    = (os.getenv("ZERODHA_UNDERLYING")   or "").strip().upper()
    strike        = (os.getenv("ZERODHA_STRIKE")        or "").strip()
    option_type   = (os.getenv("ZERODHA_OPTION_TYPE")   or "").strip().upper()
    expiry        = (os.getenv("ZERODHA_EXPIRY")        or "").strip().upper() or None
    exchange      = (os.getenv("ZERODHA_EXCHANGE")      or "").strip().upper() or None
    force_refresh = (os.getenv("ZERODHA_FORCE_REFRESH") or "").strip().lower() in {"1", "true", "yes", "y"}

    if underlying and strike and option_type:
        return fetch_option_ema(
            underlying=underlying, strike=float(strike), option_type=option_type,
            expiry=expiry, exchange=exchange, limit=limit, length=length,
            force_refresh=force_refresh,
        )["latest_ema"]

    return latest_ema(merge_latest_candles(limit=limit), length=length)


if __name__ == "__main__":
    underlying    = (os.getenv("ZERODHA_UNDERLYING")   or "").strip().upper()
    strike        = (os.getenv("ZERODHA_STRIKE")        or "").strip()
    option_type   = (os.getenv("ZERODHA_OPTION_TYPE")   or "").strip().upper()
    expiry        = (os.getenv("ZERODHA_EXPIRY")        or "").strip().upper() or None
    exchange      = (os.getenv("ZERODHA_EXCHANGE")      or "").strip().upper() or None
    force_refresh = (os.getenv("ZERODHA_FORCE_REFRESH") or "").strip().lower() in {"1", "true", "yes", "y"}
    limit         = int((os.getenv("ZERODHA_EMA_LIMIT")  or str(DEFAULT_EMA_CANDLE_LIMIT)).strip())
    length        = int((os.getenv("ZERODHA_EMA_LENGTH") or str(DEFAULT_EMA_LENGTH)).strip())

    if underlying and strike and option_type:
        result = fetch_option_ema(
            underlying=underlying, strike=float(strike), option_type=option_type,
            expiry=expiry, exchange=exchange, limit=limit, length=length,
            force_refresh=force_refresh,
        )
        instrument = result["instrument"]
        rows       = result["rows"]
        print(
            "Resolved option instrument:",
            instrument.get("exchange"),
            instrument.get("tradingsymbol"),
            f"token={instrument.get('instrument_token')}",
        )
    else:
        rows = calculate_ema(merge_latest_candles(limit=limit), length=length)

    for row in rows:
        print(
            f"{row['timestamp']} "
            f"open={row['open']:.2f} high={row['high']:.2f} "
            f"low={row['low']:.2f} close={row['close']:.2f} "
            f"ema={row['ema']:.2f} bullish={row['ema_bullish']}"
        )

    print(f"Latest EMA({length}):", rows[-1]["ema"] if rows else None)
