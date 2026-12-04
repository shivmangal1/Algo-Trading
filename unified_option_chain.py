"""Small Black-Scholes helpers used by the Zerodha option-chain adapter."""

from __future__ import annotations

import math
from datetime import datetime
from statistics import NormalDist
from typing import Any


NORMAL = NormalDist()


def _number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _years_to_expiry(expiry: str) -> float:
    for fmt in ("%d%b%Y", "%Y-%m-%d"):
        try:
            expiry_date = datetime.strptime(str(expiry).upper(), fmt).replace(hour=15, minute=30)
            return max((expiry_date - datetime.now()).total_seconds() / 31_536_000, 1 / 31_536_000)
        except ValueError:
            continue
    return 1 / 365


def _price(spot: float, strike: float, years: float, volatility: float, option_type: str) -> float:
    rate = 0.065
    root_t = math.sqrt(years)
    d1 = (math.log(spot / strike) + (rate + volatility * volatility / 2) * years) / (volatility * root_t)
    d2 = d1 - volatility * root_t
    discount = math.exp(-rate * years)
    if option_type == "CE":
        return spot * NORMAL.cdf(d1) - strike * discount * NORMAL.cdf(d2)
    return strike * discount * NORMAL.cdf(-d2) - spot * NORMAL.cdf(-d1)


def _implied_volatility(
    premium: float,
    spot: float,
    strike: float,
    years: float,
    option_type: str,
) -> float | None:
    intrinsic = max(spot - strike, 0) if option_type == "CE" else max(strike - spot, 0)
    if premium <= intrinsic or premium <= 0:
        return None
    low, high = 0.01, 5.0
    for _ in range(60):
        mid = (low + high) / 2
        if _price(spot, strike, years, mid, option_type) > premium:
            high = mid
        else:
            low = mid
    return (low + high) / 2


def enrich_leg_with_calculated_greeks(
    leg: dict[str, Any],
    *,
    underlying_ltp: float | None,
    strike: float,
    expiry: str,
    option_type: str,
) -> dict[str, Any]:
    spot = _number(underlying_ltp)
    premium = _number(leg.get("ltp"))
    strike_value = _number(strike)
    if not spot or not strike_value or premium is None:
        return leg

    years = _years_to_expiry(expiry)
    volatility = _number(leg.get("iv"))
    if not volatility:
        volatility = _implied_volatility(premium, spot, strike_value, years, option_type)
    if not volatility:
        return leg

    rate = 0.065
    root_t = math.sqrt(years)
    d1 = (math.log(spot / strike_value) + (rate + volatility * volatility / 2) * years) / (
        volatility * root_t
    )
    d2 = d1 - volatility * root_t
    density = NORMAL.pdf(d1)
    discount = math.exp(-rate * years)
    delta = NORMAL.cdf(d1) if option_type == "CE" else NORMAL.cdf(d1) - 1
    gamma = density / (spot * volatility * root_t)
    vega = spot * density * root_t / 100
    common_theta = -(spot * density * volatility) / (2 * root_t)
    if option_type == "CE":
        theta = (common_theta - rate * strike_value * discount * NORMAL.cdf(d2)) / 365
    else:
        theta = (common_theta + rate * strike_value * discount * NORMAL.cdf(-d2)) / 365

    leg.update(
        {
            "iv": round(volatility * 100, 4),
            "delta": round(delta, 6),
            "gamma": round(gamma, 8),
            "theta": round(theta, 6),
            "vega": round(vega, 6),
        }
    )
    return leg


def backfill_missing_greeks(
    strikes: dict[str, Any],
    *,
    underlying_ltp: float | None,
    expiry: str,
) -> dict[str, Any]:
    for strike_label, pair in strikes.items():
        strike = _number(strike_label)
        if strike is None or not isinstance(pair, dict):
            continue
        for leg_key in ("ce", "pe"):
            leg = pair.get(leg_key)
            if isinstance(leg, dict) and any(leg.get(name) is None for name in ("delta", "gamma", "theta", "vega")):
                enrich_leg_with_calculated_greeks(
                    leg,
                    underlying_ltp=underlying_ltp,
                    strike=strike,
                    expiry=expiry,
                    option_type=leg_key.upper(),
                )
    return strikes
