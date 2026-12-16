"""Weekly Trio backtest: credit spread, broken-wing put butterfly and double calendar on NIFTY weekly options.

The three option-selling structures from the course transcript the user shared, with the test values proposed for
the rules the transcript leaves out ([T] = from the transcript, [Test] = a starting value to test):

    All       Index only, one fixed entry day a week [T]: the first trading day of each week, at the close.
              Short options 7-14 days to expiry; closed at the close of the trading day before expiry [Test].
              Profit targets are checked once a day at the close (end-of-day data).
    Credit    Up/flat (NIFTY above its 20-day EMA): bull put spread; down/flat: bear call spread [T].
    spread    Sell 1 OTM, buy 1 further OTM, width WIDTH_PCT of NIFTY [T]. Short strike: two variants
                far  - breakeven about 3% away [T example]
                rich - credit about 20% of the width [T example]
              Exit at 50% of the maximum profit [T].
    Broken    Buy 1 put above the centre, sell 2 at the centre, buy 1 below; lower wing 2x wider [T].
    wing      Centre CENTRE_PCT below NIFTY (a slow fall to the centre) [Test]. Only for a net credit [T].
              Exit at 50% of the credit [Test]. Max loss = upper wing width - credit.
    Double    Sell the near-expiry put CAL_OFFSET below NIFTY and call above; buy the same strikes one weekly
    calendar  expiry later [T]. Only when India VIX's 1-year percentile is below 40 [Test]. Exit at 25% of the
              debit [Test]. Max loss = the debit (an estimate: a calendar can lose a little more).

Prices: NSE bhavcopy closes (an option that did not trade: its settlement price). Fills at the close -/+ SLIPPAGE
points per leg; real F&O charges (backend/fno_charges.py) on every order. One lot (the lot size of the day).
Results in rupees per lot and in R = P&L / maximum loss, so the three compare on risk.

Run:  python backend/strategies/weekly_trio/backtest.py            -> backtest_results/weekly_trio/
"""

from __future__ import annotations

import csv
import math
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
ROOT_DIR = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fno_charges import fno_charges  # noqa: E402

BHAV_DIR = ROOT_DIR / "data" / "nse_fo_bhavcopy" / "NIFTY"
VIX_FILE = ROOT_DIR / "data" / "zerodha" / "advisor" / "INDIAVIX.csv"
RESULTS_DIR = ROOT_DIR / "backtest_results" / "weekly_trio"

CAPITAL = 500_000.0
RISK_PCT = 1.0
SLIPPAGE = 0.5                  # points per leg per fill
DTE_MIN, DTE_MAX = 7, 14
WIDTH_PCT = 2.0                 # credit spread width, % of NIFTY
FAR_PCT = 3.0                   # "far" variant: breakeven this far from NIFTY
RICH_CREDIT = 0.20              # "rich" variant: credit / width
CS_TAKE = 0.50                  # take 50% of the max profit
BWB_WING_PCT = 1.0              # upper wing width, % of NIFTY (the lower wing is 2x)
CENTRE_PCT = 0.5                # butterfly centre below NIFTY
BWB_TAKE = 0.50
CAL_OFFSET_PCT = 1.0            # calendar strikes, % from NIFTY
CAL_TAKE = 0.25
VIX_PCTL_MAX = 40.0
EMA_DAYS = 20


# ===================================================================== data

@dataclass
class Day:
    day: date
    spot: float
    lot: int
    prices: dict[tuple[date, float, str], float] = field(default_factory=dict)   # (expiry, strike, CE/PE) -> close

    def expiries(self) -> list[date]:
        return sorted({k[0] for k in self.prices})

    def strikes(self, expiry: date, kind: str) -> list[float]:
        return sorted(k[1] for k in self.prices if k[0] == expiry and k[2] == kind)

    def price(self, expiry: date, strike: float, kind: str) -> float | None:
        return self.prices.get((expiry, strike, kind))


def load_days() -> list[Day]:
    days = []
    for path in sorted(BHAV_DIR.glob("NIFTY_*.csv")):
        d = date.fromisoformat(path.stem.split("_", 1)[1])
        day = Day(d, 0.0, 0)
        with path.open(newline="", encoding="utf-8") as handle:
            for r in csv.DictReader(handle):
                if r["FinInstrmTp"] != "IDO":
                    continue
                expiry = date.fromisoformat(r["XpryDt"])
                if (expiry - d).days > 40:
                    continue
                traded = float(r["TtlTradgVol"] or 0) > 0
                price = float(r["ClsPric"] or 0) if traded else float(r["SttlmPric"] or 0)
                if price <= 0:
                    continue
                day.spot = day.spot or float(r["UndrlygPric"] or 0)
                day.lot = day.lot or int(float(r["NewBrdLotQty"] or 0))
                day.prices[(expiry, float(r["StrkPric"]), r["OptnTp"])] = price
        if day.spot and day.prices:
            days.append(day)
    return days


def load_vix() -> dict[date, float]:
    out: dict[date, float] = {}
    if VIX_FILE.exists():
        with VIX_FILE.open(newline="", encoding="utf-8") as handle:
            for r in csv.DictReader(handle):
                out[date.fromisoformat(r["timestamp"][:10])] = float(r["close"])   # the day's last 5-min close
    return out


def vix_percentile(vix: dict[date, float], day: date, window: int = 252, minimum: int = 120) -> float | None:
    past = [v for d, v in sorted(vix.items()) if d < day][-window:]
    today = vix.get(day)
    if today is None or len(past) < minimum:
        return None
    return sum(v < today for v in past) / len(past) * 100


# ===================================================================== positions

@dataclass
class Leg:
    expiry: date
    strike: float
    kind: str
    qty: int            # + bought, - sold (lots)
    entry: float = 0.0


@dataclass
class Trade:
    strategy: str
    opened: date
    expiry: date
    legs: list[Leg]
    lot: int
    max_loss_pts: float
    credit_pts: float          # + credit received, - debit paid
    take_pts: float            # close when the P&L reaches this many points
    note: str = ""
    closed: date | None = None
    reason: str = ""
    pnl_pts: float = 0.0
    costs: float = 0.0

    @property
    def pnl_rs(self) -> float:
        return self.pnl_pts * self.lot - self.costs

    @property
    def r(self) -> float:
        return self.pnl_rs / (self.max_loss_pts * self.lot) if self.max_loss_pts > 0 else 0.0


def fill(price: float, qty: int) -> float:
    return price + SLIPPAGE if qty > 0 else max(price - SLIPPAGE, 0.05)


def open_legs(day: Day, legs: list[Leg]) -> tuple[float, float] | None:
    """Fill every leg at the close; (net points paid (+) or received (-), charges in rupees), None if unpriced."""
    net, costs = 0.0, 0.0
    for leg in legs:
        price = day.price(leg.expiry, leg.strike, leg.kind)
        if price is None:
            return None
        leg.entry = fill(price, leg.qty)
        net += leg.entry * leg.qty
        costs += fno_charges(leg.entry, abs(leg.qty) * day.lot, "BUY" if leg.qty > 0 else "SELL", leg.kind, day.day)
    return net, costs


def mark(day: Day, legs: list[Leg], exit_fill: bool) -> float | None:
    """Points P&L of the legs if closed at this day's close (with slippage when exit_fill)."""
    total = 0.0
    for leg in legs:
        price = day.price(leg.expiry, leg.strike, leg.kind)
        if price is None:
            if leg.expiry < day.day:
                return None
            return None
        out = fill(price, -leg.qty) if exit_fill else price
        total += (out - leg.entry) * leg.qty
    return total


def close_costs(day: Day, legs: list[Leg]) -> float:
    costs = 0.0
    for leg in legs:
        price = day.price(leg.expiry, leg.strike, leg.kind) or 0.0
        costs += fno_charges(fill(price, -leg.qty), abs(leg.qty) * day.lot, "SELL" if leg.qty > 0 else "BUY", leg.kind, day.day)
    return costs


def nearest(values: list[float], target: float) -> float | None:
    return min(values, key=lambda v: abs(v - target)) if values else None


# ===================================================================== strategies

def credit_spread(day: Day, expiry: date, bullish: bool, variant: str) -> Trade | None:
    kind = "PE" if bullish else "CE"
    strikes = day.strikes(expiry, kind)
    width = round(day.spot * WIDTH_PCT / 100 / 50) * 50
    sign = -1 if bullish else 1                                  # OTM direction
    best = None
    for short in strikes:
        if (short - day.spot) * sign <= 0:                       # in the money: no
            continue
        long = short + sign * width
        sp, lp = day.price(expiry, short, kind), day.price(expiry, long, kind)
        if sp is None or lp is None:
            continue
        credit = (sp - SLIPPAGE) - (lp + SLIPPAGE)
        if credit <= 0:
            continue
        breakeven = short - credit if bullish else short + credit
        if variant == "far":
            score = abs(abs(breakeven - day.spot) / day.spot * 100 - FAR_PCT)
        else:
            score = abs(credit / width - RICH_CREDIT)
        if best is None or score < best[0]:
            best = (score, short, long, credit)
    if best is None:
        return None
    _, short, long, credit = best
    legs = [Leg(expiry, short, kind, -1), Leg(expiry, long, kind, +1)]
    opened = open_legs(day, legs)
    if opened is None:
        return None
    net, costs = opened
    credit = -net
    trade = Trade(f"credit_{variant}", day.day, expiry, legs, day.lot, width - credit, credit, CS_TAKE * credit,
                  note=f"{'bull put' if bullish else 'bear call'} {short:.0f}/{long:.0f}, credit {credit:.1f} "
                       f"({credit / width:.0%} of {width:.0f}), BE {abs((short - credit if bullish else short + credit) / day.spot - 1) * 100:.1f}% away")
    trade.costs = costs
    return trade


def broken_wing(day: Day, expiry: date) -> Trade | None:
    strikes = day.strikes(expiry, "PE")
    wing = round(day.spot * BWB_WING_PCT / 100 / 50) * 50
    centre = nearest(strikes, day.spot * (1 - CENTRE_PCT / 100))
    if centre is None:
        return None
    upper, lower = centre + wing, centre - 2 * wing
    if upper not in strikes or lower not in strikes:
        return None
    legs = [Leg(expiry, upper, "PE", +1), Leg(expiry, centre, "PE", -2), Leg(expiry, lower, "PE", +1)]
    opened = open_legs(day, legs)
    if opened is None:
        return None
    net, costs = opened
    credit = -net
    if credit <= 0:
        return None                                              # only for a net credit [T]
    trade = Trade("broken_wing", day.day, expiry, legs, day.lot, wing - credit, credit, BWB_TAKE * credit,
                  note=f"{upper:.0f}/{centre:.0f}x2/{lower:.0f}, credit {credit:.1f}")
    trade.costs = costs
    return trade


def double_calendar(day: Day, expiry: date, far: date, pctl: float | None) -> Trade | None:
    if pctl is None or pctl >= VIX_PCTL_MAX:
        return None
    put = nearest(day.strikes(expiry, "PE"), day.spot * (1 - CAL_OFFSET_PCT / 100))
    call = nearest(day.strikes(expiry, "CE"), day.spot * (1 + CAL_OFFSET_PCT / 100))
    if put is None or call is None:
        return None
    legs = [Leg(expiry, put, "PE", -1), Leg(far, put, "PE", +1), Leg(expiry, call, "CE", -1), Leg(far, call, "CE", +1)]
    opened = open_legs(day, legs)
    if opened is None:
        return None
    debit, costs = opened
    if debit <= 0:
        return None
    trade = Trade("double_calendar", day.day, expiry, legs, day.lot, debit, -debit, CAL_TAKE * debit,
                  note=f"{put:.0f}PE/{call:.0f}CE {expiry:%d %b}/{far:%d %b}, debit {debit:.1f}, VIX pctl {pctl:.0f}")
    trade.costs = costs
    return trade


# ===================================================================== run

def ema(values: list[float], n: int) -> list[float]:
    k, out = 2 / (n + 1), []
    for v in values:
        out.append(v if not out else out[-1] + k * (v - out[-1]))
    return out


def run(days: list[Day], vix: dict[date, float]) -> list[Trade]:
    trend = ema([d.spot for d in days], EMA_DAYS)
    index = {d.day: i for i, d in enumerate(days)}
    trades: list[Trade] = []
    week = None
    for i, day in enumerate(days):
        if i < EMA_DAYS:
            continue
        iso = day.day.isocalendar()[:2]
        if iso == week:
            continue
        week = iso                                               # the first trading day of the week
        expiries = day.expiries()
        near = [e for e in expiries if DTE_MIN <= (e - day.day).days <= DTE_MAX]
        if not near:
            continue
        expiry = near[0]
        later = [e for e in expiries if e > expiry]
        bullish = day.spot >= trend[i]
        made = [credit_spread(day, expiry, bullish, "far"), credit_spread(day, expiry, bullish, "rich"),
                broken_wing(day, expiry)]
        if later:
            made.append(double_calendar(day, expiry, later[0], vix_percentile(vix, day.day)))
        for trade in filter(None, made):
            settle(trade, days[i + 1:], index)
            trades.append(trade)
    return trades


def settle(trade: Trade, after: list[Day], index: dict[date, int]) -> None:
    """Walk the closes after entry: take the profit target, else close on the last trading day before expiry."""
    last_day = max((d for d in after if d.day < trade.expiry), key=lambda d: d.day, default=None)
    for day in after:
        if day.day > (last_day.day if last_day else trade.expiry):
            break
        pnl = mark(day, trade.legs, exit_fill=True)
        if pnl is None:
            continue
        final = last_day is not None and day.day == last_day.day
        if pnl >= trade.take_pts or final:
            trade.closed, trade.reason, trade.pnl_pts = day.day, "TARGET" if pnl >= trade.take_pts else "TIME", pnl
            trade.costs += close_costs(day, trade.legs)
            return
    trade.reason = "OPEN"


def stats(trades: list[Trade]) -> dict:
    done = [t for t in trades if t.reason in ("TARGET", "TIME")]
    if not done:
        return {"trades": 0}
    pnl = [t.pnl_rs for t in done]
    equity = peak = drawdown = 0.0
    for t in sorted(done, key=lambda t: t.closed):
        equity += t.pnl_rs
        peak = max(peak, equity)
        drawdown = min(drawdown, equity - peak)
    risk = CAPITAL * RISK_PCT / 100
    return {
        "trades": len(done), "win": sum(p > 0 for p in pnl) / len(done) * 100, "total": sum(pnl),
        "avg": sum(pnl) / len(done), "avg_r": sum(t.r for t in done) / len(done), "worst": min(pnl),
        "best": max(pnl), "drawdown": drawdown, "targets": sum(t.reason == "TARGET" for t in done),
        "max_loss_avg": sum(t.max_loss_pts * t.lot for t in done) / len(done),
        "over_risk": sum(t.max_loss_pts * t.lot > risk for t in done),
    }


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    days = load_days()
    vix = load_vix()
    trades = run(days, vix)
    print(f"Weekly Trio backtest: {days[0].day:%d %b %Y} - {days[-1].day:%d %b %Y}, {len(days)} days, NIFTY weekly "
          f"options, 1 lot, entry the first trading day of each week, {DTE_MIN}-{DTE_MAX} days to expiry, "
          f"slippage {SLIPPAGE} pt/leg + real charges.\n")
    names = {"credit_far": "Credit spread, BE 3% away", "credit_rich": "Credit spread, credit 20% of width",
             "broken_wing": "Broken-wing put butterfly", "double_calendar": "Double calendar (VIX pctl < 40)"}
    print(f"{'Strategy':36} {'Trades':>6} {'Win%':>5} {'Avg R':>7} {'Avg ₹':>8} {'Total ₹':>10} {'Worst ₹':>9} "
          f"{'Max DD ₹':>9} {'Target':>6} {'Max loss/lot':>12} {'>1% risk':>8}")
    by_strategy = defaultdict(list)
    for t in trades:
        by_strategy[t.strategy].append(t)
    for key, label in names.items():
        s = stats(by_strategy[key])
        if not s["trades"]:
            print(f"{label:36} no trades")
            continue
        print(f"{label:36} {s['trades']:6} {s['win']:5.0f} {s['avg_r']:+7.2f} {s['avg']:+8,.0f} {s['total']:+10,.0f} "
              f"{s['worst']:+9,.0f} {s['drawdown']:+9,.0f} {s['targets']:6} {s['max_loss_avg']:12,.0f} {s['over_risk']:8}")
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    with (RESULTS_DIR / "trades.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["strategy", "opened", "expiry", "closed", "reason", "note", "lot", "credit_pts", "max_loss_pts",
                         "pnl_pts", "costs", "pnl_rs", "r"])
        for t in trades:
            writer.writerow([t.strategy, t.opened, t.expiry, t.closed, t.reason, t.note, t.lot, round(t.credit_pts, 2),
                             round(t.max_loss_pts, 2), round(t.pnl_pts, 2), round(t.costs, 2), round(t.pnl_rs, 2), round(t.r, 3)])
    print(f"\nEvery trade: {RESULTS_DIR / 'trades.csv'}")
    write_bot_record(days, [t for t in trades if t.strategy in BOT_STRATEGIES])
    return 0


BOT_STRATEGIES = ("credit_far", "broken_wing", "double_calendar")   # what the Weekly Earning bot trades


def write_bot_record(days: list[Day], trades: list[Trade]) -> None:
    """The Weekly Earning bot's record (the dashboard's backtest phase): daily booked P&L, trades, summary."""
    folder = RESULTS_DIR / "weekly_earning"
    folder.mkdir(parents=True, exist_ok=True)
    done = sorted((t for t in trades if t.closed), key=lambda t: t.closed)
    with (folder / "daily.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["date", "nifty", "equity"])
        total, i = 0.0, 0
        for day in days:
            while i < len(done) and done[i].closed <= day.day:
                total += done[i].pnl_rs
                i += 1
            writer.writerow([day.day, day.spot, round(total, 2)])
    with (folder / "trades.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["strategy", "opened", "expiry", "closed", "reason", "note", "trade_pnl"])
        for t in done:
            writer.writerow([t.strategy, t.opened, t.expiry, t.closed, t.reason, t.note, round(t.pnl_rs, 2)])
    s = stats(done)
    with (folder / "summary.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["start", "end", "trades", "win_rate", "costs", "net_pnl", "max_drawdown"])
        writer.writerow([days[0].day, days[-1].day, s["trades"], round(s["win"], 1),
                         round(sum(t.costs for t in done), 2), round(s["total"], 2), round(s["drawdown"], 2)])
    print(f"Weekly Earning bot (credit spread BE 3% + broken wing + calendar): {s['trades']} trades, "
          f"{s['win']:.0f}% win, total Rs {s['total']:+,.0f}, max drawdown Rs {s['drawdown']:+,.0f} -> {folder}")


if __name__ == "__main__":
    sys.exit(main())
