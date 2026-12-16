"""Weekly Earning paper bot: three weekly NIFTY option-selling structures in one account ("all-weather").

PAPER TRADING ONLY: live Zerodha prices, virtual money, no real orders are ever placed (live_bot.py places them).

The three structures from the course transcript the user shared (backtest: strategies/weekly_trio/backtest.py):

    CS   Credit spread    NIFTY at or above its 20-day EMA: bull put spread; below: bear call spread. Sell 1 OTM,
                          buy 1 a width of 2% of NIFTY further out. Short strike: breakeven about 3% from NIFTY.
                          Profit target 50% of the credit.            -> earns when NIFTY goes up / stays (or falls)
    BWB  Broken-wing put  Buy 1 put a wing (1% of NIFTY) above the centre, sell 2 at the centre (0.5% below NIFTY),
         butterfly        buy 1 two wings below. Only for a net credit. Target 50% of the credit.
                                                                      -> earns when NIFTY is flat or drifts down
    CAL  Double calendar  Sell the near-expiry put 1% below and call 1% above NIFTY, buy the same strikes one weekly
                          expiry later. Only when India VIX's 1-year percentile is below 40. Target 25% of the debit.
                                                                      -> earns when NIFTY is sideways, IV steady/up
    ALL  Entry once a week, on the first day the bot runs in that week, at ENTRY_TIME (3:15 pm), for each structure
         that is flat. Short options 7-14 days to expiry. Bought legs are opened before sold legs; on an exit the sold
         legs are bought back first. Targets are checked on every price poll (every few seconds) at the prices the
         exit would fill at, AFTER all charges (entry and exit): a target exit is always a real profit.
         Time exit: 3:15 pm on the last weekday before the short expiry (at once if that was missed).
         No stop-loss [transcript]: every structure has a known maximum loss, shown before entry.
Fills: buys at the best ask, sells at the best bid; full F&O charges. One lot of each structure.

Run (from the project root), every weekday while it should trade or watch the positions:
    python backend/strategies/weekly_earning/paper_bot.py            # today's session, until 3:30 pm
    python backend/strategies/weekly_earning/paper_bot.py --check    # each structure's entry plan now; no trade
    python backend/strategies/weekly_earning/paper_bot.py --report   # the paper account
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time as dt_time, timedelta
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[2]
ROOT_DIR = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from indian_time import now_ist  # noqa: E402
from strategies.blaze_butterfly.paper_bot import (  # noqa: E402  (log, ledger, contracts, margin, live marks, end of day)
    LIVE_MARK_SECONDS, MARKET_CLOSE, MARKET_OPEN, POLL_SECONDS, ButterflyBot,
)
from strategies.trishul_nifty.paper_bot import API, SPOT_KEY, Kite, Leg, charges, connect, fill_price, ltp  # noqa: E402

OUT_DIR = Path(os.getenv("WEEKLY_EARNING_PAPER_DIR") or ROOT_DIR / "paper_trading" / "weekly_earning")
STOP_FILE = "stop.request"           # written by the dashboard's Stop button
NIFTY_TOKEN, VIX_TOKEN = 256265, 264969
VIX_FILE = ROOT_DIR / "data" / "zerodha" / "advisor" / "INDIAVIX.csv"

CAPITAL = 500_000.0
LOTS = 1
RISK_PCT = 1.0                       # shown before entry; a block only with WEEKLY_EARNING_RISK_BLOCK=1
RISK_BLOCK = os.getenv("WEEKLY_EARNING_RISK_BLOCK", "") == "1"
ENTRY_TIME = dt_time(15, 15)
ENTRY_UNTIL = dt_time(15, 28)
EXIT_TIME = dt_time(15, 15)
DTE_MIN, DTE_MAX = 7, 14
EMA_DAYS = 20

WIDTH_PCT = 2.0                      # credit spread width, % of NIFTY
FAR_PCT = 3.0                        # credit spread breakeven distance from NIFTY
CS_TAKE = 0.50
BWB_WING_PCT = 1.0                   # upper wing, % of NIFTY (the lower wing is 2x)
CENTRE_PCT = 0.5                     # butterfly centre below NIFTY
BWB_TAKE = 0.50
CAL_OFFSET_PCT = 1.0                 # calendar strikes, % from NIFTY
CAL_TAKE = 0.25
VIX_PCTL_MAX = 40.0

STRATEGIES = {"CS": "Credit spread", "BWB": "Broken-wing put butterfly", "CAL": "Double calendar"}


# ===================================================================== helpers

def ema(values: list[float], n: int) -> float:
    k, out = 2 / (n + 1), None
    for v in values:
        out = v if out is None else out + k * (v - out)
    return out or 0.0


def round50(x: float) -> float:
    return round(x / 50) * 50


def last_weekday_before(day: date) -> date:
    d = day - timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def week_key(day: date) -> str:
    year, week, _ = day.isocalendar()
    return f"{year}-W{week:02d}"


def vix_percentile(history: list[float], today: float) -> float | None:
    past = history[-252:]
    if today <= 0 or len(past) < 120:
        return None
    return sum(v < today for v in past) / len(past) * 100


# ===================================================================== state

@dataclass
class State:
    capital: float = CAPITAL
    realized: float = 0.0
    costs: float = 0.0
    legs: list[Leg] = field(default_factory=list)       # every open leg; role "<CODE>:<ROLE>", e.g. "CS:SHORT_PE"
    positions: list[dict] = field(default_factory=list)  # one per open structure: code, expiry, credit, target ...
    entered: dict[str, str] = field(default_factory=dict)   # code -> ISO week of its last entry
    started: str = ""
    trades: int = 0
    weekly_plan: dict[str, Any] = field(default_factory=dict)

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
        payload = {**asdict(self), "strategy": "Weekly Earning", "saved_at": now_ist().isoformat(timespec="seconds")}
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        temporary.replace(path)

    def unrealized(self) -> float:
        return sum((leg.last - leg.entry) * leg.side * leg.qty for leg in self.legs)

    def equity(self) -> float:
        return self.capital + self.realized + self.unrealized()

    def position(self, code: str) -> dict | None:
        return next((p for p in self.positions if p["code"] == code), None)

    def legs_of(self, code: str) -> list[Leg]:
        return [leg for leg in self.legs if leg.role.split(":", 1)[0] == code]

    def pnl_of(self, code: str) -> float:
        """The structure's P&L in rupees: its booked part (after charges) plus its open legs."""
        p = self.position(code)
        return (p["booked"] if p else 0.0) + sum((l.last - l.entry) * l.side * l.qty for l in self.legs_of(code))


# ===================================================================== bot

class WeeklyEarningBot(ButterflyBot):
    position_name = "structures"
    mode_label = "paper trading, virtual money, no real orders"

    def __init__(self, kite: Kite, out_dir: Path = OUT_DIR) -> None:
        super().__init__(kite, out_dir)
        self.state = State.load(self.state_path)

    # -------------------------------------------------- clock, log, market data (replaced in tests)
    def now(self) -> datetime:
        return now_ist()

    def stamp(self) -> str:
        return self.now().isoformat(timespec="seconds")

    def log(self, message: str) -> None:
        line = f"[{self.now():%Y-%m-%d %H:%M:%S}] {message}"
        try:
            print(line, flush=True)
        except UnicodeEncodeError:
            print(line.replace("✅", "[yes]").replace("❌", "[no]").encode("ascii", "replace").decode(), flush=True)
        with (self.out / "bot.log").open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")

    def spot(self) -> float:
        price = ltp(self.kite.quotes([SPOT_KEY]).get(SPOT_KEY, {}))
        if price <= 0:
            raise RuntimeError("No NIFTY price")
        return price

    def _daily(self, token: int, days: int) -> list[tuple[date, float]]:
        response = self.kite.session.get(f"{API}/instruments/historical/{token}/day", timeout=30, params={
            "from": (self.now() - timedelta(days=days)).strftime("%Y-%m-%d 00:00:00"),
            "to": self.now().strftime("%Y-%m-%d %H:%M:%S")})
        response.raise_for_status()
        return [(date.fromisoformat(r[0][:10]), float(r[4])) for r in response.json()["data"]["candles"]]

    def nifty_closes(self) -> list[float]:
        """Daily NIFTY closes before today (the trend rule adds today's price)."""
        today = self.now().date()
        try:
            rows = self._daily(NIFTY_TOKEN, 90)
        except Exception:
            rows = self.kite.daily_closes(NIFTY_TOKEN, 90)      # Yahoo NIFTY 50 when the historical API is refused
        return [c for d, c in rows if d < today]

    def vix_history(self) -> tuple[list[float], float]:
        """India VIX daily closes before today, and VIX now."""
        today = self.now().date()
        now_vix = ltp(self.kite.quotes(["NSE:INDIA VIX"]).get("NSE:INDIA VIX", {}))
        try:
            rows = self._daily(VIX_TOKEN, 400)
        except Exception:
            rows = []
            if VIX_FILE.exists():                                 # the Advisory's 5-minute VIX history
                last: dict[date, float] = {}
                with VIX_FILE.open(newline="", encoding="utf-8") as handle:
                    for r in csv.DictReader(handle):
                        last[date.fromisoformat(r["timestamp"][:10])] = float(r["close"])
                rows = sorted(last.items())
        return [c for d, c in rows if d < today], now_vix

    # -------------------------------------------------- contracts
    def expiries(self) -> list[date]:
        return sorted({date.fromisoformat(r["expiry"]) for r in self._contracts() if r["instrument_type"] in ("CE", "PE")})

    def option(self, expiry: date, strike: float, kind: str, exact: bool = False) -> dict | None:
        rows = [r for r in self._contracts() if r["instrument_type"] == kind and r["expiry"] == expiry.isoformat()]
        if not rows:
            return None
        row = min(rows, key=lambda r: (abs(float(r["strike"]) - strike), float(r["strike"])))
        return row if not exact or abs(float(row["strike"]) - strike) < 0.01 else None

    def strikes(self, expiry: date, kind: str) -> list[float]:
        return sorted(float(r["strike"]) for r in self._contracts()
                      if r["instrument_type"] == kind and r["expiry"] == expiry.isoformat())

    def quotes_for(self, rows: list[dict]) -> dict[str, dict]:
        return self.kite.quotes([f"NFO:{r['tradingsymbol']}" for r in rows])

    # -------------------------------------------------- entry plans
    def plan_all(self) -> dict[str, dict]:
        """Each structure's entry now: legs with their fill quotes, credit, max loss, target, and the checks."""
        today = self.now().date()
        spot = self.spot()
        near = [e for e in self.expiries() if DTE_MIN <= (e - today).days <= DTE_MAX]
        expiry = near[0] if near else None
        later = [e for e in self.expiries() if expiry and e > expiry]
        far = later[0] if later else None
        closes = self.nifty_closes()
        trend = ema(closes + [spot], EMA_DAYS) if len(closes) >= EMA_DAYS else 0.0
        common = [(f"Short expiry {expiry:%d %b} is {(expiry - today).days} days away (7–14)" if expiry
                   else "No expiry 7–14 days away", expiry is not None)]
        plans = {"CS": {"checks": list(common)}, "BWB": {"checks": list(common)}, "CAL": {"checks": list(common)}}
        if expiry:
            plans["CS"] = self.plan_credit_spread(spot, expiry, trend, common)
            plans["BWB"] = self.plan_broken_wing(spot, expiry, common)
            plans["CAL"] = self.plan_calendar(spot, expiry, far, common)
        for code, plan in plans.items():
            plan.setdefault("legs", [])
            plan.update(code=code, name=STRATEGIES[code], spot=spot)
            if plan["legs"]:
                lot = plan["lot"]
                risk = plan["max_loss"] * lot
                limit = self.state.capital * RISK_PCT / 100
                plan["checks"].append((f"Max loss ₹{risk:,.0f} a lot vs 1% of capital ₹{limit:,.0f}"
                                       f"{'' if RISK_BLOCK else ' (shown, not a block)'}", risk <= limit or not RISK_BLOCK))
            plan["ok"] = bool(plan["legs"]) and all(ok for _, ok in plan["checks"])
        return plans

    def _leg(self, role: str, row: dict, side: int, units: int, quotes: dict) -> tuple:
        return role, row, side, units, quotes.get(f"NFO:{row['tradingsymbol']}", {})

    def plan_credit_spread(self, spot: float, expiry: date, trend: float, common: list) -> dict:
        checks = list(common)
        bullish = trend <= 0 or spot >= trend
        checks.append((f"NIFTY {spot:,.0f} {'≥' if bullish else '<'} 20-day EMA {trend:,.0f} → "
                       f"{'bull put' if bullish else 'bear call'} spread" if trend else "No 20-day EMA: bull put spread", True))
        kind, sign = ("PE", -1) if bullish else ("CE", 1)
        width = round50(spot * WIDTH_PCT / 100)
        shorts = [s for s in self.strikes(expiry, kind) if 0.01 <= (s - spot) * sign / spot <= 0.06]
        pairs = [(self.option(expiry, s, kind, True), self.option(expiry, s + sign * width, kind, True)) for s in shorts]
        pairs = [(a, b) for a, b in pairs if a and b]
        quotes = self.quotes_for([r for pair in pairs for r in pair])
        best = None
        for short_row, long_row in pairs:
            bid = fill_price(quotes.get(f"NFO:{short_row['tradingsymbol']}", {}), "SELL")
            ask = fill_price(quotes.get(f"NFO:{long_row['tradingsymbol']}", {}), "BUY")
            credit = bid - ask
            if bid <= 0 or ask <= 0 or credit <= 0:
                continue
            short = float(short_row["strike"])
            breakeven = short - credit if bullish else short + credit
            score = abs(abs(breakeven - spot) / spot * 100 - FAR_PCT)
            if best is None or score < best[0]:
                best = (score, short_row, long_row, credit, breakeven)
        if best is None:
            checks.append(("A spread with a credit and breakeven near 3%", False))
            return {"checks": checks}
        _, short_row, long_row, credit, breakeven = best
        checks.append((f"Credit {credit:.1f} pts ({credit / width:.0%} of the {width:.0f} width), "
                       f"breakeven {breakeven:,.0f} ({abs(breakeven / spot - 1) * 100:.1f}% away)", True))
        lot = int(float(short_row["lot_size"]))
        tag = "PE" if bullish else "CE"
        return {"checks": checks, "lot": lot, "expiry": expiry.isoformat(), "far_expiry": "", "credit": credit,
                "max_loss": width - credit, "take": CS_TAKE * credit,
                "note": f"{'bull put' if bullish else 'bear call'} {float(short_row['strike']):.0f}/{float(long_row['strike']):.0f}",
                "legs": [self._leg(f"CS:LONG_{tag}", long_row, +1, lot * LOTS, quotes),
                         self._leg(f"CS:SHORT_{tag}", short_row, -1, lot * LOTS, quotes)]}

    def plan_broken_wing(self, spot: float, expiry: date, common: list) -> dict:
        checks = list(common)
        wing = round50(spot * BWB_WING_PCT / 100)
        centre_row = self.option(expiry, spot * (1 - CENTRE_PCT / 100), "PE")
        if centre_row is None:
            checks.append(("Puts listed for the expiry", False))
            return {"checks": checks}
        centre = float(centre_row["strike"])
        upper_row = self.option(expiry, centre + wing, "PE", True)
        lower_row = self.option(expiry, centre - 2 * wing, "PE", True)
        if not upper_row or not lower_row:
            checks.append((f"Strikes {centre + wing:.0f} and {centre - 2 * wing:.0f} listed", False))
            return {"checks": checks}
        quotes = self.quotes_for([upper_row, centre_row, lower_row])
        px = lambda row, side: fill_price(quotes.get(f"NFO:{row['tradingsymbol']}", {}), side)  # noqa: E731
        credit = 2 * px(centre_row, "SELL") - px(upper_row, "BUY") - px(lower_row, "BUY")
        priced = min(px(centre_row, "SELL"), px(upper_row, "BUY"), px(lower_row, "BUY")) > 0
        checks.append((f"Net credit {credit:+.1f} pts for {centre + wing:.0f}/{centre:.0f}×2/{centre - 2 * wing:.0f} (must be > 0)",
                       priced and credit > 0))
        lot = int(float(centre_row["lot_size"]))
        if not (priced and credit > 0):
            return {"checks": checks}
        return {"checks": checks, "lot": lot, "expiry": expiry.isoformat(), "far_expiry": "", "credit": credit,
                "max_loss": wing - credit, "take": BWB_TAKE * credit,
                "note": f"{centre + wing:.0f}/{centre:.0f}x2/{centre - 2 * wing:.0f} puts",
                "legs": [self._leg("BWB:UPPER_PE", upper_row, +1, lot * LOTS, quotes),
                         self._leg("BWB:LOWER_PE", lower_row, +1, lot * LOTS, quotes),
                         self._leg("BWB:CENTRE_PE", centre_row, -1, 2 * lot * LOTS, quotes)]}

    def plan_calendar(self, spot: float, expiry: date, far: date | None, common: list) -> dict:
        checks = list(common)
        history, vix = self.vix_history()
        pctl = vix_percentile(history, vix)
        checks.append((f"India VIX {vix:.2f}, 1-year percentile {pctl:.0f} (below {VIX_PCTL_MAX:.0f})" if pctl is not None
                       else "India VIX 1-year percentile (not enough VIX history)", pctl is not None and pctl < VIX_PCTL_MAX))
        if far is None:
            checks.append(("A later weekly expiry for the bought legs", False))
            return {"checks": checks}
        put_row = self.option(expiry, spot * (1 - CAL_OFFSET_PCT / 100), "PE")
        call_row = self.option(expiry, spot * (1 + CAL_OFFSET_PCT / 100), "CE")
        far_put = put_row and self.option(far, float(put_row["strike"]), "PE", True)
        far_call = call_row and self.option(far, float(call_row["strike"]), "CE", True)
        if not (put_row and call_row and far_put and far_call):
            checks.append(("The same strikes listed in both expiries", False))
            return {"checks": checks}
        quotes = self.quotes_for([put_row, call_row, far_put, far_call])
        px = lambda row, side: fill_price(quotes.get(f"NFO:{row['tradingsymbol']}", {}), side)  # noqa: E731
        prices = [px(far_put, "BUY"), px(far_call, "BUY"), px(put_row, "SELL"), px(call_row, "SELL")]
        debit = prices[0] + prices[1] - prices[2] - prices[3]
        ok = min(prices) > 0 and debit > 0
        checks.append((f"Debit {debit:.1f} pts for {float(put_row['strike']):.0f}PE / {float(call_row['strike']):.0f}CE, "
                       f"{expiry:%d %b} vs {far:%d %b}", ok))
        lot = int(float(put_row["lot_size"]))
        if not ok:
            return {"checks": checks}
        return {"checks": checks, "lot": lot, "expiry": expiry.isoformat(), "far_expiry": far.isoformat(), "credit": -debit,
                "max_loss": debit, "take": CAL_TAKE * debit,
                "note": f"{float(put_row['strike']):.0f}PE/{float(call_row['strike']):.0f}CE {expiry:%d %b}/{far:%d %b}",
                "legs": [self._leg("CAL:FAR_PE", far_put, +1, lot * LOTS, quotes),
                         self._leg("CAL:FAR_CE", far_call, +1, lot * LOTS, quotes),
                         self._leg("CAL:NEAR_PE", put_row, -1, lot * LOTS, quotes),
                         self._leg("CAL:NEAR_CE", call_row, -1, lot * LOTS, quotes)]}

    # -------------------------------------------------- fills (paper; live_bot.py replaces open_leg / close_leg)
    def _book(self, code: str, amount: float) -> None:
        p = self.state.position(code)
        if p is not None:
            p["booked"] = p.get("booked", 0.0) + amount

    def open_leg(self, row: dict, side: int, role: str, qty: int, quote: dict | None = None) -> Leg:
        state = self.state
        key = f"NFO:{row['tradingsymbol']}"
        quote = quote if quote is not None else self.kite.quotes([key]).get(key, {})
        action = "BUY" if side > 0 else "SELL"
        price = fill_price(quote, action)
        if price <= 0:
            raise RuntimeError(f"No price for {row['tradingsymbol']}")
        kind = row["instrument_type"]
        leg = Leg(role, row["tradingsymbol"], kind, float(row["strike"]), row["expiry"], side, qty, price, self.stamp(), price)
        cost = charges(price, qty, action, kind, self.now().date())
        state.costs += cost
        state.realized -= cost
        self._book(role.split(":", 1)[0], -cost)
        state.legs.append(leg)
        self._ledger({"time": leg.opened, "cycle": f"{role.split(':', 1)[0]}#{state.trades}", "action": "OPEN", "role": role,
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
        self._book(leg.role.split(":", 1)[0], pnl - cost)
        state.legs.remove(leg)
        self._ledger({"time": self.stamp(), "cycle": f"{leg.role.split(':', 1)[0]}#{state.trades}", "action": "CLOSE",
                      "role": f"{leg.role}:{reason}", "symbol": leg.symbol, "side": action, "qty": leg.qty,
                      "price": price, "ltp": ltp(quote), "charges": round(cost, 2), "realized_pnl": round(pnl - cost, 2)})
        self.log(f"  CLOSE {action:4} {leg.symbol} x{leg.qty} @ {price:.2f}  [{leg.role}]  P&L Rs {pnl - cost:+,.0f}")
        return pnl - cost

    # -------------------------------------------------- open / close one structure
    def open_structure(self, plan: dict) -> None:
        state = self.state
        code = plan["code"]
        state.trades += 1
        state.entered[code] = week_key(self.now().date())
        margin = self.margin_of([(row, side, qty) for _, row, side, qty, _ in plan["legs"]])
        state.positions.append({"code": code, "name": plan["name"], "opened": self.stamp(), "expiry": plan["expiry"],
                                "far_expiry": plan["far_expiry"], "credit": round(plan["credit"], 2),
                                "max_loss": round(plan["max_loss"], 2), "take": round(plan["take"], 2), "lot": plan["lot"] * LOTS,
                                "spot": plan["spot"], "note": plan["note"], "margin": round(margin, 2), "booked": 0.0})
        self.log(f"OPEN {plan['name']}: {plan['note']}, expiry {plan['expiry']}. "
                 f"{'Credit' if plan['credit'] > 0 else 'Debit'} {abs(plan['credit']):.1f} pts, max loss {plan['max_loss']:.1f} pts "
                 f"(Rs {plan['max_loss'] * plan['lot'] * LOTS:,.0f}), target {plan['take']:.1f} pts.")
        for role, row, side, qty, quote in sorted(plan["legs"], key=lambda leg: 0 if leg[2] > 0 else 1):   # buys first
            self.open_leg(row, side, role, qty, quote)
        state.save(self.state_path)

    def exit_net(self, code: str, quotes: dict[str, dict]) -> float:
        """The structure's P&L in rupees if closed now: entry charges already booked, plus the legs at their exit
        prices, minus the exit's charges. The target is met only when this reaches it, so a target is real profit."""
        p = self.state.position(code)
        if not p:
            return 0.0
        total = p.get("booked", 0.0)
        for leg in self.state.legs_of(code):
            action = "SELL" if leg.side > 0 else "BUY"
            price = fill_price(quotes.get(leg.key, {}), action) or leg.last
            total += (price - leg.entry) * leg.side * leg.qty - charges(price, leg.qty, action, leg.kind, self.now().date())
        return total

    def close_structure(self, code: str, quotes: dict[str, dict], reason: str) -> None:
        state = self.state
        for leg in sorted(state.legs_of(code), key=lambda l: 0 if l.side < 0 else 1):   # sold legs bought back first
            self.close_leg(leg, quotes.get(leg.key, {}), reason)
        p = state.position(code)
        if p is None:
            return
        state.positions.remove(p)
        self.log(f"EXIT {p['name']} ({reason.replace('_', ' ').lower()}): P&L Rs {p['booked']:+,.0f} after charges. "
                 f"Equity Rs {state.equity():,.0f}.")
        path = self.out / "positions.csv"
        row = {"strategy": p["name"], "code": code, "opened": p["opened"][:16], "closed": self.stamp()[:16],
               "expiry": p["expiry"], "note": p["note"], "credit_pts": p["credit"], "max_loss_pts": p["max_loss"],
               "reason": reason, "trade_pnl": round(p["booked"], 2)}
        new = not path.exists()
        with path.open("a", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(row))
            if new:
                writer.writeheader()
            writer.writerow(row)
        state.save(self.state_path)

    def close_all(self, quotes: dict[str, dict], reason: str) -> None:
        """Close every open structure (the dashboard's Exit), then any leg left without one."""
        for code in [p["code"] for p in self.state.positions] + list(STRATEGIES):
            if self.state.legs_of(code) or self.state.position(code):
                self.close_structure(code, quotes, reason)

    def refresh(self) -> dict[str, dict]:
        quotes = self.kite.quotes([leg.key for leg in self.state.legs]) if self.state.legs else {}
        for leg in self.state.legs:
            price = ltp(quotes.get(leg.key, {}))
            if price > 0:
                leg.last = price
        return quotes

    # -------------------------------------------------- the rules, every poll
    def exits_due(self, quotes: dict[str, dict]) -> list[tuple[str, str]]:
        now = self.now()
        due = []
        for p in list(self.state.positions):
            last_day = last_weekday_before(date.fromisoformat(p["expiry"]))
            if now.date() > last_day or (now.date() == last_day and now.time() >= EXIT_TIME):
                due.append((p["code"], "TIME_EXIT"))
            elif self.state.legs_of(p["code"]) and self.exit_net(p["code"], quotes) >= p["take"] * p["lot"]:
                due.append((p["code"], "TARGET"))
            elif not self.state.legs_of(p["code"]):
                due.append((p["code"], "NO_LEGS"))
        return due

    def entry_due(self) -> bool:
        now = self.now()
        return ENTRY_TIME <= now.time() < ENTRY_UNTIL and any(
            self.state.position(code) is None and self.state.entered.get(code) != week_key(now.date()) for code in STRATEGIES)

    def enter(self) -> None:
        week = week_key(self.now().date())
        plans = self.plan_all()
        self.state.weekly_plan = {"time": self.stamp(), "spot": next(iter(plans.values()))["spot"],
                                "plans": {code: {"name": p["name"], "ok": p["ok"], "note": p.get("note", ""),
                                                 "checks": p["checks"]} for code, p in plans.items()}}
        for code, plan in plans.items():
            if self.state.position(code) is not None or self.state.entered.get(code) == week:
                continue
            self.log(f"{plan['name']}: {'ENTRY' if plan['ok'] else 'NO TRADE this week'}")
            for text, ok in plan["checks"]:
                self.log(f"   {'✅' if ok else '❌'} {text}")
            if plan["ok"]:
                self.open_structure(plan)
            else:
                self.state.entered[code] = week        # checked once a week, at the entry time
        self.state.save(self.state_path)

    def step(self) -> None:
        quotes = self.refresh()
        for code, reason in self.exits_due(quotes):
            self.close_structure(code, quotes, reason)
        if self.entry_due():
            self.enter()

    # -------------------------------------------------- session
    def stop_requested(self) -> bool:
        flag = self.out / STOP_FILE
        if not flag.exists():
            return False
        flag.unlink(missing_ok=True)
        self.log("STOPPED from the dashboard. Open positions are kept; nothing is checked until the bot runs again.")
        return True

    def run_session(self) -> None:
        today = now_ist().date()
        (self.out / STOP_FILE).unlink(missing_ok=True)
        if today.weekday() >= 5 or now_ist().time() >= MARKET_CLOSE:
            self.log("Market closed: nothing to do.")
            return
        self.log(f"Session started (Weekly Earning, {self.mode_label}).")
        while now_ist().time() < MARKET_OPEN:
            if self.stop_requested():
                return
            time.sleep(10)
        spot_quote = self.kite.quotes([SPOT_KEY])[SPOT_KEY]
        if str(spot_quote.get("timestamp") or "")[:10] != today.isoformat():
            self.log("No trading today (holiday): NIFTY price was not updated.")
            return
        last_mark, spot = 0.0, ltp(spot_quote)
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


# ===================================================================== entry points

def report(out_dir: Path = OUT_DIR) -> None:
    state = State.load(out_dir / "state.json")
    print("WEEKLY EARNING ACCOUNT")
    print(f"  equity : Rs {state.equity():,.0f} ({(state.equity() / state.capital - 1) * 100:+.2f}%)   "
          f"booked Rs {state.realized:,.0f}   charges Rs {state.costs:,.0f}   structures opened {state.trades}")
    for p in state.positions:
        print(f"  {p['name']}: {p['note']}, expiry {p['expiry']}, P&L Rs {state.pnl_of(p['code']):+,.0f}, target {p['take']:.1f} pts")
        for leg in state.legs_of(p["code"]):
            print(f"      {'BOUGHT' if leg.side > 0 else 'SOLD  '} {leg.symbol} x{leg.qty} @ {leg.entry:.2f}, now {leg.last:.2f}")


def print_plans(bot: WeeklyEarningBot) -> None:
    week = week_key(bot.now().date())
    plans = bot.plan_all()
    for code, plan in plans.items():
        held = bot.state.position(code)
        status = ("open now" if held else "already checked this week" if bot.state.entered.get(code) == week
                  else "would ENTER at 3:15 pm" if plan["ok"] else "NO TRADE")
        print(f"\n{plan['name']} ({status})")
        for text, ok in plan["checks"]:
            print(f"  {'✅' if ok else '❌'} {text}")
        for role, row, side, qty, quote in plan["legs"]:
            print(f"  {'BUY ' if side > 0 else 'SELL'} {row['tradingsymbol']} x{qty} @ {fill_price(quote, 'BUY' if side > 0 else 'SELL'):.2f}  [{role}]")
        if plan["legs"]:
            print(f"  max loss {plan['max_loss']:.1f} pts = Rs {plan['max_loss'] * plan['lot'] * LOTS:,.0f}; target {plan['take']:.1f} pts")


def check() -> int:
    kite = connect(wait_until_close=False)
    if kite is None:
        print("No valid Zerodha session.")
        return 1
    bot = WeeklyEarningBot(kite)
    print(f"Now {bot.now():%Y-%m-%d %H:%M}. Entry {ENTRY_TIME:%H:%M} once a week for each flat structure.")
    print_plans(bot)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--report", action="store_true", help="print the paper account and exit")
    parser.add_argument("--check", action="store_true", help="each structure's entry plan now, without trading")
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
    WeeklyEarningBot(kite).run_session()
    return 0


if __name__ == "__main__":
    os.environ.setdefault("SHIV_DISABLE_BACKGROUND_TASKS", "1")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if "--check" in sys.argv or "--report" in sys.argv:
        sys.exit(main())
    from strategies.trishul_nifty.paper_bot import run_logged
    sys.exit(run_logged(main, OUT_DIR))
