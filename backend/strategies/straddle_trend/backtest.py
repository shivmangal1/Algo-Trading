"""Backtest of the Straddle Trend rules on NSE end-of-day prices: the paper bot's own code, fed one day at a time.

Data: data/nse_fo_bhavcopy/NIFTY (download with backend/scripts/download_nse_fo_bhavcopy.py).

How each rule is simulated
--------------------------
Prices     Each day's close: an option that traded is valued at its close, one that did not at NSE's settlement
           price (its own close is a stale old price). Futures at their close.
Decisions  Once a day, the 3:00 pm decision, at the close. The live bot also decides at 9:20, 10:00 and 12:30.
Hard stop  Seen once a day at the close, so it can be passed by a wide margin. The live bot checks every few seconds.
Fills      At the close +/- slippage points (bought higher, sold lower).
Costs      Rs 40 per order + STT, as the paper bot.
Size       One lot: the lot of the day by default, or a fixed --lot so old and new trades compare.

Usage (from the project root):
    python backend/strategies/straddle_trend/backtest.py                       # 1 Jan 2026 to the last file
    python backend/strategies/straddle_trend/backtest.py --start 2026-01-01 --no-delta-trigger
Results: backtest_results/straddle_trend/<run>/ (trades.csv, daily.csv, summary.csv)
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import io
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
ROOT_DIR = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from strategies.straddle_trend import paper_bot as st  # noqa: E402  (the live bot's rules)
from strategies.trishul_nifty.paper_bot import SPOT_KEY  # noqa: E402

BHAV_DIR = ROOT_DIR / "data" / "nse_fo_bhavcopy" / "NIFTY"
RESULTS_DIR = ROOT_DIR / "backtest_results" / "straddle_trend"
MAX_DAYS_OUT = 100               # monthly expiries further than this are never traded
LOT: int | None = None           # fixed units per lot (--lot); None = the lot of the day (25 in 2024, 75 in 2025, 65 now)


def load_day(path: Path) -> tuple[float, list[dict], dict[str, float]]:
    """(NIFTY spot, contract rows in the paper bot's format, symbol -> price) of one bhavcopy file."""
    day = date.fromisoformat(path.stem.split("_", 1)[1])
    spot, rows, prices = 0.0, [], {}
    with path.open(newline="", encoding="utf-8") as handle:
        for r in csv.DictReader(handle):
            kind = {"IDF": "FUT", "IDO": r["OptnTp"]}.get(r["FinInstrmTp"])
            expiry = date.fromisoformat(r["XpryDt"])
            if not kind or (expiry - day).days > MAX_DAYS_OUT:
                continue
            spot = spot or float(r["UndrlygPric"] or 0)
            traded = float(r["TtlTradgVol"] or 0) > 0
            price = float(r["ClsPric"] or 0) if traded or kind == "FUT" else float(r["SttlmPric"] or 0)
            if price <= 0:
                continue
            symbol = r["FinInstrmNm"]
            rows.append({"tradingsymbol": symbol, "instrument_type": kind, "expiry": expiry.isoformat(),
                         "strike": r["StrkPric"] or "0", "lot_size": str(LOT) if LOT else (r["NewBrdLotQty"] or "65"), "name": "NIFTY"})
            prices[symbol] = price
    return spot, rows, prices


class BhavKite:
    """Serves one day's closes as Kite quotes; the book is the close +/- the slippage."""

    def __init__(self, slippage: float) -> None:
        self.slippage = slippage
        self.clock = datetime(2026, 1, 1, 15, 0)
        self.spot, self.rows, self.prices = 0.0, [], {}

    def nfo_instruments(self, cache_dir: Path) -> list[dict]:
        return self.rows

    def quotes(self, keys: list[str]) -> dict[str, dict]:
        result = {}
        for key in keys:
            price = self.spot if key == SPOT_KEY else self.prices.get(key[4:], 0.0)
            if price > 0:
                book = {"buy": [{"price": max(price - self.slippage, 0.05)}], "sell": [{"price": price + self.slippage}]}
                result[key] = {"last_price": price, "depth": book}
        return result


class BacktestBot(st.StraddleTrendBot):
    def __init__(self, kite: BhavKite, out_dir: Path) -> None:
        super().__init__(kite, out_dir)  # type: ignore[arg-type]
        self.trades: list[dict] = []
        self.current: dict = {}

    def now(self) -> datetime:
        return self.kite.clock

    def margin_of(self, legs) -> float:
        return 0.0

    def open_position(self) -> None:
        before, trades = self.state.realized, self.state.trades
        super().open_position()
        if self.state.trades > trades:
            s = self.state
            self.current = {"entry": self.now().date().isoformat(), "expiry": s.expiry, "entry_future": s.entry_future,
                            "strike": next(l.strike for l in s.legs if l.role == "SHORT_CE"),
                            "credit_pts": s.net_points, "realized_before": before}

    def close_position(self, quotes: dict[str, dict], reason: str) -> None:
        s = self.state
        rolls, hedges, future = s.rolls, s.hedges_used, self.kite.prices.get(s.future_symbol, 0.0)
        legs = " ".join(f"{'+' if l.side > 0 else '-'}{l.symbol[10:]}" for l in s.legs)
        super().close_position(quotes, reason)
        c = self.current
        self.trades.append({"entry": c["entry"], "expiry": c["expiry"], "entry_future": c["entry_future"],
                            "strike": c["strike"], "credit_pts": c["credit_pts"], "exit": self.now().date().isoformat(),
                            "exit_future": future,
                            "nifty_exit": self.kite.spot, "reason": reason, "rolls": rolls, "hedges": hedges,
                            "legs_at_exit": legs, "trade_pnl": round(s.realized - c["realized_before"], 2)})
        self.current = {}


def run(start: date, end: date | None, slippage: float) -> tuple[BacktestBot, list[dict]]:
    files = [p for p in sorted(BHAV_DIR.glob("NIFTY_*.csv"))
             if start <= date.fromisoformat(p.stem.split("_", 1)[1]) and (not end or date.fromisoformat(p.stem.split("_", 1)[1]) <= end)]
    daily = []
    with tempfile.TemporaryDirectory() as folder:
        kite = BhavKite(slippage)
        bot = BacktestBot(kite, Path(folder))
        for path in files:
            day = date.fromisoformat(path.stem.split("_", 1)[1])
            kite.spot, kite.rows, kite.prices = load_day(path)
            kite.clock = datetime.combine(day, st.DECISION_TIMES[-1])
            bot.instruments = None                       # today's contracts
            with contextlib.redirect_stdout(io.StringIO()):
                bot.step()
            daily.append({"date": day.isoformat(), "nifty": kite.spot, "open": len(bot.state.legs),
                          "equity": round(bot.state.realized + bot.state.unrealized(), 2)})
        bot.log_text = (Path(folder) / "bot.log").read_text(encoding="utf-8")
    return bot, daily


def summarize(bot: BacktestBot, daily: list[dict], capital: float = st.CAPITAL) -> dict:
    pnl = [t["trade_pnl"] for t in bot.trades]
    wins, losses = [p for p in pnl if p > 0], [p for p in pnl if p <= 0]
    peak = drawdown = 0.0
    for row in daily:
        peak = max(peak, row["equity"])
        drawdown = min(drawdown, row["equity"] - peak)
    count = lambda reason: sum(t["reason"] == reason for t in bot.trades)  # noqa: E731
    total = daily[-1]["equity"] if daily else 0.0
    return {"start": daily[0]["date"], "end": daily[-1]["date"], "trades": len(pnl), "wins": len(wins),
            "win_rate": round(len(wins) / len(pnl) * 100, 1) if pnl else 0,
            "avg_win": round(sum(wins) / len(wins)) if wins else 0, "avg_loss": round(sum(losses) / len(losses)) if losses else 0,
            "best": max(pnl, default=0), "worst": min(pnl, default=0),
            "time_exits": count("TIME_EXIT"), "hard_stops": count("HARD_STOP"), "max_hedge_exits": count("TRIGGER_AFTER_MAX_HEDGES"),
            "rolls": sum(t["rolls"] for t in bot.trades), "hedges": sum(t["hedges"] for t in bot.trades),
            "costs": round(bot.state.costs), "booked_pnl": round(sum(pnl)), "open_pnl": round(total - sum(pnl)),
            "net_pnl": round(total), "return_pct": round(total / capital * 100, 2), "max_drawdown": round(drawdown)}


def write_run(bot: BacktestBot, daily: list[dict], run_name: str) -> Path:
    out = RESULTS_DIR / run_name
    out.mkdir(parents=True, exist_ok=True)
    for name, rows in (("trades", bot.trades), ("daily", daily), ("summary", [summarize(bot, daily)])):
        if rows:
            with (out / f"{name}.csv").open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
    (out / "bot.log").write_text(bot.log_text, encoding="utf-8")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--start", type=date.fromisoformat, default=date(2026, 1, 1))
    parser.add_argument("--end", type=date.fromisoformat)
    parser.add_argument("--slippage", type=float, default=0.5, help="points per order (default 0.5)")
    parser.add_argument("--no-delta-trigger", action="store_true", help="trigger on the 500-point move only")
    parser.add_argument("--wings", type=float, default=st.WINGS, help="iron-fly wings in points (0 = straddle)")
    parser.add_argument("--lot", type=int, help="fixed units per lot (default: the lot of the day)")
    parser.add_argument("--run", default="base")
    args = parser.parse_args()
    global LOT
    LOT = args.lot
    st.WINGS = args.wings
    if args.no_delta_trigger:
        st.DELTA_TRIGGER = 1e9
    bot, daily = run(args.start, args.end, args.slippage)
    out = write_run(bot, daily, args.run)
    for key, value in summarize(bot, daily).items():
        print(f"  {key:15} {value}")
    print(f"Results: {out}")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
