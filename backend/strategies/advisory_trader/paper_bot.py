"""Advisory Trader paper bot: buys and sells options from the Advisory page's signals.

PAPER TRADING ONLY: live Zerodha prices, virtual money, no real orders are ever placed.

The Advisory scan decides WHAT to trade; this bot only trades it. It reads the day's signal log
(cache/advisory_signals/<day>.json), which the dashboard writes after each scan, and never changes it. It starts no
scan itself: "Auto every 15 min" must be on (or scans run by hand) on the Advisory page.

Rules:
    BUY        each NEW advised signal (9:30 am - 2:30 pm): 1 lot of the option the signal names, at the best ask,
               within FRESH_MINUTES of the scan that found it. Older signals are not chased.
               Not bought when the stock is already at the signal's stop or target, or when the cash does not cover it.
    TARGET     the stock touches the signal's target  -> sold at the best bid
    STOP       the stock touches the signal's stop    -> sold at the best bid
               (the stock's live price, checked every few seconds)
    SQUARE-OFF anything still open at 3:15 pm
Each stock and side is traded once a day, as in the signal log. Charges are included.

Run (from the project root or backend):
    python backend/strategies/advisory_trader/paper_bot.py             # today's session, until 3:30 pm
    python backend/strategies/advisory_trader/paper_bot.py --report    # the paper account
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time as dt_time
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[2]
ROOT_DIR = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from indian_time import now_ist  # noqa: E402
from strategies.session_control import SessionControl  # noqa: E402
from strategies.trade_advisor.scanner import SIGNAL_DIR  # noqa: E402  (where the Advisory scan logs its signals)
from strategies.trishul_nifty.paper_bot import (  # noqa: E402  (read-only Zerodha client, fills, charges)
    SPOT_KEY, Kite, Leg, charges, connect, fill_price, ltp,
)

OUT_DIR = Path(os.getenv("ADVISORY_TRADER_PAPER_DIR") or ROOT_DIR / "paper_trading" / "advisory_trader")
AUTO_PATH = ROOT_DIR / "cache" / "advisory_auto.json"       # the Advisory page's "Auto every 15 min" switch
CAPITAL = 500_000.0              # virtual money: a lot costs about Rs 4,000-30,000 and many can be open together
LOTS = 1
FRESH_MINUTES = 5                # a signal is bought only this soon after the scan that found it
SQUARE_OFF = dt_time(15, 15)
MARKET_OPEN = dt_time(9, 15)
MARKET_CLOSE = dt_time(15, 30)
POLL_SECONDS = 3.0
LIVE_MARK_SECONDS = 30.0


# ===================================================================== rules (pure, tested)

def signal_id(signal: dict[str, Any]) -> str:
    return f"{signal['symbol']}|{signal['side']}"


def stock_key(symbol: str) -> str:
    return SPOT_KEY if symbol == "NIFTY" else f"NSE:{symbol}"


def signal_age(signal: dict[str, Any], now: datetime) -> float:
    """Minutes since the scan that found the signal."""
    found = datetime.combine(now.date(), datetime.strptime(signal["found"], "%H:%M").time())
    return (now.replace(tzinfo=None) - found).total_seconds() / 60


def exit_reason(kind: str, spot: float, stop: float, target: float) -> str:
    """SIGNAL_STOP / SIGNAL_TARGET when the stock is at or past that level of a call's (CE) or put's (PE) signal."""
    if spot <= 0:
        return ""
    up = kind == "CE"
    if spot <= stop if up else spot >= stop:
        return "SIGNAL_STOP"
    return "SIGNAL_TARGET" if (spot >= target if up else spot <= target) else ""


def read_signals(day: date, folder: Path = SIGNAL_DIR) -> list[dict[str, Any]]:
    """The day's Advisory signals; none when there is no log yet, or while the scan is writing it."""
    try:
        return json.loads((folder / f"{day.isoformat()}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


# ===================================================================== state

@dataclass
class SignalLeg(Leg):
    """A bought option and the signal it came from; stop and target are prices of the STOCK."""
    stock: str = ""
    stop: float = 0.0
    target: float = 0.0
    signal_at: str = ""
    stock_entry: float = 0.0
    stock_last: float = 0.0


@dataclass
class State:
    capital: float = CAPITAL
    realized: float = 0.0
    costs: float = 0.0
    legs: list[SignalLeg] = field(default_factory=list)
    started: str = ""
    day: str = ""
    trades_today: int = 0
    signals: dict[str, dict[str, Any]] = field(default_factory=dict)     # today's, by signal_id: what was done with each

    @classmethod
    def load(cls, path: Path) -> "State":
        if not path.exists():
            return cls(started=now_ist().isoformat(timespec="seconds"))
        data = json.loads(path.read_text(encoding="utf-8"))
        known = set(SignalLeg.__dataclass_fields__)
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__ and k != "legs"},
                   legs=[SignalLeg(**{k: v for k, v in leg.items() if k in known}) for leg in data.get("legs", [])])

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {**asdict(self), "strategy": "Advisory Trader option buying",
                   "saved_at": now_ist().isoformat(timespec="seconds")}
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        from atomic_file import replace_file
        replace_file(temporary, path)

    def unrealized(self) -> float:
        return sum((leg.last - leg.entry) * leg.side * leg.qty for leg in self.legs)

    def equity(self) -> float:
        return self.capital + self.realized + self.unrealized()

    def cash(self) -> float:
        """Money not tied up in open options."""
        return self.capital + self.realized - sum(leg.entry * leg.qty for leg in self.legs)


# ===================================================================== bot

class AdvisoryTraderBot(SessionControl):
    def __init__(self, kite: Kite, out_dir: Path = OUT_DIR, signal_dir: Path = SIGNAL_DIR) -> None:
        self.kite = kite
        self.out = out_dir
        self.signal_dir = signal_dir
        self.out.mkdir(parents=True, exist_ok=True)
        self.state_path = self.out / "state.json"
        self.state = State.load(self.state_path)
        self.instruments: dict[str, dict] | None = None
        self.auto_scan: bool | None = None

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

    def _contract(self, symbol: str) -> dict | None:
        if self.instruments is None:
            self.instruments = {row["tradingsymbol"]: row for row in self.kite.nfo_instruments(self.out / "cache", None)}
        return self.instruments.get(symbol)

    # -------------------------------------------------- signals -> trades
    def new_day(self, today: date) -> None:
        if self.state.day != today.isoformat():
            self.state.day, self.state.trades_today, self.state.signals = today.isoformat(), 0, {}

    def _mark(self, signal: dict[str, Any], status: str, note: str) -> None:
        """Remember what was done with a signal: each one is handled once."""
        self.state.signals[signal_id(signal)] = {"at": signal["at"], "symbol": signal["symbol"], "side": signal["side"],
                                                 "status": status, "note": note}

    def follow_signals(self) -> None:
        """Buy every signal not handled yet; the ones that cannot be bought are logged with the reason."""
        now = now_ist()
        if now.time() >= SQUARE_OFF:
            return
        fresh, missed = [], []
        for signal in read_signals(now.date(), self.signal_dir):
            if signal_id(signal) in self.state.signals:
                continue
            (fresh if signal_age(signal, now) <= FRESH_MINUTES else missed).append(signal)
        for signal in missed:
            self._mark(signal, "SKIPPED", f"found {signal['found']}, more than {FRESH_MINUTES} minutes ago")
        if missed:
            self.log(f"{len(missed)} earlier signal(s) not chased (more than {FRESH_MINUTES} minutes old): "
                     + ", ".join(f"{s['symbol']} {s['side']} {s['at']}" for s in missed))
        tradable = [s for s in fresh if s.get("option")]
        quotes = self.kite.quotes([key for s in tradable for key in (stock_key(s["symbol"]), f"NFO:{s['option']}")]) \
            if tradable else {}
        for signal in fresh:
            self.open_trade(signal, quotes)
        if fresh or missed:
            self.state.save(self.state_path)

    def open_trade(self, signal: dict[str, Any], quotes: dict[str, dict]) -> None:
        name = f"{signal['symbol']} {signal['side']} ({signal['at']})"

        def skip(reason: str) -> None:
            self._mark(signal, "SKIPPED", reason)
            self.log(f"SKIP {name}: {reason}.")

        if not signal.get("option"):
            return skip("the signal has no option contract")
        contract = self._contract(signal["option"])
        if contract is None:
            return skip(f"{signal['option']} is not in Zerodha's contract list")
        quote = quotes.get(f"NFO:{signal['option']}", {})
        spot = ltp(quotes.get(stock_key(signal["symbol"]), {}))
        price = fill_price(quote, "BUY")
        if price <= 0 or spot <= 0:
            return skip("no live price")
        kind = "CE" if signal["side"] == "CALL" else "PE"
        if signal.get("result") in ("STOP", "TARGET") or exit_reason(kind, spot, signal["stop"], signal["target"]):
            return skip(f"{signal['symbol']} at {spot:,.2f} already touched the signal's stop or target")
        qty = int(float(contract["lot_size"])) * LOTS
        cost = charges(price, qty, "BUY", kind)
        if price * qty + cost > self.state.cash():
            return skip(f"needs Rs {price * qty + cost:,.0f}, cash left Rs {self.state.cash():,.0f}")
        leg = SignalLeg(f"ADVISORY_{kind}", signal["option"], kind, float(contract["strike"]), str(contract["expiry"]), 1,
                        qty, price, now_ist().isoformat(timespec="seconds"), ltp(quote) or price, stock=signal["symbol"],
                        stop=signal["stop"], target=signal["target"], signal_at=signal["at"], stock_entry=spot,
                        stock_last=spot)
        self.state.costs += cost
        self.state.realized -= cost
        self.state.legs.append(leg)
        self.state.trades_today += 1
        self._mark(signal, "BOUGHT", f"{leg.symbol} @ {price:.2f}")
        self._ledger({"time": leg.opened, "cycle": f"{now_ist():%Y-%m-%d}", "action": "OPEN", "role": leg.role,
                      "symbol": leg.symbol, "side": "BUY", "qty": qty, "price": price, "ltp": ltp(quote),
                      "charges": round(cost, 2), "realized_pnl": round(-cost, 2)})
        self.log(f"BUY {leg.symbol} qty {qty} @ {price:.2f} (Rs {price * qty:,.0f}): signal {name}, {leg.stock} {spot:,.2f}, "
                 f"stop {leg.stop:,.2f}, target {leg.target:,.2f}")
        self.state.save(self.state_path)

    def close_leg(self, leg: SignalLeg, quote: dict, reason: str) -> None:
        price = fill_price(quote, "SELL") or leg.last
        pnl = (price - leg.entry) * leg.qty
        cost = charges(price, leg.qty, "SELL", leg.kind)
        self.state.costs += cost
        self.state.realized += pnl - cost
        self.state.legs.remove(leg)
        done = self.state.signals.get(f"{leg.stock}|{'CALL' if leg.kind == 'CE' else 'PUT'}")
        if done and done["status"] == "BOUGHT":
            bought_cost = charges(leg.entry, leg.qty, "BUY", leg.kind)
            done.update(status=reason, note=f"{leg.symbol} {leg.entry:.2f} -> {price:.2f}",
                        pnl=round(pnl - cost - bought_cost, 2))
        self._ledger({"time": now_ist().isoformat(timespec="seconds"), "cycle": leg.opened[:10], "action": "CLOSE",
                      "role": reason, "symbol": leg.symbol, "side": "SELL", "qty": leg.qty, "price": price,
                      "ltp": ltp(quote), "charges": round(cost, 2), "realized_pnl": round(pnl - cost, 2)})
        self.log(f"SELL {leg.symbol} qty {leg.qty} @ {price:.2f} ({reason.replace('_', ' ').lower()}, {leg.stock} "
                 f"{leg.stock_last:,.2f}): P&L Rs {pnl - cost:+,.0f}")
        self.state.save(self.state_path)

    def watch_positions(self) -> None:
        """Re-price the open options and sell those whose stock touched the stop or target, or everything at 3:15 pm."""
        if not self.state.legs:
            return
        quotes = self.kite.quotes(sorted({key for leg in self.state.legs for key in (leg.key, stock_key(leg.stock))}))
        now = now_ist()
        for leg in list(self.state.legs):
            quote = quotes.get(leg.key, {})
            leg.last = ltp(quote) or leg.last
            leg.stock_last = ltp(quotes.get(stock_key(leg.stock), {})) or leg.stock_last
            reason = exit_reason(leg.kind, leg.stock_last, leg.stop, leg.target)
            if now.time() >= SQUARE_OFF or leg.opened[:10] != now.date().isoformat():   # or left from an earlier day
                reason = reason or "SQUARE_OFF"
            if reason:
                self.close_leg(leg, quote, reason)

    # -------------------------------------------------- session
    def check_auto_scan(self) -> None:
        """Say once, and again on every change, whether the Advisory page scans by itself: no scans = no signals."""
        try:
            on = bool(json.loads(AUTO_PATH.read_text(encoding="utf-8")).get("enabled"))
        except (OSError, ValueError):
            on = False
        if on != self.auto_scan:
            self.auto_scan = on
            self.log("Advisory auto-scan is ON: new signals every 15 minutes." if on else
                     "WARNING: the Advisory auto-scan is OFF. Switch on \"Auto every 15 min\" on the Advisory page, "
                     "or there will be no signals to trade.")

    def mark_live(self) -> None:
        self.state.save(self.state_path)
        live = {"time": now_ist().isoformat(timespec="seconds"), "unrealized": round(self.state.unrealized(), 2),
                "equity": round(self.state.equity(), 2), "positions": len(self.state.legs)}
        (self.out / "live.json").write_text(json.dumps(live), encoding="utf-8")

    def end_of_day(self, today: date) -> None:
        self.watch_positions()                                    # past 3:15 pm: closes whatever is left
        equity = self.state.equity()
        row = {"date": today.isoformat(), "trades": self.state.trades_today,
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
        self.mark_live()
        skipped = sum(s["status"] == "SKIPPED" for s in self.state.signals.values())
        self.log(f"END OF DAY: {len(self.state.signals)} signals, {self.state.trades_today} trades, {skipped} skipped, "
                 f"equity Rs {equity:,.0f} ({row['return_pct']:+.2f}%).")

    def run_session(self) -> None:
        today = now_ist().date()
        if today.weekday() >= 5 or now_ist().time() >= MARKET_CLOSE:
            self.log("Market closed: nothing to do.")
            return
        self.new_day(today)
        self.clear_stop_request()
        self.log("Session started (Advisory Trader: buys the Advisory page's signals, paper trading, virtual money, "
                 "no real orders).")
        while now_ist().time() < MARKET_OPEN:
            if self.stop_requested():
                return
            time.sleep(10)
        if str(self.kite.quotes([SPOT_KEY]).get(SPOT_KEY, {}).get("timestamp") or "")[:10] != today.isoformat():
            self.log("No trading today (holiday): NIFTY price was not updated.")
            return
        last_mark = 0.0
        while now_ist().time() < MARKET_CLOSE:
            if self.stop_requested():
                self.mark_live()
                return
            try:
                self.watch_positions()
                self.follow_signals()
                if time.time() - last_mark >= LIVE_MARK_SECONDS:
                    self.check_auto_scan()
                    self.mark_live()
                    last_mark = time.time()
            except Exception as exc:  # keep the session alive; the next poll retries
                self.log(f"ERROR {type(exc).__name__}: {exc}")
                time.sleep(10)
            time.sleep(POLL_SECONDS)
        self.end_of_day(today)


# ===================================================================== entry points

def report(out_dir: Path = OUT_DIR) -> None:
    state = State.load(out_dir / "state.json")
    print("ADVISORY TRADER PAPER ACCOUNT (virtual money)")
    print(f"  equity : Rs {state.equity():,.0f} ({(state.equity() / state.capital - 1) * 100:+.2f}%)   "
          f"booked Rs {state.realized:,.0f}   charges Rs {state.costs:,.0f}   trades today {state.trades_today}")
    for leg in state.legs:
        print(f"  open   : BOUGHT {leg.symbol} qty {leg.qty} @ {leg.entry:.2f}, now {leg.last:.2f}; {leg.stock} "
              f"{leg.stock_last:,.2f}, stop {leg.stop:,.2f}, target {leg.target:,.2f}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--report", action="store_true", help="print the paper account and exit")
    args = parser.parse_args()
    if args.report:
        report()
        return 0
    if now_ist().weekday() >= 5:
        print("Weekend: nothing to do.")
        return 0
    kite = connect(wait_until_close=True, out_dir=OUT_DIR)
    if kite is None:
        print("No valid Zerodha session today; nothing was done.")
        return 1
    AdvisoryTraderBot(kite).run_session()
    return 0


if __name__ == "__main__":
    os.environ.setdefault("SHIV_DISABLE_BACKGROUND_TASKS", "1")
    from strategies.trishul_nifty.paper_bot import run_logged
    sys.exit(run_logged(main, OUT_DIR))
