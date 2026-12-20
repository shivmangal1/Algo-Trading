"""Blaze Butterfly paper bot: a broken-wing NIFTY put butterfly, entered on Monday near the close.

PAPER TRADING ONLY: live Zerodha prices, virtual money, no real orders are ever placed.

Rules (from the strategy's slide: NIFTY, 5 days, bi-weekly expiry, Monday 8 DTE):
    ENTRY     Monday 3:16 pm (the slide's backtest time; its live 3:30-3:35 pm is after NSE's 3:30 close).
              NIFTY PUTS of NEXT week's expiry (Monday -> the Tuesday 8 days later: 8 DTE).
    LEGS      ATM = strike nearest to NIFTY spot (spot 23,000 -> 22,800 / 22,600 x2 / 22,200):
                  BUY  1 lot  put 200 points OTM   (ATM - 200)
                  SELL 2 lots put 400 points OTM   (ATM - 400)
                  BUY  1 lot  put 800 points OTM   (ATM - 800)
    LIMITS    net credit <= 0.6%, net debit <= 0.7% of deployed capital.
              Outside the limits: all three strikes move 100 points further OTM, up to MAX_SHIFT
              (the slide does not say how; "move the strikes" is from the video summary). No fit -> no trade.
    CAPITAL   deployed capital = Zerodha's basket margin for the 4 lots (MARGIN_PER_LOT when it can't be read).
    EXITS     (checked every few seconds on live prices; no adjustments)
              TARGET     open P&L >= +1% of deployed capital
              STOP-LOSS  open P&L <= -1% of deployed capital
              TIME       still open at 3:16 pm on the day before expiry (5 trading days) -> closed,
                         then that Monday's new entry
Fills: buys at the best ask, sells at the best bid (LTP when the book is empty); charges as the other bots.

Run (from the project root or backend), every weekday while it should trade or watch a position:
    python backend/strategies/blaze_butterfly/paper_bot.py            # today's session, until 3:30 pm
    python backend/strategies/blaze_butterfly/paper_bot.py --check    # the butterfly it would build now, no trade
    python backend/strategies/blaze_butterfly/paper_bot.py --report   # the paper account
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import date, time as dt_time, timedelta
from pathlib import Path
from typing import Any, Sequence

BACKEND_DIR = Path(__file__).resolve().parents[2]
ROOT_DIR = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from indian_time import now_ist  # noqa: E402
from strategies.session_control import SessionControl  # noqa: E402
from strategies.trishul_nifty.paper_bot import (  # noqa: E402  (read-only Zerodha client, fills, charges)
    API, SPOT_KEY, Kite, Leg, charges, connect, fill_price, ltp, nearest_strike,
)

OUT_DIR = Path(os.getenv("BLAZE_BUTTERFLY_PAPER_DIR") or ROOT_DIR / "paper_trading" / "blaze_butterfly")
VIX_KEY = "NSE:INDIA VIX"        # shown for information only; the slide has no VIX rule
CAPITAL = 1_000_000.0            # virtual money, as in the backtest (backtest.py)
MARGIN_PER_LOT = 80_000.0        # per butterfly (Opstra showed Rs 79,798 on 9 Dec 2026); used when Zerodha's
                                 # margin can't be read
LOTS = int(CAPITAL // MARGIN_PER_LOT)    # butterflies (1-2-1 lots each): Rs 10 lakh -> 12
OTM_BUY_NEAR = 200.0             # points below ATM: bought 1x
OTM_SELL = 400.0                 # sold 2x
OTM_BUY_FAR = 800.0              # bought 1x
SHIFT_STEP = 100.0               # strikes move this much further OTM when outside the limits
MAX_SHIFT = 400.0
MAX_CREDIT_PCT = 0.6             # of deployed capital
MAX_DEBIT_PCT = 0.7
TARGET_PCT = 1.0                 # of deployed capital, on the open P&L
STOP_PCT = 1.0
ENTRY_DAY = 0                    # Monday
ENTRY_TIME = dt_time(15, 16)
ENTRY_END = dt_time(15, 29)
MARKET_OPEN = dt_time(9, 15)
MARKET_CLOSE = dt_time(15, 30)
POLL_SECONDS = 3.0
LIVE_MARK_SECONDS = 30.0


# ===================================================================== rules (pure, tested)

def pick_expiry(expiries: Sequence[date], today: date) -> date:
    """Next week's expiry: the one after the current week's (the first expiry on or after today)."""
    ahead = sorted(e for e in set(expiries) if e >= today)
    if len(ahead) < 2:
        raise ValueError("No NIFTY expiry after the current week's")
    return ahead[1]


def strikes_for(atm: float, shift: float = 0.0) -> tuple[float, float, float]:
    """(near bought, sold x2, far bought) put strikes: ATM-200, ATM-400, ATM-800, all moved `shift` further OTM."""
    return atm - OTM_BUY_NEAR - shift, atm - OTM_SELL - shift, atm - OTM_BUY_FAR - shift


def net_premium(near: float, body: float, far: float) -> float:
    """Points received per unit (positive = credit, negative = debit): sell 2 body, buy 1 near and 1 far."""
    return 2 * body - near - far


def limits_check(net_points: float, qty: int, deployed: float) -> list[tuple[str, bool]]:
    """Both premium limits, each with pass/fail (net_points: + credit / - debit per unit)."""
    amount = net_points * qty
    credit, debit = max(amount, 0.0), max(-amount, 0.0)
    max_credit, max_debit = deployed * MAX_CREDIT_PCT / 100, deployed * MAX_DEBIT_PCT / 100
    return [
        (f"Credit Rs {credit:,.0f} <= {MAX_CREDIT_PCT:g}% of capital (Rs {max_credit:,.0f})", credit <= max_credit),
        (f"Debit Rs {debit:,.0f} <= {MAX_DEBIT_PCT:g}% of capital (Rs {max_debit:,.0f})", debit <= max_debit),
    ]


def shifts_to_try() -> list[float]:
    """How far further OTM the strikes are moved, in the order tried: 0, 100, ... MAX_SHIFT."""
    return [i * SHIFT_STEP for i in range(int(MAX_SHIFT // SHIFT_STEP) + 1)]


def exit_reason(pnl: float, deployed: float) -> str | None:
    """TARGET at +TARGET_PCT, STOP_LOSS at -STOP_PCT of deployed capital (open P&L in rupees)."""
    if pnl >= deployed * TARGET_PCT / 100:
        return "TARGET"
    if pnl <= -deployed * STOP_PCT / 100:
        return "STOP_LOSS"
    return None


def time_exit_due(today: date, expiry: date, clock: dt_time) -> bool:
    """Still open at ENTRY_TIME on the day before expiry (or later): close it."""
    return today >= expiry - timedelta(days=1) and clock >= ENTRY_TIME


def is_entry_time(today: date, clock: dt_time) -> bool:
    return today.weekday() == ENTRY_DAY and ENTRY_TIME <= clock <= ENTRY_END


def put_chain(instruments: Sequence[dict], expiry: date) -> dict[float, dict]:
    """Strike -> PE row of one expiry."""
    return {float(r["strike"]): r for r in instruments
            if r["instrument_type"] == "PE" and r.get("segment", "NFO-OPT") == "NFO-OPT"
            and r["expiry"] == expiry.isoformat()}


def plan(instruments: Sequence[dict], spot: float, today: date, price_of, margin_of=None) -> dict[str, Any]:
    """The butterfly to open now.

    `price_of(rows)` returns {tradingsymbol: (buy fill, sell fill)}; `margin_of(legs)` returns the deployed capital
    (rupees) of [(row, side, qty)], or 0 when unknown (then MARGIN_PER_LOT * LOTS is used).
    Returns {"ok", "expiry", "atm", "shift", "strikes", "legs": [(row, side, lots_factor, price)], "net", "qty",
    "deployed", "checks", "tried"}.
    """
    expiries = {date.fromisoformat(r["expiry"]) for r in instruments
                if r["instrument_type"] == "PE" and r.get("segment", "NFO-OPT") == "NFO-OPT"}
    expiry = pick_expiry(sorted(expiries), today)
    chain = put_chain(instruments, expiry)
    atm = nearest_strike(sorted(chain), spot)
    tried: list[str] = []
    last: dict[str, Any] = {}
    for shift in shifts_to_try():
        strikes = strikes_for(atm, shift)
        label = f"{strikes[0]:g} / {strikes[1]:g} x2 / {strikes[2]:g}"
        if not all(s in chain for s in strikes):
            tried.append(f"{label}: strike missing")
            continue
        rows = [chain[s] for s in strikes]
        prices = price_of(rows)
        near_buy = prices[rows[0]["tradingsymbol"]][0]
        body_sell = prices[rows[1]["tradingsymbol"]][1]
        far_buy = prices[rows[2]["tradingsymbol"]][0]
        if min(near_buy, body_sell, far_buy) <= 0:
            tried.append(f"{label}: no price")
            continue
        qty = int(float(rows[0]["lot_size"])) * LOTS
        deployed = (margin_of([(rows[0], +1, qty), (rows[1], -1, 2 * qty), (rows[2], +1, qty)]) if margin_of else 0.0) \
            or MARGIN_PER_LOT * LOTS
        net = net_premium(near_buy, body_sell, far_buy)
        checks = limits_check(net, qty, deployed)
        last = {"expiry": expiry, "atm": atm, "shift": shift, "strikes": strikes, "qty": qty, "net": net,
                "deployed": deployed, "checks": checks,
                "legs": [(rows[0], +1, 1, near_buy), (rows[1], -1, 2, body_sell), (rows[2], +1, 1, far_buy)]}
        ok = all(passed for _, passed in checks)
        tried.append(f"{label}: {'credit' if net >= 0 else 'debit'} {abs(net):.2f} pts (Rs {abs(net) * qty:,.0f}), "
                     f"capital Rs {deployed:,.0f} -> {'OK' if ok else 'outside the limits'}")
        if ok:
            return {**last, "ok": True, "tried": tried}
    return {"expiry": expiry, "atm": atm, **last, "ok": False, "tried": tried}


# ===================================================================== state

@dataclass
class State:
    capital: float = CAPITAL
    realized: float = 0.0
    costs: float = 0.0
    legs: list[Leg] = field(default_factory=list)
    started: str = ""
    expiry: str = ""                  # of the open butterfly
    shift: float = 0.0                # how far the strikes were moved further OTM
    deployed: float = 0.0             # its deployed capital (margin); target and stop are 1% of it
    net_points: float = 0.0           # + credit / - debit per unit at entry
    target: float = 0.0               # rupees of open P&L
    stop: float = 0.0
    trades: int = 0
    last_entry_day: str = ""          # the Monday the last entry decision was made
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
        payload = {**asdict(self), "strategy": "Blaze Butterfly",
                   "saved_at": now_ist().isoformat(timespec="seconds")}
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        from atomic_file import replace_file
        replace_file(temporary, path)

    def unrealized(self) -> float:
        return sum((leg.last - leg.entry) * leg.side * leg.qty for leg in self.legs)

    def equity(self) -> float:
        return self.capital + self.realized + self.unrealized()


# ===================================================================== bot

class ButterflyBot(SessionControl):        # also the base of Delta Calendar, Straddle Trend and Weekly Earning
    position_name = "butterfly"

    def __init__(self, kite: Kite, out_dir: Path = OUT_DIR) -> None:
        self.kite = kite
        self.out = out_dir
        self.out.mkdir(parents=True, exist_ok=True)
        self.state_path = self.out / "state.json"
        self.state = State.load(self.state_path)
        self.instruments: list[dict] | None = None

    def log(self, message: str) -> None:
        line = f"[{now_ist():%Y-%m-%d %H:%M:%S}] {message}"
        print(line, flush=True)
        with (self.out / "bot.log").open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")

    def _ledger(self, row: dict) -> None:
        path = self.out / "trades.csv"
        new = not path.exists()
        with path.open("a", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(row))
            if new:
                writer.writeheader()
            writer.writerow(row)

    def _contracts(self) -> list[dict]:
        if self.instruments is None:
            self.instruments = self.kite.nfo_instruments(self.out / "cache")
        return self.instruments

    def price_of(self, rows: Sequence[dict]) -> dict[str, tuple[float, float]]:
        keys = [f"NFO:{r['tradingsymbol']}" for r in rows]
        quotes = self.kite.quotes(keys)
        return {r["tradingsymbol"]: (fill_price(quotes.get(k, {}), "BUY"), fill_price(quotes.get(k, {}), "SELL"))
                for r, k in zip(rows, keys)}

    def vix(self) -> float:
        try:
            return ltp(self.kite.quotes([VIX_KEY]).get(VIX_KEY, {}))
        except Exception:  # information only
            return 0.0

    def margin_of(self, legs: Sequence[tuple[dict, int, int]]) -> float:
        """Zerodha's margin for the whole basket (a read-only margin calculation, no order); 0 when unavailable."""
        orders = [{"exchange": "NFO", "tradingsymbol": row["tradingsymbol"], "transaction_type": "BUY" if side > 0 else "SELL",
                   "variety": "regular", "product": "NRML", "order_type": "MARKET", "quantity": qty, "price": 0}
                  for row, side, qty in legs]
        try:
            response = self.kite.session.post(f"{API}/margins/basket", params={"consider_positions": "false"},
                                              json=orders, timeout=20)
            response.raise_for_status()
            data = response.json().get("data") or {}
            return float((data.get("final") or data.get("initial") or {}).get("total") or 0.0)
        except Exception:
            return 0.0

    # -------------------------------------------------- trading
    def open_butterfly(self) -> None:
        today = now_ist().date()
        spot = ltp(self.kite.quotes([SPOT_KEY])[SPOT_KEY])
        vix = self.vix()
        p = plan(self._contracts(), spot, today, self.price_of, self.margin_of)
        self.state.last_entry_day = today.isoformat()      # decided: one entry decision per Monday
        self.state.last_plan = {
            "time": now_ist().isoformat(timespec="seconds"), "spot": spot, "vix": vix, "ok": p["ok"],
            "expiry": str(p.get("expiry", "")), "atm": p.get("atm"), "shift": p.get("shift"),
            "deployed": p.get("deployed"), "tried": p["tried"], "checks": [[text, ok] for text, ok in p.get("checks", [])],
        }
        self.log(f"Monday entry: NIFTY {spot:,.2f}, VIX {vix:.2f}, ATM {p.get('atm')}, expiry {p.get('expiry')}. "
                 + "; ".join(p["tried"]))
        if not p["ok"]:
            self.log("NO TRADE this week: no butterfly inside the credit/debit limits.")
            self.state.save(self.state_path)
            return
        deployed = p["deployed"]
        self.state.trades += 1
        cycle = f"{today:%Y-%m-%d}#{self.state.trades}"
        legs = []
        for row, side, factor, price in p["legs"]:
            qty = p["qty"] * factor
            action = "BUY" if side > 0 else "SELL"
            leg = Leg(f"{action}_PE_{row['strike']}", row["tradingsymbol"], "PE", float(row["strike"]), row["expiry"],
                      side, qty, price, now_ist().isoformat(timespec="seconds"), price)
            cost = charges(price, qty, action, "PE")
            self.state.costs += cost
            self.state.realized -= cost
            legs.append(leg)
            self._ledger({"time": leg.opened, "cycle": cycle, "action": "OPEN", "role": leg.role,
                          "symbol": leg.symbol, "side": action, "qty": qty, "price": price, "ltp": price,
                          "charges": round(cost, 2), "realized_pnl": round(-cost, 2)})
        self.state.legs = legs
        self.state.expiry, self.state.shift, self.state.net_points = str(p["expiry"]), p["shift"], round(p["net"], 2)
        self.state.deployed = round(deployed, 2)
        self.state.target = round(deployed * TARGET_PCT / 100, 2)
        self.state.stop = round(-deployed * STOP_PCT / 100, 2)
        self.log(f"OPEN butterfly {p['expiry']}: " + ", ".join(
            f"{'BUY' if leg.side > 0 else 'SELL'} {leg.symbol} x{leg.qty} @ {leg.entry:.2f}" for leg in legs)
                 + f" | net {'credit' if p['net'] >= 0 else 'debit'} {abs(p['net']):.2f} pts; "
                   f"capital Rs {deployed:,.0f}, target Rs {self.state.target:+,.0f}, stop Rs {self.state.stop:+,.0f}")
        self.state.save(self.state_path)

    def close_butterfly(self, quotes: dict[str, dict], reason: str) -> None:
        total = 0.0
        cycle = f"{self.state.legs[0].opened[:10]}#{self.state.trades}"
        for leg in self.state.legs:
            quote = quotes.get(leg.key, {})
            action = "SELL" if leg.side > 0 else "BUY"
            price = fill_price(quote, action) or leg.last
            pnl = (price - leg.entry) * leg.side * leg.qty
            cost = charges(price, leg.qty, action, "PE")
            self.state.costs += cost
            self.state.realized += pnl - cost
            total += pnl - cost
            self._ledger({"time": now_ist().isoformat(timespec="seconds"), "cycle": cycle, "action": "CLOSE",
                          "role": reason, "symbol": leg.symbol, "side": action, "qty": leg.qty, "price": price,
                          "ltp": ltp(quote), "charges": round(cost, 2), "realized_pnl": round(pnl - cost, 2)})
        self.log(f"CLOSE butterfly ({reason.replace('_', ' ').lower()}): P&L Rs {total:+,.0f} after charges.")
        self.state.legs = []
        self.state.expiry, self.state.shift, self.state.deployed = "", 0.0, 0.0
        self.state.net_points, self.state.target, self.state.stop = 0.0, 0.0, 0.0
        self.state.save(self.state_path)

    def watch_position(self) -> None:
        if not self.state.legs:
            return
        quotes = self.kite.quotes([leg.key for leg in self.state.legs])
        for leg in self.state.legs:
            price = ltp(quotes.get(leg.key, {}))
            if price > 0:
                leg.last = price
        now = now_ist()
        if time_exit_due(now.date(), date.fromisoformat(self.state.expiry), now.time()):
            self.close_butterfly(quotes, "TIME_EXIT")
            return
        reason = exit_reason(self.state.unrealized(), self.state.deployed or MARGIN_PER_LOT * LOTS)
        if reason:
            self.close_butterfly(quotes, reason)

    def mark_live(self, spot: float) -> None:
        self.state.save(self.state_path)
        live = {"time": now_ist().isoformat(timespec="seconds"), "spot": spot,
                "unrealized": round(self.state.unrealized(), 2), "equity": round(self.state.equity(), 2),
                "positions": len(self.state.legs)}
        (self.out / "live.json").write_text(json.dumps(live), encoding="utf-8")

    def end_of_day(self, today: date, spot: float) -> None:
        equity = self.state.equity()
        row = {"date": today.isoformat(), "nifty": spot, "open_legs": len(self.state.legs),
               "realized": round(self.state.realized, 2), "costs": round(self.state.costs, 2),
               "equity": round(equity, 2), "return_pct": round((equity / self.state.capital - 1) * 100, 2)}
        path = self.out / "daily.csv"
        rows = []
        if path.exists():
            with path.open(newline="", encoding="utf-8") as handle:
                rows = [r for r in csv.DictReader(handle) if r["date"] != row["date"]]
        rows.append({k: str(v) for k, v in row.items()})
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(row))
            writer.writeheader()
            writer.writerows(rows)
        self.mark_live(spot)
        self.log(f"END OF DAY: {f'{self.position_name} open' if self.state.legs else 'flat'}, "
                 f"equity Rs {equity:,.0f} ({row['return_pct']:+.2f}%).")

    # -------------------------------------------------- session
    def run_session(self) -> None:
        today = now_ist().date()
        if today.weekday() >= 5 or now_ist().time() >= MARKET_CLOSE:
            self.log("Market closed: nothing to do.")
            return
        self.clear_stop_request()
        self.log("Session started (Blaze Butterfly, paper trading, virtual money, no real orders).")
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
                self.watch_position()          # exits first: Monday's time exit frees the slot for the new entry
                if (not self.state.legs and self.state.last_entry_day != today.isoformat()
                        and is_entry_time(today, now_ist().time())):
                    self.open_butterfly()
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
    print("BLAZE BUTTERFLY PAPER ACCOUNT (virtual money)")
    print(f"  equity : Rs {state.equity():,.0f} ({(state.equity() / state.capital - 1) * 100:+.2f}%)   "
          f"booked Rs {state.realized:,.0f}   charges Rs {state.costs:,.0f}   butterflies {state.trades}")
    if state.legs:
        print(f"  open   : expiry {state.expiry}, capital Rs {state.deployed:,.0f}, open P&L Rs {state.unrealized():+,.0f} "
              f"(target Rs {state.target:+,.0f}, stop Rs {state.stop:+,.0f})")
    for leg in state.legs:
        print(f"           {'BOUGHT' if leg.side > 0 else 'SOLD  '} {leg.symbol} qty {leg.qty} @ {leg.entry:.2f}, now {leg.last:.2f}")


def check() -> int:
    """The butterfly the bot would open right now, every rule with pass/fail, without trading."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    kite = connect(wait_until_close=False)
    if kite is None:
        print("No valid Zerodha session.")
        return 1
    bot = ButterflyBot(kite, OUT_DIR)
    now = now_ist()
    spot = ltp(kite.quotes([SPOT_KEY])[SPOT_KEY])
    vix = bot.vix()
    p = plan(bot._contracts(), spot, now.date(), bot.price_of, bot.margin_of)
    expiry = p.get("expiry")
    dte = (expiry - now.date()).days if expiry else 0
    print(f"NIFTY {spot:,.2f}   India VIX {vix:.2f} (info)   ATM {p.get('atm')}   next week's expiry {expiry} ({dte} DTE)")
    print(f"  {'✅' if now.weekday() == ENTRY_DAY else '❌'} Entry day is Monday (today {now:%A})")
    print(f"  {'✅' if is_entry_time(now.date(), now.time()) else '❌'} Entry time {ENTRY_TIME:%H:%M}-{ENTRY_END:%H:%M} (now {now:%H:%M})")
    for line in p["tried"]:
        print(f"     {line}")
    for text, ok in p.get("checks", []):
        print(f"  {'✅' if ok else '❌'} {text}")
    if p.get("legs"):
        print("Butterfly:" if p["ok"] else "Last butterfly tried (outside the limits):")
        for row, side, factor, price in p["legs"]:
            print(f"  {'BUY ' if side > 0 else 'SELL'} {row['tradingsymbol']} x{p['qty'] * factor} @ {price:.2f}")
    deployed = p.get("deployed") or MARGIN_PER_LOT * LOTS
    print(f"Deployed capital Rs {deployed:,.0f}. Exits: target Rs {deployed * TARGET_PCT / 100:+,.0f}, stop Rs {-deployed * STOP_PCT / 100:+,.0f} on the open P&L; "
          f"time exit {ENTRY_TIME:%H:%M} the day before expiry.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--report", action="store_true", help="print the paper account and exit")
    parser.add_argument("--check", action="store_true", help="show the butterfly it would open now, without trading")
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
    ButterflyBot(kite).run_session()
    return 0


if __name__ == "__main__":
    os.environ.setdefault("SHIV_DISABLE_BACKGROUND_TASKS", "1")
    from strategies.trishul_nifty.paper_bot import run_logged
    sys.exit(run_logged(main, OUT_DIR))
