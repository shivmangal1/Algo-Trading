"""The ALPHA green paper bot's rules as a portfolio backtest: Rs 10 lakh, 10 slots of Rs 1 lakh, every F&O stock.

Same code as the bot (paper_bot.py): buy_signal / exit_signal, plan() (sell first, then buy the highest RS 65),
quantity() and charges(). Fills at the daily close instead of the 3:20 pm bid/ask.

Writes
  backtest_results/alpha_green/fno_10slots/   daily.csv, trades.csv, summary.csv  (read by the dashboard's record)
  backend/strategies/alpha/results/portfolio_fno.md                              (the report, kept with the strategy)
  backend/strategies/alpha/results/portfolio_fno_equity.png, _tearsheet.png      (matplotlib + pyfolio charts)

Caveat: the stock list is today's F&O list, so stocks that left F&O since the start are missing
(survivorship bias: results look somewhat better than reality).

    python backend/strategies/alpha/portfolio_backtest.py              # from 2022
    python backend/strategies/alpha/portfolio_backtest.py --from 2020
"""

from __future__ import annotations

import argparse
import csv
import statistics
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from strategies.alpha import backtest as bt  # noqa: E402
from strategies.alpha import paper_bot as pb  # noqa: E402
from strategies.alpha import tearsheet  # noqa: E402

RUN_DIR = pb.ROOT_DIR / "backtest_results" / "alpha_green" / "fno_10slots"
REPORT = bt.RESULTS_DIR / "portfolio_fno.md"
EQUITY_PNG = bt.RESULTS_DIR / "portfolio_fno_equity.png"        # equity vs NIFTY + drawdown (matplotlib)
TEAR_PNG = bt.RESULTS_DIR / "portfolio_fno_tearsheet.png"       # full pyfolio returns tear sheet


def simulate(data: dict[str, list[bt.Row]], days: list, capital: float = pb.CAPITAL, slots: int = pb.SLOTS):
    """Day by day: sells first, then buys. Returns (daily rows, closed trades, open positions)."""
    index = {name: {r["timestamp"].date(): i for i, r in enumerate(rows)} for name, rows in data.items()}
    held: dict[str, dict] = {}
    realized = costs = 0.0
    daily, trades = [], []
    last_price: dict[str, float] = {}
    for day in days:
        signals = {}
        for name, rows in data.items():
            i = index[name].get(day)
            if i is None:
                continue
            row = rows[i]
            last_price[name] = row["close"]
            signals[name] = {"buy": bt.buy_signal(row), "exit": bt.exit_signal(row), "rs65": row["rs65"], "close": row["close"]}
        sell, buy, _ = pb.plan(list(held), signals, slots)
        for name in sell:
            p = held.pop(name)
            price = signals[name]["close"]
            cost = pb.charges(price * p["qty"], "SELL")
            pnl = (price - p["entry"]) * p["qty"] - cost - p["buy_cost"]
            realized += (price - p["entry"]) * p["qty"] - cost
            costs += cost
            trades.append({"symbol": name, "entry_date": p["date"], "entry": p["entry"], "exit_date": day.isoformat(),
                           "exit": price, "qty": p["qty"], "days": (day - datetime.fromisoformat(p["date"]).date()).days,
                           "return_pct": round((price / p["entry"] - 1) * 100, 2), "trade_pnl": round(pnl, 2)})
        for name in buy:
            price = signals[name]["close"]
            invested = sum(p["entry"] * p["qty"] for p in held.values())
            qty = pb.quantity(price, capital + realized - invested)
            if qty < 1:
                continue
            cost = pb.charges(price * qty, "BUY")
            realized -= cost
            costs += cost
            held[name] = {"date": day.isoformat(), "entry": price, "qty": qty, "buy_cost": cost}
        open_pnl = sum((last_price[n] - p["entry"]) * p["qty"] for n, p in held.items())
        daily.append({"date": day.isoformat(), "equity": round(realized + open_pnl, 2), "positions": len(held),
                      "invested": round(sum(last_price[n] * p["qty"] for n, p in held.items()), 2),
                      "realized": round(realized, 2), "costs": round(costs, 2)})
    return daily, trades, held, last_price


def write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]) if rows else ["date"])
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--from", dest="year", type=int, default=2022)
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    universe = pb.saved_universe(pb.OUT_DIR / "cache")
    if not universe:
        print("No F&O list yet: run `paper_bot.py --check` once with Zerodha logged in.")
        return 1
    bench = bt.download(bt.BENCHMARK)
    history = pb.load_history(universe)
    print(f"Computing ALPHA for {len(history)} stocks...")
    data = {name: bt.analyse(candles, bench) for name, candles in history.items() if len(candles) >= 60}
    days = [c.timestamp.date() for c in bench if c.timestamp.year >= args.year]
    daily, trades, held, last_price = simulate(data, days)

    capital = pb.CAPITAL
    final = daily[-1]["equity"]
    peak, drawdown = 0.0, 0.0
    for row in daily:
        peak = max(peak, row["equity"])
        drawdown = min(drawdown, row["equity"] - peak)
    pnls = [t["trade_pnl"] for t in trades]
    wins = [x for x in pnls if x > 0]
    losses = [x for x in pnls if x <= 0]
    nifty = (bench[-1].close / next(c.close for c in bench if c.timestamp.year >= args.year) - 1) * 100
    years = (days[-1] - days[0]).days / 365.25
    cagr = ((capital + final) / capital) ** (1 / years) - 1 if years > 0 else 0.0
    exposure = statistics.mean(r["positions"] for r in daily)

    write_csv(RUN_DIR / "daily.csv", daily)
    write_csv(RUN_DIR / "trades.csv", trades)
    write_csv(RUN_DIR / "summary.csv", [{
        "run": RUN_DIR.name, "period": f"{days[0]} -> {days[-1]}", "stocks": len(data), "trades": len(trades),
        "total_pnl": final, "costs": daily[-1]["costs"], "winning_trades": len(wins), "losing_trades": len(losses),
        "max_drawdown": round(drawdown, 2), "open_positions": len(held)}])

    yearly = []
    for year in sorted({d.year for d in days}):
        rows = [r for r in daily if r["date"].startswith(str(year))]
        before = [r for r in daily if r["date"] < f"{year}-01-01"]
        base = before[-1]["equity"] if before else 0.0
        yearly.append((year, rows[-1]["equity"] - base))
    best = sorted(trades, key=lambda t: -t["trade_pnl"])[:10]
    worst = sorted(trades, key=lambda t: t["trade_pnl"])[:5]

    lines = [
        f"# ALPHA green portfolio backtest: every F&O stock, ₹10 lakh in 10 slots, {days[0]:%d %b %Y} – {days[-1]:%d %b %Y}", "",
        f"Generated {datetime.now():%d %b %Y %H:%M} by `portfolio_backtest.py`, with the paper bot's own rules and code. "
        f"{len(data)} stocks (today's F&O list: stocks that left F&O are missing, so results flatter reality). "
        "Fills at the daily close; equity delivery charges included; slot size fixed at ₹1 lakh (no compounding).", "",
        "| Measure | Value |", "|---|---|",
        f"| Profit after charges | **₹{final:,.0f} ({final / capital * 100:+.1f}%)** |",
        f"| Per year (compounded) | {cagr * 100:+.1f}% |",
        f"| NIFTY 50 over the same period | {nifty:+.1f}% |",
        f"| Max drawdown | ₹{drawdown:,.0f} ({drawdown / capital * 100:.1f}% of capital) |",
        f"| Trades closed | {len(trades)}: {len(wins)} won ({len(wins) / max(len(trades), 1) * 100:.0f}%) |",
        f"| Average win / average loss | ₹{statistics.mean(wins) if wins else 0:,.0f} / ₹{statistics.mean(losses) if losses else 0:,.0f} |",
        f"| Profit factor | {sum(wins) / abs(sum(losses)) if losses and sum(losses) else 0:.2f} |",
        f"| Average holding | {statistics.mean(t['days'] for t in trades) if trades else 0:.0f} calendar days |",
        f"| Average slots in use | {exposure:.1f} of {pb.SLOTS} |",
        f"| Charges paid | ₹{daily[-1]['costs']:,.0f} |", "",
        "## Year by year", "", "| Year | P&L | % of capital |", "|---|---|---|",
        *(f"| {y} | ₹{p:,.0f} | {p / capital * 100:+.1f}% |" for y, p in yearly), "",
        "## Open positions at the end", "",
        "| Stock | Since | Entry | Last | Return |", "|---|---|---|---|---|",
        *(f"| {n} | {p['date']} | {p['entry']:,.2f} | {last_price[n]:,.2f} | {(last_price[n] / p['entry'] - 1) * 100:+.1f}% |"
          for n, p in sorted(held.items(), key=lambda x: x[1]["date"])), "",
        "## Best 10 trades", "", "| Stock | Bought | Sold | Days | Return | P&L |", "|---|---|---|---|---|---|",
        *(f"| {t['symbol']} | {t['entry_date']} | {t['exit_date']} | {t['days']} | {t['return_pct']:+.1f}% | ₹{t['trade_pnl']:,.0f} |" for t in best), "",
        "## Worst 5 trades", "", "| Stock | Bought | Sold | Days | Return | P&L |", "|---|---|---|---|---|---|",
        *(f"| {t['symbol']} | {t['entry_date']} | {t['exit_date']} | {t['days']} | {t['return_pct']:+.1f}% | ₹{t['trade_pnl']:,.0f} |" for t in worst), "",
        f"All trades: `backtest_results/alpha_green/{RUN_DIR.name}/trades.csv`.", "",
    ]
    returns = tearsheet.daily_returns(daily, capital)
    bench_returns = tearsheet.benchmark_returns(bench, returns.index)
    lines += tearsheet.report_lines(returns, bench_returns, capital, EQUITY_PNG, TEAR_PNG)
    REPORT.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines[:18]))
    print(f"-> {REPORT.relative_to(pb.ROOT_DIR)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
