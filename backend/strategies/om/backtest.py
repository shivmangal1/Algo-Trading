"""Backtest of the OM rules (the same rule functions as paper_bot.py) on NSE end-of-day prices.

Data: data/nse_fo_bhavcopy/NIFTY/NIFTY_<date>.csv (option prices) and data/zerodha/NIFTY_SPOT_day_since2024.csv
(NIFTY daily closes, for the 20 / 50 EMA warm-up).

How each rule is simulated
--------------------------
Trend      Monday, on that day's close (the live bot decides at 3:15 pm with the live price as today's close).
Entry      The day's LAST TRADED prices of the sold and bought options; only strikes that traded that day.
           Credit checked on those quoted prices (35-80 points); fills lose `slippage` points per option.
Exits      Once a day at the close: TARGET (value <= 50% of credit), STOP_LOSS (value >= 2x credit), TREND_EXIT
           (NIFTY on the wrong side of its 20 EMA), TIME_EXIT (day before expiry). The live bot checks target and
           stop every few seconds, so here an exit can land beyond its level (both ways).
Costs      per order Rs 40 (one order per 1,800 quantity) + STT 0.1% of the sell premium + slippage.

Usage (from the project root):
    python backend/strategies/om/backtest.py                                  # Rs 10 lakh, all data
    python backend/strategies/om/backtest.py --start 2026-11-04 --end 2026-12-04 --run last_month
Results: backtest_results/om/<run>/ (trades.csv, weeks.csv, daily.csv, summary.csv)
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

from strategies.om.paper_bot import (  # noqa: E402  (the live bot's rules)
    CAPITAL, EMA_FAST, EMA_SLOW, STOP_MULT, TARGET_KEEP, credit_checks, exit_reason, lots_for, option_kind,
    pick_expiry, spread_by_credit, spread_strikes, time_exit_due, trend_broken, trend_checks, trend_signal,
)

# Rule variants compared before changing the live bot (fixed before the Jul 2024 - Nov 2025 data was seen):
VARIANTS = {
    "V0": {"sides": "both", "strikes": "pct"},       # OM as built
    "V1": {"sides": "bull", "strikes": "pct"},       # put spreads only
    "V2": {"sides": "both", "strikes": "credit"},    # strikes by premium (credit nearest 40, >= 1% OTM)
    "V3": {"sides": "bull", "strikes": "credit"},    # both changes
}

BHAV_DIR = ROOT_DIR / "data" / "nse_fo_bhavcopy" / "NIFTY"
SPOT_DAILY = ROOT_DIR / "data" / "zerodha" / "NIFTY_SPOT_day_since2024.csv"
RESULTS_DIR = ROOT_DIR / "backtest_results" / "om"
FREEZE_QTY = 1800


@dataclass
class Settings:
    capital: float = CAPITAL
    slippage: float = 0.25           # points per option bought or sold
    cost_per_order: float = 40.0
    stt: float = 0.001
    start: date | None = None
    end: date | None = None
    sides: str = "both"              # "both" or "bull" (put spreads only)
    strikes: str = "pct"             # "pct" (1.5% OTM) or "credit" (credit nearest 40 points, >= 1% OTM)


def ema_series(closes: list[float], length: int) -> list[float]:
    multiplier = 2.0 / (length + 1)
    out, value = [], None
    for close in closes:
        value = close if value is None else close * multiplier + value * (1 - multiplier)
        out.append(value)
    return out


class Market:
    """Per day: NIFTY close, 20 / 50 EMA, and traded options {(expiry, strike, CE/PE): (last price, lot)}."""

    def __init__(self, settings: Settings) -> None:
        closes: dict[date, float] = {}
        if SPOT_DAILY.exists():
            with SPOT_DAILY.open(newline="", encoding="utf-8") as handle:
                for row in csv.DictReader(handle):
                    closes[date.fromisoformat(row["timestamp"][:10])] = float(row["close"])
        self.days: list[date] = []
        self.options: dict[date, dict[tuple[date, float, str], tuple[float, int]]] = {}
        self.listed: dict[date, dict[str, dict[date, set[float]]]] = {}
        for path in sorted(BHAV_DIR.glob("NIFTY_*.csv")):
            day = date.fromisoformat(path.stem.split("_", 1)[1])
            if (settings.start and day < settings.start) or (settings.end and day > settings.end):
                continue
            options: dict[tuple[date, float, str], tuple[float, int]] = {}
            listed: dict[str, dict[date, set[float]]] = {"CE": {}, "PE": {}}
            with path.open(newline="", encoding="utf-8") as handle:
                for row in csv.DictReader(handle):
                    if row["FinInstrmTp"] != "IDO":
                        continue
                    expiry, strike, kind = date.fromisoformat(row["XpryDt"]), float(row["StrkPric"]), row["OptnTp"]
                    listed[kind].setdefault(expiry, set()).add(strike)
                    if day not in closes and row["UndrlygPric"]:
                        closes[day] = float(row["UndrlygPric"])
                    if float(row["TtlTradgVol"] or 0) <= 0:
                        continue           # untraded: NSE's listed "close" is theoretical, not a price
                    price = float(row["LastPric"] or 0) or float(row["ClsPric"] or 0)
                    if price > 0:
                        options[(expiry, strike, kind)] = (price, int(float(row["NewBrdLotQty"] or 65)))
            self.days.append(day)
            self.options[day] = options
            self.listed[day] = listed
        if not self.days:
            raise ValueError("No NSE option prices for these dates (data/nse_fo_bhavcopy/NIFTY)")
        history = sorted(closes)
        values = [closes[d] for d in history]
        fast, slow = ema_series(values, EMA_FAST), ema_series(values, EMA_SLOW)
        self.spot = closes
        self.ema = {d: (fast[i], slow[i]) for i, d in enumerate(history)}

    def price(self, day: date, expiry: date, strike: float, kind: str) -> float:
        return self.options[day].get((expiry, strike, kind), (0.0, 0))[0]


@dataclass
class Leg:
    strike: float
    side: int
    qty: int
    entry: float
    last: float


class Backtest:
    def __init__(self, market: Market, settings: Settings) -> None:
        self.m, self.s = market, settings
        self.realized = self.costs = 0.0
        self.legs: list[Leg] = []
        self.trade: dict = {}
        self.trades: list[dict] = []
        self.weeks: list[dict] = []
        self.daily: list[dict] = []

    def _cost(self, price: float, qty: int, side: int) -> float:
        return math.ceil(qty / FREEZE_QTY) * self.s.cost_per_order + (price * qty * self.s.stt if side < 0 else 0.0)

    def _fill(self, price: float, buying: bool) -> float:
        return price + self.s.slippage if buying else max(price - self.s.slippage, 0.05)

    def value(self) -> float:
        return self.legs[0].last - self.legs[1].last          # sold - bought

    def unrealized(self) -> float:
        return sum((leg.last - leg.entry) * leg.side * leg.qty for leg in self.legs)

    def open(self, day: date) -> None:
        spot = self.m.spot[day]
        ema20, ema50 = self.m.ema[day]
        side = trend_signal(trend_checks(spot, ema20, ema50))
        week = {"monday": day.isoformat(), "spot": spot, "ema20": round(ema20, 2), "ema50": round(ema50, 2),
                "signal": side or "MIXED", "traded": False, "note": ""}
        self.weeks.append(week)
        if side is None:
            week["note"] = "mixed trend"
            return
        if self.s.sides == "bull" and side == "BEAR":
            week["note"] = "downtrend: put spreads only"
            return
        kind = option_kind(side)
        listed = self.m.listed[day][kind]
        try:
            expiry = pick_expiry(list(listed), day)
        except ValueError:
            week["note"] = "no expiry"
            return
        if self.s.strikes == "credit":
            prices = {k: p for (e, k, t), (p, _) in self.m.options[day].items() if e == expiry and t == kind}
            found = spread_by_credit(side, spot, prices)
            if found is None:
                week["note"] = "no spread with a 35-80 credit at least 1% OTM"
                return
            sold_k, bought_k, _ = found
        else:
            sold_k, bought_k = spread_strikes(side, spot, sorted(listed[expiry]))
        sold_px, bought_px = self.m.price(day, expiry, sold_k, kind), self.m.price(day, expiry, bought_k, kind)
        if sold_px <= 0 or bought_px <= 0:
            week["note"] = f"{sold_k:g}/{bought_k:g} {kind} not traded"
            return
        credit = sold_px - bought_px
        week.update(expiry=expiry.isoformat(), sold=sold_k, bought=bought_k, credit=round(credit, 2))
        if not all(ok for _, ok in credit_checks(credit)):
            week["note"] = f"credit {credit:.2f} outside 35-80"
            return
        lot = self.m.options[day][(expiry, sold_k, kind)][1]
        lots = lots_for(credit, lot, self.s.capital)
        qty = lot * lots
        self.legs = [Leg(sold_k, -1, qty, self._fill(sold_px, False), sold_px),
                     Leg(bought_k, +1, qty, self._fill(bought_px, True), bought_px)]
        cost = sum(self._cost(leg.entry, leg.qty, leg.side) for leg in self.legs)
        self.costs += cost
        self.realized -= cost
        self.trade = {"entry": day.isoformat(), "side": side, "kind": kind, "expiry": expiry.isoformat(),
                      "dte": (expiry - day).days, "spot": spot, "ema20": round(ema20, 2), "ema50": round(ema50, 2),
                      "sold": sold_k, "bought": bought_k, "sold_px": sold_px, "bought_px": bought_px,
                      "credit": round(credit, 2), "lot": lot, "lots": lots, "costs": cost}
        week["traded"] = True

    def close(self, day: date, reason: str) -> None:
        gross, cost = 0.0, 0.0
        for leg in self.legs:
            fill = self._fill(leg.last, buying=leg.side < 0)
            gross += (fill - leg.entry) * leg.side * leg.qty
            cost += self._cost(fill, leg.qty, -leg.side)
        self.costs += cost
        self.realized += gross - cost
        total_cost = self.trade["costs"] + cost
        self.trades.append({**self.trade, "exit": day.isoformat(),
                            "days_held": (day - date.fromisoformat(self.trade["entry"])).days, "reason": reason,
                            "exit_spot": self.m.spot[day], "exit_value": round(self.value(), 2),
                            "gross_pnl": round(gross, 2), "costs": round(total_cost, 2),
                            "trade_pnl": round(gross - total_cost, 2),
                            "pct_of_capital": round((gross - total_cost) / self.s.capital * 100, 3)})
        self.legs, self.trade = [], {}

    def run(self) -> None:
        for day in self.m.days:
            if self.legs:
                expiry, kind = date.fromisoformat(self.trade["expiry"]), self.trade["kind"]
                for leg in self.legs:
                    price = self.m.price(day, expiry, leg.strike, kind)
                    if price > 0:
                        leg.last = price
                reason = exit_reason(self.value(), self.trade["credit"])
                if reason is None and time_exit_due(day, expiry):
                    reason = "TIME_EXIT"
                if reason is None and trend_broken(self.trade["side"], self.m.spot[day], self.m.ema[day][0]):
                    reason = "TREND_EXIT"
                if reason:
                    self.close(day, reason)
            if day.weekday() == 0 and not self.legs:
                self.open(day)
            self.daily.append({"date": day.isoformat(), "nifty": self.m.spot.get(day, 0.0),
                               "equity": round(self.realized + self.unrealized(), 2), "open": bool(self.legs)})


def simulate(settings: Settings) -> Backtest:
    bt = Backtest(Market(settings), settings)
    bt.run()
    return bt


def data_range() -> tuple[str, str] | None:
    days = sorted(path.stem.split("_", 1)[1] for path in BHAV_DIR.glob("NIFTY_*.csv"))
    return (days[0], days[-1]) if days else None


def summarize(bt: Backtest, run: str = "") -> dict:
    pnl = [t["trade_pnl"] for t in bt.trades]
    wins, losses = [p for p in pnl if p > 0], [p for p in pnl if p <= 0]
    peak = drawdown = 0.0
    for row in bt.daily:
        peak = max(peak, row["equity"])
        drawdown = min(drawdown, row["equity"] - peak)
    reasons = {r: sum(1 for t in bt.trades if t["reason"] == r) for r in ("TARGET", "STOP_LOSS", "TREND_EXIT", "TIME_EXIT")}
    net = bt.realized + bt.unrealized()
    return {
        "run": run, "start": bt.m.days[0].isoformat(), "end": bt.m.days[-1].isoformat(), "capital": bt.s.capital,
        "slippage": bt.s.slippage, "mondays": len(bt.weeks), "trades": len(bt.trades),
        "bull": sum(1 for t in bt.trades if t["side"] == "BULL"), "bear": sum(1 for t in bt.trades if t["side"] == "BEAR"),
        "skipped_weeks": sum(1 for w in bt.weeks if not w["traded"]),
        "wins": len(wins), "win_rate": round(len(wins) / len(pnl) * 100, 1) if pnl else 0,
        "avg_win": round(sum(wins) / len(wins), 0) if wins else 0,
        "avg_loss": round(sum(losses) / len(losses), 0) if losses else 0,
        "best": max(pnl) if pnl else 0, "worst": min(pnl) if pnl else 0,
        "targets": reasons["TARGET"], "stops": reasons["STOP_LOSS"], "trend_exits": reasons["TREND_EXIT"],
        "time_exits": reasons["TIME_EXIT"], "costs": round(bt.costs, 2), "net_pnl": round(net, 2),
        "return_pct": round(net / bt.s.capital * 100, 2), "max_drawdown": round(drawdown, 2), "open_at_end": bool(bt.legs),
    }


def _write(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def report(bt: Backtest, run: str) -> dict:
    out = RESULTS_DIR / run
    out.mkdir(parents=True, exist_ok=True)
    summary = summarize(bt, run)
    _write(out / "trades.csv", bt.trades)
    _write(out / "weeks.csv", bt.weeks)
    _write(out / "daily.csv", bt.daily)
    _write(out / "summary.csv", [summary])
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--capital", type=float, default=CAPITAL)
    parser.add_argument("--slippage", type=float, default=0.25, help="points per option bought or sold")
    parser.add_argument("--start", type=date.fromisoformat)
    parser.add_argument("--end", type=date.fromisoformat)
    parser.add_argument("--run", default="")
    parser.add_argument("--variant", choices=sorted(VARIANTS), default="V0", help="rule variant (V0 = OM as built)")
    args = parser.parse_args()
    bt = simulate(Settings(capital=args.capital, slippage=args.slippage, start=args.start, end=args.end,
                           **VARIANTS[args.variant]))
    run = args.run or f"cap{int(args.capital / 1000)}k_slip{args.slippage:g}"
    s = report(bt, run)
    print(f"OM BACKTEST {s['start']} .. {s['end']}  (results: backtest_results/om/{run})")
    print(f"  capital Rs {s['capital']:,.0f}, slippage {s['slippage']:g} pt; target {TARGET_KEEP:.0%} of credit kept, "
          f"stop at {STOP_MULT:g}x credit")
    print(f"  Mondays {s['mondays']}, trades {s['trades']} ({s['bull']} bull put, {s['bear']} bear call), skipped {s['skipped_weeks']}")
    print(f"  wins {s['wins']} ({s['win_rate']}%), avg win Rs {s['avg_win']:,.0f}, avg loss Rs {s['avg_loss']:,.0f}, "
          f"best Rs {s['best']:,.0f}, worst Rs {s['worst']:,.0f}")
    print(f"  exits: target {s['targets']}, stop-loss {s['stops']}, trend {s['trend_exits']}, time {s['time_exits']}")
    print(f"  net P&L Rs {s['net_pnl']:+,.0f} ({s['return_pct']:+.2f}% of capital) after costs Rs {s['costs']:,.0f}; "
          f"max drawdown Rs {s['max_drawdown']:,.0f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
