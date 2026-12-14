"""Gann Buying backtest: the paper bot's rules on a year of 5-minute NIFTY candles, and on F&O stocks.

NIFTY: data/zerodha/NIFTY_SPOT_minute.csv (1-minute candles, Dec 2025 – Dec 2026) grouped into 5-minute candles.
Stocks: Yahoo Finance 5-minute candles, the most it serves (about 60 days); there is no stock minute history here.

The rules are paper_bot.replay(): entry at the 5-minute close that completes the setup, target = next GANN level
(touched by a candle's high/low), stop-loss = a 5-minute close back across the entry level, square-off 3:10 candle.
Results are in index/stock POINTS (and % for stocks). No intraday option prices exist for the past, so the option
P&L is only estimated: points x 0.5 (ATM delta) x 65 (lot) minus OPTION_COST_POINTS x 65 per trade for the
bid-ask spread, slippage and the day's time decay. Treat that rupee line as a rough guide.

Run (from backend):
    python -m strategies.gann_buying.backtest                 # NIFTY, the rules and the variants
    python -m strategies.gann_buying.backtest --stocks        # also F&O stocks on Yahoo's 60 days
    python -m strategies.gann_buying.backtest --trades        # also list every NIFTY trade
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import defaultdict
from datetime import datetime, time as dt_time, timedelta, timezone
from pathlib import Path
from typing import Any, Sequence

BACKEND_DIR = Path(__file__).resolve().parents[2]
ROOT_DIR = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from indicator.alpha import Candle  # noqa: E402
from strategies.gann_buying.paper_bot import replay, summarize  # noqa: E402

NIFTY_MINUTES = ROOT_DIR / "data" / "zerodha" / "NIFTY_SPOT_minute.csv"
OUT_DIR = ROOT_DIR / "backtest_results" / "gann_buying"
IST = timezone(timedelta(hours=5, minutes=30))
LOT = 65
DELTA = 0.5
OPTION_COST_POINTS = 3.0          # per trade, in option points: spread + slippage + intraday decay (estimate)
STOCKS = ["RELIANCE", "HDFCBANK", "ICICIBANK", "INFY", "TCS", "SBIN", "AXISBANK", "KOTAKBANK", "LT", "BHARTIARTL",
          "ITC", "HINDUNILVR", "BAJFINANCE", "MARUTI", "SUNPHARMA", "TATAMOTORS", "TITAN", "ULTRACEMCO", "M&M", "NTPC"]

VARIANTS = [
    ("Rules (GANN regain + 4 boxes)", {}),
    ("+ close in top third", {"filters": ("top_third",)}),
    ("+ range 1.5x average", {"filters": ("range",)}),
    ("+ 9:30 – 2:30 pm only", {"filters": ("timing",)}),
    ("+ beyond opening range", {"filters": ("opening_range",)}),
    ("+ top third + range", {"filters": ("top_third", "range")}),
    ("+ all four checklist filters", {"filters": ("top_third", "range", "timing", "opening_range")}),
    ("Rules, a wick through the level counts", {"touch": True}),
    ("Rules, entry in the half near the level", {"near_half": True}),
    ("Wick counts + near half", {"touch": True, "near_half": True}),
    ("GANN regain only (no boxes)", {"boxes": False}),
    ("Rules, one trade per level a day", {"one_per_level": True}),
    ("Rules, entries from 9:30", {"entry_start": dt_time(9, 30)}),
    ("Rules, 1 trade a day", {"max_trades": 1}),
    ("Rules, stop 10 pts beyond level", {"stop_buffer": 10.0}),
    ("Rules, stop 20 pts beyond level", {"stop_buffer": 20.0}),
    ("Rules, target halfway (~160 pts)", {"target_frac": 0.5}),
    ("Rules, target 3/4 of the way", {"target_frac": 0.75}),
    ("Stop +20, target halfway", {"stop_buffer": 20.0, "target_frac": 0.5}),
]


def five_minute(path: Path = NIFTY_MINUTES) -> list[Candle]:
    """1-minute candles grouped into 5-minute candles (9:15, 9:20, ...), IST without tzinfo like the live bot."""
    groups: dict[datetime, list[float]] = {}
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            stamp = datetime.strptime(row["timestamp"][:19], "%Y-%m-%dT%H:%M:%S")
            start = stamp.replace(minute=stamp.minute - stamp.minute % 5, second=0)
            o, h, l, c = (float(row[k]) for k in ("open", "high", "low", "close"))
            if start not in groups:
                groups[start] = [o, h, l, c]
            else:
                g = groups[start]
                g[1], g[2], g[3] = max(g[1], h), min(g[2], l), c
    return [Candle(start, *values, 0.0) for start, values in sorted(groups.items())]


def yahoo_five_minute(symbol: str) -> list[Candle]:
    """Yahoo's 5-minute candles for an NSE stock (about 60 days), completed candles only."""
    import requests

    response = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}.NS",
                            params={"range": "60d", "interval": "5m"}, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
    response.raise_for_status()
    result = response.json()["chart"]["result"][0]
    quote = result["indicators"]["quote"][0]
    out = []
    now = datetime.now(IST).replace(tzinfo=None)
    for i, stamp in enumerate(result.get("timestamp") or []):
        start = datetime.fromtimestamp(stamp, IST).replace(tzinfo=None)
        values = [quote[k][i] for k in ("open", "high", "low", "close")]
        if None in values or start.minute % 5 or start + timedelta(minutes=5) > now:
            continue
        out.append(Candle(start, *[float(v) for v in values], 0.0))
    return out


def rupees(stats: dict[str, Any]) -> float:
    """Rough option P&L for 1 ATM lot: points x delta x lot, minus the per-trade cost estimate."""
    return stats["total"] * DELTA * LOT - stats["trades"] * OPTION_COST_POINTS * LOT


def line(name: str, s: dict[str, Any]) -> str:
    if not s["trades"]:
        return f"  {name:36} no trades"
    pf = f"{s['profit_factor']:.2f}" if s["profit_factor"] else "—"
    return (f"  {name:36} {s['trades']:4}  {s['win_rate']:5.1f}%  {s['total']:+9,.0f}  {s['avg']:+7.1f}  "
            f"{s['avg_win']:+7.1f} / {s['avg_loss']:+6.1f}  {pf:>5}  {s['max_drawdown']:+8,.0f}  {s['losing_streak']:3}  "
            f"₹{rupees(s):+10,.0f}")


HEADER = (f"  {'':36} {'trd':>4}  {'win%':>6}  {'pts':>9}  {'avg':>7}  {'avg win / loss':>16}  {'PF':>5}  "
          f"{'max DD':>8}  {'L-run':>3}  {'≈ option ₹ (1 lot)':>12}")


def nifty(show_trades: bool) -> list[dict[str, Any]]:
    candles = five_minute()
    days = len({c.timestamp.date() for c in candles})
    print(f"NIFTY: {len(candles):,} five-minute candles, {days} sessions, "
          f"{candles[0].timestamp:%d %b %Y} – {candles[-1].timestamp:%d %b %Y}\n")
    print(HEADER)
    results = {}
    for name, options in VARIANTS:
        trades = replay(candles, **options)
        results[name] = trades
        print(line(name, summarize(trades)))
    base = results[VARIANTS[0][0]]
    stats = summarize(base)
    print(f"\n  Exits (rules): " + ", ".join(f"{r.lower()} {n} trades {p:+,.0f} pts" for r, (n, p) in stats["by_reason"].items()))
    for side in ("LONG", "SHORT"):
        s = summarize([t for t in base if t["side"] == side])
        print(f"  {side:5}: {s['trades']} trades, {s.get('win_rate', 0):.0f}% winners, {s.get('total', 0):+,.0f} pts")
    months: dict[str, list[float]] = defaultdict(list)
    for t in base:
        months[f"{t['time']:%Y-%m}"].append(t["points"])
    print("\n  Month by month (rules):")
    for month, points in sorted(months.items()):
        print(f"    {month}  {len(points):3} trades  {sum(points):+8,.0f} pts  {'█' * max(0, int(sum(points) / 50))}"
              f"{'░' * max(0, int(-sum(points) / 50))}")
    if show_trades:
        print("\n  Every trade (rules):")
        for t in base:
            print(f"    {t['time']:%d %b %Y %H:%M}  {t['side']:5} GANN {t['level']:>7,.0f}  entry {t['entry']:>9,.2f}  "
                  f"-> {t['exit_time']:%H:%M} {t['reason']:10} {t['exit']:>9,.2f}  {t['points']:+8.2f}")
    save(base, OUT_DIR / "nifty_trades.csv")
    return base


def stocks() -> None:
    print(f"\nSTOCKS: {len(STOCKS)} F&O stocks, Yahoo 5-minute candles (about 60 days). Results in % of the entry price.\n")
    total: list[dict[str, Any]] = []
    for symbol in STOCKS:
        try:
            candles = yahoo_five_minute(symbol)
        except Exception as exc:  # one bad symbol must not stop the run
            print(f"  {symbol:12} no data ({type(exc).__name__})")
            continue
        trades = replay(candles)
        for t in trades:
            t["symbol"], t["pct"] = symbol, t["points"] / t["entry"] * 100
        total.extend(trades)
        s = summarize([{**t, "points": t["pct"]} for t in trades])
        if s["trades"]:
            print(f"  {symbol:12} {s['trades']:3} trades  {s['win_rate']:5.1f}% win  total {s['total']:+6.2f}%  "
                  f"avg {s['avg']:+.2f}%  (price {candles[-1].close:,.0f}, GANN gap there ≈ "
                  f"{2 * candles[-1].close ** 0.5:,.0f} pts = {2 / candles[-1].close ** 0.5 * 100:.1f}%)")
        else:
            print(f"  {symbol:12}   0 trades  (price {candles[-1].close:,.0f}, GANN gap ≈ {2 / candles[-1].close ** 0.5 * 100:.1f}%)")
    s = summarize([{**t, "points": t["pct"]} for t in total])
    if s["trades"]:
        print(f"\n  All stocks: {s['trades']} trades, {s['win_rate']:.1f}% winners, total {s['total']:+.2f}% "
              f"(sum of per-trade %), average {s['avg']:+.3f}% a trade, profit factor "
              f"{s['profit_factor']:.2f}" if s["profit_factor"] else "")
    save(total, OUT_DIR / "stock_trades.csv")


def save(trades: Sequence[dict[str, Any]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not trades:
        return
    fields = list(trades[0])
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(trades)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--stocks", action="store_true", help="also test F&O stocks on Yahoo's 60 days")
    parser.add_argument("--trades", action="store_true", help="list every NIFTY trade")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    nifty(args.trades)
    if args.stocks:
        stocks()
    return 0


if __name__ == "__main__":
    sys.exit(main())
