"""Linear GANN levels, a port of the TradingView Pine v6 script "Linear GANN 2.0" (overlay, horizontal lines).

The Pine script draws one fixed horizontal line per price level and labels it on the right edge. It has no
inputs that change the levels (only colour, width and labels), so the indicator is the level table itself.

The Pine table (1, 5, 9, 17, 25, 37, 49, ... 199809, 200705) follows one rule, for n = 1 .. 448:
    level(n) = n * n          when n is odd       (1, 9, 25, 49, 81 ...  = odd squares)
    level(n) = n * n + 1      when n is even      (5, 17, 37, 65, 101 ... = even squares + 1)
so it is generated here instead of copied. tests/test_linear_gann.py checks the rule against the Pine list.

Usage:
    from indicator.linear_gann import gann_levels, gann_zone
    gann_zone(25706.8)     # {"price": 25706.8, "below": [...], "above": [...], "support": 25601, "resistance": 25921, ...}

CLI (a price, or the last daily close from Yahoo, as the other indicator CLIs use):
    python -m indicator.linear_gann 25706.8
    python -m indicator.linear_gann ^NSEI RELIANCE --count 4
"""

from __future__ import annotations

import argparse
import bisect
import sys
from typing import Any, Sequence

LEVEL_COUNT = 448          # the Pine table ends at 448 * 448 + 1 = 200705


def gann_level(n: int) -> float:
    """The n-th Linear GANN level (n counted from 1)."""
    if n < 1:
        raise ValueError("n starts at 1")
    return float(n * n + (1 if n % 2 == 0 else 0))


def gann_levels(count: int = LEVEL_COUNT) -> list[float]:
    """All levels of the Pine table, lowest first."""
    return [gann_level(n) for n in range(1, count + 1)]


LEVELS = gann_levels()


def gann_zone(price: float, count: int = 3, levels: Sequence[float] = LEVELS) -> dict[str, Any]:
    """Where `price` sits between the GANN lines.

    support / resistance: the nearest level at or below / strictly above the price.
    below / above: the `count` nearest levels on each side, nearest first.
    position_pct: how far the price is through the support -> resistance band (0 = on support, 100 = on resistance).
    A price on a level counts as on support. Outside the table, the missing side is None.
    """
    if price <= 0:
        raise ValueError("price must be positive")
    index = bisect.bisect_right(levels, price)            # levels[:index] <= price < levels[index:]
    below = list(reversed(levels[max(0, index - count):index]))
    above = list(levels[index:index + count])
    support = below[0] if below else None
    resistance = above[0] if above else None
    gap = resistance - support if support is not None and resistance is not None else None
    return {
        "price": price,
        "support": support,
        "resistance": resistance,
        "gap": gap,
        "to_support": price - support if support is not None else None,
        "to_resistance": resistance - price if resistance is not None else None,
        "position_pct": (price - support) / gap * 100 if gap else None,
        "below": below,
        "above": above,
    }


def crossed(previous_close: float, close: float, levels: Sequence[float] = LEVELS) -> list[tuple[float, str]]:
    """GANN levels crossed between two closes: (level, "UP"/"DOWN"), in the order price passed them."""
    if close > previous_close:
        return [(level, "UP") for level in levels if previous_close < level <= close]
    if close < previous_close:
        return [(level, "DOWN") for level in reversed(levels) if close <= level < previous_close]
    return []


def _describe(name: str, price: float, count: int) -> str:
    zone = gann_zone(price, count)
    lines = [f"\n{name}  price {price:,.2f}"]
    if zone["support"] is not None and zone["resistance"] is not None:
        lines.append(f"  between GANN {zone['support']:,.0f} and {zone['resistance']:,.0f}  "
                     f"(band {zone['gap']:,.0f} pts, {zone['position_pct']:.0f}% of the way up)")
        lines.append(f"  support {zone['support']:,.0f}  ({zone['to_support']:,.2f} pts below)   "
                     f"resistance {zone['resistance']:,.0f}  ({zone['to_resistance']:,.2f} pts above)")
    for level in reversed(zone["above"]):
        lines.append(f"    R  {level:>10,.0f}   +{level - price:,.2f}")
    lines.append(f"    -> {price:>10,.2f}")
    for level in zone["below"]:
        lines.append(f"    S  {level:>10,.0f}   -{price - level:,.2f}")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Linear GANN levels around a price or a symbol's last close.")
    parser.add_argument("targets", nargs="+", help="prices (e.g. 25706.8) or NSE symbols (^NSEI for NIFTY 50)")
    parser.add_argument("--count", type=int, default=3, help="levels to show on each side (default 3)")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    for target in args.targets:
        try:
            price = float(target.replace(",", ""))
            print(_describe("Price", price, args.count))
        except ValueError:
            from strategies.alpha import backtest as bt

            candles = bt.download(target)
            last = candles[-1]
            print(_describe(f"{target} close {last.timestamp:%d %b %Y}", last.close, args.count))
            if len(candles) > 1:
                for level, way in crossed(candles[-2].close, last.close):
                    print(f"    crossed {level:,.0f} {way} on the last candle")
    return 0


if __name__ == "__main__":
    sys.exit(main())
