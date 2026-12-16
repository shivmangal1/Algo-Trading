"""Straddle Trend paper bot: a positional NIFTY short straddle (or iron fly) adjusted for a one-way trend.

PAPER TRADING ONLY: live Zerodha prices, virtual money, no real orders are ever placed.

Rules (from the user's "Short Straddle / Iron Fly - One-Way Trend Adjustment Algo", 16 Dec 2026):
    ENTRY        At a decision time when nothing is open (not on a day a position was closed): SELL the ATM call and
                 put of the first monthly expiry at least MIN_ENTRY_DTE days away, 1 lot each. With WINGS > 0 it
                 first BUYS a call and a put WINGS points away (an iron fly).
    DECISIONS    09:20, 10:00, 12:30 and 15:00. Prices are read from the NIFTY future of the same expiry.
    1 TRIGGER    the future moved >= TRIGGER_POINTS from the reference price, or |net delta per unit| >= DELTA_TRIGGER.
    2 ROLL       the first MAX_ROLLS triggers close the UNTESTED short leg and sell it again at the new ATM strike
                 (rally: the put is rolled up; fall: the call is rolled down).
    3 HEDGE      once the rolls are used, or a roll would invert the strikes by more than MAX_INVERSION points, or the
                 new ATM is the leg's own strike: no more rolls. A hedge is added in the trend's direction:
                 HEDGE_TYPE "FUT" = 1 lot of the future (long on a rally, short on a fall),
                 HEDGE_TYPE "OPT" = 1 lot of the ATM call (rally) / put (fall), bought.
    4 HEDGE STOP the future moves HEDGE_STOP_POINTS against the hedge's entry: the hedge is closed and the reference
                 reset. It may be added again on a new trigger, up to MAX_HEDGES times; a trigger after that closes
                 everything. While a hedge is open, only the hedge stop, the time exit and the hard stop act.
    5 TIME EXIT  everything is closed at the first decision time EXIT_DTE calendar days or less before expiry.
    6 HARD STOP  everything is closed when the position's P&L (after charges) reaches -HARD_STOP_RUPEES, checked on
                 every price poll (every few seconds).
Fills: buys at the best ask, sells at the best bid (LTP when the book is empty); charges as the other bots.

The wings cap the loss of a gap open (7 Apr 2025: -Rs 18,963 with wings, -Rs 44,142 without). With WINGS = 0 a
naked straddle has no limit to its loss between two checks: a gap open can pass the hard stop.

Run (from the project root or backend), every weekday while it should trade or watch a position:
    python backend/strategies/straddle_trend/paper_bot.py            # today's session, until 3:30 pm
    python backend/strategies/straddle_trend/paper_bot.py --check    # every rule now, with pass/fail; no trade
    python backend/strategies/straddle_trend/paper_bot.py --report   # the paper account
    python backend/strategies/straddle_trend/paper_bot.py --sim      # replay of the 3 Nov 2026 rally (no Zerodha)
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time as dt_time
from pathlib import Path
from statistics import NormalDist
from typing import Any, Sequence

BACKEND_DIR = Path(__file__).resolve().parents[2]
ROOT_DIR = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from indian_time import now_ist  # noqa: E402
from strategies.blaze_butterfly.paper_bot import (  # noqa: E402  (same log, ledger, margin reading and session clock)
    LIVE_MARK_SECONDS, MARKET_CLOSE, MARKET_OPEN, POLL_SECONDS, ButterflyBot,
)
from strategies.delta_calendar.paper_bot import implied_vol, option_price, years_to  # noqa: E402  (Black-76)
from strategies.trishul_nifty.paper_bot import SPOT_KEY, Kite, Leg, charges, connect, fill_price, ltp  # noqa: E402

OUT_DIR = Path(os.getenv("STRADDLE_TREND_PAPER_DIR") or ROOT_DIR / "paper_trading" / "straddle_trend")
STOP_FILE = "stop.request"       # written by the dashboard's Stop button: the session ends at the next poll
CAPITAL = 500_000.0              # virtual money: a naked straddle's margin plus a futures hedge
LOTS = 1
STRIKE_STEP = 50.0
WINGS = 1000.0                   # points: bought call and put this far from the ATM (iron fly); 0 = naked straddle.
                                 # The wings stay where they were bought; only the short legs roll.
MIN_ENTRY_DTE = 30               # calendar days to the monthly expiry at entry (3 Nov -> the 29 Dec expiry)

TRIGGER_POINTS = 500.0           # rule 1
DELTA_TRIGGER = 0.30             # rule 1: net delta per unit (1 lot-equivalent)
MAX_ROLLS = 2                    # rule 2
MAX_INVERSION = 1000.0           # rule 3: put strike - call strike, at most
HEDGE_TYPE = "FUT"               # rule 3: "FUT" or "OPT"
HEDGE_STOP_POINTS = 300.0        # rule 4
MAX_HEDGES = 2                   # rule 4
EXIT_DTE = 7                     # rule 5
HARD_STOP_RUPEES = 40_000.0      # rule 6

DECISION_TIMES = (dt_time(9, 20), dt_time(10, 0), dt_time(12, 30), dt_time(15, 0))
FALLBACK_VOL = 0.15              # for a delta when an option's price gives no implied volatility
NORMAL = NormalDist()


# ===================================================================== rules (pure, tested)

def atm(price: float, step: float = STRIKE_STEP) -> float:
    return round(price / step) * step


def pick_expiry(monthly_expiries: Sequence[date], today: date, min_dte: int = MIN_ENTRY_DTE) -> date:
    """The first monthly expiry (one with a future) at least `min_dte` calendar days away."""
    ahead = sorted(e for e in set(monthly_expiries) if (e - today).days >= min_dte)
    if not ahead:
        raise ValueError(f"No NIFTY monthly expiry {min_dte} or more days away")
    return ahead[0]


def decision_due(now: datetime, last_decision: str) -> str:
    """'YYYY-MM-DD HH:MM' of the latest decision time already reached today that has not been acted on, else ''.
    A bot started late acts once, on the most recent decision time."""
    passed = [t for t in DECISION_TIMES if t <= now.time()]
    if not passed:
        return ""
    key = f"{now.date().isoformat()} {passed[-1]:%H:%M}"
    return key if key > (last_decision or "") else ""


def option_delta(price: float, future: float, strike: float, years: float, kind: str) -> float:
    """Black-76 delta (N(d1), or N(d1) - 1 for a put) at the option's own implied volatility."""
    vol = implied_vol(price, future, strike, years, kind) if price > 0 else None
    vol = vol or FALLBACK_VOL
    spread = vol * math.sqrt(years)
    call = NORMAL.cdf(math.log(future / strike) / spread + spread / 2)
    return call if kind == "CE" else call - 1


def hedge_stop_hit(future: float, hedge_entry: float, hedge_dir: int) -> bool:
    return (future - hedge_entry) * hedge_dir <= -HEDGE_STOP_POINTS


def decide_action(move: float, delta: float, call_strike: float, put_strike: float, new_atm: float,
                  rolls: int, hedges_used: int) -> tuple[str, int, list[tuple[str, bool]]]:
    """(HOLD / ROLL / HEDGE / EXIT, trend direction +1 rally / -1 fall, every condition with whether it is true)."""
    by_move = abs(move) >= TRIGGER_POINTS
    by_delta = abs(delta) >= DELTA_TRIGGER
    # The trend is the side the position is losing on: the move's direction, else the opposite of the delta.
    direction = (1 if move > 0 else -1) if by_move else (1 if delta < 0 else -1)
    untested = "put" if direction > 0 else "call"
    untested_strike = put_strike if direction > 0 else call_strike
    inversion = new_atm - call_strike if direction > 0 else put_strike - new_atm
    checks = [
        (f"Future moved {move:+.0f} pts from the reference (trigger {TRIGGER_POINTS:g})", by_move),
        (f"Net delta {delta:+.2f} per unit (trigger {DELTA_TRIGGER:.2f})", by_delta),
        (f"Roll left: {rolls} of {MAX_ROLLS} used", rolls < MAX_ROLLS),
        (f"Rolling the {untested} to {new_atm:g} inverts the strikes by {inversion:+g} pts (max {MAX_INVERSION:g})",
         inversion <= MAX_INVERSION),
        (f"New ATM {new_atm:g} is not the {untested}'s strike {untested_strike:g}", new_atm != untested_strike),
        (f"Hedge left: {hedges_used} of {MAX_HEDGES} used", hedges_used < MAX_HEDGES),
    ]
    if not (by_move or by_delta):
        return "HOLD", direction, checks
    if rolls < MAX_ROLLS and inversion <= MAX_INVERSION and new_atm != untested_strike:
        return "ROLL", direction, checks
    if hedges_used < MAX_HEDGES:
        return "HEDGE", direction, checks
    return "EXIT", direction, checks


# ===================================================================== state

@dataclass
class State:
    capital: float = CAPITAL
    realized: float = 0.0
    costs: float = 0.0
    legs: list[Leg] = field(default_factory=list)
    started: str = ""
    expiry: str = ""                  # monthly expiry of the open position
    future_symbol: str = ""           # the future of that expiry: the price every rule reads
    entry_future: float = 0.0
    ref_price: float = 0.0            # rule 1: moves are measured from here
    rolls: int = 0
    hedges_used: int = 0
    hedge_entry: float = 0.0
    hedge_dir: int = 0                # +1 long hedge (rally), -1 short hedge (fall)
    position_pnl: float = 0.0         # booked P&L of the open position's closed legs, after all its charges
    deployed: float = 0.0             # margin at entry
    net_points: float = 0.0           # credit per unit at entry
    trades: int = 0
    last_decision: str = ""           # 'YYYY-MM-DD HH:MM' of the last decision time acted on
    last_exit_day: str = ""           # no new position on the day one was closed
    last_check: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> "State":
        if not path.exists():
            return cls(started=now_ist().isoformat(timespec="seconds"))
        data = json.loads(path.read_text(encoding="utf-8"))
        known = set(Leg.__dataclass_fields__)
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__ and k != "legs"},
                   legs=[Leg(**{k: v for k, v in leg.items() if k in known}) for leg in data.get("legs", [])])

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {**asdict(self), "strategy": "Straddle Trend", "saved_at": now_ist().isoformat(timespec="seconds")}
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        temporary.replace(path)

    def unrealized(self) -> float:
        return sum((leg.last - leg.entry) * leg.side * leg.qty for leg in self.legs)

    def equity(self) -> float:
        return self.capital + self.realized + self.unrealized()

    def mtm(self) -> float:
        """The open position's P&L: its closed legs (after charges) plus its open legs."""
        return self.position_pnl + self.unrealized()

    def find(self, role: str) -> Leg | None:
        return next((leg for leg in self.legs if leg.role == role), None)


# ===================================================================== bot

class StraddleTrendBot(ButterflyBot):
    """Reuses the butterfly bot's ledger, contracts, margin reading and end of day; the rules are its own."""

    position_name = "straddle"

    def __init__(self, kite: Kite, out_dir: Path = OUT_DIR) -> None:
        super().__init__(kite, out_dir)
        self.state = State.load(self.state_path)

    # -------------------------------------------------- clock and prices (replaced in the simulation)
    def now(self) -> datetime:
        return now_ist()

    def log(self, message: str) -> None:
        line = f"[{self.now():%Y-%m-%d %H:%M:%S}] {message}"
        try:
            print(line, flush=True)
        except UnicodeEncodeError:              # a console without ✅/❌ (Windows cp1252); bot.log keeps them
            print(line.replace("✅", "[yes]").replace("❌", "[no]").encode("ascii", "replace").decode(), flush=True)
        with (self.out / "bot.log").open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")

    def stamp(self) -> str:
        return self.now().isoformat(timespec="seconds")

    def option_row(self, expiry: str, strike: float, kind: str) -> dict:
        """The listed option of that expiry and kind nearest to `strike`."""
        rows = [r for r in self._contracts() if r["instrument_type"] == kind and r["expiry"] == expiry]
        if not rows:
            raise ValueError(f"No NIFTY {kind} options listed for {expiry}")
        return min(rows, key=lambda r: (abs(float(r["strike"]) - strike), float(r["strike"])))

    def future_row(self, expiry: str) -> dict:
        return next(r for r in self._contracts() if r["instrument_type"] == "FUT" and r["expiry"] == expiry)

    def future_price(self) -> float:
        key = f"NFO:{self.state.future_symbol}"
        price = ltp(self.kite.quotes([key]).get(key, {}))
        if price <= 0:
            raise RuntimeError(f"No price for {self.state.future_symbol}")
        return price

    def refresh(self) -> dict[str, dict]:
        """Quotes of the open legs; each leg's last price is updated."""
        quotes = self.kite.quotes([leg.key for leg in self.state.legs]) if self.state.legs else {}
        for leg in self.state.legs:
            price = ltp(quotes.get(leg.key, {}))
            if price > 0:
                leg.last = price
        return quotes

    def net_delta(self, future: float) -> float:
        """Net delta per unit of one lot-equivalent (a lot of the future = 1.00)."""
        s = self.state
        years = years_to(date.fromisoformat(s.expiry), self.now())
        lot = max((leg.qty for leg in s.legs if leg.role.startswith("SHORT")), default=0) or 1
        total = 0.0
        for leg in s.legs:
            each = 1.0 if leg.kind == "FUT" else option_delta(leg.last, future, float(leg.strike), years, leg.kind)
            total += leg.side * each * leg.qty
        return total / lot

    # -------------------------------------------------- orders (paper)
    def open_leg(self, row: dict, side: int, role: str, qty: int, quote: dict | None = None) -> Leg:
        state = self.state
        key = f"NFO:{row['tradingsymbol']}"
        quote = quote if quote is not None else self.kite.quotes([key]).get(key, {})
        action = "BUY" if side > 0 else "SELL"
        price = fill_price(quote, action)
        if price <= 0:
            raise RuntimeError(f"No price for {row['tradingsymbol']}")
        kind = row["instrument_type"]
        leg = Leg(role, row["tradingsymbol"], kind, float(row["strike"]) if kind != "FUT" else None, row["expiry"],
                  side, qty, price, self.stamp(), price)
        cost = charges(price, qty, action, kind, self.now().date())
        state.costs += cost
        state.realized -= cost
        state.position_pnl -= cost
        state.legs.append(leg)
        self._ledger({"time": leg.opened, "cycle": f"{state.expiry}#{state.trades}", "action": "OPEN", "role": role,
                      "symbol": leg.symbol, "side": action, "qty": qty, "price": price, "ltp": ltp(quote) or price,
                      "charges": round(cost, 2), "realized_pnl": round(-cost, 2)})
        self.log(f"  OPEN  {action:4} {leg.symbol} x{qty} @ {price:.2f}  [{role}]")
        return leg

    def close_leg(self, leg: Leg, quote: dict, reason: str) -> float:
        state = self.state
        action = "SELL" if leg.side > 0 else "BUY"
        price = fill_price(quote, action) or leg.last
        pnl = (price - leg.entry) * leg.side * leg.qty
        cost = charges(price, leg.qty, action, leg.kind, self.now().date())
        state.costs += cost
        state.realized += pnl - cost
        state.position_pnl += pnl - cost
        state.legs.remove(leg)
        self._ledger({"time": self.stamp(), "cycle": f"{state.expiry}#{state.trades}", "action": "CLOSE",
                      "role": f"{leg.role}:{reason}", "symbol": leg.symbol, "side": action, "qty": leg.qty,
                      "price": price, "ltp": ltp(quote), "charges": round(cost, 2), "realized_pnl": round(pnl - cost, 2)})
        self.log(f"  CLOSE {action:4} {leg.symbol} x{leg.qty} @ {price:.2f}  [{leg.role}]  P&L Rs {pnl - cost:+,.0f}")
        return pnl - cost

    def close_position(self, quotes: dict[str, dict], reason: str) -> None:
        """Close every leg (sold ones first) and go flat; the next position opens on a later day."""
        state = self.state
        if not state.legs:
            return
        for leg in sorted(state.legs, key=lambda l: 0 if l.side < 0 else 1):
            self.close_leg(leg, quotes.get(leg.key, {}), reason)
        self.log(f"EXIT ALL ({reason.replace('_', ' ').lower()}): position P&L Rs {state.position_pnl:+,.0f} after charges. "
                 f"Equity Rs {state.equity():,.0f}.")
        state.last_exit_day = self.now().date().isoformat()
        state.expiry = state.future_symbol = ""
        state.entry_future = state.ref_price = state.hedge_entry = state.position_pnl = 0.0
        state.deployed = state.net_points = 0.0
        state.rolls = state.hedges_used = state.hedge_dir = 0
        state.save(self.state_path)

    # -------------------------------------------------- the rules
    def entry_plan(self) -> dict[str, Any]:
        """The straddle it would sell now: expiry, future, ATM and the legs with their fill prices."""
        today = self.now().date()
        expiry = pick_expiry([date.fromisoformat(r["expiry"]) for r in self._contracts() if r["instrument_type"] == "FUT"],
                             today)
        future = self.future_row(expiry.isoformat())
        key = f"NFO:{future['tradingsymbol']}"
        price = ltp(self.kite.quotes([key]).get(key, {}))
        strike = atm(price)
        wanted = [("SHORT_CE", "CE", strike, -1), ("SHORT_PE", "PE", strike, -1)]
        if WINGS:
            wanted = [("WING_CE", "CE", strike + WINGS, 1), ("WING_PE", "PE", strike - WINGS, 1)] + wanted
        rows = [(role, self.option_row(expiry.isoformat(), k, kind), side) for role, kind, k, side in wanted]
        quotes = self.kite.quotes([f"NFO:{row['tradingsymbol']}" for _, row, _ in rows])
        legs = [(role, row, side, quotes.get(f"NFO:{row['tradingsymbol']}", {})) for role, row, side in rows]
        qty = int(float(rows[0][1]["lot_size"])) * LOTS
        fills = [fill_price(quote, "BUY" if side > 0 else "SELL") for _, _, side, quote in legs]
        checks = [(f"Monthly expiry {expiry} is {(expiry - today).days} days away (at least {MIN_ENTRY_DTE})", True),
                  (f"Future {future['tradingsymbol']} has a price: {price:,.2f}", price > 0),
                  (f"Every leg has a price: " + ", ".join(f"{row['tradingsymbol']} {p:.2f}" for (_, row, _, _), p in zip(legs, fills)),
                   all(p > 0 for p in fills))]
        return {"ok": all(ok for _, ok in checks), "expiry": expiry, "future": future, "future_price": price,
                "atm": strike, "legs": legs, "qty": qty, "checks": checks,
                "net": -sum(side * p for (_, _, side, _), p in zip(legs, fills))}

    def open_position(self) -> None:
        state = self.state
        p = self.entry_plan()
        state.last_check = {"time": self.stamp(), "future": p["future_price"], "action": "ENTRY" if p["ok"] else "NO TRADE",
                            "checks": [[text, ok] for text, ok in p["checks"]]}
        self.log(f"Entry check: {p['future']['tradingsymbol']} {p['future_price']:,.2f}, ATM {p['atm']:g}. "
                 + "; ".join(f"{'✅' if ok else '❌'} {text}" for text, ok in p["checks"]))
        if not p["ok"]:
            self.log("NO TRADE now: tried again at the next decision time.")
            state.save(self.state_path)
            return
        state.trades += 1
        state.expiry, state.future_symbol = p["expiry"].isoformat(), p["future"]["tradingsymbol"]
        state.entry_future = state.ref_price = p["future_price"]
        state.position_pnl = 0.0
        state.rolls = state.hedges_used = state.hedge_dir = 0
        state.hedge_entry = 0.0
        self.log(f"ENTRY {'iron fly' if WINGS else 'short straddle'} {p['atm']:g}, expiry {state.expiry}:")
        for role, row, side, quote in p["legs"]:              # wings first: never naked
            self.open_leg(row, side, role, p["qty"], quote)
        state.net_points = round(p["net"], 2)
        state.deployed = round(self.margin_of([(row, side, p["qty"]) for _, row, side, _ in p["legs"]]), 2)
        self.log(f"  credit {state.net_points:.2f} pts (Rs {state.net_points * p['qty']:,.0f})"
                 + (f", margin Rs {state.deployed:,.0f}" if state.deployed else "")
                 + f"; hard stop Rs {-HARD_STOP_RUPEES:,.0f}, time exit {EXIT_DTE} days before expiry.")
        state.save(self.state_path)

    def check_hard_stop(self, quotes: dict[str, dict]) -> bool:
        """Rule 6, on every poll. True when it closed the position."""
        if self.state.legs and self.state.mtm() <= -HARD_STOP_RUPEES:
            self.log(f"HARD STOP: position P&L Rs {self.state.mtm():+,.0f} (limit Rs {-HARD_STOP_RUPEES:,.0f}).")
            self.close_position(quotes, "HARD_STOP")
            return True
        return False

    def assess(self, future: float) -> dict[str, Any]:
        """Every rule at this moment, without trading: {"action", "direction", "atm", "checks", ...}."""
        s = self.state
        now = self.now()
        dte = (date.fromisoformat(s.expiry) - now.date()).days
        mtm = s.mtm()
        checks = [(f"Days to expiry {dte} are more than {EXIT_DTE} (else time exit)", dte > EXIT_DTE),
                  (f"Position P&L Rs {mtm:+,.0f} is above the hard stop Rs {-HARD_STOP_RUPEES:,.0f}", mtm > -HARD_STOP_RUPEES)]
        result = {"dte": dte, "mtm": mtm, "future": future, "move": future - s.ref_price, "direction": 0, "atm": atm(future)}
        if dte <= EXIT_DTE:
            return {**result, "action": "TIME_EXIT", "checks": checks}
        delta = self.net_delta(future)
        if s.find("HEDGE"):
            gone = (future - s.hedge_entry) * s.hedge_dir
            stopped = hedge_stop_hit(future, s.hedge_entry, s.hedge_dir)
            checks.append((f"Hedge stop: the future is {gone:+.0f} pts from the hedge's entry {s.hedge_entry:,.0f} "
                           f"(stop at -{HEDGE_STOP_POINTS:g})", stopped))
            if not stopped:
                checks.append((f"Hedge open (net delta {delta:+.2f}): no roll or new hedge until its stop", True))
            return {**result, "action": "HEDGE_STOP" if stopped else "HOLD_HEDGE", "delta": delta, "checks": checks}
        call, put = s.find("SHORT_CE"), s.find("SHORT_PE")
        action, direction, rule_checks = decide_action(result["move"], delta, float(call.strike), float(put.strike),
                                                       atm(future), s.rolls, s.hedges_used)
        return {**result, "action": action, "direction": direction, "delta": delta, "checks": checks + rule_checks}

    def decide(self) -> None:
        """One decision time (09:20 / 10:00 / 12:30 / 15:00) with a position open."""
        s = self.state
        quotes = self.refresh()
        future = self.future_price()
        a = self.assess(future)
        s.last_check = {"time": self.stamp(), "future": future, "move": round(a["move"], 2),
                        "delta": round(a.get("delta", 0.0), 4), "mtm": round(a["mtm"], 2), "action": a["action"],
                        "checks": [[text, ok] for text, ok in a["checks"]]}
        self.log(f"DECISION {self.now():%H:%M}: future {future:,.0f} -> {a['action']}. "
                 + "; ".join(f"{'✅' if ok else '❌'} {text}" for text, ok in a["checks"]))
        action = a["action"]
        if action == "TIME_EXIT":
            return self.close_position(quotes, "TIME_EXIT")
        if action == "HEDGE_STOP":
            self.log(f"HEDGE STOP: future {future:,.0f} vs hedge entry {s.hedge_entry:,.0f}.")
            hedge = s.find("HEDGE")
            self.close_leg(hedge, quotes.get(hedge.key, {}), "HEDGE_STOP")
            s.ref_price, s.hedge_entry, s.hedge_dir = future, 0.0, 0
            return self.decide()             # the trigger is checked again at once, from the new reference
        if action in ("HOLD", "HOLD_HEDGE"):
            s.save(self.state_path)
            return
        direction, new_atm = a["direction"], a["atm"]
        if action == "EXIT":
            return self.close_position(quotes, "TRIGGER_AFTER_MAX_HEDGES")
        if action == "ROLL":
            role, kind = ("SHORT_PE", "PE") if direction > 0 else ("SHORT_CE", "CE")
            self.log(f"ROLL #{s.rolls + 1}: the untested {'put up' if kind == 'PE' else 'call down'} to {new_atm:g}.")
            old = s.find(role)
            self.close_leg(old, quotes.get(old.key, {}), "ROLL")
            self.open_leg(self.option_row(s.expiry, new_atm, kind), -1, role, old.qty)
            s.rolls += 1
        else:  # HEDGE
            qty = max(leg.qty for leg in s.legs if leg.role.startswith("SHORT"))
            self.log(f"HEDGE #{s.hedges_used + 1} ({HEDGE_TYPE}): {'LONG' if direction > 0 else 'SHORT'}.")
            if HEDGE_TYPE == "FUT":
                self.open_leg(self.future_row(s.expiry), direction, "HEDGE", qty)
            else:
                self.open_leg(self.option_row(s.expiry, new_atm, "CE" if direction > 0 else "PE"), 1, "HEDGE", qty)
            s.hedges_used += 1
            s.hedge_entry, s.hedge_dir = future, direction
        s.ref_price = future
        s.save(self.state_path)

    def step(self) -> None:
        """One price poll: the hard stop always; at a decision time the rules, or an entry when flat."""
        s = self.state
        quotes = self.refresh()
        if self.check_hard_stop(quotes):
            return
        key = decision_due(self.now(), s.last_decision)
        if not key:
            return
        s.last_decision = key
        if s.legs:
            self.decide()
        elif s.last_exit_day != self.now().date().isoformat():
            self.open_position()
        else:
            s.save(self.state_path)

    # -------------------------------------------------- session
    def stop_requested(self) -> bool:
        """The dashboard asked this session to end. Positions stay open; the state is already saved."""
        flag = self.out / STOP_FILE
        if not flag.exists():
            return False
        flag.unlink(missing_ok=True)
        self.log("STOPPED from the dashboard. Open positions are kept; nothing is checked until the bot runs again.")
        return True

    def run_session(self) -> None:
        today = now_ist().date()
        (self.out / STOP_FILE).unlink(missing_ok=True)       # an old request must not stop a new session
        if today.weekday() >= 5 or now_ist().time() >= MARKET_CLOSE:
            self.log("Market closed: nothing to do.")
            return
        self.log("Session started (Straddle Trend, paper trading, virtual money, no real orders).")
        while now_ist().time() < MARKET_OPEN:
            if self.stop_requested():
                return
            time.sleep(10)
        spot_quote = self.kite.quotes([SPOT_KEY])[SPOT_KEY]
        if str(spot_quote.get("timestamp") or "")[:10] != today.isoformat():
            self.log("No trading today (holiday): NIFTY price was not updated.")
            return
        last_mark = 0.0
        spot = ltp(spot_quote)
        while now_ist().time() < MARKET_CLOSE:
            if self.stop_requested():
                self.mark_live(spot)
                return
            try:
                spot = ltp(self.kite.quotes([SPOT_KEY])[SPOT_KEY]) or spot
                self.step()
                if time.time() - last_mark >= LIVE_MARK_SECONDS:
                    self.mark_live(spot)
                    last_mark = time.time()
            except Exception as exc:  # stale data / no price: no action taken, the next poll retries
                self.log(f"ERROR {type(exc).__name__}: {exc} (no action taken)")
                time.sleep(10)
            time.sleep(POLL_SECONDS)
        self.end_of_day(today, spot)


# ===================================================================== simulation (no Zerodha)

SIM_PATH = (      # the user's assumed path: a ~2,200-point rally after a 23800 straddle sold on 3 Nov 2026
    ("2026-11-03 15:00", 23800), ("2026-11-06 15:00", 23950), ("2026-11-10 15:00", 24120),
    ("2026-11-13 15:00", 24300), ("2026-11-18 15:00", 24480), ("2026-11-24 15:00", 24800),
    ("2026-11-27 15:00", 24950), ("2026-12-01 15:00", 25080), ("2026-12-04 15:00", 25300),
    ("2026-12-08 15:00", 25500), ("2026-12-11 15:00", 25700), ("2026-12-15 15:00", 25900),
    ("2026-12-18 15:00", 25950), ("2026-12-22 15:00", 26000),
)
SIM_EXPIRIES = (date(2026, 11, 24), date(2026, 12, 29), date(2027, 1, 26))


class SimKite:
    """Prices every NIFTY future at the path's level and every option with Black-76 at one volatility."""

    def __init__(self, vol: float = 0.14, lot: int = 65) -> None:
        self.vol, self.future, self.clock = vol, 0.0, datetime(2026, 11, 3, 15, 0)
        self.rows: list[dict] = []
        for expiry in SIM_EXPIRIES:
            tag = f"NIFTY{expiry:%y%b}".upper()
            self.rows.append({"tradingsymbol": f"{tag}FUT", "instrument_type": "FUT", "expiry": expiry.isoformat(),
                              "strike": "0", "lot_size": str(lot), "name": "NIFTY"})
            self.rows += [{"tradingsymbol": f"{tag}{k}{kind}", "instrument_type": kind, "expiry": expiry.isoformat(),
                           "strike": str(k), "lot_size": str(lot), "name": "NIFTY"}
                          for k in range(20000, 30001, 50) for kind in ("CE", "PE")]
        self.by_key = {f"NFO:{r['tradingsymbol']}": r for r in self.rows}

    def nfo_instruments(self, cache_dir: Path) -> list[dict]:
        return self.rows

    def quotes(self, keys: list[str]) -> dict[str, dict]:
        result = {}
        for key in keys:
            row = self.by_key.get(key)
            if key == SPOT_KEY or (row and row["instrument_type"] == "FUT"):
                price = self.future
            elif row:
                years = years_to(date.fromisoformat(row["expiry"]), self.clock)
                price = round(option_price(self.future, float(row["strike"]), years, self.vol, row["instrument_type"]), 2)
            else:
                continue
            result[key] = {"last_price": price, "depth": {}}
        return result


class SimBot(StraddleTrendBot):
    def __init__(self, kite: SimKite, out_dir: Path) -> None:
        super().__init__(kite, out_dir)  # type: ignore[arg-type]

    def now(self) -> datetime:
        return self.kite.clock

    def margin_of(self, legs) -> float:
        return 0.0


def simulate(path: Sequence[tuple[str, float]] = SIM_PATH, vol: float = 0.14, out_dir: Path | None = None) -> SimBot:
    with tempfile.TemporaryDirectory() as temporary:
        kite = SimKite(vol)
        bot = SimBot(kite, out_dir or Path(temporary))
        for stamp, price in path:
            kite.clock, kite.future = datetime.strptime(stamp, "%Y-%m-%d %H:%M"), float(price)
            bot.step()
            if bot.state.trades and not bot.state.legs:
                break
        if bot.state.legs:
            bot.log(f"END OF PATH: still open, position P&L Rs {bot.state.mtm():+,.0f}.")
        bot.log(f"FINAL: booked Rs {bot.state.realized:+,.0f} after charges of Rs {bot.state.costs:,.0f}.")
        return bot


# ===================================================================== entry points

def report(out_dir: Path = OUT_DIR) -> None:
    state = State.load(out_dir / "state.json")
    print("STRADDLE TREND PAPER ACCOUNT (virtual money)")
    print(f"  equity : Rs {state.equity():,.0f} ({(state.equity() / state.capital - 1) * 100:+.2f}%)   "
          f"booked Rs {state.realized:,.0f}   charges Rs {state.costs:,.0f}   positions taken {state.trades}")
    if state.legs:
        print(f"  open   : expiry {state.expiry}, future at entry {state.entry_future:,.0f}, reference {state.ref_price:,.0f}, "
              f"rolls {state.rolls}/{MAX_ROLLS}, hedges {state.hedges_used}/{MAX_HEDGES}, position P&L Rs {state.mtm():+,.0f}")
    for leg in state.legs:
        print(f"           {'BOUGHT' if leg.side > 0 else 'SOLD  '} {leg.symbol} qty {leg.qty} @ {leg.entry:.2f}, now {leg.last:.2f}  [{leg.role}]")


def check() -> int:
    """Every rule right now, with pass/fail, without trading."""
    kite = connect(wait_until_close=False)
    if kite is None:
        print("No valid Zerodha session.")
        return 1
    bot = StraddleTrendBot(kite)
    now = bot.now()
    due = decision_due(now, "")
    print(f"Now {now:%Y-%m-%d %H:%M}. Decision times {', '.join(f'{t:%H:%M}' for t in DECISION_TIMES)}"
          f" (last one reached today: {due[-5:] if due else 'none yet'}).")
    if not bot.state.legs:
        p = bot.entry_plan()
        print(f"Flat. Entry at the next decision time{' (not today: a position was closed today)' if bot.state.last_exit_day == now.date().isoformat() else ''}:")
        for text, ok in p["checks"]:
            print(f"  {'✅' if ok else '❌'} {text}")
        for role, row, side, quote in p["legs"]:
            print(f"  {'BUY ' if side > 0 else 'SELL'} {row['tradingsymbol']} x{p['qty']} @ {fill_price(quote, 'BUY' if side > 0 else 'SELL'):.2f}  [{role}]")
        print(f"Credit {p['net']:.2f} pts (Rs {p['net'] * p['qty']:,.0f}).")
        return 0
    bot.refresh()
    a = bot.assess(bot.future_price())
    print(f"Open since {bot.state.legs[0].opened[:10]}: future {a['future']:,.2f}, reference {bot.state.ref_price:,.2f}. "
          f"At a decision time now it would: {a['action']}")
    for text, ok in a["checks"]:
        print(f"  {'✅' if ok else '❌'} {text}")
    for leg in bot.state.legs:
        print(f"  {'BOUGHT' if leg.side > 0 else 'SOLD  '} {leg.symbol} x{leg.qty} @ {leg.entry:.2f}, now {leg.last:.2f}  [{leg.role}]")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--report", action="store_true", help="print the paper account and exit")
    parser.add_argument("--check", action="store_true", help="show every rule now, without trading")
    parser.add_argument("--sim", action="store_true", help="replay the 3 Nov 2026 rally with Black-76 prices (no Zerodha)")
    parser.add_argument("--vol", type=float, default=0.14, help="volatility for --sim (default 0.14)")
    args = parser.parse_args()
    if args.sim:
        simulate(vol=args.vol)
        return 0
    if args.report:
        report()
        return 0
    if args.check:
        return check()
    if now_ist().weekday() >= 5:
        print("Weekend: nothing to do.")
        return 0
    kite = connect(wait_until_close=True, out_dir=OUT_DIR)
    if kite is None:
        print("No valid Zerodha session today; nothing was done.")
        return 1
    StraddleTrendBot(kite).run_session()
    return 0


if __name__ == "__main__":
    os.environ.setdefault("SHIV_DISABLE_BACKGROUND_TASKS", "1")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if "--sim" in sys.argv:
        sys.exit(main())
    from strategies.trishul_nifty.paper_bot import run_logged
    sys.exit(run_logged(main, OUT_DIR))
