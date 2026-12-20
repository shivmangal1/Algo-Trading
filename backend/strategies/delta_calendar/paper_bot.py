"""Delta Calendar paper bot: the six-leg NIFTY calendar position, with every strike picked by its delta.

PAPER TRADING ONLY: live Zerodha prices, virtual money, no real orders are ever placed.

Rules (position from the user's Opstra screenshot of 14 Dec 2026; entry, stop-losses and holding set by the user):
    ENTRY     Any trading day, any time from 9:20 am, when nothing is open.
              NEAR = next week's expiry (the one after the current week's), FAR = the expiry after it.
    LEGS      1 lot each, the listed strike whose delta is nearest to:
                  BUY  near call  0.77      SELL near call  0.44      SELL far call  0.37
                  BUY  near put  -0.70      SELL near put  -0.56      SELL far put  -0.53
              No trade when a leg is more than DELTA_TOLERANCE from its delta, the strikes are out of order, or a
              bought option already costs no more than its stop-loss price.
    DELTA     Black-76 on the forward NIFTY level implied by the option prices themselves (call/put parity), with the
              volatility of the out-of-the-money option at each strike, so a call and a put always agree.
    STOP      on the price of the two BOUGHT options (bought call 482 -> stop 200, bought put 399 -> stop 180):
                  CALL STOP  bought call at 200 or less: close everything except the FAR SOLD CALL
                  PUT STOP   bought put at 180 or less:  close everything except the FAR SOLD PUT
              The kept option has no stop-loss and is held to its own expiry.
    EXPIRY    no stop hit: all six legs are closed at 3:16 pm on the NEAR expiry day. A kept option is closed at 3:16 pm
              on its own (far) expiry day. Either way the next position is opened right after, by the same rules.
Fills: buys at the best ask, sells at the best bid (LTP when the book is empty); charges as the other bots.

A kept option is a naked short: its loss has no limit if NIFTY turns back through its strike.

Run (from the project root or backend), every weekday while it should trade or watch a position:
    python backend/strategies/delta_calendar/paper_bot.py            # today's session, until 3:30 pm
    python backend/strategies/delta_calendar/paper_bot.py --check    # the position it would build now, no trade
    python backend/strategies/delta_calendar/paper_bot.py --report   # the paper account
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time as dt_time
from pathlib import Path
from statistics import NormalDist, median
from typing import Any, NamedTuple, Sequence

BACKEND_DIR = Path(__file__).resolve().parents[2]
ROOT_DIR = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from indian_time import now_ist  # noqa: E402
from strategies.blaze_butterfly.paper_bot import (  # noqa: E402  (same exit time and account files)
    ENTRY_TIME as EXIT_TIME, LIVE_MARK_SECONDS, MARKET_CLOSE, MARKET_OPEN, POLL_SECONDS, ButterflyBot,
)
from strategies.trishul_nifty.paper_bot import SPOT_KEY, Kite, Leg, charges, connect, fill_price, ltp  # noqa: E402

OUT_DIR = Path(os.getenv("DELTA_CALENDAR_PAPER_DIR") or ROOT_DIR / "paper_trading" / "delta_calendar")
CAPITAL = 300_000.0              # virtual money
MARGIN_PER_SET = 270_000.0       # one lot of each leg (Opstra on 14 Dec 2026); used when Zerodha's can't be read
LOTS = 1
STOPS = {"CE": 200.0, "PE": 180.0}         # price of the bought call / bought put that stops its side
ENTRY_FROM = dt_time(9, 20)
ENTRY_UNTIL = dt_time(15, 28)
RETRY_SECONDS = 300.0            # when the strikes did not fit the rules
DELTA_TOLERANCE = 0.06
RATE = 0.065
CHAIN_WIDTH = 1500.0             # strikes this far either side of spot are read
NORMAL = NormalDist()


class LegRule(NamedTuple):
    expiry: str                  # "near" or "far"
    kind: str                    # CE / PE
    side: int                    # +1 bought, -1 sold
    delta: float


LEG_RULES = (
    LegRule("near", "CE", +1, 0.77), LegRule("near", "CE", -1, 0.44), LegRule("far", "CE", -1, 0.37),
    LegRule("near", "PE", +1, -0.70), LegRule("near", "PE", -1, -0.56), LegRule("far", "PE", -1, -0.53),
)
Prices = dict[float, tuple[float, float]]        # strike -> (call price, put price), 0 when there is none


# ===================================================================== rules (pure, tested)

def years_to(expiry: date, now: datetime) -> float:
    """Years until 3:30 pm on the expiry day."""
    return max((datetime.combine(expiry, MARKET_CLOSE) - now.replace(tzinfo=None)).total_seconds(), 60.0) / 31_536_000


def pick_expiries(expiries: Sequence[date], today: date) -> tuple[date, date]:
    """(near, far): next week's expiry and the one after it."""
    ahead = sorted(e for e in set(expiries) if e >= today)
    if len(ahead) < 3:
        raise ValueError("Two NIFTY expiries after the current week's are needed")
    return ahead[1], ahead[2]


def implied_forward(prices: Prices, spot: float, years: float) -> float:
    """The NIFTY level the options are priced from: median of strike + (call - put) near the money."""
    growth = math.exp(RATE * years)
    levels = [k + (ce - pe) * growth for k, (ce, pe) in prices.items() if ce > 0 and pe > 0 and abs(k - spot) <= 300]
    if not levels:
        raise ValueError("No call and put prices near the money")
    return median(levels)


def _d1(forward: float, strike: float, years: float, vol: float) -> float:
    spread = vol * math.sqrt(years)
    return math.log(forward / strike) / spread + spread / 2


def option_price(forward: float, strike: float, years: float, vol: float, kind: str) -> float:
    d1 = _d1(forward, strike, years, vol)
    d2 = d1 - vol * math.sqrt(years)
    sign = 1 if kind == "CE" else -1
    return math.exp(-RATE * years) * sign * (forward * NORMAL.cdf(sign * d1) - strike * NORMAL.cdf(sign * d2))


def implied_vol(price: float, forward: float, strike: float, years: float, kind: str) -> float | None:
    low, high = 0.01, 3.0
    if not option_price(forward, strike, years, low, kind) < price < option_price(forward, strike, years, high, kind):
        return None
    for _ in range(60):
        mid = (low + high) / 2
        if option_price(forward, strike, years, mid, kind) > price:
            high = mid
        else:
            low = mid
    return (low + high) / 2


def call_deltas(prices: Prices, spot: float, years: float) -> dict[float, float]:
    """Strike -> call delta (the put's is that minus 1), from the out-of-the-money option at each strike."""
    forward = implied_forward(prices, spot, years)
    result = {}
    for strike, (ce, pe) in prices.items():
        kind, price = ("PE", pe) if strike < forward else ("CE", ce)
        vol = implied_vol(price, forward, strike, years, kind) if price > 0 else None
        if vol:
            result[strike] = NORMAL.cdf(_d1(forward, strike, years, vol))
    return result


def leg_delta(deltas: dict[float, float], strike: float, kind: str) -> float | None:
    """Delta of one option; a strike without its own value takes the straight line between its neighbours."""
    call = deltas.get(strike)
    if call is None:
        below, above = [k for k in deltas if k < strike], [k for k in deltas if k > strike]
        if below and above:
            a, b = max(below), min(above)
            call = deltas[a] + (deltas[b] - deltas[a]) * (strike - a) / (b - a)
        elif deltas:
            call = 1.0 if not below else 0.0
        else:
            return None
    return call if kind == "CE" else call - 1


def choose_strikes(chains: dict[str, Prices], deltas: dict[str, dict[float, float]],
                   rules: Sequence[LegRule] = LEG_RULES) -> tuple[list[tuple[LegRule, float, float]], list[tuple[str, bool]]]:
    """([(rule, strike, its delta)], [(check, passed)]) for the position."""
    legs: list[tuple[LegRule, float, float]] = []
    checks: list[tuple[str, bool]] = []
    for rule in rules:
        index = 0 if rule.kind == "CE" else 1
        usable = [(k, leg_delta(deltas[rule.expiry], k, rule.kind)) for k in deltas[rule.expiry]
                  if chains[rule.expiry][k][index] > 0]
        name = f"{'BUY' if rule.side > 0 else 'SELL'} {rule.expiry} {rule.kind}"
        if not usable:
            checks.append((f"{name}: no price", False))
            continue
        strike, delta = min(usable, key=lambda item: (abs(item[1] - rule.delta), item[0]))
        legs.append((rule, strike, delta))
        checks.append((f"{name} {strike:g}: delta {delta:+.2f} (wanted {rule.delta:+.2f})",
                       abs(delta - rule.delta) <= DELTA_TOLERANCE))
    if len(legs) == len(rules):
        by_rule = {(r.expiry, r.kind, r.side): k for r, k, _ in legs}
        checks.append(("Bought call strike is below the sold one", by_rule["near", "CE", 1] < by_rule["near", "CE", -1]))
        checks.append(("Bought put strike is above the sold one", by_rule["near", "PE", 1] > by_rule["near", "PE", -1]))
    return legs, checks


def stop_side(call_price: float, put_price: float, stops: dict[str, float] = STOPS) -> str | None:
    """"CE" / "PE" when that bought option is at or below its stop-loss price (0 = no price), else None."""
    if 0 < call_price <= stops["CE"]:
        return "CE"
    if 0 < put_price <= stops["PE"]:
        return "PE"
    return None


def expiry_due(now: datetime, expiry: date) -> bool:
    """3:16 pm on the expiry day, or later."""
    return (now.date(), now.time()) >= (expiry, EXIT_TIME)


# ===================================================================== state

@dataclass
class State:
    capital: float = CAPITAL
    realized: float = 0.0
    costs: float = 0.0
    legs: list[Leg] = field(default_factory=list)
    started: str = ""
    expiry: str = ""                  # near expiry of the open position
    far_expiry: str = ""
    kept: str = ""                    # CE / PE: that side's stop was hit and only its far sold option is left
    deployed: float = 0.0             # margin at entry
    net_points: float = 0.0           # + credit / - debit per unit at entry
    entry_delta: float = 0.0          # net, per unit
    trades: int = 0
    last_plan: dict[str, Any] = field(default_factory=dict)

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
        payload = {**asdict(self), "strategy": "Delta Calendar", "saved_at": now_ist().isoformat(timespec="seconds")}
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        from atomic_file import replace_file
        replace_file(temporary, path)

    def unrealized(self) -> float:
        return sum((leg.last - leg.entry) * leg.side * leg.qty for leg in self.legs)

    def equity(self) -> float:
        return self.capital + self.realized + self.unrealized()


# ===================================================================== bot

def mid_price(quote: dict) -> float:
    """Middle of the best bid and ask, else the last price."""
    depth = quote.get("depth") or {}
    best = [next((float(level["price"]) for level in depth.get(side) or [] if float(level.get("price") or 0) > 0), 0.0)
            for side in ("buy", "sell")]
    return sum(best) / 2 if all(best) else ltp(quote)


class DeltaCalendarBot(ButterflyBot):
    """Reuses the butterfly bot's log, ledger, contracts and margin reading; the position and its rules are its own."""

    position_name = "calendar"

    def __init__(self, kite: Kite, out_dir: Path = OUT_DIR) -> None:
        super().__init__(kite, out_dir)
        self.state = State.load(self.state_path)
        self.next_try = 0.0

    def read_chain(self, expiry: date, spot: float) -> tuple[dict[tuple[float, str], dict], dict[str, dict], Prices]:
        """(contracts by strike and kind, quotes, prices) of one expiry."""
        rows = {(float(r["strike"]), r["instrument_type"]): r for r in self._contracts()
                if r["instrument_type"] in ("CE", "PE") and r["expiry"] == expiry.isoformat()
                and abs(float(r["strike"]) - spot) <= CHAIN_WIDTH}
        quotes = self.kite.quotes([f"NFO:{r['tradingsymbol']}" for r in rows.values()])
        price = {key: mid_price(quotes.get(f"NFO:{r['tradingsymbol']}", {})) for key, r in rows.items()}
        return rows, quotes, {k: (price.get((k, "CE"), 0.0), price.get((k, "PE"), 0.0)) for k in {k for k, _ in rows}}

    def plan(self, spot: float) -> dict[str, Any]:
        """The position to open now: {"ok", "near", "far", "legs": [(rule, row, delta, fill)], "checks", ...}."""
        now = now_ist()
        near, far = pick_expiries([date.fromisoformat(r["expiry"]) for r in self._contracts()
                                   if r["instrument_type"] == "CE"], now.date())
        books = {"near": self.read_chain(near, spot), "far": self.read_chain(far, spot)}
        chains = {name: book[2] for name, book in books.items()}
        deltas = {name: call_deltas(chains[name], spot, years_to(day, now)) for name, day in (("near", near), ("far", far))}
        picked, checks = choose_strikes(chains, deltas)
        legs = []
        for rule, strike, delta in picked:
            rows, quotes, _ = books[rule.expiry]
            row = rows[strike, rule.kind]
            legs.append((rule, row, delta, fill_price(quotes.get(f"NFO:{row['tradingsymbol']}", {}),
                                                      "BUY" if rule.side > 0 else "SELL")))
        for rule, _, _, price in legs:
            if rule.side > 0:
                checks.append((f"Bought {rule.kind} {price:.2f} is above its stop-loss {STOPS[rule.kind]:g}", price > STOPS[rule.kind]))
        ok = len(legs) == len(LEG_RULES) and all(passed for _, passed in checks) and all(leg[3] > 0 for leg in legs)
        qty = int(float(legs[0][1]["lot_size"])) * LOTS if legs else 0
        margin = (self.margin_of([(row, rule.side, qty) for rule, row, _, _ in legs]) if ok else 0.0) or MARGIN_PER_SET * LOTS
        return {"ok": ok, "near": near, "far": far, "legs": legs, "checks": checks, "qty": qty, "margin": margin,
                "net_delta": sum(rule.side * delta for rule, _, delta, _ in legs),
                "net": -sum(rule.side * price for rule, _, _, price in legs)}

    def open_position(self, spot: float) -> None:
        today = now_ist().date()
        p = self.plan(spot)
        state = self.state
        self.next_try = time.time() + RETRY_SECONDS
        state.last_plan = {"time": now_ist().isoformat(timespec="seconds"), "spot": spot, "vix": self.vix(), "ok": p["ok"],
                           "expiry": str(p["near"]), "far_expiry": str(p["far"]), "deployed": p["margin"],
                           "checks": [[text, ok] for text, ok in p["checks"]]}
        self.log(f"Entry check: NIFTY {spot:,.2f}, expiries {p['near']} and {p['far']}. "
                 + "; ".join(f"{text}{'' if ok else ' -> NOT MET'}" for text, ok in p["checks"]))
        if not p["ok"]:
            self.log("NO TRADE now: the rules above are not all met. Trying again in 5 minutes.")
            state.save(self.state_path)
            return
        state.trades += 1
        cycle = f"{today:%Y-%m-%d}#{state.trades}"
        for rule, row, delta, price in p["legs"]:
            action = "BUY" if rule.side > 0 else "SELL"
            leg = Leg(f"{action}_{rule.expiry.upper()}_{rule.kind} (delta {delta:+.2f})", row["tradingsymbol"], rule.kind,
                      float(row["strike"]), row["expiry"], rule.side, p["qty"], price,
                      now_ist().isoformat(timespec="seconds"), price)
            cost = charges(price, leg.qty, action, rule.kind)
            state.costs += cost
            state.realized -= cost
            state.legs.append(leg)
            self._ledger({"time": leg.opened, "cycle": cycle, "action": "OPEN", "role": leg.role, "symbol": leg.symbol,
                          "side": action, "qty": leg.qty, "price": price, "ltp": price, "charges": round(cost, 2),
                          "realized_pnl": round(-cost, 2)})
        state.expiry, state.far_expiry = str(p["near"]), str(p["far"])
        state.deployed, state.net_points = round(p["margin"], 2), round(p["net"], 2)
        state.kept = ""
        state.entry_delta = round(p["net_delta"], 4)
        self.log("OPEN: " + ", ".join(f"{'BUY' if leg.side > 0 else 'SELL'} {leg.symbol} @ {leg.entry:.2f}" for leg in state.legs)
                 + f" | net {'credit' if p['net'] >= 0 else 'debit'} {abs(p['net']):.2f} pts, net delta {state.entry_delta:+.2f}, "
                   f"margin Rs {p['margin']:,.0f}, stop-loss: bought call {STOPS['CE']:g}, bought put {STOPS['PE']:g}")
        state.save(self.state_path)

    def close_legs(self, quotes: dict[str, dict], reason: str, keep: Leg | None = None) -> None:
        """Close every leg except `keep`."""
        state = self.state
        total = 0.0
        cycle = f"{state.legs[0].opened[:10]}#{state.trades}"
        for leg in state.legs:
            if leg is keep:
                continue
            quote = quotes.get(leg.key, {})
            action = "SELL" if leg.side > 0 else "BUY"
            price = fill_price(quote, action) or leg.last
            pnl = (price - leg.entry) * leg.side * leg.qty
            cost = charges(price, leg.qty, action, leg.kind)
            state.costs += cost
            state.realized += pnl - cost
            total += pnl - cost
            self._ledger({"time": now_ist().isoformat(timespec="seconds"), "cycle": cycle, "action": "CLOSE", "role": reason,
                          "symbol": leg.symbol, "side": action, "qty": leg.qty, "price": price, "ltp": ltp(quote),
                          "charges": round(cost, 2), "realized_pnl": round(pnl - cost, 2)})
        self.log(f"CLOSE ({reason.replace('_', ' ').lower()}): P&L Rs {total:+,.0f} after exit charges."
                 + (f" Keeping {keep.symbol}, sold at {keep.entry:.2f}, until its expiry {keep.expiry}." if keep else ""))
        state.legs = [keep] if keep else []
        state.kept = keep.kind if keep else ""
        if not keep:
            state.expiry = state.far_expiry = ""
            state.deployed = state.net_points = state.entry_delta = 0.0
        state.save(self.state_path)

    def watch(self) -> None:
        state = self.state
        if not state.legs:
            return
        quotes = self.kite.quotes([leg.key for leg in state.legs])
        for leg in state.legs:
            price = ltp(quotes.get(leg.key, {}))
            if price > 0:
                leg.last = price
        now = now_ist()
        if state.kept:
            if expiry_due(now, date.fromisoformat(state.legs[0].expiry)):
                self.close_legs(quotes, "KEPT_EXPIRY")
            return
        bought = {leg.kind: leg.last for leg in state.legs if leg.side > 0}
        side = stop_side(bought["CE"], bought["PE"])
        if expiry_due(now, date.fromisoformat(state.expiry)):
            self.close_legs(quotes, "EXPIRY")
        elif side:
            keep = next(leg for leg in state.legs if leg.side < 0 and leg.kind == side and leg.expiry == state.far_expiry)
            self.close_legs(quotes, "CALL_STOP" if side == "CE" else "PUT_STOP", keep)

    # -------------------------------------------------- session
    def run_session(self) -> None:
        today = now_ist().date()
        if today.weekday() >= 5 or now_ist().time() >= MARKET_CLOSE:
            self.log("Market closed: nothing to do.")
            return
        self.clear_stop_request()
        self.log("Session started (Delta Calendar, paper trading, virtual money, no real orders).")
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
                self.watch()                 # exits first: an expiry makes room for the next position
                if not self.state.legs and time.time() >= self.next_try and ENTRY_FROM <= now_ist().time() <= ENTRY_UNTIL:
                    self.open_position(spot)
                if time.time() - last_mark >= LIVE_MARK_SECONDS:
                    self.mark_live(spot)
                    last_mark = time.time()
            except Exception as exc:  # keep the session alive; the next poll retries
                self.log(f"ERROR {type(exc).__name__}: {exc}")
                time.sleep(10)
            time.sleep(POLL_SECONDS)
        self.end_of_day(today, spot)


# ===================================================================== entry points

def report(out_dir: Path = OUT_DIR) -> None:
    state = State.load(out_dir / "state.json")
    print("DELTA CALENDAR PAPER ACCOUNT (virtual money)")
    print(f"  equity : Rs {state.equity():,.0f} ({(state.equity() / state.capital - 1) * 100:+.2f}%)   "
          f"booked Rs {state.realized:,.0f}   charges Rs {state.costs:,.0f}   positions taken {state.trades}")
    if state.legs:
        print(f"  open   : " + (f"only the far sold {state.kept}, held to {state.far_expiry}" if state.kept
                               else f"all six legs, expiries {state.expiry} / {state.far_expiry}") + f", open P&L Rs {state.unrealized():+,.0f}")
    for leg in state.legs:
        print(f"           {'BOUGHT' if leg.side > 0 else 'SOLD  '} {leg.symbol} qty {leg.qty} @ {leg.entry:.2f}, now {leg.last:.2f}")


def check() -> int:
    """The position the bot would open right now, every rule with pass/fail, without trading."""
    kite = connect(wait_until_close=False)
    if kite is None:
        print("No valid Zerodha session.")
        return 1
    bot = DeltaCalendarBot(kite)
    now = now_ist()
    spot = ltp(kite.quotes([SPOT_KEY])[SPOT_KEY])
    p = bot.plan(spot)
    print(f"NIFTY {spot:,.2f}   near expiry {p['near']}   far expiry {p['far']}")
    print(f"  {'✅' if ENTRY_FROM <= now.time() <= ENTRY_UNTIL else '❌'} Entry time {ENTRY_FROM:%H:%M}-{ENTRY_UNTIL:%H:%M} (now {now:%H:%M})")
    for text, ok in p["checks"]:
        print(f"  {'✅' if ok else '❌'} {text}")
    for rule, row, delta, price in p["legs"]:
        print(f"  {'BUY ' if rule.side > 0 else 'SELL'} {row['tradingsymbol']} x{p['qty']} @ {price:.2f}  delta {delta:+.2f}")
    print(f"Net {'credit' if p['net'] >= 0 else 'debit'} {abs(p['net']):.2f} pts, net delta {p['net_delta']:+.2f}, margin Rs {p['margin']:,.0f}. "
          f"Stop-loss: bought call {STOPS['CE']:g}, bought put {STOPS['PE']:g}; else held to {EXIT_TIME:%H:%M} on the near expiry.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--report", action="store_true", help="print the paper account and exit")
    parser.add_argument("--check", action="store_true", help="show the position it would open now, without trading")
    args = parser.parse_args()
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
    DeltaCalendarBot(kite).run_session()
    return 0


if __name__ == "__main__":
    os.environ.setdefault("SHIV_DISABLE_BACKGROUND_TASKS", "1")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    from strategies.trishul_nifty.paper_bot import run_logged
    sys.exit(run_logged(main, OUT_DIR))
