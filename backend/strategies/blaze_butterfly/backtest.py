"""Backtest of the Blaze Butterfly rules (the same rule functions as paper_bot.py) on NSE end-of-day prices.

Data: data/nse_fo_bhavcopy/NIFTY/NIFTY_<date>.csv (download with backend/scripts/download_nse_fo_bhavcopy.py).

How each rule is simulated
--------------------------
Entry      Every Monday that NSE traded, at that day's LAST TRADED price (only end-of-day prices exist for
           expired options; the slide's backtest enters at 3:16 pm). Strikes that did not trade are skipped.
           Next week's expiry (8 DTE). ATM = strike nearest to NIFTY's close.
           BUY 1 put ATM-200, SELL 2 puts ATM-400, BUY 1 put ATM-800, x `lots`.
Sizing     lots = capital // margin per butterfly (Rs 10 lakh / Rs 70,000 = 14). Deployed capital = lots x margin.
Limits     net credit <= 0.6%, net debit <= 0.7% of deployed capital, on the quoted prices (before slippage);
           otherwise strikes move 100 points
           further OTM (up to 400); no fit -> no trade that week.
Exits      Once a day at the close: open P&L >= +1% of deployed (TARGET) or <= -1% (STOP_LOSS), filled at that
           close, so an exit can land beyond the 1% level. Still open on the day before expiry: closed at the
           close (TIME_EXIT), then that Monday's new entry.
Costs      per order Rs 40 (one order per 1,800 quantity, NSE's freeze limit) + STT 0.1% of the sell premium
           + slippage points on every option bought or sold.

Limits of the test: the intraday target/stop (checked every few seconds live) is only seen at the close, and
Monday holidays skip that week.

Usage (from the project root):
    python backend/strategies/blaze_butterfly/backtest.py                      # Rs 10 lakh, all data
    python backend/strategies/blaze_butterfly/backtest.py --capital 1000000 --slippage 1
    python backend/strategies/blaze_butterfly/backtest.py --start 2026-01-01 --end 2026-08-31
Results: backtest_results/blaze_butterfly/<run>/ (trades.csv, legs.csv, weeks.csv, daily.csv, summary.csv)
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
ROOT_DIR = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from strategies.blaze_butterfly.paper_bot import (  # noqa: E402  (the live bot's rules)
    MARGIN_PER_LOT, STOP_PCT, TARGET_PCT, exit_reason, limits_check, net_premium, pick_expiry, shifts_to_try,
    strikes_for,
)
from strategies.trishul_nifty.paper_bot import nearest_strike  # noqa: E402

BHAV_DIR = ROOT_DIR / "data" / "nse_fo_bhavcopy" / "NIFTY"
RESULTS_DIR = ROOT_DIR / "backtest_results" / "blaze_butterfly"
FREEZE_QTY = 1800


@dataclass
class Settings:
    capital: float = 1_000_000.0
    margin: float = MARGIN_PER_LOT
    slippage: float = 0.5            # points per option unit bought or sold
    cost_per_order: float = 40.0
    stt: float = 0.001               # on sell premium
    start: date | None = None
    end: date | None = None


class Market:
    """Per day: NIFTY close and {(expiry, strike): (put price, lot size)}, for puts that TRADED that day.

    Price = the last traded price (what a 3:16-3:30 pm trader sees; it matched the strategy's broker screenshot
    of 28 Sep 2026 exactly), else NSE's close. Strikes with no trades are left out: NSE still lists a theoretical
    close for them (23050 PE on 9 Mar 2026: volume 0, "close" 0.75 next to 140 and 154), which is not a price.
    """

    def __init__(self, settings: Settings) -> None:
        self.days: list[date] = []
        self.spot: dict[date, float] = {}
        self.puts: dict[date, dict[tuple[date, float], tuple[float, int]]] = {}
        self.listed: dict[date, set[tuple[date, float]]] = {}
        for path in sorted(BHAV_DIR.glob("NIFTY_*.csv")):
            day = date.fromisoformat(path.stem.split("_", 1)[1])
            if (settings.start and day < settings.start) or (settings.end and day > settings.end):
                continue
            puts: dict[tuple[date, float], tuple[float, int]] = {}
            listed: set[tuple[date, float]] = set()
            with path.open(newline="", encoding="utf-8") as handle:
                for row in csv.DictReader(handle):
                    if row["FinInstrmTp"] != "IDO" or row["OptnTp"] != "PE":
                        continue
                    key = (date.fromisoformat(row["XpryDt"]), float(row["StrkPric"]))
                    listed.add(key)
                    if day not in self.spot and row["UndrlygPric"]:
                        self.spot[day] = float(row["UndrlygPric"])
                    if float(row["TtlTradgVol"] or 0) <= 0:
                        continue
                    price = float(row["LastPric"] or 0) or float(row["ClsPric"] or 0)
                    if price > 0:
                        puts[key] = (price, int(float(row["NewBrdLotQty"] or 65)))
            self.days.append(day)
            self.puts[day] = puts
            self.listed[day] = listed
        if not self.days:
            raise ValueError("No NSE option prices for these dates (data/nse_fo_bhavcopy/NIFTY; download them with "
                             "backend/scripts/download_nse_fo_bhavcopy.py)")

    def price(self, day: date, expiry: date, strike: float) -> float:
        """0 when the put did not trade that day (an open leg then keeps its last price)."""
        return self.puts[day].get((expiry, strike), (0.0, 0))[0]


@dataclass
class Leg:
    strike: float
    side: int            # +1 bought, -1 sold
    qty: int
    entry: float         # fill price incl. slippage
    last: float


class Backtest:
    def __init__(self, market: Market, settings: Settings) -> None:
        self.m = market
        self.s = settings
        self.lots = int(settings.capital // settings.margin)
        self.deployed = self.lots * settings.margin
        self.realized = 0.0
        self.costs = 0.0
        self.legs: list[Leg] = []
        self.trade: dict = {}
        self.trades: list[dict] = []
        self.leg_rows: list[dict] = []
        self.weeks: list[dict] = []
        self.daily: list[dict] = []

    def _cost(self, price: float, qty: int, side: int) -> float:
        orders = math.ceil(qty / FREEZE_QTY)
        return orders * self.s.cost_per_order + (price * qty * self.s.stt if side < 0 else 0.0)

    def _fill(self, close: float, buying: bool) -> float:
        return close + self.s.slippage if buying else max(close - self.s.slippage, 0.05)

    def unrealized(self) -> float:
        return sum((leg.last - leg.entry) * leg.side * leg.qty for leg in self.legs)

    # ------------------------------------------------------------------ entry
    def open(self, day: date) -> None:
        week = {"monday": day.isoformat(), "spot": self.m.spot.get(day, 0.0), "traded": False, "note": ""}
        self.weeks.append(week)
        chain = self.m.puts[day]
        expiries = sorted({expiry for expiry, _ in self.m.listed[day]})
        try:
            expiry = pick_expiry(expiries, day)
        except ValueError:
            week["note"] = "no expiry"
            return
        strikes = sorted(strike for e, strike in self.m.listed[day] if e == expiry)
        atm = nearest_strike(strikes, self.m.spot[day])
        week.update(expiry=expiry.isoformat(), dte=(expiry - day).days, atm=atm)
        tried = []
        for shift in shifts_to_try():
            near, body, far = strikes_for(atm, shift)
            closes = [self.m.price(day, expiry, k) for k in (near, body, far)]
            if min(closes) <= 0:
                tried.append(f"{near:g}/{body:g}/{far:g} no price")
                continue
            lot = chain[(expiry, near)][1]
            qty = lot * self.lots
            fills = [self._fill(closes[0], True), self._fill(closes[1], False), self._fill(closes[2], True)]
            net = net_premium(*closes)       # the limits are checked on the quoted prices, as in a strategy builder
            ok = all(passed for _, passed in limits_check(net, lot, self.s.margin))     # per butterfly = per deployed
            tried.append(f"{near:g}/{body:g}x2/{far:g} {'credit' if net >= 0 else 'debit'} {abs(net):.2f}"
                         f"{'' if ok else ' outside'}")
            if not ok:
                continue
            self.legs = [Leg(near, +1, qty, fills[0], closes[0]), Leg(body, -1, 2 * qty, fills[1], closes[1]),
                         Leg(far, +1, qty, fills[2], closes[2])]
            cost = sum(self._cost(leg.entry, leg.qty, leg.side) for leg in self.legs)
            self.costs += cost
            self.realized -= cost
            self.trade = {"entry": day.isoformat(), "expiry": expiry.isoformat(), "dte": (expiry - day).days,
                          "spot": self.m.spot[day], "atm": atm, "shift": shift, "near": near, "body": body, "far": far,
                          "near_px": round(closes[0], 2), "body_px": round(closes[1], 2), "far_px": round(closes[2], 2),
                          "net_points": round(net, 2), "lot": lot, "lots": self.lots, "costs": cost}
            for leg in self.legs:
                self.leg_rows.append({"date": day.isoformat(), "action": "OPEN", "expiry": expiry.isoformat(),
                                      "strike": leg.strike, "side": "BUY" if leg.side > 0 else "SELL", "qty": leg.qty,
                                      "close": leg.last, "fill": round(leg.entry, 2)})
            week.update(traded=True, shift=shift)
            break
        week["note"] = "; ".join(tried)

    # ------------------------------------------------------------------ exit
    def close(self, day: date, reason: str) -> None:
        expiry = date.fromisoformat(self.trade["expiry"])
        gross, cost = 0.0, 0.0
        for leg in self.legs:
            fill = self._fill(leg.last, buying=leg.side < 0)
            gross += (fill - leg.entry) * leg.side * leg.qty
            cost += self._cost(fill, leg.qty, -leg.side)
            self.leg_rows.append({"date": day.isoformat(), "action": "CLOSE", "expiry": expiry.isoformat(),
                                  "strike": leg.strike, "side": "SELL" if leg.side > 0 else "BUY", "qty": leg.qty,
                                  "close": leg.last, "fill": round(fill, 2)})
        self.costs += cost
        self.realized += gross - cost
        total_cost = self.trade["costs"] + cost
        self.trades.append({**self.trade, "exit": day.isoformat(), "days_held": (day - date.fromisoformat(self.trade["entry"])).days,
                            "reason": reason, "exit_spot": self.m.spot[day], "gross_pnl": round(gross, 2),
                            "costs": round(total_cost, 2), "trade_pnl": round(gross - total_cost, 2),
                            "pct_of_deployed": round((gross - total_cost) / self.deployed * 100, 3)})
        self.legs, self.trade = [], {}

    # ------------------------------------------------------------------ run
    def run(self) -> None:
        for day in self.m.days:
            if self.legs:
                expiry = date.fromisoformat(self.trade["expiry"])
                for leg in self.legs:
                    price = self.m.price(day, expiry, leg.strike)
                    if price > 0:
                        leg.last = price
                if day >= date.fromordinal(expiry.toordinal() - 1):
                    self.close(day, "TIME_EXIT")
                else:
                    reason = exit_reason(self.unrealized(), self.deployed)
                    if reason:
                        self.close(day, reason)
            if day.weekday() == 0 and not self.legs:
                self.open(day)
            self.daily.append({"date": day.isoformat(), "nifty": self.m.spot.get(day, 0.0),
                               "equity": round(self.realized + self.unrealized(), 2), "open": bool(self.legs)})


def _write(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def data_range() -> tuple[str, str] | None:
    """First and last day with NSE option prices on disk."""
    days = sorted(path.stem.split("_", 1)[1] for path in BHAV_DIR.glob("NIFTY_*.csv"))
    return (days[0], days[-1]) if days else None


def simulate(settings: Settings) -> Backtest:
    if settings.capital < settings.margin:
        raise ValueError(f"Capital must be at least one butterfly's margin (Rs {settings.margin:,.0f})")
    bt = Backtest(Market(settings), settings)
    bt.run()
    return bt


def summarize(bt: Backtest, run: str = "") -> dict:
    trades = bt.trades
    pnl = [t["trade_pnl"] for t in trades]
    wins = [p for p in pnl if p > 0]
    losses = [p for p in pnl if p <= 0]
    peak, drawdown = 0.0, 0.0
    for row in bt.daily:
        peak = max(peak, row["equity"])
        drawdown = min(drawdown, row["equity"] - peak)
    reasons = {r: sum(1 for t in trades if t["reason"] == r) for r in ("TARGET", "STOP_LOSS", "TIME_EXIT")}
    mondays = len(bt.weeks)
    summary = {
        "run": run, "start": bt.m.days[0].isoformat(), "end": bt.m.days[-1].isoformat(),
        "capital": bt.s.capital, "lots": bt.lots, "deployed": bt.deployed, "slippage": bt.s.slippage,
        "target_rs": bt.deployed * TARGET_PCT / 100, "stop_rs": -bt.deployed * STOP_PCT / 100,
        "mondays": mondays, "trades": len(trades), "skipped_weeks": sum(1 for w in bt.weeks if not w["traded"]),
        "wins": len(wins), "win_rate": round(len(wins) / len(pnl) * 100, 1) if pnl else 0,
        "avg_win": round(sum(wins) / len(wins), 0) if wins else 0, "avg_loss": round(sum(losses) / len(losses), 0) if losses else 0,
        "best": max(pnl) if pnl else 0, "worst": min(pnl) if pnl else 0,
        "targets": reasons["TARGET"], "stops": reasons["STOP_LOSS"], "time_exits": reasons["TIME_EXIT"],
        "costs": round(bt.costs, 2), "net_pnl": round(bt.realized + bt.unrealized(), 2),
        "return_pct": round((bt.realized + bt.unrealized()) / bt.s.capital * 100, 2),
        "max_drawdown": round(drawdown, 2), "open_at_end": bool(bt.legs),
    }
    return summary


def report(bt: Backtest, run: str) -> dict:
    """Write the run to backtest_results/blaze_butterfly/<run>/ and return its summary."""
    out = RESULTS_DIR / run
    out.mkdir(parents=True, exist_ok=True)
    summary = summarize(bt, run)
    trades = bt.trades
    _write(out / "trades.csv", trades)
    _write(out / "legs.csv", bt.leg_rows)
    _write(out / "weeks.csv", bt.weeks)
    _write(out / "daily.csv", bt.daily)
    _write(out / "summary.csv", [summary])
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--capital", type=float, default=1_000_000.0)
    parser.add_argument("--margin", type=float, default=MARGIN_PER_LOT, help="margin per butterfly (1-2-1 lots)")
    parser.add_argument("--slippage", type=float, default=0.5, help="points per option unit bought or sold")
    parser.add_argument("--start", type=date.fromisoformat)
    parser.add_argument("--end", type=date.fromisoformat)
    parser.add_argument("--run", default="", help="results folder name")
    args = parser.parse_args()
    settings = Settings(capital=args.capital, margin=args.margin, slippage=args.slippage, start=args.start, end=args.end)
    bt = simulate(settings)
    run = args.run or f"cap{int(args.capital / 1000)}k_slip{args.slippage:g}"
    s = report(bt, run)
    print(f"BLAZE BUTTERFLY BACKTEST {s['start']} .. {s['end']}  (results: backtest_results/blaze_butterfly/{run})")
    print(f"  capital Rs {s['capital']:,.0f}: {s['lots']} butterflies, deployed Rs {s['deployed']:,.0f}, "
          f"target Rs {s['target_rs']:+,.0f} / stop Rs {s['stop_rs']:+,.0f}, slippage {s['slippage']:g} pt")
    print(f"  Mondays {s['mondays']}, trades {s['trades']}, skipped {s['skipped_weeks']}")
    print(f"  wins {s['wins']} ({s['win_rate']}%), avg win Rs {s['avg_win']:,.0f}, avg loss Rs {s['avg_loss']:,.0f}, "
          f"best Rs {s['best']:,.0f}, worst Rs {s['worst']:,.0f}")
    print(f"  exits: target {s['targets']}, stop-loss {s['stops']}, time {s['time_exits']}")
    print(f"  net P&L Rs {s['net_pnl']:+,.0f} ({s['return_pct']:+.2f}% of capital) after costs Rs {s['costs']:,.0f}; "
          f"max drawdown Rs {s['max_drawdown']:,.0f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
