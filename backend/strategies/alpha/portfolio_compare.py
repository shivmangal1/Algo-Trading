"""Portfolio comparison: ALPHA green on daily and weekly candles, weekly EMA 50, and the two combined.

Every version uses the paper bot's money rules (paper_bot.py): Rs 10 lakh, 10 slots of Rs 1 lakh, no compounding, sells first,
then buys by highest daily RS 65, delivery charges, fills at the close. Weekly versions act only on a week's last trading day.
The random runs repeat each version choosing among the same signals at random, to show how much is the choice of stock.
Today's F&O list is used, so stocks that left F&O are missing: every version looks better than reality.

    python backend/strategies/alpha/portfolio_compare.py            # from 2022; writes results/portfolio_compare.md
"""

from __future__ import annotations

import random
import statistics as st
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from strategies.alpha import backtest as bt  # noqa: E402
from strategies.alpha import paper_bot as pb  # noqa: E402
from strategies.alpha.swing_advisory import weekly  # noqa: E402

START, RANDOM_RUNS, WORKERS = 2022, 40, 6
VERSIONS = {
    "daily": "ALPHA green daily (the bot today)",
    "daily_up": "ALPHA green daily, only if weekly EMA 50 is rising",
    "weekly": "ALPHA green weekly",
    "ema": "Weekly EMA 50: buy when it turns green",
    "ema_any": "Weekly EMA 50: buy any week it is green",
}


def signals(job):
    """Day -> (close, rs65, {version: (buy, exit)}) for one stock, using only what was known at that day's close."""
    name, candles, bench = job
    daily, week = bt.analyse(candles, bench), bt.analyse(weekly(candles), weekly(bench))
    by_week = {r["timestamp"].date().isocalendar()[:2]: i for i, r in enumerate(week)}
    out = {}
    for i, row in enumerate(daily):
        day = row["timestamp"].date()
        if day.year < START:
            continue
        k = by_week[day.isocalendar()[:2]]
        before, now = week[k - 1] if k else None, week[k]
        ema = before["ema50"] if before else None                    # the last finished week's
        rising = ema is not None and row["close"] > ema              # today's close would lift the weekly EMA 50
        # a week is finished on its last candle; the final candle of the data counts as finished
        ends = i + 1 == len(daily) or daily[i + 1]["timestamp"].date().isocalendar()[:2] != day.isocalendar()[:2]
        buy, leave = bt.buy_signal(row), bt.exit_signal(row)
        green = ends and rising
        out[day] = (row["close"], row["rs65"] or 0.0, {
            "daily": (buy, leave), "daily_up": (buy and rising, leave),
            "weekly": (ends and bt.buy_signal(now), ends and bt.exit_signal(now)),
            "ema": (green and before["close"] <= before["ema50"], ends and ema is not None and not rising),
            "ema_any": (green, ends and ema is not None and not rising)})
    return name, out


def simulate(data, days, version, rng=None):
    held, last, cash, equity, trades, used = {}, {}, pb.CAPITAL, [], [], 0
    for day in days:
        today = {n: rows[day] for n, rows in data.items() if day in rows}
        for n, row in today.items():
            last[n] = row[0]
        for n in [n for n in held if n in today and today[n][2][version][1]]:
            qty, entry, paid, since = held.pop(n)
            value = last[n] * qty
            value -= pb.charges(value, "SELL")
            cash += value
            trades.append((n, since, day, value - paid))
        wanted = [n for n, row in today.items() if row[2][version][0] and n not in held]
        wanted.sort(key=(lambda n: rng.random()) if rng else (lambda n: -today[n][1]))
        for n in wanted[:pb.SLOTS - len(held)]:
            qty = pb.quantity(last[n], cash)
            if qty:
                paid = last[n] * qty + pb.charges(last[n] * qty, "BUY")
                cash -= paid
                held[n] = (qty, last[n], paid, day)
        used += len(held)
        equity.append(cash + sum(last[n] * p[0] for n, p in held.items()))
    return equity, trades, held, used / len(days)


def fall(equity):
    """Biggest fall from a peak, in % of that peak."""
    peak, worst = pb.CAPITAL, 0.0
    for value in equity:
        peak = max(peak, value)
        worst = min(worst, value / peak - 1)
    return worst * 100


def random_runs(job):
    data, days, version = job
    return version, [(simulate(data, days, version, random.Random(seed))[0][-1] / pb.CAPITAL - 1) * 100 for seed in range(RANDOM_RUNS)]


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    bench = bt.download(bt.BENCHMARK)
    history = {n: c for n, c in pb.load_history(pb.saved_universe(pb.OUT_DIR / "cache")).items() if len(c) >= 60}
    end = Counter(c[-1].timestamp.date() for c in history.values()).most_common(1)[0][0]
    with ProcessPoolExecutor(WORKERS) as pool:
        data = dict(pool.map(signals, [(n, c, bench) for n, c in history.items()], chunksize=8))
        days = [c.timestamp.date() for c in bench if c.timestamp.year >= START and c.timestamp.date() <= end]
        chance = dict(pool.map(random_runs, [(data, days, v) for v in VERSIONS]))
    if "--check" in sys.argv:                                          # against results/portfolio_fno.md
        until = datetime(2026, 12, 18).date()
        print("daily to 18 Dec 2026:", round((simulate(data, [d for d in days if d <= until], "daily")[0][-1] / pb.CAPITAL - 1) * 100, 1))
    first = next(c.close for c in bench if c.timestamp.date() == days[0])
    prices = [c.close / first * pb.CAPITAL for c in bench if days[0] <= c.timestamp.date() <= end]
    years = sorted({d.year for d in days})
    out = [f"# ALPHA green daily and weekly against weekly EMA 50, {days[0]:%d %b %Y} to {days[-1]:%d %b %Y}", "",
           __doc__.split("\n\n")[1].strip(), "", f"{len(data)} stocks. Latest prices: {end:%d %b %Y}.", "",
           "| Version | Total | Biggest fall | Trades | Won | Profit factor | Without best 5 trades | Slots used | Random picks: middle (worst to best) |", "|---|---|---|---|---|---|---|---|---|"]
    yearly = ["", "| P&L in % of capital | " + " | ".join(map(str, years)) + " |", "|---|" + "---|" * len(years)]

    def by_year(curve):
        ends = [pb.CAPITAL] + [curve[max(i for i, d in enumerate(days) if d.year == y)] for y in years]
        return " | ".join(f"{(b - a) / pb.CAPITAL * 100:+.0f}%" for a, b in zip(ends, ends[1:]))

    for v, label in VERSIONS.items():
        equity, trades, held, used = simulate(data, days, v)
        pnl = sorted((t[3] for t in trades), reverse=True)
        won, lost = sum(x for x in pnl if x > 0), -sum(x for x in pnl if x <= 0)
        total = (equity[-1] / pb.CAPITAL - 1) * 100
        r = sorted(chance[v])
        out.append(f"| {label} | {total:+.1f}% | {fall(equity):.1f}% | {len(trades)} | {sum(x > 0 for x in pnl) / len(pnl):.0%} | {won / lost:.2f} | "
                   f"{total - sum(pnl[:5]) / pb.CAPITAL * 100:+.0f}% | {used:.1f} | {st.median(r):+.0f}% ({r[0]:+.0f}% to {r[-1]:+.0f}%) |")
        yearly.append(f"| {label} | {by_year(equity)} |")
    out.append(f"| NIFTY 50 | {(prices[-1] / pb.CAPITAL - 1) * 100:+.1f}% | {fall(prices):.1f}% | | | | | | |")
    yearly.append(f"| NIFTY 50 | {by_year(prices)} |")
    (bt.RESULTS_DIR / "portfolio_compare.md").write_text("\n".join(out + yearly) + "\n", encoding="utf-8")
    print("\n".join(out + yearly))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
