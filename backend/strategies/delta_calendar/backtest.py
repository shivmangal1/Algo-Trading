"""Backtest of the Delta Calendar rules (the same rule functions as paper_bot.py) on NSE end-of-day prices.

Data: data/nse_fo_bhavcopy/NIFTY (download with backend/scripts/download_nse_fo_bhavcopy.py).

How each rule is simulated
--------------------------
Entry      The first day with no six-leg set open (options kept after a stop do not block it), at that day's last traded prices. Only options that traded.
Deltas     The same calculation as the bot, on those prices.
Size       One lot of each leg, always 65 units (today's lot), so old and new trades can be compared.
Stops      Seen once a day at the close, so they can be passed by a wide margin, and a stop touched only during the
           day is missed (the `touched` column counts those days). The live bot checks every few seconds.
Kept       The kept far option is closed at a close 35% above its entry, else on the Monday before its expiry
           (at that day's close; the bot does it at 1:00 pm).
           --hold-kept holds it to its expiry with no stop, the rule before 21 Dec 2026.
Expiry     The position is closed on its near expiry day and the next set opened the same day,
           also after a stop, but only one set per near expiry. --one-at-a-time waits for the kept option to expire, the rule before 21 Dec 2026.
Illiquid   A leg that barely traded is valued from the other option at the same strike (call/put parity).
Costs      Rs 40 per order + STT 0.1% of sell premium + slippage points on every option bought or sold.

Usage (from the project root):
    python backend/strategies/delta_calendar/backtest.py
    python backend/strategies/delta_calendar/backtest.py --slippage 1 --call-stop 200 --put-stop 180
Results: backtest_results/delta_calendar/<run>/ (trades.csv, daily.csv, summary.csv)
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
ROOT_DIR = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from strategies.delta_calendar.paper_bot import (  # noqa: E402  (the live bot's rules)
    MARKET_CLOSE, RATE, STOPS, call_deltas, choose_strikes, implied_forward, kept_exit_day, kept_stop, leg_delta, new_week, pick_expiries, stop_side, years_to,
)

BHAV_DIR = ROOT_DIR / "data" / "nse_fo_bhavcopy" / "NIFTY"
RESULTS_DIR = ROOT_DIR / "backtest_results" / "delta_calendar"
LOT = 65
MIN_VOLUME = 100                 # contracts; below this a leg is valued by parity


@dataclass
class Settings:
    capital: float = 300_000.0
    slippage: float = 0.5
    call_stop: float = STOPS["CE"]
    put_stop: float = STOPS["PE"]
    stop_pct: bool = False           # stops given as % of the bought option's entry price instead of a price
    keep: bool = True                # False: a stop closes all six legs
    kept_exit: bool = True           # False: a kept option has no stop and is held to its expiry
    overlap: bool = True             # False: no new set while an option kept after a stop is still open
    start: date | None = None
    end: date | None = None


def load_market(start: date | None = None, end: date | None = None) -> dict[date, dict]:
    """day -> {"spot", "expiries", "chains": {expiry: {strike: {kind: (price, volume, day low)}}}}"""
    market = {}
    for path in sorted(BHAV_DIR.glob("NIFTY_*.csv")):
        day = date.fromisoformat(path.stem.split("_", 1)[1])
        if (start and day < start) or (end and day > end):
            continue
        spot, expiries, chains = 0.0, set(), {}
        with path.open(newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                if row["FinInstrmTp"] != "IDO":
                    continue
                expiry = date.fromisoformat(row["XpryDt"])
                expiries.add(expiry)
                spot = spot or float(row["UndrlygPric"] or 0)
                volume = float(row["TtlTradgVol"] or 0)
                price = float(row["LastPric"] or 0) or float(row["ClsPric"] or 0)
                if volume > 0 and price > 0 and (expiry - day).days <= 35:
                    chains.setdefault(expiry, {}).setdefault(float(row["StrkPric"]), {})[row["OptnTp"]] = (price, volume, float(row["LwPric"] or 0) or price)
        market[day] = {"spot": spot, "expiries": sorted(expiries), "chains": chains}
    return market


class Backtest:
    def __init__(self, market: dict[date, dict], settings: Settings) -> None:
        self.market, self.s = market, settings
        self.days = [d for d in market if (not settings.start or d >= settings.start) and (not settings.end or d <= settings.end)]
        self.legs: list[dict] = []           # the open six-leg set
        self.trade: dict = {}
        self.kept: list[tuple[dict, dict]] = []      # (option kept after a stop, its trade)
        self.trades: list[dict] = []
        self.skipped: list[dict] = []
        self.daily: list[dict] = []
        self.realized = 0.0
        self.last_near = ""
        self.stops: dict[str, float] = {}

    def _prices(self, day: date, expiry: date):
        chain = self.market[day]["chains"].get(expiry, {})
        return {k: (v.get("CE", (0.0,))[0], v.get("PE", (0.0,))[0]) for k, v in chain.items()}

    def _deltas(self, day: date, expiry: date):
        at_close = datetime.combine(day, MARKET_CLOSE)
        return call_deltas(self._prices(day, expiry), self.market[day]["spot"], years_to(expiry, at_close))

    def _value(self, day: date, leg: dict) -> float:
        """Last traded price, or call/put parity when this option barely traded; the previous value as a last resort."""
        quotes = self.market[day]["chains"].get(leg["expiry"], {}).get(leg["strike"], {})
        price, volume = quotes.get(leg["kind"], (0.0, 0))[:2]
        other, other_volume = quotes.get("PE" if leg["kind"] == "CE" else "CE", (0.0, 0))[:2]
        if volume >= MIN_VOLUME or (price and other_volume <= volume):
            return price
        years = years_to(leg["expiry"], datetime.combine(day, MARKET_CLOSE))
        try:
            forward = implied_forward(self._prices(day, leg["expiry"]), self.market[day]["spot"], years)
        except ValueError:
            return price or leg["last"]
        intrinsic = (forward - leg["strike"]) * math.exp(-RATE * years) * (1 if leg["kind"] == "CE" else -1)
        if other:
            return max(other + intrinsic, 0.05)
        return price or max(leg["last"], intrinsic, 0.05)

    def _cost(self, price: float, side: int) -> float:
        return 40.0 + (price * LOT * 0.001 if side < 0 else 0.0)

    def open(self, day: date) -> None:
        try:
            near, far = pick_expiries(self.market[day]["expiries"], day)
            if self.s.overlap and not new_week(near, self.last_near):
                return
            chains = {"near": self._prices(day, near), "far": self._prices(day, far)}
            deltas = {"near": self._deltas(day, near), "far": self._deltas(day, far)}
        except ValueError as exc:
            self.skipped.append({"date": day.isoformat(), "why": str(exc)})
            return
        picked, checks = choose_strikes(chains, deltas)
        stops = {"CE": self.s.call_stop, "PE": self.s.put_stop}
        if not self.s.stop_pct:
            checks += [(f"bought {r.kind} is not above its stop", chains["near"][k][r.kind == "PE"] > stops[r.kind]) for r, k, _ in picked if r.side > 0]
        failed = [text for text, ok in checks if not ok]
        if failed:
            self.skipped.append({"date": day.isoformat(), "why": "; ".join(failed)})
            return
        cost = 0.0
        for rule, strike, delta in picked:
            expiry = near if rule.expiry == "near" else far
            leg = {"expiry": expiry, "strike": strike, "kind": rule.kind, "side": rule.side, "last": 0.0}
            leg["last"] = self._value(day, leg)
            leg["entry"] = max(leg["last"] + rule.side * self.s.slippage, 0.05)
            cost += self._cost(leg["entry"], rule.side)
            self.legs.append(leg)
        if self.s.stop_pct:
            stops = {leg["kind"]: leg["entry"] * stops[leg["kind"]] / 100 for leg in self.legs if leg["side"] > 0}
        self.stops, self.last_near = stops, near.isoformat()
        self.trade = {"entry": day.isoformat(), "near": near.isoformat(), "far": far.isoformat(), "spot": self.market[day]["spot"],
                      "strikes": " ".join(f"{'+' if r.side > 0 else '-'}{k:g}{r.kind}{'' if r.expiry == 'near' else 'f'}" for r, k, _ in picked),
                      "net_points": round(-sum(leg["side"] * leg["entry"] for leg in self.legs), 2),
                      "entry_delta": round(sum(r.side * d for r, _, d in picked), 3), "costs": cost, "booked": 0.0,
                      "reason": "", "stop_date": "", "stop_spot": "", "six_leg_pnl": "", "kept_pnl": "", "kept_reason": "", "touched": 0}

    def equity(self) -> float:
        """Closed trades plus everything still open, after the costs so far."""
        total = self.realized
        for trade, legs in [(self.trade, self.legs)] + [(trade, [leg]) for leg, trade in self.kept]:
            if legs:
                total += trade["booked"] - trade["costs"] + sum((leg["last"] - leg["entry"]) * leg["side"] * LOT for leg in legs)
        return total

    def _close(self, trade: dict, legs: list[dict]) -> float:
        """Books these legs into their trade; their P&L after exit costs."""
        gross = cost = 0.0
        for leg in legs:
            fill = max(leg["last"] - leg["side"] * self.s.slippage, 0.05)
            gross += (fill - leg["entry"]) * leg["side"] * LOT
            cost += self._cost(fill, -leg["side"])
        trade["booked"] += gross
        trade["costs"] += cost
        return gross - cost

    def _finish(self, day: date, trade: dict) -> None:
        pnl = trade["booked"] - trade["costs"]
        self.realized += pnl
        self.trades.append({**{k: v for k, v in trade.items() if k != "booked"}, "exit": day.isoformat(),
                            "days_held": (day - date.fromisoformat(trade["entry"])).days,
                            "exit_spot": self.market[day]["spot"], "costs": round(trade["costs"], 2), "trade_pnl": round(pnl, 2)})

    def close_set(self, day: date, reason: str, keep: dict | None = None) -> None:
        trade = self.trade
        self._close(trade, [leg for leg in self.legs if leg is not keep])
        trade.update(reason=reason, six_leg_pnl=round(trade["booked"] - trade["costs"], 2))
        if keep:
            trade.update(stop_date=day.isoformat(), stop_spot=self.market[day]["spot"])
            self.kept.append((keep, trade))
        else:
            self._finish(day, trade)
        self.legs, self.trade = [], {}

    def run(self) -> "Backtest":
        for i, day in enumerate(self.days):
            following = self.days[i + 1] if i + 1 < len(self.days) else None
            due = lambda expiry: day >= expiry or bool(following and following > expiry)  # noqa: B023, E731
            for leg in self.legs + [leg for leg, _ in self.kept]:
                leg["last"] = self._value(day, leg)
            ended = [(leg, trade) for leg, trade in self.kept
                     if due(kept_exit_day(leg["expiry"]) if self.s.kept_exit else leg["expiry"])
                     or (self.s.kept_exit and leg["last"] >= kept_stop(leg["entry"]))]
            for leg, trade in ended:
                trade["kept_reason"] = "STOP" if self.s.kept_exit and leg["last"] >= kept_stop(leg["entry"]) else "TIME"
                trade["kept_pnl"] = round(self._close(trade, [leg]), 2)
                self._finish(day, trade)
            self.kept = [item for item in self.kept if not any(item[0] is leg for leg, _ in ended)]
            if self.legs:
                expiry = date.fromisoformat(self.trade["near"])
                bought = {leg["kind"]: leg for leg in self.legs if leg["side"] > 0}
                side = stop_side(bought["CE"]["last"], bought["PE"]["last"], self.stops)
                if due(expiry):
                    self.close_set(day, "EXPIRY")
                elif side:
                    keep = next(leg for leg in self.legs if leg["side"] < 0 and leg["kind"] == side and leg["expiry"].isoformat() == self.trade["far"])
                    self.close_set(day, "CALL_STOP" if side == "CE" else "PUT_STOP", keep if self.s.keep else None)
                else:
                    chain = self.market[day]["chains"].get(expiry, {})
                    lows = [chain.get(leg["strike"], {}).get(kind, (0, 0, 1e9))[2] for kind, leg in bought.items()]
                    self.trade["touched"] += any(low <= self.stops[kind] for kind, low in zip(bought, lows))
            if not self.legs and (self.s.overlap or not self.kept):
                self.open(day)
            self.daily.append({"date": day.isoformat(), "nifty": self.market[day]["spot"], "open": len(self.legs) + len(self.kept),
                               "kept": len(self.kept), "equity": round(self.equity(), 2)})
        return self


def summarize(bt: Backtest) -> dict:
    pnl = [t["trade_pnl"] for t in bt.trades]
    wins, losses = [p for p in pnl if p > 0], [p for p in pnl if p <= 0]
    peak = drawdown = 0.0
    for row in bt.daily:
        peak = max(peak, row["equity"])
        drawdown = min(drawdown, row["equity"] - peak)
    count = lambda reason, key="reason": sum(t[key] == reason for t in bt.trades)  # noqa: E731
    return {"start": bt.days[0].isoformat(), "end": bt.days[-1].isoformat(), "call_stop": bt.s.call_stop, "put_stop": bt.s.put_stop,
            "slippage": bt.s.slippage, "trades": len(pnl), "skipped": len(bt.skipped),
            "wins": len(wins), "win_rate": round(len(wins) / len(pnl) * 100, 1) if pnl else 0,
            "avg_win": round(sum(wins) / len(wins)) if wins else 0, "avg_loss": round(sum(losses) / len(losses)) if losses else 0,
            "best": max(pnl, default=0), "worst": min(pnl, default=0), "call_stops": count("CALL_STOP"), "put_stops": count("PUT_STOP"), "expiries": count("EXPIRY"),
            "kept_pnl": round(sum(t["kept_pnl"] or 0 for t in bt.trades)), "kept_stops": count("STOP", "kept_reason"), "max_kept": max(row["kept"] for row in bt.daily), "touched": sum(t["touched"] > 0 for t in bt.trades),
            "costs": round(sum(t["costs"] for t in bt.trades)),
            "net_pnl": round(sum(pnl)), "open_pnl": round(bt.daily[-1]["equity"] - sum(pnl)), "return_pct": round(sum(pnl) / bt.s.capital * 100, 2), "max_drawdown": round(drawdown)}


def write_run(bt: Backtest, run: str) -> None:
    out = RESULTS_DIR / run
    out.mkdir(parents=True, exist_ok=True)
    for name, rows in (("trades", bt.trades), ("daily", bt.daily), ("skipped", bt.skipped), ("summary", [summarize(bt)])):
        if rows:
            with (out / f"{name}.csv").open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--slippage", type=float, default=0.5)
    parser.add_argument("--call-stop", type=float, default=STOPS["CE"], help="price of the bought call")
    parser.add_argument("--put-stop", type=float, default=STOPS["PE"], help="price of the bought put")
    parser.add_argument("--start", type=date.fromisoformat)
    parser.add_argument("--end", type=date.fromisoformat)
    parser.add_argument("--one-at-a-time", action="store_true", help="wait for a kept option to expire before the next set")
    parser.add_argument("--hold-kept", action="store_true", help="no stop on a kept option, held to its expiry")
    parser.add_argument("--run", default="base")
    args = parser.parse_args()
    settings = Settings(slippage=args.slippage, call_stop=args.call_stop, put_stop=args.put_stop, start=args.start, end=args.end,
                        overlap=not args.one_at_a_time, kept_exit=not args.hold_kept)
    bt = Backtest(load_market(args.start, args.end), settings).run()
    write_run(bt, args.run)
    for key, value in summarize(bt).items():
        print(f"  {key:13} {value}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
