"""Backtest of the Future Rollover Strategy (rules: future_rollover_strategy.md).

Data (download first with backend/scripts/download_*.py):
  * data/nse_fo_bhavcopy/NIFTY/NIFTY_<date>.csv  end-of-day prices of every NIFTY contract
  * data/zerodha/NIFTY_SPOT_minute.csv            1-minute NIFTY spot, for the futures stops

How each rule is simulated
--------------------------
Rule 2   Futures calendar: long near-month, short next-month, 1 lot each, no stop-loss.
         On the near-month expiry day both are closed at that day's close and the
         next pair (long next, short the one after) is opened at the close.
Rule 3   Options, on the first trading day of each week, at that day's CLOSE price
         (only end-of-day option prices exist for expired contracts):
           - close every open option leg from last week (Rule 3.6),
           - skip this week's expiry; SELL 4 lots CE+PE of the next expiry with
             close in 180-190 (nearest 185), BUY 1 lot CE+PE of the expiry after
             that with close in 160-170 (nearest 165). Only OTM strikes that traded.
Rule 4   Sold-option exit, per side, once a week: 2 of the 4 sold lots are bought
         back when the close is >= entry + 35% (stop-loss) or <= entry - 45%
         (target). The other 2 lots, the bought options and the futures have no
         stop and are held until the weekly / monthly roll.
Rule 5   Optional (--max-loss): when the week's P&L at a close is <= -X, close all
         options and futures until the next weekly entry, which re-opens everything.
Costs    Per order: fixed charges + slippage points x quantity + STT on the sell
         side. All configurable; the defaults are rough estimates.

Limits: option prices are daily closes, so the 9:30 entry and the intraday stop /
target are approximated by end-of-day prices (filled at the close).

Usage (from the project root):
    python backend/strategies/future_rollover/backtest.py
    python backend/strategies/future_rollover/backtest.py --max-loss 25000
    python backend/strategies/future_rollover/backtest.py --stop-pct 0.35 --target-pct 0.45
Results: backtest_results/future_rollover/<run>/ (weekly.csv, trades.csv, daily.csv)
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time as dt_time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[3]
BHAV_DIR = ROOT_DIR / "data" / "nse_fo_bhavcopy" / "NIFTY"
SPOT_MINUTE = ROOT_DIR / "data" / "zerodha" / "NIFTY_SPOT_minute.csv"
RESULTS_DIR = ROOT_DIR / "backtest_results" / "future_rollover"


# ----------------------------------------------------------------- settings

@dataclass
class Settings:
    sell_lots: int = 4
    buy_lots: int = 1
    exit_lots: int = 2               # sold lots per side that carry the stop-loss / target
    stop_pct: float = 0.35           # sold option up 35% -> buy back exit_lots
    target_pct: float = 0.45         # sold option down 45% -> buy back exit_lots
    sell_band: tuple[float, float] = (180.0, 190.0)
    buy_band: tuple[float, float] = (160.0, 170.0)
    max_loss: float = 0.0            # 0 = no weekly loss limit
    cost_per_order: float = 40.0     # brokerage + exchange/SEBI/stamp, rough
    option_slippage: float = 1.0     # points per option order
    future_slippage: float = 1.0     # points per futures order
    option_stt: float = 0.001        # on option sell premium
    future_stt: float = 0.0002       # on futures sell value
    start: date | None = None
    end: date | None = None


# --------------------------------------------------------------------- data

@dataclass(frozen=True)
class Quote:
    close: float
    volume: float
    lot: int


class Market:
    """End-of-day chain per day plus 1-minute spot bars."""

    def __init__(self, settings: Settings) -> None:
        self.days: list[date] = []
        self.options: dict[date, dict[tuple[date, float, str], Quote]] = {}
        self.futures: dict[date, dict[date, Quote]] = {}
        self.spot: dict[date, float] = {}
        self.minutes: dict[date, list[tuple[float, float, float, float]]] = defaultdict(list)
        for path in sorted(BHAV_DIR.glob("NIFTY_*.csv")):
            day = date.fromisoformat(path.stem.split("_", 1)[1])
            if (settings.start and day < settings.start) or (settings.end and day > settings.end):
                continue
            options: dict[tuple[date, float, str], Quote] = {}
            futures: dict[date, Quote] = {}
            with path.open(newline="", encoding="utf-8") as handle:
                for row in csv.DictReader(handle):
                    expiry = date.fromisoformat(row["XpryDt"])
                    quote = Quote(float(row["ClsPric"] or 0), float(row["TtlTradgVol"] or 0),
                                  int(float(row["NewBrdLotQty"] or 65)))
                    if row["FinInstrmTp"] == "IDO":
                        options[(expiry, float(row["StrkPric"]), row["OptnTp"])] = quote
                    elif row["FinInstrmTp"] == "IDF":
                        futures[expiry] = quote
                    if day not in self.spot and row["UndrlygPric"]:
                        self.spot[day] = float(row["UndrlygPric"])
            self.days.append(day)
            self.options[day] = options
            self.futures[day] = futures
        if not self.days:
            raise SystemExit(f"No bhavcopy files in {BHAV_DIR}; run backend/scripts/download_nse_fo_bhavcopy.py")
        if SPOT_MINUTE.exists():
            with SPOT_MINUTE.open(newline="", encoding="utf-8") as handle:
                for row in csv.DictReader(handle):
                    stamp = datetime.fromisoformat(row["timestamp"][:19])
                    if stamp.time() >= dt_time(15, 30):
                        continue
                    self.minutes[stamp.date()].append(
                        (float(row["open"]), float(row["high"]), float(row["low"]), float(row["close"]))
                    )

    def option_expiries(self, day: date) -> list[date]:
        return sorted({key[0] for key in self.options[day] if key[0] >= day})

    def future_expiries(self, day: date) -> list[date]:
        return sorted(expiry for expiry in self.futures[day] if expiry >= day)


# ---------------------------------------------------------------- strategy

@dataclass
class OptionLeg:
    role: str
    expiry: date
    strike: float
    kind: str           # CE / PE
    side: int           # +1 bought, -1 sold
    lots: int
    lot_size: int
    entry: float
    opened: date
    last: float = 0.0

    @property
    def qty(self) -> int:
        return self.lots * self.lot_size

    @property
    def name(self) -> str:
        return f"{self.expiry:%d%b%y} {self.strike:g}{self.kind}".upper()


@dataclass
class FutureLeg:
    role: str           # LONG_NEAR / SHORT_FAR
    expiry: date
    side: int
    lot_size: int
    entry: float | None = None   # None once closed
    last: float = 0.0


@dataclass
class Week:
    start: date
    sell_expiry: date | None = None
    buy_expiry: date | None = None
    sold_pe: float | None = None
    sold_ce: float | None = None
    bought_pe: float | None = None
    bought_ce: float | None = None
    credit: float = 0.0
    ce_exit: str = ""            # "", "STOP" or "TARGET": what closed the call exit lots
    pe_exit: str = ""
    events: list[str] = field(default_factory=list)
    halted: bool = False
    start_equity: float = 0.0
    end_equity: float = 0.0
    options_pnl: float = 0.0
    futures_pnl: float = 0.0
    note: str = ""


def pick_by_premium(
    chain: dict[tuple[date, float, str], Quote],
    expiry: date,
    kind: str,
    band: tuple[float, float],
    spot: float | None = None,
) -> tuple[float, Quote] | None:
    """Strike whose close is inside the band (nearest the band's middle), else nearest the band.

    With spot given, only out-of-the-money strikes are considered. Only strikes that
    traded that day count, so a stale closing price is never chosen.
    """
    target = (band[0] + band[1]) / 2
    candidates = [
        (strike, quote) for (exp, strike, typ), quote in chain.items()
        if exp == expiry and typ == kind and quote.close > 0 and quote.volume > 0
        and (spot is None or (strike > spot if kind == "CE" else strike < spot))
    ]
    if not candidates:
        return None
    inside = [item for item in candidates if band[0] <= item[1].close <= band[1]]
    pool = inside or candidates
    return min(pool, key=lambda item: (abs(item[1].close - target), item[0]))


def choose_expiries(expiries: list[date], day: date) -> tuple[date, date] | None:
    """Skip this week's expiry; sell the next one, buy the one after (Rule 3.1)."""
    upcoming = [expiry for expiry in expiries if expiry >= day]
    if upcoming and upcoming[0].isocalendar()[:2] == day.isocalendar()[:2]:
        upcoming = upcoming[1:]
    if len(upcoming) < 2:
        return None
    return upcoming[0], upcoming[1]


def exit_levels(entry: float, stop_pct: float, target_pct: float) -> tuple[float, float]:
    """Rule 4: (stop-loss, target) prices of a sold option: entry + stop_pct, entry - target_pct."""
    return round(entry * (1 + stop_pct), 2), round(entry * (1 - target_pct), 2)


def exit_reason(price: float, stop: float, target: float) -> str | None:
    """'STOP' when the sold option rose to its stop, 'TARGET' when it fell to its target."""
    if price <= 0:
        return None
    if price >= stop:
        return "STOP"
    if price <= target:
        return "TARGET"
    return None


class Backtest:
    def __init__(self, market: Market, settings: Settings) -> None:
        self.m = market
        self.s = settings
        self.options: list[OptionLeg] = []
        self.futures: list[FutureLeg] = []
        self.realized = 0.0
        self.realized_options = 0.0
        self.realized_futures = 0.0
        self.costs = 0.0
        self.trades: list[dict] = []
        self.daily: list[dict] = []
        self.weeks: list[Week] = []
        self.week: Week | None = None
        self.basis: dict[date, float] = {}

    # ---------------------------------------------------------- orders
    def _cost(self, price: float, qty: int, sell: bool, option: bool) -> float:
        slippage = (self.s.option_slippage if option else self.s.future_slippage) * qty
        stt = price * qty * (self.s.option_stt if option else self.s.future_stt) if sell else 0.0
        return self.s.cost_per_order + slippage + stt

    def _log(self, day: date, action: str, name: str, side: str, qty: int, price: float, pnl: float = 0.0,
             note: str = "") -> None:
        self.trades.append({
            "date": day.isoformat(), "action": action, "instrument": name, "side": side,
            "qty": qty, "price": round(price, 2), "realized_pnl": round(pnl, 2), "note": note,
        })

    def _open_option(self, day: date, role: str, expiry: date, strike: float, kind: str, side: int,
                     lots: int, quote: Quote) -> OptionLeg:
        leg = OptionLeg(role, expiry, strike, kind, side, lots, quote.lot, quote.close, day, quote.close)
        cost = self._cost(quote.close, leg.qty, side < 0, True)
        self.costs += cost
        self.realized -= cost
        self.options.append(leg)
        self._log(day, "OPEN", leg.name, "BUY" if side > 0 else "SELL", leg.qty, quote.close, -cost, role)
        return leg

    def _close_option(self, day: date, leg: OptionLeg, price: float, reason: str, lots: int | None = None) -> None:
        """Close the leg, or only `lots` of it (the rest stays open at the same entry)."""
        lots = leg.lots if lots is None else min(lots, leg.lots)
        qty = lots * leg.lot_size
        pnl = (price - leg.entry) * leg.side * qty
        cost = 0.0 if reason == "EXPIRY" else self._cost(price, qty, leg.side > 0, True)
        self.costs += cost
        self.realized += pnl - cost
        self.realized_options += pnl - cost
        if self.week:
            self.week.options_pnl += pnl - cost
        leg.lots -= lots
        if leg.lots <= 0:
            self.options.remove(leg)
        self._log(day, "CLOSE", leg.name, "SELL" if leg.side > 0 else "BUY", qty, price, pnl - cost, reason)

    def _open_future(self, day: date, leg: FutureLeg, price: float, note: str) -> None:
        leg.entry = price
        leg.last = price
        cost = self._cost(price, leg.lot_size, leg.side < 0, False)
        self.costs += cost
        self.realized -= cost
        self.realized_futures -= cost
        if self.week:
            self.week.futures_pnl -= cost
        self._log(day, "OPEN", f"FUT {leg.expiry:%b%y}".upper(), "BUY" if leg.side > 0 else "SELL",
                  leg.lot_size, price, -cost, note)

    def _close_future(self, day: date, leg: FutureLeg, price: float, note: str) -> None:
        if leg.entry is None:  # already flat: nothing to close
            return
        pnl = (price - leg.entry) * leg.side * leg.lot_size
        cost = self._cost(price, leg.lot_size, leg.side > 0, False)
        self.costs += cost
        self.realized += pnl - cost
        self.realized_futures += pnl - cost
        if self.week:
            self.week.futures_pnl += pnl - cost
        self._log(day, "CLOSE", f"FUT {leg.expiry:%b%y}".upper(), "SELL" if leg.side > 0 else "BUY",
                  leg.lot_size, price, pnl - cost, note)
        leg.entry = None

    # ---------------------------------------------------------- pricing
    def _option_price(self, day: date, leg: OptionLeg) -> float:
        quote = self.m.options[day].get((leg.expiry, leg.strike, leg.kind))
        if quote and quote.close > 0:
            leg.last = quote.close
        return leg.last

    def _future_price(self, day: date, leg: FutureLeg) -> float:
        quote = self.m.futures[day].get(leg.expiry)
        if quote and quote.close > 0:
            leg.last = quote.close
        return leg.last

    def equity(self, day: date) -> float:
        open_options = sum(
            (self._option_price(day, leg) - leg.entry) * leg.side * leg.qty for leg in self.options
        )
        open_futures = sum(
            (self._future_price(day, leg) - leg.entry) * leg.side * leg.lot_size
            for leg in self.futures if leg.entry is not None
        )
        return self.realized + open_options + open_futures

    # ---------------------------------------------------------- futures
    def _open_future_pair(self, day: date) -> None:
        expiries = self.m.future_expiries(day)
        near = [expiry for expiry in expiries if expiry > day]
        if len(near) < 2:
            return
        lot = self.m.futures[day][near[0]].lot
        self.futures = [
            FutureLeg("LONG_NEAR", near[0], +1, lot),
            FutureLeg("SHORT_FAR", near[1], -1, lot),
        ]
        for leg in self.futures:
            self._open_future(day, leg, self._future_price(day, leg), "CALENDAR_ENTRY")

    def _roll_futures(self, day: date) -> None:
        for leg in self.futures:
            self._close_future(day, leg, self._future_price(day, leg), "MONTHLY_ROLL")
        self._open_future_pair(day)

    # ---------------------------------------------------------- options
    def _weekly_entry(self, day: date) -> None:
        if self.week:
            self.week.end_equity = self.equity(day)
        for leg in list(self.options):
            self._close_option(day, leg, self._option_price(day, leg), "WEEKLY_ROLL")
        week = Week(start=day)
        if self.week:
            self.weeks.append(self.week)
        self.week = week
        if not self.futures or any(leg.entry is None for leg in self.futures):
            # first week, or everything was closed by the weekly loss limit
            for leg in self.futures:
                if leg.entry is not None:
                    self._close_future(day, leg, self._future_price(day, leg), "RESET")
            self._open_future_pair(day)
        chain = self.m.options[day]
        spot = self.m.spot[day]
        expiries = choose_expiries(self.m.option_expiries(day), day)
        if expiries is None:
            week.note = "no expiries"
            week.start_equity = self.equity(day)
            return
        week.sell_expiry, week.buy_expiry = expiries
        picks = {
            ("SELL", "CE"): pick_by_premium(chain, week.sell_expiry, "CE", self.s.sell_band, spot),
            ("SELL", "PE"): pick_by_premium(chain, week.sell_expiry, "PE", self.s.sell_band, spot),
            ("BUY", "CE"): pick_by_premium(chain, week.buy_expiry, "CE", self.s.buy_band, spot),
            ("BUY", "PE"): pick_by_premium(chain, week.buy_expiry, "PE", self.s.buy_band, spot),
        }
        if any(pick is None for pick in picks.values()):
            week.note = "missing strikes"
            week.start_equity = self.equity(day)
            return
        for (action, kind), (strike, quote) in picks.items():
            selling = action == "SELL"
            expiry = week.sell_expiry if selling else week.buy_expiry
            self._open_option(day, f"{action}_{kind}", expiry, strike, kind, -1 if selling else 1,
                              self.s.sell_lots if selling else self.s.buy_lots, quote)
        week.sold_ce, week.sold_pe = picks[("SELL", "CE")][0], picks[("SELL", "PE")][0]
        week.bought_ce, week.bought_pe = picks[("BUY", "CE")][0], picks[("BUY", "PE")][0]
        week.credit = (
            self.s.sell_lots * (picks[("SELL", "CE")][1].close + picks[("SELL", "PE")][1].close)
            - self.s.buy_lots * (picks[("BUY", "CE")][1].close + picks[("BUY", "PE")][1].close)
        )
        week.start_equity = self.equity(day)

    def _sold_exits(self, day: date) -> None:
        """Rule 4: buy back exit_lots of a sold side at its stop-loss or target (once per side a week)."""
        week = self.week
        if week is None or week.halted or week.sell_expiry is None or day <= week.start:
            return
        for kind in ("CE", "PE"):
            flag = f"{kind.lower()}_exit"
            sold = next((leg for leg in self.options if leg.role == f"SELL_{kind}"), None)
            if getattr(week, flag) or sold is None:
                continue
            stop, target = exit_levels(sold.entry, self.s.stop_pct, self.s.target_pct)
            price = self._option_price(day, sold)
            reason = exit_reason(price, stop, target)
            if reason is None:
                continue
            self._close_option(day, sold, price, f"SOLD_{reason}", lots=self.s.exit_lots)
            setattr(week, flag, reason)
            week.events.append(f"{day:%d%b} {kind} {reason.lower()}")

    def _expire_options(self, day: date) -> None:
        for leg in [leg for leg in self.options if leg.expiry <= day]:
            self._close_option(day, leg, self._option_price(day, leg), "EXPIRY")

    def _loss_limit(self, day: date) -> None:
        week = self.week
        if not self.s.max_loss or week is None or week.halted:
            return
        if self.equity(day) - week.start_equity <= -self.s.max_loss:
            for leg in list(self.options):
                self._close_option(day, leg, self._option_price(day, leg), "MAX_LOSS")
            for leg in self.futures:
                self._close_future(day, leg, self._future_price(day, leg), "MAX_LOSS")
            week.halted = True
            week.note = "max loss hit"

    # ---------------------------------------------------------- run
    def run(self) -> None:
        previous_week = None
        for day in self.m.days:
            iso_week = day.isocalendar()[:2]
            self._expire_options(day)
            if self.futures and any(leg.expiry == day for leg in self.futures):
                self._roll_futures(day)
            if iso_week != previous_week:
                self._weekly_entry(day)
                previous_week = iso_week
            else:
                self._sold_exits(day)
            self._loss_limit(day)
            self.daily.append({
                "date": day.isoformat(), "spot": self.m.spot.get(day),
                "equity": round(self.equity(day), 2),
                "realized_options": round(self.realized_options, 2),
                "realized_futures": round(self.realized_futures, 2),
                "costs": round(self.costs, 2),
            })
        if self.week:
            self.week.end_equity = self.equity(self.m.days[-1])
            self.weeks.append(self.week)


# ----------------------------------------------------------------- reports

def _write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def report(bt: Backtest, run_name: str) -> dict:
    weekly = []
    for week in bt.weeks:
        weekly.append({
            "week_start": week.start.isoformat(),
            "sell_expiry": week.sell_expiry.isoformat() if week.sell_expiry else "",
            "buy_expiry": week.buy_expiry.isoformat() if week.buy_expiry else "",
            "sold_pe": week.sold_pe, "sold_ce": week.sold_ce,
            "bought_pe": week.bought_pe, "bought_ce": week.bought_ce,
            "net_credit_pts": round(week.credit, 2),
            "call_exit": week.ce_exit, "put_exit": week.pe_exit,
            "events": "; ".join(week.events),
            "week_pnl": round(week.end_equity - week.start_equity, 2),
            "note": week.note,
        })
    equity = [row["equity"] for row in bt.daily]
    peak, drawdown = float("-inf"), 0.0
    for value in equity:
        peak = max(peak, value)
        drawdown = min(drawdown, value - peak)
    pnl = [row["week_pnl"] for row in weekly]
    summary = {
        "run": run_name,
        "period": f"{bt.m.days[0]} -> {bt.m.days[-1]}",
        "weeks": len(weekly),
        "total_pnl": round(equity[-1], 0) if equity else 0,
        "options_realized": round(bt.realized_options, 0),
        "futures_realized": round(bt.realized_futures, 0),
        "costs": round(bt.costs, 0),
        "winning_weeks": sum(1 for value in pnl if value > 0),
        "losing_weeks": sum(1 for value in pnl if value <= 0),
        "best_week": max(pnl) if pnl else 0,
        "worst_week": min(pnl) if pnl else 0,
        "max_drawdown": round(drawdown, 0),
        "sold_stops": sum((week.ce_exit == "STOP") + (week.pe_exit == "STOP") for week in bt.weeks),
        "sold_targets": sum((week.ce_exit == "TARGET") + (week.pe_exit == "TARGET") for week in bt.weeks),
        "max_loss_exits": sum(1 for week in bt.weeks if week.note == "max loss hit"),
    }
    out = RESULTS_DIR / run_name
    out.mkdir(parents=True, exist_ok=True)
    _write_csv(out / "weekly.csv", weekly)
    _write_csv(out / "trades.csv", bt.trades)
    _write_csv(out / "daily.csv", bt.daily)
    _write_csv(out / "summary.csv", [summary])
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--start", type=date.fromisoformat)
    parser.add_argument("--end", type=date.fromisoformat)
    parser.add_argument("--max-loss", type=float, default=0.0, help="weekly loss limit in rupees (0 = off)")
    parser.add_argument("--stop-pct", type=float, default=0.35, help="sold option stop-loss, 0.35 = +35%%")
    parser.add_argument("--target-pct", type=float, default=0.45, help="sold option target, 0.45 = -45%%")
    parser.add_argument("--name", default="")
    args = parser.parse_args()
    settings = Settings(
        start=args.start, end=args.end, max_loss=args.max_loss,
        stop_pct=args.stop_pct, target_pct=args.target_pct,
    )
    name = args.name or "_".join(filter(None, [
        f"sl{int(args.stop_pct * 100)}_tgt{int(args.target_pct * 100)}",
        f"maxloss{int(args.max_loss)}" if args.max_loss else "",
    ]))
    market = Market(settings)
    bt = Backtest(market, settings)
    bt.run()
    summary = report(bt, name)
    for key, value in summary.items():
        print(f"{key:>18}: {value}")
    print(f"{'results':>18}: {RESULTS_DIR / name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
