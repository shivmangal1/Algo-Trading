"""ALPHA + EMA50 swing system: backtests, result reports and per-date condition checks.

The rules (README.md in this folder):
  Entry     all ALPHA boxes green except RS 123 (EMA200 also ignored while a new listing has no EMA200 yet)
  Exit      a daily close below EMA50
  Re-entry  a daily close back above EMA50

Every run tests that system and the variants compared so far, writes results/<STOCK>.md, and rebuilds
results/summary.md for every stock tested. Prices are Yahoo Finance daily candles (NSE), cached in data/.

Usage (from the project root):

    python backend/strategies/alpha/backtest.py                      # re-run every stock tested so far
    python backend/strategies/alpha/backtest.py ICICIBANK SBIN       # test new or existing stocks (from 2022)
    python backend/strategies/alpha/backtest.py PAYTM --from 2025    # choose the start year
    python backend/strategies/alpha/backtest.py HCLTECH --date 2026-10-13 --date 2026-07-20
                                                                     # every condition on those dates
    python backend/strategies/alpha/backtest.py --refresh            # download fresh prices first

Fills are at the daily close; brokerage and taxes are not included.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time as clock
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Sequence

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from indicator.alpha import Candle, compute_alpha, load_csv  # noqa: E402

HERE = Path(__file__).resolve().parent
DATA_DIR = HERE / "data"
RESULTS_DIR = HERE / "results"
SUMMARY_JSON = RESULTS_DIR / "summary.json"
BENCHMARK = "^NSEI"                   # NIFTY 50, the benchmark ALPHA's RS boxes use
DEFAULT_FROM = 2022
CACHE_HOURS = 20                      # re-download prices older than this
SIGNAL_WINDOW = 40                    # candles to look ahead for signals and the size of a move

# Stocks tested when the folder was created, and the year each test starts.
WATCHLIST = {"FORCEMOT": 2022, "HCLTECH": 2022, "ETERNAL": 2022, "TVSMOTOR": 2022,
             "ICICIBANK": 2022, "PAYTM": 2025, "ATHERENERG": 2025}

Row = dict[str, Any]


# =====================================================================
# Prices
# =====================================================================
def yahoo_symbol(name: str) -> str:
    return name if name.startswith("^") or "." in name else f"{name}.NS"


def download(name: str, refresh: bool = False) -> list[Candle]:
    """Daily candles for an NSE symbol (or ^NSEI), from the cache unless it is stale or refresh is set."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = DATA_DIR / f"{name.replace('^', '').upper()}.csv"
    stale = not path.exists() or (clock.time() - path.stat().st_mtime) > CACHE_HOURS * 3600
    if refresh or stale:
        import requests

        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{yahoo_symbol(name)}"
        response = requests.get(url, params={"range": "10y", "interval": "1d"},
                                headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
        response.raise_for_status()
        result = (response.json().get("chart", {}).get("result") or [None])[0]
        if not result or not result.get("timestamp"):
            raise SystemExit(f"No price data for {name} ({yahoo_symbol(name)})")
        quote = result["indicators"]["quote"][0]
        ist = timezone(timedelta(hours=5, minutes=30))
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["date", "open", "high", "low", "close", "volume"])
            for i, stamp in enumerate(result["timestamp"]):
                values = [quote[k][i] for k in ("open", "high", "low", "close")]
                if None in values:
                    continue
                day = datetime.fromtimestamp(stamp, ist).date().isoformat()
                writer.writerow([day, *(round(v, 4) for v in values), quote["volume"][i] or 0])
    return load_csv(str(path))


def analyse(candles: Sequence[Candle], benchmark: Sequence[Candle]) -> list[Row]:
    """ALPHA for every candle, plus RS 51 (used by the 8-condition checklist)."""
    rows = compute_alpha(candles, [(c.timestamp, c.close) for c in benchmark])
    for i, row in enumerate(rows):
        then = rows[i - 51] if i >= 51 else None
        ok = then and row["benchmark"] and then["benchmark"] and then["close"]
        row["rs51"] = ((row["close"] / then["close"]) / (row["benchmark"] / then["benchmark"]) - 1) * 100 if ok else None
    return rows


# =====================================================================
# Conditions
# =====================================================================
def _gt(a: float | None, b: float | None) -> bool:
    return a is not None and b is not None and a > b


def _ge(a: float | None, b: float | None) -> bool:
    return a is not None and b is not None and a >= b


def _fmt(value: float | None, pattern: str = "{:.2f}") -> str:
    return "n/a" if value is None else pattern.format(value)


@dataclass(frozen=True)
class Condition:
    name: str
    test: Callable[[Row], bool]
    show: Callable[[Row], str]


# The 12 boxes of the ALPHA table, green when test() is true.
BOXES = (
    Condition("MACD Hist", lambda r: _ge(r["macd_hist"], 0), lambda r: _fmt(r["macd_hist"])),
    Condition("RSI (14) > 50", lambda r: _gt(r["rsi"], 50), lambda r: _fmt(r["rsi"], "{:.1f}")),
    Condition("ADX: DI+ > DI-", lambda r: _gt(r["di_plus"], r["di_minus"]),
              lambda r: f"DI+ {_fmt(r['di_plus'], '{:.1f}')} / DI- {_fmt(r['di_minus'], '{:.1f}')} (ADX {_fmt(r['adx'], '{:.0f}')})"),
    Condition("RS 123", lambda r: _gt(r["rs123"], 0), lambda r: _fmt(r["rs123"], "{:+.2f}%")),
    Condition("RS 65", lambda r: _gt(r["rs65"], 0), lambda r: _fmt(r["rs65"], "{:+.2f}%")),
    Condition("RS 21", lambda r: _gt(r["rs21"], 0), lambda r: _fmt(r["rs21"], "{:+.2f}%")),
    *(Condition(f"EMA{n}", (lambda n: lambda r: _ge(r[f"pct{n}"], 0))(n),
                (lambda n: lambda r: f"{_fmt(r[f'ema{n}'], '{:,.2f}')} ({_fmt(r[f'pct{n}'], '{:+.2f}%')})")(n))
      for n in (9, 21, 50, 100, 200)),
    Condition("VWAP", lambda r: _ge(r["vwap_pct"], 0), lambda r: _fmt(r["vwap_pct"], "{:+.2f}%")),
)

# The user's original 8-condition checklist.
RULE8 = (
    Condition("RS 21 > 0", lambda r: _gt(r["rs21"], 0), lambda r: _fmt(r["rs21"], "{:+.2f}%")),
    Condition("RS 51 > 0", lambda r: _gt(r["rs51"], 0), lambda r: _fmt(r["rs51"], "{:+.2f}%")),
    *(Condition(f"Close > EMA{n}", (lambda n: lambda r: _gt(r["close"], r[f"ema{n}"]))(n),
                (lambda n: lambda r: _fmt(r[f"ema{n}"], "{:,.2f}"))(n)) for n in (10, 20, 50)),
    Condition("MACD > 0", lambda r: _gt(r["macd"], 0), lambda r: _fmt(r["macd"])),
    Condition("ADX > 25", lambda r: _gt(r["adx"], 25), lambda r: _fmt(r["adx"], "{:.1f}")),
    Condition("RSI > 60", lambda r: _gt(r["rsi"], 60), lambda r: _fmt(r["rsi"], "{:.1f}")),
)


def alpha_red(row: Row, skip_missing_ema200: bool = True) -> list[str]:
    """ALPHA boxes that are red, RS 123 ignored (and EMA200 while it does not exist yet)."""
    red = []
    for box in BOXES:
        if box.name == "RS 123" or (skip_missing_ema200 and box.name == "EMA200" and row["ema200"] is None):
            continue
        if not box.test(row):
            red.append(box.name)
    return red


def alpha_green(row: Row, skip_missing_ema200: bool = True) -> bool:
    return not alpha_red(row, skip_missing_ema200)


def rule8_missing(row: Row) -> list[str]:
    return [c.name for c in RULE8 if not c.test(row)]


def above_ema50(row: Row) -> bool:
    return _gt(row["close"], row["ema50"])


EXIT_BUFFER = 0.01                    # ALPHA green exits on a close more than 1% below EMA50


def buy_signal(row: Row) -> bool:
    """The "ALPHA green" strategy's BUY, for every entry and re-entry: every ALPHA box green except RS 123 and
    VWAP (EMA200 too while a new listing has none), RSI above 60, and the close above EMA50."""
    return not [x for x in alpha_red(row) if x != "VWAP"] and _gt(row["rsi"], 60) and above_ema50(row)


def exit_signal(row: Row) -> bool:
    """The "ALPHA green" strategy's SELL: a close more than 1% below EMA50."""
    return row["ema50"] is not None and row["close"] < row["ema50"] * (1 - EXIT_BUFFER)


def closes_above(rows: Sequence[Row], k: int, n: int) -> bool:
    """The last n closes are above EMA50 and the one before them was not: a fresh n-close cross."""
    if k - n < 0:
        return False
    return all(above_ema50(rows[j]) for j in range(k - n + 1, k + 1)) and not above_ema50(rows[k - n])


# =====================================================================
# Systems and the backtest engine
# =====================================================================
@dataclass(frozen=True)
class System:
    key: str
    name: str
    entry: Callable[[Sequence[Row], int], bool]       # first entry
    reentry: Callable[[Sequence[Row], int], bool]     # entries after an exit
    exit_buffer: float = 0.0                          # exit on a close below EMA50 x (1 - buffer)
    entry_label: str = "ALPHA green"
    reentry_label: str = "close back above EMA50"


SYSTEMS = (
    System("green", "ALPHA green (official): buy on ALPHA green + RSI > 60 every time, exit 1% below EMA50",
           lambda rows, k: buy_signal(rows[k]), lambda rows, k: buy_signal(rows[k]), exit_buffer=EXIT_BUFFER,
           entry_label="ALPHA green + RSI > 60", reentry_label="ALPHA green + RSI > 60 again"),
    System("system", "Your system: ALPHA entry, exit below EMA50, re-enter 1 close above",
           lambda rows, k: alpha_green(rows[k]), lambda rows, k: closes_above(rows, k, 1)),
    System("B", "B: re-enter only when ALPHA is green again",
           lambda rows, k: alpha_green(rows[k]), lambda rows, k: alpha_green(rows[k]), reentry_label="ALPHA green again"),
    System("C", "C: your 8-condition checklist for entry and re-entry",
           lambda rows, k: not rule8_missing(rows[k]), lambda rows, k: not rule8_missing(rows[k]),
           entry_label="8 conditions met", reentry_label="8 conditions met"),
    System("E", "E: re-enter after 2 closes above EMA50",
           lambda rows, k: alpha_green(rows[k]), lambda rows, k: closes_above(rows, k, 2), reentry_label="2 closes above EMA50"),
    System("F", "F: exit only on a close more than 1% below EMA50",
           lambda rows, k: alpha_green(rows[k]), lambda rows, k: closes_above(rows, k, 1), exit_buffer=0.01),
    System("G", "G: E + F (2 closes to re-enter, 1% exit buffer)",
           lambda rows, k: alpha_green(rows[k]), lambda rows, k: closes_above(rows, k, 2), exit_buffer=0.01,
           reentry_label="2 closes above EMA50"),
)


@dataclass
class Trade:
    entry: int
    entry_reason: str
    exit: int | None = None            # None while the trade is still open


@dataclass
class Stats:
    trades: int
    wins: int
    total_pct: float
    best_pct: float
    worst_pct: float
    days_in_market: int
    days: int


def run_system(rows: Sequence[Row], start: int, system: System) -> list[Trade]:
    """Long only. Buy at the close when entry (or re-entry after an exit) is true and the close is above EMA50."""
    trades: list[Trade] = []
    position: Trade | None = None
    exited = False
    for k in range(start, len(rows)):
        row = rows[k]
        if row["ema50"] is None:
            continue
        if position is None:
            wanted = system.reentry(rows, k) if exited else system.entry(rows, k)
            if wanted and above_ema50(row):
                position = Trade(k, system.reentry_label if exited else system.entry_label)
        elif row["close"] < row["ema50"] * (1 - system.exit_buffer):
            position.exit = k
            trades.append(position)
            position, exited = None, True
    if position is not None:
        trades.append(position)
    return trades


def trade_return(rows: Sequence[Row], trade: Trade) -> float:
    exit_row = rows[trade.exit] if trade.exit is not None else rows[-1]
    return (exit_row["close"] / rows[trade.entry]["close"] - 1) * 100


def stats(rows: Sequence[Row], start: int, trades: Sequence[Trade]) -> Stats:
    returns = [trade_return(rows, t) for t in trades]
    growth = 1.0
    for ret in returns:
        growth *= 1 + ret / 100
    held = sum((t.exit if t.exit is not None else len(rows) - 1) - t.entry for t in trades)
    return Stats(len(trades), sum(1 for r in returns if r > 0), (growth - 1) * 100,
                 max(returns, default=0.0), min(returns, default=0.0), held, len(rows) - start)


# =====================================================================
# Reports
# =====================================================================
def start_index(rows: Sequence[Row], year: int) -> int:
    return next((i for i, r in enumerate(rows) if r["timestamp"].year >= year), len(rows))


def _d(row: Row) -> str:
    return row["timestamp"].strftime("%d %b %Y")


def _p(value: float) -> str:
    return f"{value:,.2f}"


def condition_table(rows: Sequence[Row], dates: Sequence[date]) -> list[str]:
    """Markdown table of every ALPHA box and every checklist condition on the given dates."""
    picked = [r for r in rows if r["timestamp"].date() in set(dates)]
    if not picked:
        return ["(no candles on those dates)"]
    head = "| Condition | " + " | ".join(f"{_d(r)} (close {_p(r['close'])})" for r in picked) + " |"
    lines = [head, "|---|" + "---|" * len(picked)]
    lines.append("| **ALPHA boxes** |" + " |" * len(picked))
    for box in BOXES:
        cells = []
        for r in picked:
            ignored = box.name == "RS 123" or (box.name == "EMA200" and r["ema200"] is None)
            mark = "➖" if ignored else ("✅" if box.test(r) else "❌")
            cells.append(f"{mark} {box.show(r)}{' (ignored)' if ignored else ''}")
        lines.append(f"| {box.name} | " + " | ".join(cells) + " |")
    lines.append("| **ALPHA without RS 123** | " + " | ".join(
        "**ALL GREEN**" if alpha_green(r) else f"red: {', '.join(alpha_red(r))}" for r in picked) + " |")
    lines.append("| **8-condition checklist** |" + " |" * len(picked))
    for cond in RULE8:
        lines.append(f"| {cond.name} | " + " | ".join(f"{'✅' if cond.test(r) else '❌'} {cond.show(r)}" for r in picked) + " |")
    lines.append("| **Checklist** | " + " | ".join(f"{len(RULE8) - len(rule8_missing(r))}/{len(RULE8)}" for r in picked) + " |")
    return lines


def crossovers(rows: Sequence[Row], start: int) -> list[str]:
    """Every close above EMA50 after a close below it, with when ALPHA and the checklist confirmed."""
    lines = ["| Crossed above EMA50 | Close | ALPHA red that day (RS 123 ignored) | ALPHA all green | 8-condition checklist | "
             f"High in next {SIGNAL_WINDOW} days | Low in next {SIGNAL_WINDOW} days |",
             "|---|---|---|---|---|---|---|"]
    for k in range(max(start, 1), len(rows)):
        if not closes_above(rows, k, 1):
            continue
        window = rows[k: k + SIGNAL_WINDOW]

        def first(test: Callable[[Row], bool]) -> str:
            hit = next((r for r in window if test(r)), None)
            return f"{_d(hit)} at {_p(hit['close'])}" if hit else "—"

        top, low, close = max(window, key=lambda r: r["high"]), min(window, key=lambda r: r["low"]), rows[k]["close"]
        lines.append(f"| {_d(rows[k])} | {_p(close)} | {', '.join(alpha_red(rows[k])) or 'none (all green)'} | "
                     f"{first(alpha_green)} | {first(lambda r: not rule8_missing(r))} | "
                     f"{_p(top['high'])} ({(top['high'] / close - 1) * 100:+.1f}%, {_d(top)}) | {(low['low'] / close - 1) * 100:+.1f}% |")
    return lines


def trade_table(rows: Sequence[Row], trades: Sequence[Trade]) -> list[str]:
    lines = ["| # | Buy | Price | Why | Sell | Price | Return | Days |", "|---|---|---|---|---|---|---|---|"]
    for n, t in enumerate(trades, 1):
        buy = rows[t.entry]
        sell = rows[t.exit] if t.exit is not None else None
        days = (t.exit if t.exit is not None else len(rows) - 1) - t.entry
        sold = f"{_d(sell)} | {_p(sell['close'])}" if sell else f"**open** ({_d(rows[-1])}) | {_p(rows[-1]['close'])}"
        ret = trade_return(rows, t)
        lines.append(f"| {n} | {_d(buy)} | {_p(buy['close'])} | {t.entry_reason} | {sold} | "
                     f"{'**' if abs(ret) >= 10 else ''}{ret:+.1f}%{'**' if abs(ret) >= 10 else ''} | {days} |")
    return lines


def stock_report(name: str, rows: Sequence[Row], year: int) -> tuple[str, dict[str, Any]]:
    start = start_index(rows, year)
    first, last = rows[start], rows[-1]
    hold = (last["close"] / first["close"] - 1) * 100
    results = {s.key: (s, run_system(rows, start, s)) for s in SYSTEMS}
    system, trades = results["system"]
    open_trade = trades[-1] if trades and trades[-1].exit is None else None

    out = [f"# {name}: ALPHA + EMA50 swing backtest", "",
           f"Generated {datetime.now():%d %b %Y %H:%M} by `backtest.py`. Daily candles from Yahoo Finance "
           f"({yahoo_symbol(name)}, benchmark NIFTY 50). Test period **{_d(first)} – {_d(last)}**. "
           "Fills at the close; no brokerage or taxes.", "",
           "## Current status", ""]
    if open_trade:
        buy = rows[open_trade.entry]
        out.append(f"- **Holding** since {_d(buy)} at {_p(buy['close'])}: {trade_return(rows, open_trade):+.1f}% at {_p(last['close'])}.")
    else:
        out.append(f"- **Not holding.** Last close {_p(last['close'])}.")
    out.append(f"- EMA50 (exit level): {_p(last['ema50'])}; the close is {(last['close'] / last['ema50'] - 1) * 100:+.2f}% from it.")
    out.append(f"- ALPHA (RS 123 ignored): {'**all green**' if alpha_green(last) else 'red: ' + ', '.join(alpha_red(last))}. "
               f"Checklist: {len(RULE8) - len(rule8_missing(last))}/8.")
    out += ["", *condition_table(rows, [last["timestamp"].date()]), "",
            "## Results", "",
            "| Version | Trades | Winners | Total | Best | Worst | Days in market |", "|---|---|---|---|---|---|---|"]
    summary: dict[str, Any] = {"from": year, "first": _d(first), "last": _d(last), "close": last["close"],
                               "buy_hold": hold, "systems": {}, "holding_since": _d(rows[open_trade.entry]) if open_trade else None,
                               "open_return": trade_return(rows, open_trade) if open_trade else None,
                               "ema50": last["ema50"], "alpha_green": alpha_green(last)}
    for key, (s, t) in results.items():
        st = stats(rows, start, t)
        summary["systems"][key] = st.__dict__
        out.append(f"| {s.name} | {st.trades} | {st.wins} | **{st.total_pct:+.1f}%** | {st.best_pct:+.1f}% | {st.worst_pct:+.1f}% | {st.days_in_market} of {st.days} |")
    out.append(f"| Buy and hold | — | — | **{hold:+.1f}%** | — | — | {len(rows) - start} of {len(rows) - start} |")
    out += ["", "## Trades: your system", "", *trade_table(rows, trades), "",
            "## EMA50 crossovers and when each signal confirmed", "", *crossovers(rows, start), ""]
    for key in ("green", "B", "C", "E", "F", "G"):
        s, t = results[key]
        out += [f"<details><summary>Trades: {s.name}</summary>", "", *trade_table(rows, t), "", "</details>", ""]
    return "\n".join(out), summary


def write_summary(all_results: dict[str, dict[str, Any]]) -> None:
    keys = [s.key for s in SYSTEMS]
    names = {s.key: s.name.split(":")[0] for s in SYSTEMS}
    lines = ["# ALPHA + EMA50 swing system: results for every stock tested", "",
             f"Updated {datetime.now():%d %b %Y %H:%M}. Rules in [../README.md](../README.md); one report per stock in this folder. "
             "Totals compound each trade's return; fills at the close; no brokerage or taxes.", "",
             "| Stock | From | " + " | ".join(names[k] for k in keys) + " | Buy and hold | Trades (your system) | Worst trade | Status |",
             "|---|---|" + "---|" * (len(keys) + 4)]
    for name in sorted(all_results):
        r = all_results[name]
        sys_stats = r["systems"]["system"]
        status = (f"holding since {r['holding_since']} ({r['open_return']:+.1f}%)" if r["holding_since"]
                  else "not holding")
        lines.append(f"| [{name}]({name}.md) | {r['first']} | "
                     + " | ".join(f"{r['systems'][k]['total_pct']:+.1f}%" for k in keys)
                     + f" | {r['buy_hold']:+.1f}% | {sys_stats['trades']} ({sys_stats['wins']} won) | "
                       f"{sys_stats['worst_pct']:+.1f}% | {status} |")
    lines += ["", "Versions: " + "; ".join(s.name for s in SYSTEMS) + "."]
    (RESULTS_DIR / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


# =====================================================================
# Command line
# =====================================================================
def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Backtest the ALPHA + EMA50 swing system and write result reports.")
    parser.add_argument("stocks", nargs="*", help="NSE symbols, e.g. ICICIBANK SBIN (default: every stock tested so far)")
    parser.add_argument("--from", dest="year", type=int, help=f"First year to test (default {DEFAULT_FROM}, or the stock's earlier setting)")
    parser.add_argument("--date", action="append", default=[], help="Print every condition on this date (YYYY-MM-DD); repeatable")
    parser.add_argument("--refresh", action="store_true", help="Download fresh prices even if the cache is recent")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    saved: dict[str, Any] = json.loads(SUMMARY_JSON.read_text(encoding="utf-8")) if SUMMARY_JSON.exists() else {}
    years = {**WATCHLIST, **{k: v["from"] for k, v in saved.items()}}
    stocks = [s.upper() for s in args.stocks] or sorted(years)
    benchmark = download(BENCHMARK, args.refresh)

    for name in stocks:
        year = args.year or years.get(name, DEFAULT_FROM)
        rows = analyse(download(name, args.refresh), benchmark)
        if args.date:
            print(f"\n{name}\n" + "\n".join(condition_table(rows, [date.fromisoformat(d) for d in args.date])))
            continue
        report, summary = stock_report(name, rows, year)
        (RESULTS_DIR / f"{name}.md").write_text(report + "\n", encoding="utf-8")
        saved[name] = summary
        s = summary["systems"]["system"]
        print(f"{name:<12} from {summary['first']}: your system {s['total_pct']:+8.1f}% ({s['trades']} trades, {s['wins']} won)"
              f"  buy & hold {summary['buy_hold']:+8.1f}%  -> results/{name}.md")

    if not args.date:
        SUMMARY_JSON.write_text(json.dumps(saved, indent=1), encoding="utf-8")
        write_summary(saved)
        print(f"Summary of {len(saved)} stocks -> results/summary.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
