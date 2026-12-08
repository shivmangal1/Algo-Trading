"""Which BUY condition works best? Compares entry rules across the NIFTY 50 stocks and writes
results/entry_study_nifty50.md.

Each entry condition is applied to EVERY entry, re-entries included, so the comparison measures the
condition itself. Exits: a close below EMA50, or a close more than 1% below it. Costs: 0.2% per round trip.

    python backend/strategies/alpha/entry_study.py               # from 2022
    python backend/strategies/alpha/entry_study.py --from 2020
"""

from __future__ import annotations

import argparse
import statistics
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from strategies.alpha import backtest as bt  # noqa: E402

# NIFTY 50 constituents (Dec 2026, as best known); symbols Yahoo cannot find are skipped.
UNIVERSE = """ADANIENT ADANIPORTS APOLLOHOSP ASIANPAINT AXISBANK BAJAJ-AUTO BAJFINANCE BAJAJFINSV BEL BHARTIARTL
CIPLA COALINDIA DRREDDY EICHERMOT ETERNAL GRASIM HCLTECH HDFCBANK HDFCLIFE HEROMOTOCO HINDALCO HINDUNILVR ICICIBANK
INDUSINDBK INFY ITC JSWSTEEL KOTAKBANK LT M&M MARUTI NESTLEIND NTPC ONGC POWERGRID RELIANCE SBILIFE SBIN
SHRIRAMFIN SUNPHARMA TATACONSUM TATASTEEL TCS TECHM TITAN TRENT ULTRACEMCO WIPRO JIOFIN TMPV""".split()
COST = 0.2          # % per round trip (brokerage, STT, charges)
MIN_CANDLES = 400


def _no_vwap(r) -> bool:
    return [x for x in bt.alpha_red(r) if x != "VWAP"] == []


ENTRIES = {
    "Close above EMA50 (no ALPHA)": lambda r: bt.above_ema50(r),
    "ALPHA 11 green (RS 123 ignored)": lambda r: bt.alpha_green(r),
    "ALPHA 10 green (RS 123 + VWAP ignored)": _no_vwap,
    "Above EMA50 and EMA50 > EMA200": lambda r: bt.above_ema50(r) and bt._gt(r["ema50"], r["ema200"]),
    "Above EMA50, EMA50 > EMA200, RS 65 > 0": lambda r: bt.above_ema50(r) and bt._gt(r["ema50"], r["ema200"]) and bt._gt(r["rs65"], 0),
    "ALPHA 10 green and EMA50 > EMA200": lambda r: _no_vwap(r) and bt._gt(r["ema50"], r["ema200"]),
    "8-condition checklist": lambda r: not bt.rule8_missing(r),
    "ALPHA 10 green and RSI > 60 (no ADX)": lambda r: _no_vwap(r) and bt._gt(r["rsi"], 60),
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--from", dest="year", type=int, default=2022)
    args = parser.parse_args()

    bench = bt.download(bt.BENCHMARK)
    data, skipped = {}, []
    for name in UNIVERSE:
        try:
            candles = bt.download(name)
        except (SystemExit, Exception):
            skipped.append(name)
            continue
        if len(candles) > MIN_CANDLES:
            data[name] = bt.analyse(candles, bench)
        else:
            skipped.append(name)

    holds = [(r[-1]["close"] / r[bt.start_index(r, args.year)]["close"] - 1) * 100 for r in data.values()]
    last = max(r[-1]["timestamp"] for r in data.values())
    lines = [f"# Which buy condition works best? NIFTY 50 stocks, {args.year} – {last:%d %b %Y}", "",
             f"Generated {datetime.now():%d %b %Y %H:%M} by `entry_study.py`. {len(data)} stocks"
             + (f" (skipped: {', '.join(skipped)})" if skipped else "") + ". "
             f"Every entry, re-entries included, must meet the condition. Fills at the close; {COST}% cost per trade.", "",
             "| Buy condition | Exit | Trades | Win rate | **Avg per trade** | Median stock total | Avg stock total | Beat buy and hold | Worst trade | Time in market |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for label, cond in ENTRIES.items():
        for buffer in (0.0, 0.01):
            system = bt.System("x", label, lambda rows, k, c=cond: c(rows[k]), lambda rows, k, c=cond: c(rows[k]), exit_buffer=buffer)
            per_trade, totals, beat, in_market = [], [], 0, []
            for rows in data.values():
                start = bt.start_index(rows, args.year)
                trades = bt.run_system(rows, start, system)
                growth = 1.0
                for t in trades:
                    ret = bt.trade_return(rows, t) - COST
                    per_trade.append(ret)
                    growth *= 1 + ret / 100
                total = (growth - 1) * 100
                totals.append(total)
                beat += total > (rows[-1]["close"] / rows[start]["close"] - 1) * 100
                in_market.append(sum((t.exit if t.exit is not None else len(rows) - 1) - t.entry for t in trades) / (len(rows) - start))
            wins = sum(1 for x in per_trade if x > 0)
            lines.append(f"| {label} | {'1% below EMA50' if buffer else 'close below EMA50'} | {len(per_trade)} | "
                         f"{wins / len(per_trade) * 100:.0f}% | **{statistics.mean(per_trade):+.2f}%** | {statistics.median(totals):+.1f}% | "
                         f"{statistics.mean(totals):+.1f}% | {beat}/{len(data)} | {min(per_trade):+.1f}% | {statistics.mean(in_market) * 100:.0f}% |")
    lines += ["", f"Buy and hold over the same period: median {statistics.median(holds):+.1f}%, average {statistics.mean(holds):+.1f}%.", ""]
    out = bt.RESULTS_DIR / "entry_study_nifty50.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
