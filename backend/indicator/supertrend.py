"""Supertrend, a line-by-line port of the TradingView Pine v4 script "Supertrend" (ATR Period 10, Multiplier 3).

Pine source (the parts that compute values):
    atr2 = sma(tr, Periods)
    atr  = changeATR ? atr(Periods) : atr2
    up  = src - Multiplier*atr ; up1 = nz(up[1], up) ; up := close[1] > up1 ? max(up, up1) : up
    dn  = src + Multiplier*atr ; dn1 = nz(dn[1], dn) ; dn := close[1] < dn1 ? min(dn, dn1) : dn
    trend := nz(trend[1], 1)
    trend := trend == -1 and close > dn1 ? 1 : trend == 1 and close < up1 ? -1 : trend
    buySignal  = trend == 1 and trend[1] == -1      (plotted at `up`)
    sellSignal = trend == -1 and trend[1] == 1      (plotted at `dn`)
The line on the chart is `up` (green) while trend is 1 and `dn` (red) while it is -1.

Pine semantics kept on purpose:
  * atr(n) is an RMA of the true range whose first bar is high - low; sma(tr, n) uses the plain `tr`, which is
    na on the first bar, so the SMA method starts one bar later.
  * Until the ATR exists, up/dn are na: every comparison with na is false, so trend stays 1 and nothing flips.
  * up[1]/dn[1] are the previous bar's FINAL values (after the max/min ratchet).

Usage:
    from indicator.supertrend import supertrend
    rows = supertrend(candles)            # candles: indicator.alpha.Candle (or anything with .high/.low/.close)
    rows[-1]["trend"], rows[-1]["line"], rows[-1]["buy"], rows[-1]["sell"]

CLI (daily candles from Yahoo, as the ALPHA backtests use):
    python -m indicator.supertrend TITAN INFY --period 10 --multiplier 3
"""

from __future__ import annotations

import argparse
import sys
from typing import Any, Sequence

from indicator.alpha import rma, sma, true_range

SOURCES = {
    "hl2": lambda c: (c.high + c.low) / 2,
    "close": lambda c: c.close,
    "hlc3": lambda c: (c.high + c.low + c.close) / 3,
    "ohlc4": lambda c: (c.open + c.high + c.low + c.close) / 4,
}


def supertrend(candles: Sequence[Any], period: int = 10, multiplier: float = 3.0, change_atr: bool = True,
               source: str = "hl2") -> list[dict[str, Any]]:
    """One row per candle: atr, up, dn, trend (1 up / -1 down), line (the plotted stop), buy, sell."""
    high = [c.high for c in candles]
    low = [c.low for c in candles]
    close = [c.close for c in candles]
    src = [SOURCES[source](c) for c in candles]
    if change_atr:
        atr = rma(true_range(high, low, close, handle_na=True), period)       # Pine atr(Periods)
    else:
        atr = sma(true_range(high, low, close, handle_na=False), period)      # Pine sma(tr, Periods)

    rows: list[dict[str, Any]] = []
    prev_up = prev_dn = None
    prev_trend = None
    for i, candle in enumerate(candles):
        up = src[i] - multiplier * atr[i] if atr[i] is not None else None
        dn = src[i] + multiplier * atr[i] if atr[i] is not None else None
        up1 = prev_up if prev_up is not None else up                           # nz(up[1], up)
        dn1 = prev_dn if prev_dn is not None else dn
        prev_close = close[i - 1] if i > 0 else None
        if up is not None and up1 is not None and prev_close is not None and prev_close > up1:
            up = max(up, up1)
        if dn is not None and dn1 is not None and prev_close is not None and prev_close < dn1:
            dn = min(dn, dn1)

        trend = prev_trend if prev_trend is not None else 1                    # nz(trend[1], trend) with trend = 1
        if trend == -1 and dn1 is not None and close[i] > dn1:
            trend = 1
        elif trend == 1 and up1 is not None and close[i] < up1:
            trend = -1

        rows.append({
            "timestamp": getattr(candle, "timestamp", None), "close": close[i], "atr": atr[i],
            "up": up, "dn": dn, "trend": trend,
            "line": up if trend == 1 else dn,
            "buy": trend == 1 and prev_trend == -1,
            "sell": trend == -1 and prev_trend == 1,
        })
        prev_up, prev_dn, prev_trend = up, dn, trend
    return rows


def last_flip(rows: Sequence[dict[str, Any]]) -> dict[str, Any] | None:
    """The most recent Buy or Sell signal row."""
    return next((r for r in reversed(rows) if r["buy"] or r["sell"]), None)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Supertrend on daily candles (Yahoo Finance).")
    parser.add_argument("symbols", nargs="+", help="NSE symbols, or ^NSEI for NIFTY 50")
    parser.add_argument("--period", type=int, default=10, help="ATR period (default 10)")
    parser.add_argument("--multiplier", type=float, default=3.0, help="ATR multiplier (default 3)")
    parser.add_argument("--sma-atr", action="store_true", help="ATR as an SMA of the true range (Pine's changeATR off)")
    parser.add_argument("--last", type=int, default=5, help="also print the last N candles")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    from strategies.alpha import backtest as bt

    for symbol in args.symbols:
        rows = supertrend(bt.download(symbol), args.period, args.multiplier, not args.sma_atr)
        last, flip = rows[-1], last_flip(rows)
        state = "UP (green, Buy side)" if last["trend"] == 1 else "DOWN (red, Sell side)"
        print(f"\n{symbol}  Supertrend({args.period}, {args.multiplier:g}) on {last['timestamp']:%d %b %Y}: {state}")
        print(f"  close {last['close']:,.2f}  line {last['line']:,.2f}  "
              f"({(last['close'] / last['line'] - 1) * 100:+.2f}% from the line)  ATR {last['atr']:,.2f}")
        if flip:
            print(f"  last signal: {'BUY' if flip['buy'] else 'SELL'} on {flip['timestamp']:%d %b %Y} at close {flip['close']:,.2f}")
        for r in rows[-args.last:]:
            print(f"    {r['timestamp']:%d %b %Y}  close {r['close']:>10,.2f}  line {r['line']:>10,.2f}  "
                  f"{'up  ' if r['trend'] == 1 else 'down'}{'  BUY' if r['buy'] else '  SELL' if r['sell'] else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
