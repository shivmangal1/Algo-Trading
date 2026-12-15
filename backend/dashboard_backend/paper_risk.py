"""Whole-account NIFTY risk of the paper bots: what every open NIFTY option and future, across all bots together,
gains or loses if NIFTY gaps by a few percent.

Each option is repriced with Black-76 at its own implied volatility (from its last price), NIFTY moved by the
gap, the time to expiry unchanged: an overnight gap. A future moves point for point with NIFTY. The index level is
used as the forward, which is close enough for a few weeks to expiry; stocks are left out.
"""

from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import NormalDist

SCENARIOS = (-3.0, -2.0, -1.0, -0.5, 0.5, 1.0, 2.0, 3.0)     # % gap in NIFTY
IST = timezone(timedelta(hours=5, minutes=30))
RATE = 0.065
NORMAL = NormalDist()


def years_to(expiry: str, now: datetime) -> float:
    close = datetime.fromisoformat(expiry[:10]).replace(hour=15, minute=30, tzinfo=IST)
    return max((close - now).total_seconds(), 3600.0) / 31_536_000


def price(forward: float, strike: float, years: float, vol: float, kind: str) -> float:
    spread = vol * math.sqrt(years)
    d1 = math.log(forward / strike) / spread + spread / 2
    d2 = d1 - spread
    sign = 1 if kind == "CE" else -1
    return math.exp(-RATE * years) * sign * (forward * NORMAL.cdf(sign * d1) - strike * NORMAL.cdf(sign * d2))


def implied_vol(value: float, forward: float, strike: float, years: float, kind: str) -> float | None:
    low, high = 0.01, 3.0
    if not price(forward, strike, years, low, kind) < value < price(forward, strike, years, high, kind):
        return None
    for _ in range(60):
        mid = (low + high) / 2
        low, high = (low, mid) if price(forward, strike, years, mid, kind) > value else (mid, high)
    return (low + high) / 2


def leg_move(leg: dict, spot: float, gap_pct: float, now: datetime, fallback_vol: float = 0.13) -> tuple[float, bool]:
    """(rupees the leg gains if NIFTY gaps by gap_pct, whether its own volatility could be read)."""
    qty, side, last = float(leg["qty"]), int(leg["side"]), float(leg.get("last") or leg.get("entry") or 0.0)
    moved = spot * (1 + gap_pct / 100)
    if leg["kind"] == "FUT":
        return side * qty * (moved - spot), True
    strike, years = float(leg["strike"]), years_to(leg["expiry"], now)
    vol = implied_vol(last, spot, strike, years, leg["kind"]) if last > 0 else None
    model = vol or fallback_vol
    # Reprice from the model at both levels so a volatility that could not be read does not show as a jump.
    before = last if vol else price(spot, strike, years, model, leg["kind"])
    return side * qty * (price(moved, strike, years, model, leg["kind"]) - before), vol is not None


def is_nifty_fno(leg: dict) -> bool:
    return leg.get("kind") in ("CE", "PE", "FUT") and str(leg.get("symbol", "")).startswith("NIFTY")


def _read(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    except (OSError, ValueError):
        return None


def account_risk(bot_dirs: dict[str, Path], now: datetime | None = None, spot: float | None = None) -> dict:
    """{"spot", "spot_time", "scenarios", "total": {gap: rupees}, "delta_per_point", "bots": [...]} for all open legs."""
    now = now or datetime.now(IST)
    books, lives = {}, []
    for bot, folder in bot_dirs.items():
        state = _read(folder / "state.json") or {}
        legs = [leg for leg in state.get("legs", []) if is_nifty_fno(leg)]
        live = _read(folder / "live.json") or {}
        if legs and live.get("spot") and float(live["spot"]) > 1000:     # a NIFTY bot's own NIFTY level
            lives.append((str(live.get("time", "")), float(live["spot"])))
        if legs:
            books[bot] = (legs, live.get("time") or state.get("saved_at") or "")
    lives.sort()
    spot_time = lives[-1][0] if lives else ""
    spot = spot or (lives[-1][1] if lives else 0.0)
    result = {"spot": spot, "spot_time": spot_time, "scenarios": list(SCENARIOS), "bots": [],
              "total": {str(g): 0.0 for g in SCENARIOS}, "delta_per_point": 0.0}
    if not spot:
        return result
    for bot, (legs, priced) in books.items():
        row = {"bot": bot, "legs": len(legs), "priced": priced, "unread_vol": 0, "pnl": {}, "delta_per_point": 0.0}
        for gap in SCENARIOS:
            total = 0.0
            for leg in legs:
                move, read = leg_move(leg, spot, gap, now)
                total += move
                row["unread_vol"] += 0 if read or gap != SCENARIOS[0] else 1
            row["pnl"][str(gap)] = round(total, 2)
            result["total"][str(gap)] += total
        # Rupees per NIFTY point: the slope over a 0.5% move each way.
        up, down = row["pnl"]["0.5"], row["pnl"]["-0.5"]
        row["delta_per_point"] = round((up - down) / (spot * 0.01), 2)
        result["delta_per_point"] += row["delta_per_point"]
        result["bots"].append(row)
    result["total"] = {gap: round(value, 2) for gap, value in result["total"].items()}
    result["delta_per_point"] = round(result["delta_per_point"], 2)
    return result
