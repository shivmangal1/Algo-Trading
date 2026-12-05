"""Future Rollover (NIFTY) paper-trading bot: virtual Rs 5 lakh, live Zerodha prices, NO real orders.

Rules: future_rollover_strategy.md (version 2), the same choices as backtest.py:
  * Futures calendar, 1 lot each: BUY the near-month future, SELL the next-month.
    Rolled on the near-month expiry day at 3:00 pm (close both, BUY next / SELL the one after).
  * Weekly options, first trading day of the week at 9:30 (Monday, or the next session):
      - close every option leg from last week,
      - skip this week's expiry; SELL 2 lots CE + PE of the next weekly expiry with
        LTP in 180-200 (nearest 190), BUY 1 lot CE + PE of the expiry after that with
        LTP in 150-160 (nearest 155). Out-of-the-money strikes only.
  * Futures stops at the premium breakeven:
      lower BE = sold PE strike - net credit, upper BE = sold CE strike + net credit,
      converted to futures prices with each future's premium over spot at entry.
      Near future <= lower trigger -> close the long near future.
      Far future  >= upper trigger -> close the short far future.
      A stopped leg is re-opened when its future is back 30 points inside the trigger.
  * Rs 100 adjustment: when a sold option's LTP falls to 100, BUY 1 lot of the same
    type and sell expiry with LTP in 90-99 (nearest 95), once per side per week.
  * No weekly loss limit and no profit target.

Paper fills: BUY at the best ask, SELL at the best bid (LTP if the book is empty).
Charges per virtual order: Rs 40 + STT on the sell side (rough estimate).

This file contains no order-placement code. It only reads prices.

Usage (from the project root):
    python backend/strategies/future_rollover/paper_bot.py            # run today's session
    python backend/strategies/future_rollover/paper_bot.py --report   # print the account
    python backend/strategies/future_rollover/paper_bot.py --check    # test login and this week's picks

Files: paper_trading/future_rollover/ (state.json, trades.csv, daily.csv, live.json, bot.log)
Needs a valid Zerodha session: log in from the dashboard every morning before 9:30.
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

BACKEND_DIR = Path(__file__).resolve().parents[2]
ROOT_DIR = BACKEND_DIR.parent
sys.path.insert(0, str(BACKEND_DIR))
sys.path.insert(0, str(BACKEND_DIR / "scripts"))

from indian_time import now_ist  # noqa: E402
from strategies.future_rollover.backtest import breakevens, choose_expiries  # noqa: E402
from strategies.trishul_nifty.paper_bot import (  # noqa: E402  (read-only Zerodha client, fills, charges)
    SPOT_KEY, Kite, Leg, charges, connect, fill_price, ltp,
)

OUT_DIR = Path(os.getenv("FUTURE_ROLLOVER_PAPER_DIR") or ROOT_DIR / "paper_trading" / "future_rollover")
CAPITAL = 500000.0
FUTURE_LOTS = 1
SELL_LOTS = 2
BUY_LOTS = 1
ADJUST_LOTS = 1
SELL_BAND = (180.0, 200.0)
BUY_BAND = (150.0, 160.0)
ADJUST_TRIGGER = 100.0
ADJUST_BAND = (90.0, 99.0)
REENTRY_BUFFER = 30.0
STRIKE_WINDOW = 60          # strikes on each side of spot that are priced when picking by premium
ENTRY_TIME = dt_time(9, 30)
FUTURES_ROLL_TIME = dt_time(15, 0)
MARKET_CLOSE = dt_time(15, 30)
POLL_SECONDS = 3.0
LIVE_MARK_SECONDS = 60.0


# ===================================================================== rules

def week_key(day: date) -> str:
    year, week, _ = day.isocalendar()
    return f"{year}-W{week:02d}"


def pick_by_premium(candidates: list[tuple[dict, dict]], band: tuple[float, float]) -> tuple[dict, dict] | None:
    """(contract, quote) whose LTP is inside the band, nearest its middle; else nearest the band.
    Contracts that traded today (volume > 0) are preferred; before the first trade of
    the day (or on a holiday) every contract with a price counts."""
    target = (band[0] + band[1]) / 2
    priced = [(row, quote) for row, quote in candidates if ltp(quote) > 0]
    usable = [item for item in priced if float(item[1].get("volume", 1) or 0) > 0] or priced
    if not usable:
        return None
    inside = [item for item in usable if band[0] <= ltp(item[1]) <= band[1]]
    pool = inside or usable
    return min(pool, key=lambda item: (abs(ltp(item[1]) - target), float(item[0]["strike"])))


def strikes_near(rows: list[dict], expiry: str, kind: str, spot: float, otm_only: bool,
                 window: int = STRIKE_WINDOW) -> list[dict]:
    """Contracts of one expiry and type around spot: OTM only (calls above, puts below) or both sides."""
    chosen = [row for row in rows if row["expiry"] == expiry and row["instrument_type"] == kind]
    if otm_only:
        chosen = [row for row in chosen if (float(row["strike"]) > spot if kind == "CE" else float(row["strike"]) < spot)]
    return sorted(chosen, key=lambda row: abs(float(row["strike"]) - spot))[: window * (1 if otm_only else 2)]


def futures_triggers(be_low: float, be_high: float, spot: float, near: float, far: float) -> tuple[float, float]:
    """Rule 4A.2: spot breakevens converted to futures prices with each future's premium over spot."""
    return round(be_low + (near - spot), 2), round(be_high + (far - spot), 2)


# ===================================================================== state

@dataclass
class Week:
    key: str
    start: str
    sell_expiry: str
    buy_expiry: str
    sold_ce: float
    sold_pe: float
    bought_ce: float
    bought_pe: float
    credit: float
    be_low: float
    be_high: float
    low_trigger: float = 0.0
    high_trigger: float = 0.0
    adjusted_put: bool = False
    adjusted_call: bool = False
    events: list[str] = field(default_factory=list)


@dataclass
class Pair:
    near_symbol: str
    near_expiry: str
    far_symbol: str
    far_expiry: str
    stopped: list[str] = field(default_factory=list)   # roles closed by a stop, waiting for re-entry


@dataclass
class State:
    capital: float = CAPITAL
    realized: float = 0.0
    costs: float = 0.0
    started: str = ""
    last_week_key: str | None = None
    last_futures_roll: str | None = None
    week: Week | None = None
    pair: Pair | None = None
    legs: list[Leg] = field(default_factory=list)

    @classmethod
    def load(cls, path: Path) -> "State":
        if not path.exists():
            return cls(started=now_ist().isoformat(timespec="seconds"))
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            capital=data.get("capital", CAPITAL), realized=data.get("realized", 0.0), costs=data.get("costs", 0.0),
            started=data.get("started", ""), last_week_key=data.get("last_week_key"),
            last_futures_roll=data.get("last_futures_roll"),
            week=Week(**data["week"]) if data.get("week") else None,
            pair=Pair(**data["pair"]) if data.get("pair") else None,
            legs=[Leg(**leg) for leg in data.get("legs", [])],
        )

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "strategy": "future_rollover",
            "capital": self.capital, "realized": round(self.realized, 2), "costs": round(self.costs, 2),
            "started": self.started, "last_week_key": self.last_week_key,
            "last_futures_roll": self.last_futures_roll,
            "week": asdict(self.week) if self.week else None,
            "pair": asdict(self.pair) if self.pair else None,
            "legs": [asdict(leg) for leg in self.legs],
            "saved_at": now_ist().isoformat(timespec="seconds"),
        }
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        temporary.replace(path)

    def unrealized(self) -> float:
        return sum((leg.last - leg.entry) * leg.side * leg.qty for leg in self.legs)

    def equity(self) -> float:
        return self.capital + self.realized + self.unrealized()


# ===================================================================== bot

class FutureRolloverBot:
    def __init__(self, kite: Kite, out_dir: Path = OUT_DIR) -> None:
        self.kite = kite
        self.out = out_dir
        self.out.mkdir(parents=True, exist_ok=True)
        self.state_path = self.out / "state.json"
        self.state = State.load(self.state_path)
        self.instruments: list[dict] | None = None

    # -------------------------------------------------- logging / ledger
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

    def save(self) -> None:
        self.state.save(self.state_path)

    # -------------------------------------------------- contracts
    def _contracts(self) -> list[dict]:
        if self.instruments is None:
            self.instruments = self.kite.nfo_instruments(self.out / "cache")
        return self.instruments

    def _contract(self, symbol: str) -> dict:
        return next(row for row in self._contracts() if row["tradingsymbol"] == symbol)

    def _options(self) -> list[dict]:
        return [row for row in self._contracts() if row["instrument_type"] in ("CE", "PE")]

    def _futures(self) -> list[dict]:
        return sorted((row for row in self._contracts() if row["instrument_type"] == "FUT"),
                      key=lambda row: row["expiry"])

    def _leg(self, role: str) -> Leg | None:
        return next((leg for leg in self.state.legs if leg.role == role), None)

    def _week_label(self) -> str:
        return self.state.week.key if self.state.week else ""

    # -------------------------------------------------- virtual orders
    def open_leg(self, role: str, contract: dict, side: int, quote: dict, lots: int) -> Leg:
        side_text = "BUY" if side > 0 else "SELL"
        price = fill_price(quote, side_text)
        qty = int(float(contract["lot_size"])) * lots
        kind = contract["instrument_type"]
        leg = Leg(role, contract["tradingsymbol"], kind,
                  float(contract["strike"]) if kind != "FUT" else None,
                  contract["expiry"], side, qty, price, now_ist().isoformat(timespec="seconds"), price)
        cost = charges(price, qty, side_text, kind)
        self.state.costs += cost
        self.state.realized -= cost
        self.state.legs.append(leg)
        self._ledger({
            "time": leg.opened, "cycle": self._week_label(), "action": "OPEN", "role": role,
            "symbol": leg.symbol, "side": side_text, "qty": qty, "price": price, "ltp": ltp(quote),
            "charges": round(cost, 2), "realized_pnl": round(-cost, 2),
        })
        self.log(f"OPEN  {side_text:4} {leg.symbol:24} qty {qty} @ {price:.2f}  ({role})")
        return leg

    def close_leg(self, leg: Leg, quote: dict, reason: str) -> float:
        side_text = "SELL" if leg.side > 0 else "BUY"
        price = fill_price(quote, side_text) or leg.last   # an expired contract has no quote: last price
        pnl = (price - leg.entry) * leg.side * leg.qty
        cost = charges(price, leg.qty, side_text, leg.kind)
        self.state.costs += cost
        self.state.realized += pnl - cost
        self.state.legs.remove(leg)
        self._ledger({
            "time": now_ist().isoformat(timespec="seconds"), "cycle": self._week_label(), "action": "CLOSE",
            "role": reason, "symbol": leg.symbol, "side": side_text, "qty": leg.qty, "price": price,
            "ltp": ltp(quote), "charges": round(cost, 2), "realized_pnl": round(pnl - cost, 2),
        })
        self.log(f"CLOSE {side_text:4} {leg.symbol:24} qty {leg.qty} @ {price:.2f}  P&L {pnl - cost:+,.0f} ({reason})")
        return pnl - cost

    # -------------------------------------------------- futures calendar (Rule 2)
    def open_pair(self, today: date) -> None:
        later = [row for row in self._futures() if date.fromisoformat(row["expiry"]) > today]
        if len(later) < 2:
            raise ValueError("Need two NIFTY futures expiring after today")
        near, far = later[0], later[1]
        keys = [f"NFO:{near['tradingsymbol']}", f"NFO:{far['tradingsymbol']}"]
        quotes = self.kite.quotes(keys)
        self.open_leg("LONG_NEAR", near, 1, quotes[keys[0]], FUTURE_LOTS)
        self.open_leg("SHORT_FAR", far, -1, quotes[keys[1]], FUTURE_LOTS)
        self.state.pair = Pair(near["tradingsymbol"], near["expiry"], far["tradingsymbol"], far["expiry"])

    def futures_roll_due(self, today: date) -> bool:
        pair = self.state.pair
        if pair is None or self.state.last_futures_roll == today.isoformat():
            return False
        expiry = date.fromisoformat(pair.near_expiry)
        return expiry < today or (expiry == today and now_ist().time() >= FUTURES_ROLL_TIME)

    def roll_futures(self, today: date) -> None:
        legs = [leg for leg in self.state.legs if leg.kind == "FUT"]
        if legs:
            quotes = self.kite.quotes([leg.key for leg in legs])
            for leg in legs:
                self.close_leg(leg, quotes.get(leg.key, {}), "MONTHLY_ROLL")
        self.log("FUTURES ROLL on expiry day")
        self.state.pair = None
        self.open_pair(today)
        self.state.last_futures_roll = today.isoformat()
        if self.state.week:
            self.set_triggers()
        self.save()

    def set_triggers(self) -> None:
        week, pair = self.state.week, self.state.pair
        if week is None or pair is None:
            return
        keys = [SPOT_KEY, f"NFO:{pair.near_symbol}", f"NFO:{pair.far_symbol}"]
        quotes = self.kite.quotes(keys)
        spot, near, far = (ltp(quotes.get(key, {})) for key in keys)
        week.low_trigger, week.high_trigger = futures_triggers(week.be_low, week.be_high, spot, near, far)
        self.log(f"FUTURES STOPS: long near at {week.low_trigger:.2f} (BE {week.be_low:.0f}), "
                 f"short far at {week.high_trigger:.2f} (BE {week.be_high:.0f})")

    # -------------------------------------------------- weekly options (Rule 3)
    def weekly_entry(self, today: date) -> None:
        old = [leg for leg in self.state.legs if leg.kind != "FUT"]
        if old:
            quotes = self.kite.quotes([leg.key for leg in old])
            for leg in old:
                self.close_leg(leg, quotes.get(leg.key, {}), "WEEKLY_ROLL")
        if self.state.week:
            self.log(f"Week {self.state.week.key} closed. Account value {self.state.equity():,.0f}")
        self.state.week = None
        self.state.last_week_key = week_key(today)
        if self.state.pair is None:
            self.open_pair(today)

        options = self._options()
        expiries = sorted({date.fromisoformat(row["expiry"]) for row in options})
        chosen = choose_expiries(expiries, today)
        if chosen is None:
            self.log("No weekly expiries to trade this week.")
            self.save()
            return
        sell_expiry, buy_expiry = (expiry.isoformat() for expiry in chosen)
        spot = ltp(self.kite.quotes([SPOT_KEY]).get(SPOT_KEY, {}))
        groups = {
            ("SELL", kind): strikes_near(options, sell_expiry, kind, spot, otm_only=True) for kind in ("CE", "PE")
        } | {
            ("BUY", kind): strikes_near(options, buy_expiry, kind, spot, otm_only=True) for kind in ("CE", "PE")
        }
        quotes = self.kite.quotes([f"NFO:{row['tradingsymbol']}" for rows in groups.values() for row in rows])
        picks = {}
        for (action, kind), rows in groups.items():
            band = SELL_BAND if action == "SELL" else BUY_BAND
            picks[(action, kind)] = pick_by_premium(
                [(row, quotes.get(f"NFO:{row['tradingsymbol']}", {})) for row in rows], band)
        if any(pick is None for pick in picks.values()):
            self.log("Could not price the weekly strikes; no options this week.")
            self.save()
            return

        self.log(f"NEW WEEK {week_key(today)}: NIFTY {spot:.2f}, SELL {sell_expiry} x{SELL_LOTS}, BUY {buy_expiry} x{BUY_LOTS}")
        legs = {}
        for action in ("BUY", "SELL"):     # hedges first, as the live order sequence would
            for kind in ("CE", "PE"):
                row, quote = picks[(action, kind)]
                legs[(action, kind)] = self.open_leg(
                    f"{action}_{kind}", row, 1 if action == "BUY" else -1, quote,
                    BUY_LOTS if action == "BUY" else SELL_LOTS)
        credit = (SELL_LOTS * (legs[("SELL", "CE")].entry + legs[("SELL", "PE")].entry)
                  - BUY_LOTS * (legs[("BUY", "CE")].entry + legs[("BUY", "PE")].entry))
        be_low, be_high = breakevens(legs[("SELL", "PE")].strike, legs[("SELL", "CE")].strike, credit)
        self.state.week = Week(
            key=week_key(today), start=now_ist().isoformat(timespec="seconds"),
            sell_expiry=sell_expiry, buy_expiry=buy_expiry,
            sold_ce=legs[("SELL", "CE")].strike, sold_pe=legs[("SELL", "PE")].strike,
            bought_ce=legs[("BUY", "CE")].strike, bought_pe=legs[("BUY", "PE")].strike,
            credit=round(credit, 2), be_low=round(be_low, 2), be_high=round(be_high, 2),
        )
        self.log(f"Net credit {credit:.2f} points; breakevens {be_low:.0f} / {be_high:.0f}")
        self.set_triggers()
        self.save()

    # -------------------------------------------------- intraday checks (Rules 4A, 4B)
    def poll(self) -> None:
        week, pair = self.state.week, self.state.pair
        keys = {leg.key for leg in self.state.legs}
        if pair:
            keys |= {f"NFO:{pair.near_symbol}", f"NFO:{pair.far_symbol}"}
        if not keys:
            return
        quotes = self.kite.quotes(sorted(keys))
        for leg in self.state.legs:
            price = ltp(quotes.get(leg.key, {}))
            if price > 0:
                leg.last = price
        changed = False
        if week and pair and week.low_trigger and week.high_trigger:
            changed |= self._futures_stops(quotes)
        if week:
            for kind, flag in (("PE", "adjusted_put"), ("CE", "adjusted_call")):
                sold = self._leg(f"SELL_{kind}")
                if not getattr(week, flag) and sold and 0 < sold.last <= ADJUST_TRIGGER:
                    changed |= self.adjust(kind, sold.last)
        if changed:
            self.save()

    def _futures_stops(self, quotes: dict) -> bool:
        week, pair = self.state.week, self.state.pair
        near_key, far_key = f"NFO:{pair.near_symbol}", f"NFO:{pair.far_symbol}"
        near, far = ltp(quotes.get(near_key, {})), ltp(quotes.get(far_key, {}))
        changed = False
        long_leg, short_leg = self._leg("LONG_NEAR"), self._leg("SHORT_FAR")
        if near > 0:
            if long_leg and near <= week.low_trigger:
                self.log(f"STOP: near future {near:.2f} <= {week.low_trigger:.2f}")
                self.close_leg(long_leg, quotes[near_key], "STOP_LOWER_BE")
                pair.stopped.append("LONG_NEAR")
                week.events.append(f"{now_ist():%d%b %H:%M} long near stopped")
                changed = True
            elif not long_leg and "LONG_NEAR" in pair.stopped and near >= week.low_trigger + REENTRY_BUFFER:
                self.log(f"RE-ENTRY: near future {near:.2f} back above {week.low_trigger + REENTRY_BUFFER:.2f}")
                self.open_leg("LONG_NEAR", self._contract(pair.near_symbol), 1, quotes[near_key], FUTURE_LOTS)
                pair.stopped.remove("LONG_NEAR")
                week.events.append(f"{now_ist():%d%b %H:%M} long near re-entered")
                changed = True
        if far > 0:
            if short_leg and far >= week.high_trigger:
                self.log(f"STOP: far future {far:.2f} >= {week.high_trigger:.2f}")
                self.close_leg(short_leg, quotes[far_key], "STOP_UPPER_BE")
                pair.stopped.append("SHORT_FAR")
                week.events.append(f"{now_ist():%d%b %H:%M} short far stopped")
                changed = True
            elif not short_leg and "SHORT_FAR" in pair.stopped and far <= week.high_trigger - REENTRY_BUFFER:
                self.log(f"RE-ENTRY: far future {far:.2f} back below {week.high_trigger - REENTRY_BUFFER:.2f}")
                self.open_leg("SHORT_FAR", self._contract(pair.far_symbol), -1, quotes[far_key], FUTURE_LOTS)
                pair.stopped.remove("SHORT_FAR")
                week.events.append(f"{now_ist():%d%b %H:%M} short far re-entered")
                changed = True
        return changed

    def adjust(self, kind: str, sold_price: float) -> bool:
        """Rule 4B: the sold option decayed to 100 -> BUY 1 lot, same type and expiry, LTP 90-99."""
        week = self.state.week
        spot = ltp(self.kite.quotes([SPOT_KEY]).get(SPOT_KEY, {}))
        rows = strikes_near(self._options(), week.sell_expiry, kind, spot, otm_only=False)
        quotes = self.kite.quotes([f"NFO:{row['tradingsymbol']}" for row in rows])
        pick = pick_by_premium([(row, quotes.get(f"NFO:{row['tradingsymbol']}", {})) for row in rows], ADJUST_BAND)
        if pick is None:
            return False
        self.log(f"ADJUSTMENT: sold {kind} at {sold_price:.2f} <= {ADJUST_TRIGGER:.0f}")
        self.open_leg(f"ADJUST_{kind}", pick[0], 1, pick[1], ADJUST_LOTS)
        setattr(week, "adjusted_put" if kind == "PE" else "adjusted_call", True)
        week.events.append(f"{now_ist():%d%b %H:%M} {kind} adjusted")
        return True

    # -------------------------------------------------- marking / end of day
    def mark_live(self) -> None:
        """Save current prices so the dashboard shows live P&L, spot and both futures (even a stopped one)."""
        pair = self.state.pair
        keys = {SPOT_KEY} | {leg.key for leg in self.state.legs}
        if pair:
            keys |= {f"NFO:{pair.near_symbol}", f"NFO:{pair.far_symbol}"}
        quotes = self.kite.quotes(sorted(keys))
        for leg in self.state.legs:
            price = ltp(quotes.get(leg.key, {}))
            if price > 0:
                leg.last = price
        self.save()
        live = {"time": now_ist().isoformat(timespec="seconds"), "spot": ltp(quotes.get(SPOT_KEY, {})),
                "unrealized": round(self.state.unrealized(), 2), "equity": round(self.state.equity(), 2)}
        if pair:
            live["near_future"] = ltp(quotes.get(f"NFO:{pair.near_symbol}", {}))
            live["far_future"] = ltp(quotes.get(f"NFO:{pair.far_symbol}", {}))
        (self.out / "live.json").write_text(json.dumps(live), encoding="utf-8")

    def end_of_day(self, today: date) -> None:
        self.mark_live()
        spot = ltp(self.kite.quotes([SPOT_KEY]).get(SPOT_KEY, {}))
        week, pair = self.state.week, self.state.pair
        futures = "+".join(leg.role for leg in self.state.legs if leg.kind == "FUT") or "none"
        equity = self.state.equity()
        row = {
            "date": today.isoformat(), "spot": spot, "week": week.key if week else "",
            "sell_expiry": week.sell_expiry if week else "", "be_low": week.be_low if week else "",
            "be_high": week.be_high if week else "", "futures_open": futures,
            "near_future": pair.near_symbol if pair else "", "open_legs": len(self.state.legs),
            "realized": round(self.state.realized, 2), "unrealized": round(self.state.unrealized(), 2),
            "costs": round(self.state.costs, 2), "equity": round(equity, 2),
            "return_pct": round((equity / self.state.capital - 1) * 100, 2),
        }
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
        self.save()
        self.log(f"END OF DAY: account {equity:,.0f} ({row['return_pct']:+.2f}%), open legs {len(self.state.legs)}")

    # -------------------------------------------------- session
    def market_open_today(self, today: date) -> bool:
        stamp = str(self.kite.quotes([SPOT_KEY]).get(SPOT_KEY, {}).get("timestamp") or "")
        return stamp[:10] == today.isoformat()

    def step(self, today: date) -> None:
        """One poll of the session: futures roll, weekly entry, stops and adjustments."""
        if now_ist().time() < ENTRY_TIME:
            return
        if self.futures_roll_due(today):
            self.roll_futures(today)
        if self.state.last_week_key != week_key(today):
            self.weekly_entry(today)
        self.poll()

    def run_session(self) -> None:
        today = now_ist().date()
        if today.weekday() >= 5:
            self.log("Weekend: nothing to do.")
            return
        self.log("Session started (paper trading, virtual money, no real orders).")
        while now_ist().time() < dt_time(9, 16):
            time.sleep(20)
        if not self.market_open_today(today):
            self.log("No trading today (holiday): spot price was not updated.")
            return
        last_mark = 0.0
        while now_ist().time() < MARKET_CLOSE:
            try:
                self.step(today)
                if time.time() - last_mark >= LIVE_MARK_SECONDS:
                    self.mark_live()
                    last_mark = time.time()
            except Exception as exc:  # keep the session alive; the next poll retries
                self.log(f"ERROR {type(exc).__name__}: {exc}")
                time.sleep(15)
            time.sleep(POLL_SECONDS)
        self.end_of_day(today)


# ===================================================================== entry points

def report(out_dir: Path = OUT_DIR) -> None:
    state = State.load(out_dir / "state.json")
    print("FUTURE ROLLOVER (NIFTY) PAPER ACCOUNT")
    print(f"  started          : {state.started or '-'}")
    print(f"  virtual capital  : Rs {state.capital:,.0f}")
    print(f"  account value    : Rs {state.equity():,.0f}  ({(state.equity() / state.capital - 1) * 100:+.2f}%)")
    print(f"  booked P&L       : Rs {state.realized:,.0f}   charges so far: Rs {state.costs:,.0f}")
    if state.week:
        w = state.week
        print(f"  week             : {w.key}, sell {w.sell_expiry} {w.sold_pe:g}PE/{w.sold_ce:g}CE, "
              f"BE {w.be_low:.0f}/{w.be_high:.0f}, futures stops {w.low_trigger:.0f}/{w.high_trigger:.0f}")
    print("  open legs        :" + ("" if state.legs else " none"))
    for leg in state.legs:
        pnl = (leg.last - leg.entry) * leg.side * leg.qty
        side = "BUY " if leg.side > 0 else "SELL"
        print(f"    {side} {leg.symbol:24} qty {leg.qty}  entry {leg.entry:9.2f}  last {leg.last:9.2f}  P&L {pnl:+10,.0f}")


def check() -> int:
    kite = connect(wait_until_close=False)
    if kite is None:
        print("Zerodha session is NOT valid. Log in from the dashboard, then run --check again.")
        return 1
    today = now_ist().date()
    while today.weekday() >= 5:          # on a weekend, show Monday's picks
        today += timedelta(days=1)
    rows = kite.nfo_instruments(OUT_DIR / "cache")
    options = [row for row in rows if row["instrument_type"] in ("CE", "PE")]
    futures = sorted({row["expiry"] for row in rows if row["instrument_type"] == "FUT" and row["expiry"] > today.isoformat()})
    chosen = choose_expiries(sorted({date.fromisoformat(row["expiry"]) for row in options}), today)
    spot = ltp(kite.quotes([SPOT_KEY])[SPOT_KEY])
    print("Zerodha session valid.")
    print(f"Picks for a weekly entry on {today} (prices are the latest LTPs):")
    print(f"NIFTY {spot:.2f}. Futures calendar: BUY {futures[0]}, SELL {futures[1]}")
    if chosen:
        sell, buy = (expiry.isoformat() for expiry in chosen)
        for label, expiry, band in (("SELL", sell, SELL_BAND), ("BUY", buy, BUY_BAND)):
            for kind in ("CE", "PE"):
                group = strikes_near(options, expiry, kind, spot, otm_only=True)
                quotes = kite.quotes([f"NFO:{row['tradingsymbol']}" for row in group])
                pick = pick_by_premium([(row, quotes.get(f"NFO:{row['tradingsymbol']}", {})) for row in group], band)
                text = f"{pick[0]['tradingsymbol']} LTP {ltp(pick[1]):.2f}" if pick else "none"
                print(f"  {label} {expiry} {kind}: {text}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--report", action="store_true", help="print the paper account and exit")
    parser.add_argument("--check", action="store_true", help="test the Zerodha session and this week's picks")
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
    FutureRolloverBot(kite).run_session()
    return 0


if __name__ == "__main__":
    os.environ.setdefault("SHIV_DISABLE_BACKGROUND_TASKS", "1")
    sys.exit(main())
