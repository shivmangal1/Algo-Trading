"""Trishul (NIFTY) paper-trading bot: virtual money, live Zerodha prices, NO real orders.

Rules: trishul_nifty_strategy.md (the original strategy, version 5):
  * Cycle 15th -> 15th. Rollover on the 15th at 9:30 (Saturday -> Friday 14th,
    Sunday -> Monday 16th; a weekday holiday or a missed day rolls on the next
    session the bot runs, up to the 22nd).
  * Direction: NIFTY spot at 9:30 vs the DAILY 50 EMA (completed daily candles
    plus today's price). Above -> LONG, below -> SHORT.
  * LONG : BUY future, SELL ATM CE, BUY OTM CE + OTM PE at ~10% of the sold premium.
    SHORT: SELL future, SELL ATM PE, same 10% hedges.
    Contracts: the monthly expiry after the cycle ends.
  * One stop on the future: entry -/+ sold premium. When hit: close the future,
    SELL a straddle at the strike nearest the stop, BUY an OTM CE / OTM PE at ~40%
    of each straddle leg's premium, keep every other leg.
  * Nothing else until the next rollover, which closes everything.

Paper fills: BUY at the best ask, SELL at the best bid (LTP if the book is empty).
Charges per virtual order: Rs 40 + STT on the sell side (rough estimate).

This file contains no order-placement code. It only reads prices.

Usage (from the project root):
    python backend/strategies/trishul_nifty/paper_bot.py            # run today's session
    python backend/strategies/trishul_nifty/paper_bot.py --report   # print the account
    python backend/strategies/trishul_nifty/paper_bot.py --check    # test login and contract selection

Files: paper_trading/trishul_nifty/ (state.json, trades.csv, daily.csv, bot.log)
Needs a valid Zerodha session: log in from the dashboard every morning before 9:30.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time as dt_time, timedelta
from pathlib import Path
from typing import Any

import requests

BACKEND_DIR = Path(__file__).resolve().parents[2]
ROOT_DIR = BACKEND_DIR.parent
sys.path.insert(0, str(BACKEND_DIR))
sys.path.insert(0, str(BACKEND_DIR / "scripts"))

from indian_time import now_ist  # noqa: E402
from strategies.session_control import SessionControl  # noqa: E402

OUT_DIR = Path(os.getenv("TRISHUL_PAPER_DIR") or ROOT_DIR / "paper_trading" / "trishul_nifty")
API = "https://api.kite.trade"
SPOT_KEY = "NSE:NIFTY 50"
SPOT_TOKEN = 256265
CAPITAL = 300000.0
EMA_LENGTH = 50
ENTRY_HEDGE = 0.10
STOP_HEDGE = 0.40
ENTRY_TIME = dt_time(9, 30)
MARKET_OPEN = dt_time(9, 15)
MARKET_CLOSE = dt_time(15, 30)
POLL_SECONDS = 3.0
LIVE_MARK_SECONDS = 60.0  # how often open legs are re-priced and saved for the dashboard


# ===================================================================== rules

def rollover_target(year: int, month: int) -> date:
    """The 15th; a Saturday moves to Friday 14th, a Sunday to Monday 16th."""
    target = date(year, month, 15)
    if target.weekday() == 5:
        return target - timedelta(days=1)
    if target.weekday() == 6:
        return target + timedelta(days=1)
    return target


def next_month(day: date) -> tuple[int, int]:
    return (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)


def current_cycle_start(today: date) -> date:
    """The rollover day that opened the cycle running today (this month's after it, else last month's)."""
    this = rollover_target(today.year, today.month)
    if today >= this:
        return this
    year, month = (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
    return rollover_target(year, month)


def roll_due(today: date, last_roll_month: str | None) -> bool:
    """True on this month's rollover day, or on a later session up to the 22nd
    when the rollover has not happened yet (holiday on the 15th, or bot not running)."""
    if last_roll_month == f"{today:%Y-%m}":
        return False
    target = rollover_target(today.year, today.month)
    return target <= today <= date(today.year, today.month, 22)


def cycle_expiry(future_expiries: list[date], today: date) -> date:
    """The monthly expiry after the cycle ends (after next month's rollover)."""
    year, month = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
    next_roll = rollover_target(year, month)
    later = sorted(expiry for expiry in future_expiries if expiry > next_roll)
    if not later:
        raise ValueError("No NIFTY future expiring after the next rollover")
    return later[0]


def ema_with_price(closes: list[float], price: float, length: int = EMA_LENGTH) -> float:
    """EMA of completed daily closes, with today's live price as the current candle."""
    multiplier = 2.0 / (length + 1)
    value = None
    for close in closes:
        value = close if value is None else close * multiplier + value * (1 - multiplier)
    if value is None:
        return price
    return price * multiplier + value * (1 - multiplier)


def nearest_strike(strikes: list[float], price: float) -> float:
    return min(strikes, key=lambda strike: (abs(strike - price), -strike))


def nearest_premium(priced: list[tuple[dict, float]], target: float) -> tuple[dict, float]:
    usable = [item for item in priced if item[1] > 0]
    if not usable:
        raise ValueError("No priced option for the hedge")
    return min(usable, key=lambda item: (abs(item[1] - target), float(item[0]["strike"])))


def charges(price: float, qty: int, side: str, kind: str, day: date | None = None) -> float:
    """Every charge on one F&O order (brokerage, STT, exchange, SEBI, stamp duty, GST): see backend/fno_charges.py."""
    from fno_charges import fno_charges

    return fno_charges(price, qty, side, kind, day)


# ===================================================================== state

@dataclass
class Leg:
    role: str
    symbol: str
    kind: str            # FUT / CE / PE
    strike: float | None
    expiry: str
    side: int            # +1 bought, -1 sold
    qty: int
    entry: float
    opened: str
    last: float = 0.0

    @property
    def key(self) -> str:
        return f"NFO:{self.symbol}"


@dataclass
class Cycle:
    cycle_id: str
    start: str
    expiry: str
    direction: str
    spot: float
    ema: float
    future_entry: float
    sold_premium: float
    stop: float
    stop_hit: str = ""
    notes: list[str] = field(default_factory=list)


@dataclass
class State:
    capital: float = CAPITAL
    realized: float = 0.0
    costs: float = 0.0
    last_roll_month: str | None = None
    cycle: Cycle | None = None
    legs: list[Leg] = field(default_factory=list)
    started: str = ""

    @classmethod
    def load(cls, path: Path) -> "State":
        if not path.exists():
            return cls(started=now_ist().isoformat(timespec="seconds"))
        data = json.loads(path.read_text(encoding="utf-8"))
        cycle = Cycle(**data["cycle"]) if data.get("cycle") else None
        legs = [Leg(**leg) for leg in data.get("legs", [])]
        return cls(
            capital=data.get("capital", CAPITAL), realized=data.get("realized", 0.0),
            costs=data.get("costs", 0.0), last_roll_month=data.get("last_roll_month"),
            cycle=cycle, legs=legs, started=data.get("started", ""),
        )

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "capital": self.capital, "realized": round(self.realized, 2), "costs": round(self.costs, 2),
            "last_roll_month": self.last_roll_month, "started": self.started,
            "cycle": asdict(self.cycle) if self.cycle else None,
            "legs": [asdict(leg) for leg in self.legs],
            "saved_at": now_ist().isoformat(timespec="seconds"),
        }
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        from atomic_file import replace_file
        replace_file(temporary, path)

    def unrealized(self) -> float:
        return sum((leg.last - leg.entry) * leg.side * leg.qty for leg in self.legs)

    def equity(self) -> float:
        return self.capital + self.realized + self.unrealized()


# ===================================================================== market data

class Kite:
    """Read-only Kite Connect client: profile, instruments, quotes, daily candles."""

    def __init__(self, api_key: str, token: str) -> None:
        self.session = requests.Session()
        self.session.headers.update({"X-Kite-Version": "3", "Authorization": f"token {api_key}:{token}"})

    def valid(self) -> bool:
        try:
            return self.session.get(f"{API}/user/profile", timeout=20).status_code == 200
        except requests.RequestException:
            return False

    def nfo_instruments(self, cache_dir: Path, name: str | None = "NIFTY") -> list[dict]:
        """Today's futures and options of one name; name=None: every F&O stock and index."""
        cache = cache_dir / f"nfo_{now_ist():%Y-%m-%d}.csv"
        if not cache.exists():
            cache_dir.mkdir(parents=True, exist_ok=True)
            response = self.session.get(f"{API}/instruments/NFO", timeout=90)
            response.raise_for_status()
            cache.write_text(response.text, encoding="utf-8")
            for old in cache_dir.glob("nfo_*.csv"):
                if old != cache:
                    old.unlink(missing_ok=True)
        rows = csv.DictReader(io.StringIO(cache.read_text(encoding="utf-8")))
        return [row for row in rows if name is None or row["name"] == name]

    def quotes(self, keys: list[str]) -> dict[str, dict]:
        result: dict[str, dict] = {}
        for start in range(0, len(keys), 450):
            chunk = keys[start:start + 450]
            for attempt in range(3):
                response = self.session.get(f"{API}/quote", params=[("i", key) for key in chunk], timeout=20)
                if response.status_code == 429:
                    time.sleep(1 + attempt)
                    continue
                response.raise_for_status()
                result.update(response.json().get("data", {}))
                break
        return result

    def daily_closes(self, token: int, days: int = 400) -> list[tuple[date, float]]:
        """Daily closes from Zerodha's historical API; when the app has no access to it (403), NIFTY 50's
        daily closes from Yahoo Finance instead (the only token the bots ask for is the NIFTY 50 index)."""
        try:
            return self._zerodha_daily_closes(token, days)
        except requests.HTTPError:
            from strategies.alpha import backtest as alpha_bt

            candles = alpha_bt.download(alpha_bt.BENCHMARK, refresh=True)
            return [(c.timestamp.date(), float(c.close)) for c in candles[-days:]]

    def _zerodha_daily_closes(self, token: int, days: int) -> list[tuple[date, float]]:
        end = now_ist().replace(tzinfo=None)
        start = end - timedelta(days=days)
        response = self.session.get(
            f"{API}/instruments/historical/{token}/day",
            params={"from": start.strftime("%Y-%m-%d 00:00:00"), "to": end.strftime("%Y-%m-%d %H:%M:%S")},
            timeout=30,
        )
        response.raise_for_status()
        candles = response.json()["data"]["candles"]
        return [(date.fromisoformat(row[0][:10]), float(row[4])) for row in candles]


def ltp(quote: dict) -> float:
    return float(quote.get("last_price") or 0.0)


def fill_price(quote: dict, side: str) -> float:
    """BUY at the best ask, SELL at the best bid; LTP when the book is empty."""
    book = (quote.get("depth") or {}).get("sell" if side == "BUY" else "buy") or []
    best = next((float(level["price"]) for level in book if float(level.get("price") or 0) > 0), 0.0)
    return best or ltp(quote)


# ===================================================================== bot

class PaperBot(SessionControl):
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

    # -------------------------------------------------- virtual orders
    def _contracts(self) -> list[dict]:
        if self.instruments is None:
            self.instruments = self.kite.nfo_instruments(self.out / "cache")
        return self.instruments

    def open_leg(self, role: str, contract: dict, side: int, quote: dict) -> Leg:
        side_text = "BUY" if side > 0 else "SELL"
        price = fill_price(quote, side_text)
        qty = int(float(contract["lot_size"]))
        kind = contract["instrument_type"]
        leg = Leg(role, contract["tradingsymbol"], kind,
                  float(contract["strike"]) if kind != "FUT" else None,
                  contract["expiry"], side, qty, price, now_ist().isoformat(timespec="seconds"), price)
        cost = charges(price, qty, side_text, kind)
        self.state.costs += cost
        self.state.realized -= cost
        self.state.legs.append(leg)
        self._ledger({
            "time": leg.opened, "cycle": self.state.cycle.cycle_id if self.state.cycle else "",
            "action": "OPEN", "role": role, "symbol": leg.symbol, "side": side_text, "qty": qty,
            "price": price, "ltp": ltp(quote), "charges": round(cost, 2), "realized_pnl": round(-cost, 2),
        })
        self.log(f"OPEN  {side_text:4} {leg.symbol:24} qty {qty} @ {price:.2f}  ({role})")
        return leg

    def close_leg(self, leg: Leg, quote: dict, reason: str) -> float:
        side_text = "SELL" if leg.side > 0 else "BUY"
        price = fill_price(quote, side_text) or leg.last
        pnl = (price - leg.entry) * leg.side * leg.qty
        cost = charges(price, leg.qty, side_text, leg.kind)
        self.state.costs += cost
        self.state.realized += pnl - cost
        self.state.legs.remove(leg)
        self._ledger({
            "time": now_ist().isoformat(timespec="seconds"),
            "cycle": self.state.cycle.cycle_id if self.state.cycle else "",
            "action": "CLOSE", "role": reason, "symbol": leg.symbol, "side": side_text, "qty": leg.qty,
            "price": price, "ltp": ltp(quote), "charges": round(cost, 2), "realized_pnl": round(pnl - cost, 2),
        })
        self.log(f"CLOSE {side_text:4} {leg.symbol:24} qty {leg.qty} @ {price:.2f}  P&L {pnl - cost:+,.0f} ({reason})")
        return pnl - cost

    # -------------------------------------------------- strategy steps
    def rollover(self, today: date, cycle_start: date | None = None) -> None:
        """Close the old cycle and open a new one. `cycle_start` (a past rollover day) opens that cycle late,
        mid-cycle: same expiry and label as if the bot had rolled on that day, so the next rollover still happens."""
        start = cycle_start or today
        if self.state.legs:
            quotes = self.kite.quotes([leg.key for leg in self.state.legs])
            for leg in list(self.state.legs):
                self.close_leg(leg, quotes.get(leg.key, {}), "ROLLOVER")
        if self.state.cycle:
            self.log(f"Cycle {self.state.cycle.cycle_id} closed. Account equity {self.state.equity():,.0f}")
        self.state.cycle = None

        rows = self._contracts()
        futures = [row for row in rows if row["instrument_type"] == "FUT"]
        expiry = cycle_expiry([date.fromisoformat(row["expiry"]) for row in futures], start)
        future = next(row for row in futures if date.fromisoformat(row["expiry"]) == expiry)
        fut_key = f"NFO:{future['tradingsymbol']}"
        quotes = self.kite.quotes([SPOT_KEY, fut_key])
        spot, fut_ltp = ltp(quotes[SPOT_KEY]), ltp(quotes[fut_key])
        closes = [close for day, close in self.kite.daily_closes(SPOT_TOKEN) if day < today]
        ema = ema_with_price(closes, spot)
        direction = "LONG" if spot > ema else "SHORT"
        sold_kind = "CE" if direction == "LONG" else "PE"
        options = [row for row in rows if row["expiry"] == expiry.isoformat() and row["instrument_type"] in ("CE", "PE")]
        strikes = sorted({float(row["strike"]) for row in options if row["instrument_type"] == sold_kind})
        strike = nearest_strike(strikes, fut_ltp)
        sold = next(row for row in options if row["instrument_type"] == sold_kind and float(row["strike"]) == strike)

        hedge_rows = self._otm_candidates(options, strike)
        keys = [fut_key, f"NFO:{sold['tradingsymbol']}"] + [f"NFO:{row['tradingsymbol']}" for row in hedge_rows]
        quotes = self.kite.quotes(keys)
        sold_quote = quotes[f"NFO:{sold['tradingsymbol']}"]
        target = fill_price(sold_quote, "SELL") * ENTRY_HEDGE
        hedge_ce = nearest_premium([(row, ltp(quotes.get(f"NFO:{row['tradingsymbol']}", {})))
                                    for row in hedge_rows if row["instrument_type"] == "CE"], target)[0]
        hedge_pe = nearest_premium([(row, ltp(quotes.get(f"NFO:{row['tradingsymbol']}", {})))
                                    for row in hedge_rows if row["instrument_type"] == "PE"], target)[0]

        self.state.cycle = Cycle(
            cycle_id=f"{start:%Y-%m}", start=now_ist().isoformat(timespec="seconds"),
            expiry=expiry.isoformat(), direction=direction, spot=spot, ema=round(ema, 2),
            future_entry=0.0, sold_premium=0.0, stop=0.0,
        )
        late = f" (started late, mid-cycle; the next rollover is {rollover_target(*next_month(start))})" if cycle_start else ""
        self.log(f"NEW CYCLE {start:%Y-%m}: NIFTY {spot:.2f} vs daily EMA50 {ema:.2f} -> {direction}, expiry {expiry}{late}")
        side = 1 if direction == "LONG" else -1
        # Hedges first, then the future, then the sold option (as the live order sequence would).
        self.open_leg("HEDGE10_CE", hedge_ce, 1, quotes[f"NFO:{hedge_ce['tradingsymbol']}"])
        self.open_leg("HEDGE10_PE", hedge_pe, 1, quotes[f"NFO:{hedge_pe['tradingsymbol']}"])
        fut_leg = self.open_leg("FUTURE", future, side, quotes[fut_key])
        sold_leg = self.open_leg(f"SOLD_{sold_kind}", sold, -1, sold_quote)
        cycle = self.state.cycle
        cycle.future_entry, cycle.sold_premium = fut_leg.entry, sold_leg.entry
        cycle.stop = round(fut_leg.entry - side * sold_leg.entry, 2)
        self.state.last_roll_month = f"{start:%Y-%m}"
        self.log(f"STOP set on the future at {cycle.stop:.2f}")
        self.state.save(self.state_path)

    def _otm_candidates(self, options: list[dict], strike: float, count: int = 40) -> list[dict]:
        calls = sorted((row for row in options if row["instrument_type"] == "CE" and float(row["strike"]) > strike),
                       key=lambda row: float(row["strike"]))[:count]
        puts = sorted((row for row in options if row["instrument_type"] == "PE" and float(row["strike"]) < strike),
                      key=lambda row: float(row["strike"]), reverse=True)[:count]
        return calls + puts

    def check_stop(self) -> None:
        cycle = self.state.cycle
        future = next((leg for leg in self.state.legs if leg.role == "FUTURE"), None)
        if cycle is None or cycle.stop_hit or future is None:
            return
        quote = self.kite.quotes([future.key]).get(future.key, {})
        price = ltp(quote)
        if price <= 0:
            return
        future.last = price
        hit = price <= cycle.stop if cycle.direction == "LONG" else price >= cycle.stop
        if not hit:
            return
        self.log(f"STOP HIT: future {price:.2f} crossed {cycle.stop:.2f}")
        self.close_leg(future, quote, "STOP")
        cycle.stop_hit = now_ist().isoformat(timespec="seconds")
        self.convert(cycle.stop)
        self.state.save(self.state_path)

    def convert(self, stop_price: float) -> None:
        cycle = self.state.cycle
        options = [row for row in self._contracts()
                   if row["expiry"] == cycle.expiry and row["instrument_type"] in ("CE", "PE")]
        both = ({float(r["strike"]) for r in options if r["instrument_type"] == "CE"}
                & {float(r["strike"]) for r in options if r["instrument_type"] == "PE"})
        strike = nearest_strike(sorted(both), stop_price)
        ce = next(r for r in options if r["instrument_type"] == "CE" and float(r["strike"]) == strike)
        pe = next(r for r in options if r["instrument_type"] == "PE" and float(r["strike"]) == strike)
        hedges = self._otm_candidates(options, strike)
        keys = [f"NFO:{ce['tradingsymbol']}", f"NFO:{pe['tradingsymbol']}"] + [f"NFO:{r['tradingsymbol']}" for r in hedges]
        quotes = self.kite.quotes(keys)
        ce_quote, pe_quote = quotes[keys[0]], quotes[keys[1]]
        hedge_ce = nearest_premium([(r, ltp(quotes.get(f"NFO:{r['tradingsymbol']}", {})))
                                    for r in hedges if r["instrument_type"] == "CE"],
                                   fill_price(ce_quote, "SELL") * STOP_HEDGE)[0]
        hedge_pe = nearest_premium([(r, ltp(quotes.get(f"NFO:{r['tradingsymbol']}", {})))
                                    for r in hedges if r["instrument_type"] == "PE"],
                                   fill_price(pe_quote, "SELL") * STOP_HEDGE)[0]
        self.log(f"CONVERT: straddle at {strike:g}, 40% hedges")
        self.open_leg("HEDGE40_CE", hedge_ce, 1, quotes[f"NFO:{hedge_ce['tradingsymbol']}"])
        self.open_leg("HEDGE40_PE", hedge_pe, 1, quotes[f"NFO:{hedge_pe['tradingsymbol']}"])
        self.open_leg("STRADDLE_CE", ce, -1, ce_quote)
        self.open_leg("STRADDLE_PE", pe, -1, pe_quote)
        cycle.notes.append(f"stop {cycle.stop_hit}: straddle {strike:g}")

    def mark_to_market(self) -> None:
        if not self.state.legs:
            return
        quotes = self.kite.quotes([leg.key for leg in self.state.legs])
        for leg in self.state.legs:
            price = ltp(quotes.get(leg.key, {}))
            if price > 0:
                leg.last = price

    def mark_live(self) -> None:
        """Save current prices so the dashboard page shows live P&L during the session."""
        self.mark_to_market()
        spot = ltp(self.kite.quotes([SPOT_KEY]).get(SPOT_KEY, {}))
        self.state.save(self.state_path)
        live = {"time": now_ist().isoformat(timespec="seconds"), "spot": spot,
                "unrealized": round(self.state.unrealized(), 2), "equity": round(self.state.equity(), 2)}
        (self.out / "live.json").write_text(json.dumps(live), encoding="utf-8")

    def end_of_day(self, today: date) -> None:
        self.mark_to_market()
        quotes = self.kite.quotes([SPOT_KEY])
        spot = ltp(quotes.get(SPOT_KEY, {}))
        closes = [close for day, close in self.kite.daily_closes(SPOT_TOKEN) if day < today]
        ema = ema_with_price(closes, spot) if spot else 0.0
        cycle = self.state.cycle
        equity = self.state.equity()
        row = {
            "date": today.isoformat(), "spot": spot, "ema50": round(ema, 2),
            "cycle": cycle.cycle_id if cycle else "", "direction": cycle.direction if cycle else "",
            "expiry": cycle.expiry if cycle else "", "stop": cycle.stop if cycle else "",
            "stop_hit": cycle.stop_hit if cycle else "", "open_legs": len(self.state.legs),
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
        self.state.save(self.state_path)
        self.log(f"END OF DAY: equity {equity:,.0f} ({row['return_pct']:+.2f}%), open legs {len(self.state.legs)}")

    # -------------------------------------------------- session
    def market_open_today(self, today: date) -> bool:
        stamp = str(self.kite.quotes([SPOT_KEY]).get(SPOT_KEY, {}).get("timestamp") or "")
        return stamp[:10] == today.isoformat()

    def run_session(self, start_now: bool = False) -> None:
        """Today's session. `start_now`: with no open cycle, enter the current cycle right away instead of waiting
        for the next rollover day (it is then rolled as usual on that day)."""
        now = now_ist()
        today = now.date()
        if today.weekday() >= 5:
            self.log("Weekend: nothing to do.")
            return
        self.clear_stop_request()
        self.log("Session started (paper trading, virtual money, no real orders).")
        while now_ist().time() < dt_time(9, 16):
            if self.stop_requested():
                return
            time.sleep(20)
        if not self.market_open_today(today):
            self.log("No trading today (holiday): spot price was not updated.")
            return
        last_mark = 0.0
        while now_ist().time() < MARKET_CLOSE:
            if self.stop_requested():
                self.mark_live()
                return
            try:
                if now_ist().time() >= ENTRY_TIME and roll_due(today, self.state.last_roll_month):
                    self.rollover(today)
                elif start_now and self.state.cycle is None and now_ist().time() >= ENTRY_TIME:
                    start_now = False
                    self.rollover(today, cycle_start=current_cycle_start(today))
                self.check_stop()
                if time.time() - last_mark >= LIVE_MARK_SECONDS:  # feed the dashboard's "Paper bot" page
                    self.mark_live()
                    last_mark = time.time()
            except Exception as exc:  # keep the session alive; the next poll retries
                self.log(f"ERROR {type(exc).__name__}: {exc}")
                time.sleep(15)
            time.sleep(POLL_SECONDS)
        self.end_of_day(today)


# ===================================================================== entry points

def credentials() -> tuple[str, str]:
    import download_zerodha_nifty_history as helper  # reads the dashboard's saved Zerodha session

    return helper._credentials()


def note_waiting(out_dir: Path) -> None:
    """Record in bot.log that the bot is waiting for the Zerodha login (shown on the dashboard)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "bot.log").open("a", encoding="utf-8") as handle:
        handle.write(f"[{now_ist():%Y-%m-%d %H:%M:%S}] Waiting for Zerodha login (log in from the dashboard). "
                     "Retrying in 2 minutes.\n")


LOCK_FILE = "bot.lock"
_LOCKS: list = []      # open lock files: held until the process ends


def single_instance(out_dir: Path) -> bool:
    """Take the account's lock; False when another copy of this bot already holds it. The 9:00 task and the
    dashboard's Start button can both start a bot; two copies would trade the same account twice. The operating
    system frees the lock when the process ends, even after a crash."""
    out_dir.mkdir(parents=True, exist_ok=True)
    handle = (out_dir / LOCK_FILE).open("a+")
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return False
    _LOCKS.append(handle)
    return True


def keep_awake() -> None:
    """Windows: keep the computer from sleeping while this bot runs (the screen may still turn off). Ends with the
    process. A sleeping PC stops every bot, and this PC sleeps after a few idle minutes."""
    if os.name != "nt":
        return
    try:
        import ctypes

        ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
    except Exception:  # never stop a bot over this
        pass


def run_logged(main, out_dir: Path) -> int:
    """Run a bot's main() and write how it ended to its bot.log. The scheduled task starts the bots with pythonw,
    which has no console: without this a crash leaves no trace (the task only shows "Last Result: 1").
    Only one copy of a bot runs per account folder: a second copy notes it in bot.log and exits."""
    import traceback

    def note(message: str) -> None:
        out_dir.mkdir(parents=True, exist_ok=True)
        with (out_dir / "bot.log").open("a", encoding="utf-8") as handle:
            handle.write(f"[{now_ist():%Y-%m-%d %H:%M:%S}] {message}\n")

    if not single_instance(out_dir):
        note("Not started: this bot is already running (another copy holds bot.lock). This copy exits.")
        return 0
    keep_awake()
    try:
        code = main()
    except KeyboardInterrupt:
        note("STOPPED by hand (Ctrl+C).")
        return 130
    except BaseException as exc:
        if isinstance(exc, SystemExit) and exc.code in (0, None):
            return 0
        note(f"CRASHED: {type(exc).__name__}: {exc}\n{traceback.format_exc()}")
        raise
    if code:
        note(f"Exited with code {code} (see the lines above; 1 usually means no Zerodha login before 3:30 pm).")
    return code or 0


def connect(wait_until_close: bool, out_dir: Path | None = None) -> Kite | None:
    """Return a Kite client with a valid session; optionally wait for the morning login."""
    while True:
        try:
            kite = Kite(*credentials())
            if kite.valid():
                return kite
        except SystemExit:
            pass
        if not wait_until_close or now_ist().time() >= MARKET_CLOSE:
            return None
        print(f"[{now_ist():%H:%M:%S}] Zerodha session not valid: log in from the dashboard. Retrying in 2 minutes.",
              flush=True)
        if out_dir is not None:
            note_waiting(out_dir)
        time.sleep(120)


def report(out_dir: Path = OUT_DIR) -> None:
    state = State.load(out_dir / "state.json")
    daily = out_dir / "daily.csv"
    last = None
    if daily.exists():
        with daily.open(newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
            last = rows[-1] if rows else None
    equity = float(last["equity"]) if last else state.equity()
    print("TRISHUL (NIFTY) PAPER ACCOUNT")
    print(f"  started          : {state.started or '-'}")
    print(f"  virtual capital  : Rs {state.capital:,.0f}")
    print(f"  equity (last EOD): Rs {equity:,.0f}  ({(equity / state.capital - 1) * 100:+.2f}%)")
    print(f"  booked P&L       : Rs {state.realized:,.0f}   charges so far: Rs {state.costs:,.0f}")
    if state.cycle:
        c = state.cycle
        print(f"  cycle            : {c.cycle_id} {c.direction}, expiry {c.expiry}, stop {c.stop}"
              f"{', STOP HIT ' + c.stop_hit if c.stop_hit else ''}")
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
    rows = kite.nfo_instruments(OUT_DIR / "cache")
    futures = [row for row in rows if row["instrument_type"] == "FUT"]
    expiry = cycle_expiry([date.fromisoformat(row["expiry"]) for row in futures], today)
    spot = ltp(kite.quotes([SPOT_KEY])[SPOT_KEY])
    closes = [close for day, close in kite.daily_closes(SPOT_TOKEN) if day < today]
    ema = ema_with_price(closes, spot)
    print("Zerodha session valid.")
    print(f"NIFTY {spot:.2f}, daily EMA50 {ema:.2f} -> {'LONG' if spot > ema else 'SHORT'} if the cycle started now")
    print(f"Contracts for a cycle starting today: monthly expiry {expiry}")
    print(f"Next rollover day this month: {rollover_target(today.year, today.month)}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--report", action="store_true", help="print the paper account and exit")
    parser.add_argument("--check", action="store_true", help="test the Zerodha session and contract selection")
    parser.add_argument("--start-now", action="store_true",
                        help="with no open cycle, enter the current monthly cycle now instead of waiting for the 15th")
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
    PaperBot(kite).run_session(start_now=args.start_now)
    return 0


if __name__ == "__main__":
    os.environ.setdefault("SHIV_DISABLE_BACKGROUND_TASKS", "1")
    sys.exit(run_logged(main, OUT_DIR))
