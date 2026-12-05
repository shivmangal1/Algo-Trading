"""Backtest of the Trishul (NIFTY) strategy (rules: trishul_nifty_strategy.md, version 4).

Data (download first with backend/scripts/download_*.py):
  * data/nse_fo_bhavcopy/NIFTY/NIFTY_<date>.csv   end-of-day prices of every NIFTY contract
  * data/zerodha/NIFTY_SPOT_minute.csv             1-minute NIFTY spot (stop-loss, 9:30 prices)
  * data/zerodha/NIFTY_SPOT_day_since2024.csv      daily NIFTY spot (50 EMA, with warm-up)

How each rule is simulated
--------------------------
1.1/1.2  Cycle from the 15th (or the nearest trading day; a tie goes to the day after)
         to the next one. Contracts: the first monthly expiry after the NEXT rollover day.
2        Direction: the day's spot close vs the daily 50 EMA (including that close).
3/4      Basket at that day's CLOSE prices (only end-of-day option prices exist for
         expired contracts): future, ATM option (strike nearest the future), and an OTM
         CE + OTM PE whose premium is nearest 10% of the sold premium.
5        Stop on the future = entry -/+ sold premium, checked on every 1-minute spot bar
         (future = spot + that day's closing basis). Fill = the stop, or the bar open
         when the market gaps through it. Only one stop per cycle.
6.1      Conversion at the stop: close the future; sell the straddle at the strike
         nearest the stop price; buy an OTM CE / OTM PE nearest 40% of each sold leg's
         premium. No intraday option data exists, so option prices AT THE STOP are
         estimated: each strike's implied volatility from that day's close, repriced
         (Black-76) at the futures stop price.
6.3      No future re-entry after the stop (rules version 5). The dropped rule can still
         be tested with --reentry: after a daily close on the wrong side of the EMA, a
         daily close back on the right side re-enters the future next day at 9:30.
7        On the next rollover day everything is closed at the close and the next cycle
         opens at the same close.
Cap      Optional (--max-loss): when a cycle's loss (booked + open) reaches the cap, every
         leg is closed and the strategy waits for the next rollover. Checked on each
         1-minute bar (options repriced from that day's implied volatility, futures from
         spot + basis) and again at the close.
Costs    Fixed charges per order + slippage points x quantity + STT on the sell side.

Usage (from the project root):
    python backend/strategies/trishul_nifty/backtest.py
    python backend/strategies/trishul_nifty/backtest.py --slope-filter 0.3
Results: backtest_results/trishul_nifty/<run>/ (cycles.csv, trades.csv, daily.csv, summary.csv)
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND_DIR))

from strategies.future_rollover.backtest import Market, Quote, Settings as _MarketSettings  # noqa: E402

ROOT_DIR = BACKEND_DIR.parent
SPOT_DAY = ROOT_DIR / "data" / "zerodha" / "NIFTY_SPOT_day_since2024.csv"
RESULTS_DIR = ROOT_DIR / "backtest_results" / "trishul_nifty"


@dataclass
class Settings:
    ema_length: int = 50
    direction_mode: str = "price"   # "price": close vs EMA; "slope": EMA rising (green) / falling (red)
    slope_filter: float = 0.0       # % EMA change over slope_days the trade direction needs (0 = off)
    slope_days: int = 10
    entry_hedge_ratio: float = 0.10
    stop_hedge_ratio: float = 0.40
    max_loss: float = 0.0          # per-cycle loss cap in rupees (0 = off)
    use_stop: bool = True          # False: no stop/conversion, hold the basket to the 15th
    reentry: bool = False          # Rule 6.3 dropped (version 5); --reentry to test it
    cost_per_order: float = 40.0
    option_slippage: float = 1.0
    future_slippage: float = 1.0
    option_stt: float = 0.001
    future_stt: float = 0.0002
    capital: float = 300000.0   # for return-on-capital; long basket margin was about 2.2 lakh


# ------------------------------------------------------------------ rules

def daily_ema(closes: dict[date, float], length: int) -> dict[date, float]:
    multiplier = 2.0 / (length + 1)
    result, value = {}, None
    for day in sorted(closes):
        value = closes[day] if value is None else closes[day] * multiplier + value * (1 - multiplier)
        result[day] = value
    return result


def ema_rising(ema: dict[date, float], day: date) -> bool:
    """Trend colour of the EMA: green (rising) when today's EMA is above yesterday's."""
    earlier = [d for d in ema if d < day]
    return bool(earlier) and ema[day] > ema[max(earlier)]


def ema_slope_pct(ema: dict[date, float], day: date, days: int) -> float:
    """EMA change in % over the last `days` trading days (a scale-free 'chart angle')."""
    earlier = sorted(d for d in ema if d < day)
    if len(earlier) < days:
        return 0.0
    return (ema[day] / ema[earlier[-days]] - 1) * 100


def rollover_days(trading_days: list[date]) -> list[date]:
    """The 15th of every month, or the nearest trading day (a tie goes to the day after)."""
    days = sorted(trading_days)
    months = sorted({(day.year, day.month) for day in days})
    result = []
    for year, month in months:
        target = date(year, month, 15)
        best = min(days, key=lambda day: (abs((day - target).days), day < target))
        if abs((best - target).days) <= 5:
            result.append(best)
    return sorted(set(result))


def nearest_strike(strikes: list[float], price: float) -> float:
    return min(strikes, key=lambda strike: (abs(strike - price), -strike))


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def black76(forward: float, strike: float, years: float, vol: float, kind: str, rate: float = 0.065) -> float:
    """Price of a European option on a future with the same expiry (NIFTY monthly options)."""
    if years <= 0 or vol <= 0:
        intrinsic = forward - strike if kind == "CE" else strike - forward
        return max(intrinsic, 0.0)
    sd = vol * math.sqrt(years)
    d1 = (math.log(forward / strike) + 0.5 * sd * sd) / sd
    d2 = d1 - sd
    discount = math.exp(-rate * years)
    if kind == "CE":
        return discount * (forward * _norm_cdf(d1) - strike * _norm_cdf(d2))
    return discount * (strike * _norm_cdf(-d2) - forward * _norm_cdf(-d1))


def implied_vol(price: float, forward: float, strike: float, years: float, kind: str) -> float | None:
    low, high = 0.01, 3.0
    if price <= black76(forward, strike, years, low, kind) or price >= black76(forward, strike, years, high, kind):
        return None
    for _ in range(60):
        mid = (low + high) / 2
        if black76(forward, strike, years, mid, kind) < price:
            low = mid
        else:
            high = mid
    return (low + high) / 2


def chain_at_price(chain: dict, expiry: date, day: date, forward_close: float, forward_now: float) -> dict:
    """Reprice the day's closing chain to another futures price, keeping each strike's
    implied volatility (end-of-day data only; this estimates prices at the stop moment)."""
    years = max((expiry - day).days, 0.5) / 365.0
    result = {}
    for (exp, strike, kind), quote in chain.items():
        if exp != expiry or quote.close <= 0 or quote.volume <= 0:
            continue
        vol = implied_vol(quote.close, forward_close, strike, years, kind)
        if vol is None:
            continue
        price = round(black76(forward_now, strike, years, vol, kind), 2)
        if price > 0:
            result[(exp, strike, kind)] = Quote(price, quote.volume, quote.lot)
    return result


def otm_by_premium(chain: dict, expiry: date, kind: str, beyond: float, target: float) -> tuple[float, Quote] | None:
    """OTM option (CE above / PE below `beyond`) whose traded close is nearest `target`."""
    rows = [
        (strike, quote) for (exp, strike, typ), quote in chain.items()
        if exp == expiry and typ == kind and quote.close > 0 and quote.volume > 0
        and (strike > beyond if kind == "CE" else strike < beyond)
    ]
    if not rows:
        return None
    return min(rows, key=lambda item: (abs(item[1].close - target), item[0]))


# --------------------------------------------------------------- simulation

@dataclass
class Leg:
    role: str
    kind: str            # FUT / CE / PE
    expiry: date
    strike: float | None
    side: int            # +1 long, -1 short
    qty: int
    entry: float
    last: float

    @property
    def name(self) -> str:
        if self.kind == "FUT":
            return f"FUT {self.expiry:%d%b%y}".upper()
        return f"{self.expiry:%d%b%y} {self.strike:g}{self.kind}".upper()


@dataclass
class Cycle:
    start: date
    expiry: date
    direction: str
    spot: float
    ema: float
    future_entry: float = 0.0
    sold_strike: float = 0.0
    sold_premium: float = 0.0
    hedge_ce: str = ""
    hedge_pe: str = ""
    stop: float = 0.0
    stop_day: date | None = None
    straddle_strike: float | None = None
    straddle_premium: str = ""
    stop_hedges: str = ""
    future_events: list[str] = field(default_factory=list)
    capped: str = ""
    start_equity: float = 0.0
    end_equity: float = 0.0
    end: date | None = None


class Trishul:
    def __init__(self, market: Market, settings: Settings) -> None:
        self.m = market
        self.s = settings
        self.legs: list[Leg] = []
        self.realized = 0.0
        self.costs = 0.0
        self.trades: list[dict] = []
        self.daily: list[dict] = []
        self.cycles: list[Cycle] = []
        self.cycle: Cycle | None = None
        self.skipped: list[dict] = []
        self.armed = False             # a close on the wrong side of the EMA has happened
        self.pending: str | None = None  # "OPEN" / "CLOSE" future at next day 9:30
        spot_closes = {}
        with SPOT_DAY.open(newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                spot_closes[date.fromisoformat(row["timestamp"][:10])] = float(row["close"])
        self.spot_close = spot_closes
        self.ema = daily_ema(spot_closes, settings.ema_length)

    # ------------------------------------------------------ orders
    def _cost(self, price: float, qty: int, sell: bool, option: bool) -> float:
        slip = (self.s.option_slippage if option else self.s.future_slippage) * qty
        stt = price * qty * (self.s.option_stt if option else self.s.future_stt) if sell else 0.0
        return self.s.cost_per_order + slip + stt

    def _record(self, day: date, action: str, leg: Leg, price: float, pnl: float, note: str) -> None:
        side = ("BUY" if leg.side > 0 else "SELL") if action == "OPEN" else ("SELL" if leg.side > 0 else "BUY")
        self.trades.append({
            "date": day.isoformat(), "action": action, "instrument": leg.name, "side": side,
            "qty": leg.qty, "price": round(price, 2), "realized_pnl": round(pnl, 2), "note": note,
        })

    def open(self, day: date, role: str, kind: str, expiry: date, strike: float | None, side: int,
             price: float, lot: int, note: str = "") -> Leg:
        leg = Leg(role, kind, expiry, strike, side, lot, price, price)
        cost = self._cost(price, lot, side < 0, kind != "FUT")
        self.costs += cost
        self.realized -= cost
        self.legs.append(leg)
        self._record(day, "OPEN", leg, price, -cost, note or role)
        return leg

    def close(self, day: date, leg: Leg, price: float, note: str) -> None:
        pnl = (price - leg.entry) * leg.side * leg.qty
        cost = self._cost(price, leg.qty, leg.side > 0, leg.kind != "FUT")
        self.costs += cost
        self.realized += pnl - cost
        self.legs.remove(leg)
        self._record(day, "CLOSE", leg, price, pnl - cost, note)

    def price(self, day: date, leg: Leg) -> float:
        if leg.kind == "FUT":
            quote = self.m.futures[day].get(leg.expiry)
        else:
            quote = self.m.options[day].get((leg.expiry, leg.strike, leg.kind))
        if quote and quote.close > 0:
            leg.last = quote.close
        return leg.last

    def equity(self, day: date) -> float:
        return self.realized + sum((self.price(day, leg) - leg.entry) * leg.side * leg.qty for leg in self.legs)

    def future_leg(self) -> Leg | None:
        return next((leg for leg in self.legs if leg.kind == "FUT"), None)

    def basis(self, day: date, expiry: date) -> float:
        quote = self.m.futures[day].get(expiry)
        return quote.close - self.m.spot[day] if quote else 0.0

    # ------------------------------------------------------ rules
    def rollover(self, day: date, next_roll: date | None) -> None:
        if self.cycle:
            for leg in list(self.legs):
                self.close(day, leg, self.price(day, leg), "ROLLOVER")
            self.cycle.end = day
            self.cycle.end_equity = self.equity(day)
            self.cycles.append(self.cycle)
            self.cycle = None
        self.armed = False
        self.pending = None
        futures = sorted(self.m.futures[day])
        after = next_roll or day
        expiry = next((exp for exp in futures if exp > after), None)
        if expiry is None or day not in self.ema:
            return
        spot, ema = self.spot_close[day], self.ema[day]
        if self.s.direction_mode == "slope":
            direction = "LONG" if ema_rising(self.ema, day) else "SHORT"
        else:
            direction = "LONG" if spot > ema else "SHORT"
        if self.s.slope_filter:
            slope = ema_slope_pct(self.ema, day, self.s.slope_days)
            agrees = slope >= self.s.slope_filter if direction == "LONG" else slope <= -self.s.slope_filter
            if not agrees:
                self.skipped.append({"date": day.isoformat(), "direction": direction,
                                     "ema_slope_pct": round(slope, 2)})
                return
        fut_quote = self.m.futures[day][expiry]
        lot = fut_quote.lot
        chain = self.m.options[day]
        sold_kind = "CE" if direction == "LONG" else "PE"
        strikes = sorted({k[1] for k in chain if k[0] == expiry and k[2] == sold_kind})
        strike = nearest_strike(strikes, fut_quote.close)
        sold = chain[(expiry, strike, sold_kind)]
        target = sold.close * self.s.entry_hedge_ratio
        hedge_ce = otm_by_premium(chain, expiry, "CE", strike, target)
        hedge_pe = otm_by_premium(chain, expiry, "PE", strike, target)
        if hedge_ce is None or hedge_pe is None:
            return
        cycle = Cycle(day, expiry, direction, spot, ema)
        self.cycle = cycle
        side = 1 if direction == "LONG" else -1
        self.open(day, "FUTURE", "FUT", expiry, None, side, fut_quote.close, lot)
        self.open(day, f"SOLD_{sold_kind}", sold_kind, expiry, strike, -1, sold.close, lot)
        self.open(day, "HEDGE10_CE", "CE", expiry, hedge_ce[0], 1, hedge_ce[1].close, lot)
        self.open(day, "HEDGE10_PE", "PE", expiry, hedge_pe[0], 1, hedge_pe[1].close, lot)
        cycle.future_entry = fut_quote.close
        cycle.sold_strike, cycle.sold_premium = strike, sold.close
        cycle.hedge_ce = f"{hedge_ce[0]:g}@{hedge_ce[1].close:g}"
        cycle.hedge_pe = f"{hedge_pe[0]:g}@{hedge_pe[1].close:g}"
        cycle.stop = fut_quote.close - side * sold.close
        cycle.start_equity = self.equity(day)

    def _option_models(self, day: date, forward_close: float) -> dict[int, tuple[str, float]]:
        """Per open option leg: ('iv', vol) from today's close, or ('tv', time value) as fallback."""
        cycle = self.cycle
        years = max((cycle.expiry - day).days, 0.5) / 365.0
        models = {}
        for leg in self.legs:
            if leg.kind == "FUT":
                continue
            close = self.price(day, leg)
            vol = implied_vol(close, forward_close, leg.strike, years, leg.kind)
            if vol is not None:
                models[id(leg)] = ("iv", vol)
            else:
                intrinsic = max(forward_close - leg.strike, 0) if leg.kind == "CE" else max(leg.strike - forward_close, 0)
                models[id(leg)] = ("tv", max(close - intrinsic, 0.0))
        return models

    def _leg_value(self, leg: Leg, forward: float, models: dict, years: float) -> float:
        if leg.kind == "FUT":
            return forward
        kind, value = models.get(id(leg), ("tv", 0.0))
        if kind == "iv":
            return black76(forward, leg.strike, years, value, leg.kind)
        intrinsic = max(forward - leg.strike, 0) if leg.kind == "CE" else max(leg.strike - forward, 0)
        return intrinsic + value

    def _cycle_pnl_at(self, forward: float, models: dict, years: float) -> float:
        open_pnl = sum((self._leg_value(leg, forward, models, years) - leg.entry) * leg.side * leg.qty
                       for leg in self.legs)
        return self.realized + open_pnl - self.cycle.start_equity

    def _exit_all(self, day: date, reason: str, forward: float | None = None,
                  models: dict | None = None, years: float = 0.0) -> None:
        for leg in list(self.legs):
            price = self.price(day, leg) if forward is None else self._leg_value(leg, forward, models, years)
            self.close(day, leg, price, reason)
        self.cycle.capped = f"{day:%d%b}"
        self.cycle.future_events.append(f"{day:%d%b} LOSS CAP exit")

    def intraday(self, day: date) -> None:
        """Minute by minute: the futures stop (Rule 5) and the per-cycle loss cap."""
        cycle = self.cycle
        if cycle is None or cycle.capped or day <= cycle.start or not self.legs:
            return
        bars = self.m.minutes.get(day) or []
        fut_close = self.m.futures[day].get(cycle.expiry)
        if not bars or fut_close is None:
            return
        basis = self.basis(day, cycle.expiry)
        years = max((cycle.expiry - day).days, 0.5) / 365.0
        models = self._option_models(day, fut_close.close) if self.s.max_loss else {}
        long_ = cycle.direction == "LONG"
        for open_, high, low, _ in bars:
            future = self.future_leg()
            if self.s.use_stop and future is not None and cycle.stop_day is None:
                hit = (low + basis <= cycle.stop) if long_ else (high + basis >= cycle.stop)
                if hit:
                    fill = min(cycle.stop, open_ + basis) if long_ else max(cycle.stop, open_ + basis)
                    self.close(day, future, fill, "STOP")
                    cycle.stop_day = day
                    cycle.future_events.append(f"{day:%d%b} STOP @{fill:.0f}")
                    self.convert(day, fill)
                    if self.s.max_loss:
                        models = self._option_models(day, fut_close.close)
            if self.s.max_loss:
                worst = min((low + basis, high + basis),
                            key=lambda f: self._cycle_pnl_at(f, models, years))
                if self._cycle_pnl_at(worst, models, years) <= -self.s.max_loss:
                    self._exit_all(day, "LOSS_CAP", worst, models, years)
                    return

    def end_of_day_cap(self, day: date) -> None:
        cycle = self.cycle
        if not self.s.max_loss or cycle is None or cycle.capped or not self.legs or day <= cycle.start:
            return
        if self.equity(day) - cycle.start_equity <= -self.s.max_loss:
            self._exit_all(day, "LOSS_CAP_CLOSE")

    def convert(self, day: date, stop_price: float) -> None:
        cycle = self.cycle
        fut_close = self.m.futures[day][cycle.expiry]
        lot = fut_close.lot
        chain = chain_at_price(self.m.options[day], cycle.expiry, day, fut_close.close, stop_price)
        strikes = sorted({k[1] for k in chain if k[0] == cycle.expiry and k[2] == "CE"}
                         & {k[1] for k in chain if k[0] == cycle.expiry and k[2] == "PE"})
        strike = nearest_strike(strikes, stop_price)
        ce, pe = chain[(cycle.expiry, strike, "CE")], chain[(cycle.expiry, strike, "PE")]
        self.open(day, "STRADDLE_CE", "CE", cycle.expiry, strike, -1, ce.close, lot)
        self.open(day, "STRADDLE_PE", "PE", cycle.expiry, strike, -1, pe.close, lot)
        hedge_ce = otm_by_premium(chain, cycle.expiry, "CE", strike, ce.close * self.s.stop_hedge_ratio)
        hedge_pe = otm_by_premium(chain, cycle.expiry, "PE", strike, pe.close * self.s.stop_hedge_ratio)
        if hedge_ce:
            self.open(day, "HEDGE40_CE", "CE", cycle.expiry, hedge_ce[0], 1, hedge_ce[1].close, lot)
        if hedge_pe:
            self.open(day, "HEDGE40_PE", "PE", cycle.expiry, hedge_pe[0], 1, hedge_pe[1].close, lot)
        cycle.straddle_strike = strike
        cycle.straddle_premium = f"CE {ce.close:g} + PE {pe.close:g}"
        cycle.stop_hedges = (
            f"CE {hedge_ce[0]:g}@{hedge_ce[1].close:g} / PE {hedge_pe[0]:g}@{hedge_pe[1].close:g}"
            if hedge_ce and hedge_pe else "missing"
        )

    def morning_future_action(self, day: date) -> None:
        """Execute a re-entry / EMA exit decided at the previous close, at 9:30."""
        cycle = self.cycle
        if cycle is None or self.pending is None:
            return
        bars = self.m.minutes.get(day) or []
        spot_930 = bars[15][0] if len(bars) > 15 else self.m.spot[day]
        price = spot_930 + self.basis(day, cycle.expiry)
        side = 1 if cycle.direction == "LONG" else -1
        future = self.future_leg()
        if self.pending == "OPEN" and future is None:
            lot = self.m.futures[day][cycle.expiry].lot
            self.open(day, "FUTURE_REENTRY", "FUT", cycle.expiry, None, side, price, lot, "EMA_REGAINED")
            cycle.future_events.append(f"{day:%d%b} RE-ENTER @{price:.0f}")
        elif self.pending == "CLOSE" and future is not None:
            self.close(day, future, price, "EMA_LOST")
            cycle.future_events.append(f"{day:%d%b} EXIT @{price:.0f}")
        self.pending = None

    def end_of_day_ema(self, day: date) -> None:
        cycle = self.cycle
        if not self.s.reentry or cycle is None or cycle.stop_day is None or day not in self.ema:
            return
        close, ema = self.spot_close[day], self.ema[day]
        right_side = close > ema if cycle.direction == "LONG" else close < ema
        future = self.future_leg()
        if future is None:
            if not right_side:
                self.armed = True
            elif self.armed:
                self.pending = "OPEN"
        elif not right_side:
            self.pending = "CLOSE"
            self.armed = True

    # ------------------------------------------------------ run
    def run(self) -> None:
        days = self.m.days
        rolls = rollover_days(days)
        for index, day in enumerate(days):
            if day in rolls:
                position = rolls.index(day)
                next_roll = rolls[position + 1] if position + 1 < len(rolls) else None
                if next_roll is None:  # data ends before the next 15th: estimate it
                    month = day.month % 12 + 1
                    next_roll = date(day.year + (day.month == 12), month, 15)
                self.rollover(day, next_roll)
            else:
                self.morning_future_action(day)
                self.intraday(day)
                self.end_of_day_cap(day)
                self.end_of_day_ema(day)
            self.daily.append({
                "date": day.isoformat(), "spot": self.m.spot.get(day),
                "ema50": round(self.ema.get(day, 0), 2),
                "equity": round(self.equity(day), 2), "costs": round(self.costs, 2),
                "open_legs": len(self.legs),
            })
        if self.cycle:
            last = days[-1]
            self.cycle.end_equity = self.equity(last)
            self.cycle.future_events.append("still open")
            self.cycles.append(self.cycle)


# ------------------------------------------------------------------ report

def _write(path: Path, rows: list[dict]) -> None:
    if rows:
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)


def report(bt: Trishul, name: str) -> dict:
    rows = []
    for c in bt.cycles:
        rows.append({
            "start": c.start.isoformat(), "end": c.end.isoformat() if c.end else "open",
            "expiry": c.expiry.isoformat(), "direction": c.direction,
            "spot": c.spot, "ema50": round(c.ema, 1), "future_entry": c.future_entry,
            "sold_strike": c.sold_strike, "sold_premium": c.sold_premium,
            "hedge10_ce": c.hedge_ce, "hedge10_pe": c.hedge_pe, "stop": round(c.stop, 1),
            "stop_day": c.stop_day.isoformat() if c.stop_day else "",
            "straddle_strike": c.straddle_strike or "", "straddle": c.straddle_premium,
            "hedge40": c.stop_hedges, "future_events": "; ".join(c.future_events),
            "loss_cap_exit": c.capped,
            "cycle_pnl": round(c.end_equity - c.start_equity, 0),
        })
    equity = [row["equity"] for row in bt.daily]
    peak, drawdown = float("-inf"), 0.0
    for value in equity:
        peak = max(peak, value)
        drawdown = min(drawdown, value - peak)
    pnl = [row["cycle_pnl"] for row in rows]
    first_roll = rollover_days(bt.m.days)[0] if bt.m.days else None
    days = (bt.m.days[-1] - first_roll).days if first_roll else 1
    total = equity[-1] if equity else 0
    summary = {
        "run": name,
        "period": f"{first_roll} -> {bt.m.days[-1]}",
        "cycles": len(rows),
        "skipped_months": ", ".join(item["date"] for item in bt.skipped) or "-",
        "long_cycles": sum(1 for c in bt.cycles if c.direction == "LONG"),
        "short_cycles": sum(1 for c in bt.cycles if c.direction == "SHORT"),
        "stops_hit": sum(1 for c in bt.cycles if c.stop_day),
        "loss_cap_exits": sum(1 for c in bt.cycles if c.capped),
        "future_reentries": sum(sum("RE-ENTER" in e for e in c.future_events) for c in bt.cycles),
        "total_pnl": round(total, 0),
        "costs": round(bt.costs, 0),
        "pnl_before_costs": round(total + bt.costs, 0),
        "winning_cycles": sum(1 for value in pnl if value > 0),
        "losing_cycles": sum(1 for value in pnl if value <= 0),
        "best_cycle": max(pnl) if pnl else 0,
        "worst_cycle": min(pnl) if pnl else 0,
        "max_drawdown": round(drawdown, 0),
        "capital": bt.s.capital,
        "return_on_capital_pct": round(total / bt.s.capital * 100, 1),
        "annualised_pct": round(total / bt.s.capital * 100 * 365 / max(days, 1), 1),
    }
    out = RESULTS_DIR / name
    out.mkdir(parents=True, exist_ok=True)
    _write(out / "cycles.csv", rows)
    _write(out / "trades.csv", bt.trades)
    _write(out / "daily.csv", bt.daily)
    _write(out / "summary.csv", [summary])
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--max-loss", type=float, default=0.0, help="loss cap per monthly cycle in rupees (0 = off)")
    parser.add_argument("--no-stop", action="store_true", help="no stop-loss: hold the basket until the rollover")
    parser.add_argument("--reentry", action="store_true", help="test the dropped future re-entry rule")
    parser.add_argument("--capital", type=float, default=300000.0)
    parser.add_argument("--direction", choices=["price", "slope"], default="price",
                        help="price: close above/below EMA; slope: EMA rising (green) / falling (red)")
    parser.add_argument("--slope-filter", type=float, default=0.0,
                        help="skip the month unless the EMA moved this %% in the trade direction (0 = off)")
    parser.add_argument("--slope-days", type=int, default=10)
    parser.add_argument("--name", default="")
    args = parser.parse_args()
    settings = Settings(max_loss=args.max_loss, use_stop=not args.no_stop, reentry=args.reentry, capital=args.capital, direction_mode=args.direction,
                        slope_filter=args.slope_filter, slope_days=args.slope_days)
    market = Market(_MarketSettings())
    bt = Trishul(market, settings)
    bt.run()
    name = args.name or "_".join(filter(None, [
        "base" if settings.direction_mode == "price" else "slope",
        "nostop" if not settings.use_stop else "",
        f"cap{int(settings.max_loss)}" if settings.max_loss else "",
        "reentry" if settings.reentry else "",
        f"slope{settings.slope_filter:g}" if settings.slope_filter else "",
    ]))
    summary = report(bt, name)
    for key, value in summary.items():
        print(f"{key:>22}: {value}")
    print(f"{'results':>22}: {RESULTS_DIR / name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
