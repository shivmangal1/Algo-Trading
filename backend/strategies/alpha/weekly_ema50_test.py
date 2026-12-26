"""Backtest: buy when the weekly EMA 50 turns up, sell when it turns down (the user's PFC chart, 26 Dec 2026).

EMA 50 rises exactly when the weekly close is above it, so this is "weekly close crosses above EMA 50 / crosses below".
Fills at that week's close, long only, cached Yahoo prices, COST_PCT per round trip, dividends left out.

    python backend/strategies/alpha/weekly_ema50_test.py            # PFC in detail, then every F&O stock
    python backend/strategies/alpha/weekly_ema50_test.py TITAN      # another stock in detail
Writes results/weekly_ema50.md.
"""

from __future__ import annotations

import re
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from indicator.alpha import ema, load_csv  # noqa: E402
from strategies.alpha import backtest as bt  # noqa: E402
from strategies.alpha.swing_advisory import weekly  # noqa: E402

COST_PCT = 0.25
NFO_CACHE = Path(__file__).resolve().parents[3] / "cache" / "nfo.cache.json"
# name: (exit this far below EMA 50, volume needed on entry (x 5-week average), entry at most this % above EMA 50)
VERSIONS = {"Your rule: green buys, red sells": (0.0, 0.0, 999), "Sell only 3% below EMA 50": (0.03, 0.0, 999),
            "Buy only on high volume (1.2x)": (0.0, 1.2, 999), "Buy only within 8% of EMA 50": (0.0, 0.0, 8)}


def run(candles, line, buffer, volume, near):
    """Trades as (entry index, exit index or None)."""
    trades, entry = [], None
    for i in range(55, len(candles)):
        close, crossed = candles[i].close, candles[i].close > line[i] and candles[i - 1].close <= line[i - 1]
        if entry is None and crossed:
            average = sum(c.volume for c in candles[i - 5:i]) / 5
            if (close / line[i] - 1) * 100 <= near and (not volume or (average and candles[i].volume / average >= volume)):
                entry = i
        elif entry is not None and close < line[i] * (1 - buffer):
            trades.append((entry, i))
            entry = None
    return trades + ([(entry, None)] if entry is not None else [])


def gains(candles, trades):
    return [(candles[len(candles) - 1 if b is None else b].close / candles[a].close - 1) * 100 - COST_PCT for a, b in trades]


def growth(returns):
    total = 1.0
    for r in returns:
        total *= 1 + r / 100
    return (total - 1) * 100


def load(name):
    candles = weekly(load_csv(str(bt.DATA_DIR / f"{name}.csv")))
    return candles, ema([c.close for c in candles], 50)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    name = (sys.argv[1] if len(sys.argv) > 1 else "PFC").upper()
    bt.download(name)
    candles, line = load(name)
    out = ["# Weekly EMA 50: buy when it turns green, sell when it turns red", "", __doc__.split("\n\n")[1], "",
           f"## {name}, {candles[55].timestamp:%b %Y} to {candles[-1].timestamp:%b %Y}", "",
           "| Buy week | Price | Sell week | Price | Result | Weeks |", "|---|---|---|---|---|---|"]
    trades = run(candles, line, *VERSIONS["Your rule: green buys, red sells"])
    for (a, b), gain in zip(trades, gains(candles, trades)):
        end = len(candles) - 1 if b is None else b
        out.append(f"| {candles[a].timestamp:%d %b %Y} | {candles[a].close:,.2f} | {'open' if b is None else format(candles[b].timestamp, '%d %b %Y')} | "
                   f"{candles[end].close:,.2f} | {gain:+.1f}% | {end - a} |")
    out += ["", "| Version | Trades | Winners | Total |", "|---|---|---|---|"]
    for label, rule in VERSIONS.items():
        g = gains(candles, run(candles, line, *rule))
        out.append(f"| {label} | {len(g)} | {sum(x > 0 for x in g)} | {growth(g):+.0f}% |")
    out.append(f"| Buy and hold | 1 | | {(candles[-1].close / candles[55].close - 1) * 100:+.0f}% |")

    fno = set(re.findall(r'"([A-Z0-9&-]+?)\d{2}[A-Z]{3}FUT"', NFO_CACHE.read_text(encoding="utf-8")))
    stocks = {p.stem: load(p.stem) for p in bt.DATA_DIR.glob("*.csv") if p.stem in fno}
    stocks = {n: d for n, d in stocks.items() if len(d[0]) >= 110}
    hold = {n: (c[-1].close / c[55].close - 1) * 100 for n, (c, _) in stocks.items()}
    out += ["", f"## All {len(stocks)} F&O stocks with 2 years of prices or more", "",
            "| Version | Trades | Winners | Average trade | Median trade | Average win | Average loss | Without the best 5% | Median stock total | Stocks beating buy and hold | Time invested |",
            "|---|---|---|---|---|---|---|---|---|---|---|"]
    for label, rule in VERSIONS.items():
        every, totals, held, weeks = [], {}, 0, 0
        for n, (c, e) in stocks.items():
            t = run(c, e, *rule)
            g = gains(c, t)
            every += g
            totals[n] = growth(g)
            held += sum((len(c) - 1 if b is None else b) - a for a, b in t)
            weeks += len(c) - 56
        wins, losses = [x for x in every if x > 0], [x for x in every if x <= 0]
        out.append(f"| {label} | {len(every)} | {len(wins) / len(every):.0%} | {st.mean(every):+.1f}% | {st.median(every):+.1f}% | {st.mean(wins):+.1f}% | "
                   f"{st.mean(losses):+.1f}% | {st.mean(sorted(every)[:int(len(every) * .95)]):+.1f}% | {st.median(totals.values()):+.0f}% | "
                   f"{sum(totals[n] > hold[n] for n in stocks)} of {len(stocks)} | {held / weeks:.0%} |")
    out += ["", f"Buy and hold, median stock: {st.median(hold.values()):+.0f}%. Today's F&O list is used, so stocks that fell out of F&O are missing: this flatters every row, buy and hold most."]
    falls = lambda values: min(v / max(values[:i + 1]) - 1 for i, v in enumerate(values)) * 100
    rule = VERSIONS["Your rule: green buys, red sells"]
    dd_rule, dd_hold = [], []
    for c, e in stocks.values():
        inside = set()
        for a, b in run(c, e, *rule):
            inside.update(range(a + 1, (len(c) - 1 if b is None else b) + 1))
        curve = [1.0]
        for i in range(56, len(c)):
            curve.append(curve[-1] * (c[i].close / c[i - 1].close if i in inside else 1))
        dd_rule.append(falls(curve))
        dd_hold.append(falls([x.close for x in c[55:]]))
    out.append(f"Biggest fall from a peak, median stock: {st.median(dd_rule):.0f}% with your rule (before costs), {st.median(dd_hold):.0f}% with buy and hold.")
    (bt.RESULTS_DIR / "weekly_ema50.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
