"""OM paper bot: a trend-filtered NIFTY weekly credit spread (2 legs), held up to 5 trading days.

PAPER TRADING ONLY: live Zerodha prices, virtual money, no real orders are ever placed.

Rules
    TREND     Monday 3:15 pm, NIFTY's daily 20 and 50 EMA with the live price as today's close:
                  BULL  NIFTY > 50 EMA and 20 EMA > 50 EMA  -> BULL PUT SPREAD  (sell put, buy put 200 lower)
                  BEAR  NIFTY < 50 EMA and 20 EMA < 50 EMA  -> BEAR CALL SPREAD (sell call, buy call 200 higher)
                  otherwise no trade that week (a Monday holiday also skips the week).
    SPREAD    Expiry: the one after the current week's (Monday -> Tuesday 8 days later, 8 DTE).
              Sold strike: nearest to 1.5% OTM (NIFTY 25,000 -> put 24,625 -> 24,600). Bought: 200 points further OTM.
              Net credit must be 35-80 points (less: not worth the risk; more: volatility too high) -> else no trade.
    SIZE      Lots so that the stop-loss loses at most 2% of capital: lots = 2% x capital / (credit x lot size),
              at most MAX_LOTS (Rs 10 lakh, credit 50, lot 65 -> 6 lots).
    EXITS     (no adjustments)
              TARGET      spread worth <= 50% of the credit (checked every few seconds)
              STOP_LOSS   spread worth >= 2x the credit: a loss about equal to the credit (every few seconds)
              TREND_EXIT  3:15 pm on any day NIFTY is on the wrong side of its 20 EMA (below for BULL, above for BEAR)
              TIME_EXIT   3:15 pm on the day before expiry (5 trading days), then that Monday's new entry
Fills: buys at the best ask, sells at the best bid (LTP when the book is empty); charges as the other bots.

Run (from the project root or backend), every weekday:
    python backend/strategies/om/paper_bot.py            # today's session, until 3:30 pm
    python backend/strategies/om/paper_bot.py --check    # trend and the spread it would open now, no trade
    python backend/strategies/om/paper_bot.py --report   # the paper account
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
    SPOT_KEY, SPOT_TOKEN, Kite, Leg, charges, connect, ema_with_price, fill_price, ltp, nearest_strike,
)

OUT_DIR = Path(os.getenv("OM_PAPER_DIR") or ROOT_DIR / "paper_trading" / "om")
CAPITAL = 1_000_000.0
RISK_PCT = 2.0                   # of capital, lost when the stop-loss is hit
MAX_LOTS = 10
EMA_FAST, EMA_SLOW = 20, 50
OTM_PCT = 1.5                    # sold strike this far from NIFTY
WIDTH = 200.0                    # bought strike this much further OTM
MIN_CREDIT, MAX_CREDIT = 35.0, 80.0
TARGET_KEEP = 0.5                # exit when the spread is worth 50% of the credit
STOP_MULT = 2.0                  # exit when the spread is worth 2x the credit
ENTRY_DAY = 0                    # Monday
DECISION_TIME = dt_time(15, 15)  # entry, trend exit and time exit
DECISION_END = dt_time(15, 29)
MARKET_OPEN = dt_time(9, 15)
MARKET_CLOSE = dt_time(15, 30)
POLL_SECONDS = 3.0
LIVE_MARK_SECONDS = 30.0


# ===================================================================== rules (pure, tested)

def trend_checks(spot: float, ema20: float, ema50: float) -> dict[str, list[tuple[str, bool]]]:
    """Every condition of both sides, each with pass/fail."""
    return {
        "BULL": [(f"NIFTY {spot:,.2f} > 50 EMA {ema50:,.2f}", spot > ema50),
                 (f"20 EMA {ema20:,.2f} > 50 EMA {ema50:,.2f}", ema20 > ema50)],
        "BEAR": [(f"NIFTY {spot:,.2f} < 50 EMA {ema50:,.2f}", spot < ema50),
                 (f"20 EMA {ema20:,.2f} < 50 EMA {ema50:,.2f}", ema20 < ema50)],
    }


def trend_signal(checks: dict[str, list[tuple[str, bool]]]) -> str | None:
    """"BULL" (bull put spread), "BEAR" (bear call spread) or None (mixed: no trade)."""
    for side in ("BULL", "BEAR"):
        if all(ok for _, ok in checks[side]):
            return side
    return None


def option_kind(side: str) -> str:
    return "PE" if side == "BULL" else "CE"


def spread_strikes(side: str, spot: float, strikes: Sequence[float]) -> tuple[float, float]:
    """(sold, bought): sold nearest to OTM_PCT out of the money (a tie goes further OTM), bought WIDTH further out."""
    if side == "BULL":
        target = round(spot * (1 - OTM_PCT / 100), 2)
        sold = min(strikes, key=lambda k: (abs(k - target), k))       # tie -> the lower put
        return sold, sold - WIDTH
    target = round(spot * (1 + OTM_PCT / 100), 2)
    sold = min(strikes, key=lambda k: (abs(k - target), -k))          # tie -> the higher call
    return sold, sold + WIDTH


def spread_by_credit(side: str, spot: float, prices: dict[float, float], target: float = 40.0,
                     min_otm_pct: float = 1.0) -> tuple[float, float, float] | None:
    """Variant (backtest only for now): the spread whose credit is nearest `target`, sold strike at least
    `min_otm_pct` OTM, credit inside MIN_CREDIT..MAX_CREDIT. `prices`: strike -> price of that side's options.
    Returns (sold, bought, credit) or None."""
    best = None
    for sold, price in prices.items():
        otm = (spot - sold) / spot * 100 if side == "BULL" else (sold - spot) / spot * 100
        bought = sold - WIDTH if side == "BULL" else sold + WIDTH
        if otm < min_otm_pct or prices.get(bought, 0) <= 0 or price <= 0:
            continue
        credit = price - prices[bought]
        if not MIN_CREDIT <= credit <= MAX_CREDIT:
            continue
        key = (abs(credit - target), -otm)          # nearest the target; a tie -> further OTM
        if best is None or key < best[0]:
            best = (key, (sold, bought, credit))
    return best[1] if best else None


def credit_checks(credit: float) -> list[tuple[str, bool]]:
    return [(f"Credit {credit:.2f} >= {MIN_CREDIT:g} points", credit >= MIN_CREDIT),
            (f"Credit {credit:.2f} <= {MAX_CREDIT:g} points", credit <= MAX_CREDIT)]


def lots_for(credit: float, lot_size: int, capital: float) -> int:
    """Lots so that a stop-loss (a loss of about the credit) costs at most RISK_PCT of capital."""
    if credit <= 0 or lot_size <= 0:
        return 0
    return max(1, min(MAX_LOTS, int(capital * RISK_PCT / 100 // (credit * lot_size))))


def exit_reason(value: float, credit: float) -> str | None:
    """On the spread's value (sold price - bought price): TARGET at 50% of the credit, STOP_LOSS at 2x."""
    if value <= 0 and credit <= 0:
        return None
    if value <= credit * TARGET_KEEP:
        return "TARGET"
    if value >= credit * STOP_MULT:
        return "STOP_LOSS"
    return None


def trend_broken(side: str, spot: float, ema20: float) -> bool:
    return spot < ema20 if side == "BULL" else spot > ema20


def time_exit_due(today: date, expiry: date) -> bool:
    """The day before expiry (or later)."""
    return today >= expiry - timedelta(days=1)


def pick_expiry(expiries: Sequence[date], today: date) -> date:
    """Next week's expiry: the one after the current week's (the first expiry on or after today)."""
    ahead = sorted(e for e in set(expiries) if e >= today)
    if len(ahead) < 2:
        raise ValueError("No NIFTY expiry after the current week's")
    return ahead[1]


# ===================================================================== state

@dataclass
class State:
    capital: float = CAPITAL
    realized: float = 0.0
    costs: float = 0.0
    legs: list[Leg] = field(default_factory=list)
    started: str = ""
    side: str = ""                    # BULL / BEAR of the open spread
    expiry: str = ""
    credit: float = 0.0               # points received per unit at entry
    target: float = 0.0               # spread value levels
    stop: float = 0.0
    trades: int = 0
    last_entry_day: str = ""          # the Monday the last entry decision was made
    last_close_check: str = ""        # the day the 3:15 pm trend / time check ran
    last_signal: dict[str, Any] = field(default_factory=dict)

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
        payload = {**asdict(self), "strategy": "OM", "saved_at": now_ist().isoformat(timespec="seconds")}
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        from atomic_file import replace_file
        replace_file(temporary, path)

    def value(self) -> float:
        """What the spread costs to close now, per unit (sold leg - bought leg)."""
        sold = next((leg.last for leg in self.legs if leg.side < 0), 0.0)
        bought = next((leg.last for leg in self.legs if leg.side > 0), 0.0)
        return sold - bought

    def unrealized(self) -> float:
        return sum((leg.last - leg.entry) * leg.side * leg.qty for leg in self.legs)

    def equity(self) -> float:
        return self.capital + self.realized + self.unrealized()


# ===================================================================== bot

class OmBot(SessionControl):
    def __init__(self, kite: Kite, out_dir: Path = OUT_DIR) -> None:
        self.kite = kite
        self.out = out_dir
        self.out.mkdir(parents=True, exist_ok=True)
        self.state_path = self.out / "state.json"
        self.state = State.load(self.state_path)
        self.instruments: list[dict] | None = None
        self.closes: list[float] | None = None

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

    def emas(self, spot: float) -> tuple[float, float]:
        """Daily 20 and 50 EMA of NIFTY, completed days plus the live price as today's close."""
        if self.closes is None:
            today = now_ist().date()
            self.closes = [close for day, close in self.kite.daily_closes(SPOT_TOKEN) if day < today]
        return ema_with_price(self.closes, spot, EMA_FAST), ema_with_price(self.closes, spot, EMA_SLOW)

    # -------------------------------------------------- the plan
    def plan(self, spot: float, today: date) -> dict[str, Any]:
        """Trend, contracts, credit and size of the spread to open now (no trade is placed)."""
        ema20, ema50 = self.emas(spot)
        checks = trend_checks(spot, ema20, ema50)
        side = trend_signal(checks)
        out: dict[str, Any] = {"spot": spot, "ema20": ema20, "ema50": ema50, "checks": checks, "side": side, "ok": False}
        if side is None:
            out["note"] = "Mixed trend: no trade this week."
            return out
        kind = option_kind(side)
        rows = [r for r in self._contracts() if r["instrument_type"] == kind and r.get("segment", "NFO-OPT") == "NFO-OPT"]
        expiry = pick_expiry([date.fromisoformat(r["expiry"]) for r in rows], today)
        chain = {float(r["strike"]): r for r in rows if r["expiry"] == expiry.isoformat()}
        sold_k, bought_k = spread_strikes(side, spot, list(chain))
        if sold_k not in chain or bought_k not in chain:
            out["note"] = f"Strike {sold_k:g} or {bought_k:g} not listed."
            return out
        sold, bought = chain[sold_k], chain[bought_k]
        keys = [f"NFO:{sold['tradingsymbol']}", f"NFO:{bought['tradingsymbol']}"]
        quotes = self.kite.quotes(keys)
        sell_px, buy_px = fill_price(quotes.get(keys[0], {}), "SELL"), fill_price(quotes.get(keys[1], {}), "BUY")
        credit = sell_px - buy_px
        lot = int(float(sold["lot_size"]))
        out.update(expiry=expiry, kind=kind, sold=sold, bought=bought, sell_px=sell_px, buy_px=buy_px, credit=credit,
                   credit_checks=credit_checks(credit), lot=lot, lots=lots_for(credit, lot, self.state.capital))
        out["ok"] = sell_px > 0 and buy_px > 0 and all(ok for _, ok in out["credit_checks"])
        if not out["ok"]:
            out["note"] = "Credit outside 35-80 points: no trade this week." if sell_px > 0 and buy_px > 0 else "No price."
        return out

    # -------------------------------------------------- trading
    def open_spread(self) -> None:
        today = now_ist().date()
        spot = ltp(self.kite.quotes([SPOT_KEY])[SPOT_KEY])
        p = self.plan(spot, today)
        self.state.last_entry_day = today.isoformat()
        self.state.last_signal = {
            "time": now_ist().isoformat(timespec="seconds"), "spot": round(spot, 2), "ema20": round(p["ema20"], 2),
            "ema50": round(p["ema50"], 2), "signal": p["side"] or "", "ok": p["ok"], "note": p.get("note", ""),
            "checks": {k: [[t, ok] for t, ok in v] for k, v in p["checks"].items()},
            "credit_checks": [[t, ok] for t, ok in p.get("credit_checks", [])],
        }
        self.log(f"Monday decision: NIFTY {spot:,.2f}, 20 EMA {p['ema20']:,.2f}, 50 EMA {p['ema50']:,.2f} -> "
                 f"{p['side'] or 'MIXED'}" + (f"; credit {p['credit']:.2f}" if "credit" in p else "")
                 + (f". {p['note']}" if p.get("note") else ""))
        if not p["ok"]:
            self.state.save(self.state_path)
            return
        qty = p["lot"] * p["lots"]
        self.state.trades += 1
        cycle = f"{today:%Y-%m-%d}#{self.state.trades}"
        legs = []
        for row, side, price in ((p["sold"], -1, p["sell_px"]), (p["bought"], +1, p["buy_px"])):
            action = "BUY" if side > 0 else "SELL"
            leg = Leg(f"{action}_{p['kind']}", row["tradingsymbol"], p["kind"], float(row["strike"]), row["expiry"],
                      side, qty, price, now_ist().isoformat(timespec="seconds"), price)
            cost = charges(price, qty, action, p["kind"])
            self.state.costs += cost
            self.state.realized -= cost
            legs.append(leg)
            self._ledger({"time": leg.opened, "cycle": cycle, "action": "OPEN", "role": leg.role, "symbol": leg.symbol,
                          "side": action, "qty": qty, "price": price, "charges": round(cost, 2),
                          "realized_pnl": round(-cost, 2)})
        credit = p["credit"]
        self.state.legs, self.state.side, self.state.expiry = legs, p["side"], p["expiry"].isoformat()
        self.state.credit = round(credit, 2)
        self.state.target, self.state.stop = round(credit * TARGET_KEEP, 2), round(credit * STOP_MULT, 2)
        self.log(f"OPEN {'BULL PUT' if p['side'] == 'BULL' else 'BEAR CALL'} SPREAD {p['expiry']}: SELL {legs[0].symbol} "
                 f"@ {legs[0].entry:.2f}, BUY {legs[1].symbol} @ {legs[1].entry:.2f}, {p['lots']} lots ({qty} qty), "
                 f"credit {credit:.2f} -> target value {self.state.target:.2f}, stop value {self.state.stop:.2f}")
        self.state.save(self.state_path)

    def close_spread(self, quotes: dict[str, dict], reason: str) -> None:
        total = 0.0
        cycle = f"{self.state.legs[0].opened[:10]}#{self.state.trades}"
        for leg in self.state.legs:
            quote = quotes.get(leg.key, {})
            action = "SELL" if leg.side > 0 else "BUY"
            price = fill_price(quote, action) or leg.last
            pnl = (price - leg.entry) * leg.side * leg.qty
            cost = charges(price, leg.qty, action, leg.kind)
            self.state.costs += cost
            self.state.realized += pnl - cost
            total += pnl - cost
            self._ledger({"time": now_ist().isoformat(timespec="seconds"), "cycle": cycle, "action": "CLOSE",
                          "role": reason, "symbol": leg.symbol, "side": action, "qty": leg.qty, "price": price,
                          "charges": round(cost, 2), "realized_pnl": round(pnl - cost, 2)})
        self.log(f"CLOSE spread ({reason.replace('_', ' ').lower()}): P&L Rs {total:+,.0f} after charges.")
        self.state.legs, self.state.side, self.state.expiry = [], "", ""
        self.state.credit, self.state.target, self.state.stop = 0.0, 0.0, 0.0
        self.state.save(self.state_path)

    def watch_position(self) -> None:
        """Target and stop-loss on the live spread value, every poll."""
        if not self.state.legs:
            return
        quotes = self.kite.quotes([leg.key for leg in self.state.legs])
        for leg in self.state.legs:
            price = ltp(quotes.get(leg.key, {}))
            if price > 0:
                leg.last = price
        reason = exit_reason(self.state.value(), self.state.credit)
        if reason:
            self.close_spread(quotes, reason)

    def close_check(self, spot: float) -> None:
        """3:15 pm, once a day: trend exit and time exit."""
        today = now_ist().date()
        self.state.last_close_check = today.isoformat()
        if not self.state.legs:
            return
        ema20, _ = self.emas(spot)
        quotes = self.kite.quotes([leg.key for leg in self.state.legs])
        if time_exit_due(today, date.fromisoformat(self.state.expiry)):
            self.close_spread(quotes, "TIME_EXIT")
        elif trend_broken(self.state.side, spot, ema20):
            self.log(f"Trend broken: NIFTY {spot:,.2f} {'below' if self.state.side == 'BULL' else 'above'} 20 EMA {ema20:,.2f}.")
            self.close_spread(quotes, "TREND_EXIT")

    def mark_live(self, spot: float) -> None:
        self.state.save(self.state_path)
        live = {"time": now_ist().isoformat(timespec="seconds"), "spot": spot,
                "unrealized": round(self.state.unrealized(), 2), "equity": round(self.state.equity(), 2),
                "positions": len(self.state.legs), "value": round(self.state.value(), 2) if self.state.legs else None}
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
        self.log(f"END OF DAY: {'spread open' if self.state.legs else 'flat'}, equity Rs {equity:,.0f} ({row['return_pct']:+.2f}%).")

    # -------------------------------------------------- session
    def run_session(self) -> None:
        today = now_ist().date()
        if today.weekday() >= 5 or now_ist().time() >= MARKET_CLOSE:
            self.log("Market closed: nothing to do.")
            return
        self.clear_stop_request()
        self.log("Session started (OM trend credit spread, paper trading, virtual money, no real orders).")
        while now_ist().time() < MARKET_OPEN:
            if self.stop_requested():
                return
            time.sleep(10)
        spot_quote = self.kite.quotes([SPOT_KEY])[SPOT_KEY]
        if str(spot_quote.get("timestamp") or "")[:10] != today.isoformat():
            self.log("No trading today (holiday): NIFTY price was not updated.")
            return
        spot = ltp(spot_quote)
        last_mark = 0.0
        while now_ist().time() < MARKET_CLOSE:
            if self.stop_requested():
                self.mark_live(spot)
                return
            try:
                clock = now_ist().time()
                spot = ltp(self.kite.quotes([SPOT_KEY])[SPOT_KEY]) or spot
                self.watch_position()
                if DECISION_TIME <= clock <= DECISION_END and self.state.last_close_check != today.isoformat():
                    self.close_check(spot)        # exits first: Monday's time exit frees the slot for the new entry
                if (DECISION_TIME <= clock <= DECISION_END and today.weekday() == ENTRY_DAY and not self.state.legs
                        and self.state.last_entry_day != today.isoformat()):
                    self.open_spread()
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
    print("OM PAPER ACCOUNT (virtual money)")
    print(f"  equity : Rs {state.equity():,.0f} ({(state.equity() / state.capital - 1) * 100:+.2f}%)   "
          f"booked Rs {state.realized:,.0f}   charges Rs {state.costs:,.0f}   spreads {state.trades}")
    if state.legs:
        print(f"  open   : {state.side} spread, expiry {state.expiry}, credit {state.credit:.2f}, now worth {state.value():.2f} "
              f"(target {state.target:.2f}, stop {state.stop:.2f}), open P&L Rs {state.unrealized():+,.0f}")
    for leg in state.legs:
        print(f"           {'BOUGHT' if leg.side > 0 else 'SOLD  '} {leg.symbol} qty {leg.qty} @ {leg.entry:.2f}, now {leg.last:.2f}")


def check() -> int:
    """The trend and the spread the bot would open right now, every rule with pass/fail, without trading."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    kite = connect(wait_until_close=False)
    if kite is None:
        print("No valid Zerodha session.")
        return 1
    bot = OmBot(kite, OUT_DIR)
    now = now_ist()
    spot = ltp(kite.quotes([SPOT_KEY])[SPOT_KEY])
    p = bot.plan(spot, now.date())
    print(f"NIFTY {spot:,.2f}   20 EMA {p['ema20']:,.2f}   50 EMA {p['ema50']:,.2f}")
    print(f"  {'✅' if now.weekday() == ENTRY_DAY else '❌'} Entry day is Monday (today {now:%A})")
    print(f"  {'✅' if DECISION_TIME <= now.time() <= DECISION_END else '❌'} Entry time {DECISION_TIME:%H:%M}-{DECISION_END:%H:%M} (now {now:%H:%M})")
    for side, title in (("BULL", "BULL -> bull put spread"), ("BEAR", "BEAR -> bear call spread")):
        print(f"{title}:")
        for text, ok in p["checks"][side]:
            print(f"  {'✅' if ok else '❌'} {text}")
    if p["side"] and "credit" in p:
        print(f"Spread ({p['expiry']}, {(p['expiry'] - now.date()).days} DTE): SELL {p['sold']['tradingsymbol']} @ {p['sell_px']:.2f}, "
              f"BUY {p['bought']['tradingsymbol']} @ {p['buy_px']:.2f}")
        for text, ok in p["credit_checks"]:
            print(f"  {'✅' if ok else '❌'} {text}")
        print(f"Size: {p['lots']} lots of {p['lot']}; target value {p['credit'] * TARGET_KEEP:.2f}, stop value {p['credit'] * STOP_MULT:.2f}")
    if p.get("note"):
        print(p["note"])
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--report", action="store_true", help="print the paper account and exit")
    parser.add_argument("--check", action="store_true", help="show the trend and spread now, without trading")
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
    OmBot(kite).run_session()
    return 0


if __name__ == "__main__":
    os.environ.setdefault("SHIV_DISABLE_BACKGROUND_TASKS", "1")
    from strategies.trishul_nifty.paper_bot import run_logged
    sys.exit(run_logged(main, OUT_DIR))
