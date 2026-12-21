"""Does the Option investment page say where NIFTY goes next? A test on the days saved by option_history.py.

    cd backend && ../venv/Scripts/python.exe option_investment_backtest.py 100      the last 100 days (no number: all)

FIXED ON 22 DEC 2026, BEFORE ANY RESULT WAS SEEN
    Reading   the page's 11:15 figures for the nearest expiry: nothing later than 11:15 is used.
    Rule      BEARISH: short buildup and call sellers in profit. BULLISH: long buildup and put sellers in profit.
              Anything else: no trade.
    Result    points of the monthly future from 11:15 to the day's last candle, in the rule's direction.
    Compare   "today's direction continues": sell if the future is below yesterday's close at 11:15, buy if above;
              on the rule's own days, and on every day.
    Costs     COST_POINTS a trade, both sides together.
    Headline  the last 100 trading days; the older days are a second, separate check.
Everything under "LOOKED AT AFTERWARDS" is only description: with several looks, one will seem good by luck.
"""

from __future__ import annotations

import math
import random
import sys
from concurrent.futures import ProcessPoolExecutor
from statistics import mean, stdev
from typing import Any, Callable

import option_history as history
import option_investment as oi

READ_AT = "11:15"
# One lot in and out at about 25,500: STT 0.05% of the sale, exchange, stamp, brokerage and GST, and 2 points of slippage.
COST_POINTS = 18.0
Row = dict[str, Any]


def week(expiry: str) -> list[Row]:
    """One row for each day of an expiry's last week: the 11:15 reading and what the future did afterwards."""
    month = oi.future_expiry(expiry)
    future, options, rows = history.future(month), history.options(expiry), []
    for day in history.last_week(expiry, future):
        wanted = set(history.strikes_on(day, month, future))
        result = oi.summarize(day, {key: bars for key, bars in options.items() if key[0] in wanted}, future, [])
        now = next((s for s in result["snapshots"] if s["time"] == READ_AT), None)
        if not now or not now["future"] or now["buildup"] is None or not result["complete"]:
            rows.append({"day": day, "left_out": True})
            continue
        close = [b for b in future if b["day"] == day and b["time"] <= oi.LAST_BAR][-1]["close"]
        rows.append({"day": day, "move": close - now["future"]["price"], "sofar": now["future"]["change"],
                     "buildup": now["buildup"], "call": now["call"]["profit"], "put": now["put"]["profit"],
                     "pcr": now["pcrCurr"], "shifts": (now["put"]["shift"] or 0) + (now["call"]["shift"] or 0)})
    return rows


def rule(row: Row) -> int:
    if row["buildup"] == "Short buildup" and row["call"] > 0:
        return -1
    if row["buildup"] == "Long buildup" and row["put"] > 0:
        return 1
    return 0


def sign(value: float) -> int:
    return (value > 0) - (value < 0)


def trend(row: Row) -> int:
    return sign(row["sofar"])


def line(name: str, rows: list[Row], side: Callable[[Row], int]) -> None:
    points = [side(row) * row["move"] for row in rows if side(row)]
    if len(points) < 2:
        print(f"{name:<42}{len(points):>4} trades")
        return
    error = 1.96 * stdev(points) / math.sqrt(len(points))
    print(f"{name:<42}{len(points):>4} trades  right {sum(p > 0 for p in points) / len(points):>4.0%}  average {mean(points):>+6.1f}"
          f"  (95% range {mean(points) - error:+.0f} to {mean(points) + error:+.0f})  after costs {mean(points) - COST_POINTS:>+6.1f}"
          f"  total {sum(points) - COST_POINTS * len(points):>+7.0f}")


def report(rows: list[Row]) -> None:
    print(f"\n=== {len(rows)} days, {rows[0]['day']} to {rows[-1]['day']}: future's points from {READ_AT} to the close")
    mine = [row for row in rows if rule(row)]
    line("THE RULE", rows, rule)
    line("  bearish days", [r for r in mine if rule(r) < 0], rule)
    line("  bullish days", [r for r in mine if rule(r) > 0], rule)
    line("Direction continues, on the rule's days", mine, trend)
    line("Direction continues, every day", rows, trend)
    line("Always buy", rows, lambda row: 1)
    print("Days where the rule and 'direction continues' differ:", sum(rule(r) != trend(r) for r in mine))
    if mine:
        actual, moves, chance = mean(rule(r) * r["move"] for r in mine), [r["move"] for r in rows], random.Random(1)
        better = sum(mean(rule(r) * m for r, m in zip(mine, chance.sample(moves, len(mine)))) >= actual for _ in range(10000))
        print(f"The same buys and sells placed on random days do at least as well {better / 100:.0f}% of the time.")
    print("LOOKED AT AFTERWARDS")
    line("Follow the side whose sellers lead", rows, lambda r: 1 if r["put"] > r["call"] else -1)
    line("Follow the strike shift", rows, lambda r: sign(r["shifts"]))
    line("PCR current above 1 = buy, below = sell", rows, lambda r: sign((r["pcr"] or 1) - 1))
    for name in ("Long buildup", "Short buildup", "Short covering", "Long unwinding", "No clear buildup"):
        line(f"{name}: buy", [r for r in rows if r["buildup"] == name], lambda r: 1)


def main(count: int | None) -> None:
    with ProcessPoolExecutor(6) as pool:
        rows = sorted((row for part in pool.map(week, history.downloaded()) for row in part), key=lambda row: row["day"])
    print("Left out (short session or missing candles):", [r["day"] for r in rows if r.get("left_out")])
    rows = [row for row in rows if not row.get("left_out")]
    report(rows[-count:] if count else rows)
    if count and len(rows) > count + 20:
        report(rows[:-count])


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else None)
