"""Gann Buying paper bot: NIFTY option buying on 5-minute candles at Linear GANN levels.

PAPER TRADING ONLY: live Zerodha prices, virtual money, no real orders are ever placed.

Rules, checked when each 5-minute NIFTY candle closes, one position at a time. Only the GANN level and four boxes
of the ALPHA table count (RSI (14), ADX (14), EMA21, EMA50); MACD Hist, RS, EMA100/200 and VWAP are ignored.
    The GANN level is a BREAKOUT LINE (the user's rule, 17 Dec 2026): only the candle that crosses it counts.
    LONG   BREAKOUT: this 5-min candle closes at or above a Linear GANN level, the previous candle of TODAY closed
           below it, and on this same candle the four boxes are green: RSI Buy (> 50), ADX Buy+ (DI+ > DI-),
           close above EMA21, close above EMA50                           -> BUY 1 lot of the ATM CALL
    SHORT  BREAKDOWN, the mirror: closes below the level, the previous candle of today closed at or above it,
           the four boxes red: RSI Sell, ADX Sell-, close below EMA21 and EMA50
                                                                          -> BUY 1 lot of the ATM PUT
    A GAP over a level is not a breakout: no trade at the open; the bot waits for price to come back to the level and
    break it again during the session. A box that turns later does not count: the breakout candle must have all four.
    (15 Dec: gap up over 25921 -> no trade at 9:20; back under it from 9:40 with the boxes mixed -> no short;
     12:25 candle closes 25,931.60 above 25921 with the four boxes green -> LONG at 12:30.
     16 Dec: gap down under 25921 and never back to it -> no trade.)
    Entries from 9:20 am (the first candle's close) to 2:45 pm.
Exits:
    MAX LOSS   the option is down Rs MAX_LOSS_RS (2,000) on the lot: sold at once, checked every few seconds on the
               option's live price (the user's rule, 17 Dec 2026: the stop is strict to Rs 2k a trade)
    STOP-LOSS  a 5-minute close back across that GANN level (closing basis): below it for a long, above for a short
    TARGET     NIFTY reaches the next GANN level (long at 25601 -> 25921; short at 25921 -> 25601),
               checked every few seconds on the live NIFTY price
    SQUARE-OFF anything still open at 3:15 pm
At most MAX_TRADES trades a day. Contract: nearest weekly expiry (the next one on expiry day), strike nearest NIFTY.
Fills: buys at the best ask, sells at the best bid (LTP when the book is empty); charges as the other bots.

Indicators: ALPHA (indicator/alpha.py, a port of the TradingView script) and Linear GANN (indicator/linear_gann.py).
Candles: Yahoo 5-minute NIFTY history to start, then built live from the Zerodha NIFTY price (as NIFTY Intraday).

Run (from the project root or backend):
    python backend/strategies/gann_buying/paper_bot.py             # today's session, until 3:30 pm
    python backend/strategies/gann_buying/paper_bot.py --check     # every condition on the last candle, no trade
    python backend/strategies/gann_buying/paper_bot.py --replay    # the rules on the last ~60 days of 5-min NIFTY (points)
    python backend/strategies/gann_buying/paper_bot.py --report    # the paper account
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time as dt_time, timedelta
from pathlib import Path
from typing import Any, Sequence

BACKEND_DIR = Path(__file__).resolve().parents[2]
ROOT_DIR = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from indian_time import now_ist  # noqa: E402
from indicator.alpha import Candle, compute_alpha  # noqa: E402
from indicator.linear_gann import LEVELS, gann_zone  # noqa: E402
from strategies.nifty_intraday.paper_bot import (  # noqa: E402  (candles and contract picking, shared)
    TIMEFRAME_MIN, CandleBuilder, bucket, pick_option, yahoo_candles,
)
from strategies.trishul_nifty.paper_bot import (  # noqa: E402  (read-only Zerodha client, fills, charges)
    SPOT_KEY, Kite, Leg, charges, connect, fill_price, ltp,
)

OUT_DIR = Path(os.getenv("GANN_BUYING_PAPER_DIR") or ROOT_DIR / "paper_trading" / "gann_buying")
STOP_FILE = "stop.request"       # written by the dashboard's Stop button: the session ends at the next poll
CAPITAL = 100_000.0              # virtual money: one bought ATM lot costs roughly Rs 8,000-15,000
LOTS = 1
REGAIN_LOOKBACK = 75             # "regained": a close on the other side of the level in the last 75 candles (1 session)
MAX_TRADES = 2                   # the user's rule, 17 Dec 2026: only two trades a day
MAX_LOSS_RS = 2_000.0            # hard stop per trade, in rupees on the lot (premium fall x quantity)
ENTRY_START = dt_time(9, 20)     # the opening 5-minute candle's close (a gap that regains a level trades at once)
ENTRY_END = dt_time(14, 45)
SQUARE_OFF = dt_time(15, 15)
MARKET_OPEN = dt_time(9, 15)
MARKET_CLOSE = dt_time(15, 30)
POLL_SECONDS = 3.0
LIVE_MARK_SECONDS = 30.0


# ===================================================================== rules (pure, tested)

def nearest_level(price: float, levels: Sequence[float] = LEVELS) -> tuple[float | None, float | None]:
    """The GANN level closest to the price, and the distance to it in points."""
    zone = gann_zone(price, 1, levels)
    options = [level for level in (zone["support"], zone["resistance"]) if level is not None]
    if not options:
        return None, None
    level = min(options, key=lambda item: abs(price - item))
    return level, abs(price - level)


def target_level(level: float, side: str, levels: Sequence[float] = LEVELS) -> float | None:
    """The next GANN level beyond the one the setup formed at: above it for LONG, below it for SHORT."""
    index = levels.index(level)
    step = 1 if side == "LONG" else -1
    return levels[index + step] if 0 <= index + step < len(levels) else None


def alpha_boxes(row: dict[str, Any], side: str) -> list[tuple[str, bool]]:
    """The four ALPHA table boxes the bot uses, coloured as indicator.alpha.dashboard colours them:
        RSI (14)  Buy when RSI > 50, else Sell
        ADX (14)  Buy+ when DI+ > DI-, else Sell-
        EMA21     green when the close is at or above EMA21 (% change >= 0), else red
        EMA50     green when the close is at or above EMA50, else red
    LONG needs all four green, SHORT all four red. MACD Hist and the RS / EMA100 / EMA200 / VWAP boxes are not used."""
    close = row.get("close")
    rsi_value, plus, minus = row.get("rsi"), row.get("di_plus"), row.get("di_minus")
    ema21, ema50 = row.get("ema21"), row.get("ema50")
    up = side == "LONG"

    def colour(green: bool | None) -> bool:      # None = not enough history: neither green nor red
        return False if green is None else (green if up else not green)

    rsi_green = None if rsi_value is None else rsi_value > 50
    adx_green = None if plus is None or minus is None else plus > minus
    ema21_green = None if ema21 is None or close is None else close >= ema21
    ema50_green = None if ema50 is None or close is None else close >= ema50
    rsi_text = f"{rsi_value:.0f}" if rsi_value is not None else "—"
    adx_text = f"DI+ {plus:.1f} / DI- {minus:.1f}" if plus is not None and minus is not None else "not ready"
    pct = lambda ema: f"{(close / ema - 1) * 100:+.2f}%" if ema and close else "not ready"
    return [
        (f"RSI (14) {'Buy' if up else 'Sell'}: {rsi_text} {'> 50' if up else '≤ 50'}", colour(rsi_green)),
        (f"ADX (14) {'Buy+' if up else 'Sell-'}: {adx_text}", colour(adx_green)),
        (f"EMA21 {ema21 or 0:,.2f}: close {'above' if up else 'below'} it ({pct(ema21)})", colour(ema21_green)),
        (f"EMA50 {ema50 or 0:,.2f}: close {'above' if up else 'below'} it ({pct(ema50)})", colour(ema50_green)),
    ]


def setup_level(close: float, side: str, levels: Sequence[float] = LEVELS) -> float | None:
    """The GANN level a setup is built on: the one at or below the close for LONG, the one above it for SHORT."""
    zone = gann_zone(close, 1, levels)
    return zone["support"] if side == "LONG" else zone["resistance"]


def _holds(row: dict[str, Any], level: float, side: str) -> bool:
    """The candle is on the setup's side of the level and all four boxes have the setup's colour."""
    close = row.get("close")
    if close is None:
        return False
    beyond = close >= level if side == "LONG" else close < level
    return beyond and all(ok for _, ok in alpha_boxes(row, side))


def breakout_checks(last: dict[str, Any], prev: dict[str, Any], level: float, side: str) -> list[tuple[str, bool]]:
    """The GANN level as a breakout line (the user's rule, 17 Dec 2026): THIS candle closes across the level from the
    other side, during today's session. A gap over the level is not a breakout: the bot waits until price comes back
    to the level and breaks it again (15 Dec: gap up over 25921 at 9:15 -> no trade; back under it from 9:40; the
    12:25 candle closed 25,931.60 above it with the four boxes green -> LONG at 12:30)."""
    up = side == "LONG"
    close, before = last["close"], prev.get("close")
    same_day = bool(prev.get("timestamp")) and prev["timestamp"].date() == last["timestamp"].date()
    crossed = before is not None and ((before < level <= close) if up else (before >= level > close))
    word = "above" if up else "below"
    return [
        (f"{'Breakout above' if up else 'Breakdown below'} GANN {level:,.0f}: the previous candle closed "
         f"{before or 0:,.2f} ({'below' if up else 'above'} it), this one {close:,.2f} ({word} it)", crossed),
        ("During the session, not a gap: " + (f"the previous candle is today's {prev['timestamp']:%H:%M}" if same_day
                                              else "the first candle of the day (a gap over a level is not a breakout)"),
         same_day),
    ]


def evaluate(rows: Sequence[dict[str, Any]], lookback: int = REGAIN_LOOKBACK, touch: bool = False,
             breakout: bool = True) -> dict[str, Any]:
    """Every condition of both setups on the last ALPHA row, each with pass/fail, and the signal (or "").

    breakout=True (the rule the bot trades): the GANN level is a breakout line. LONG: this candle closes at or above
    the level, the previous candle (today's) closed below it, and the four boxes (RSI, ADX, EMA21, EMA50) are green
    on this same candle. SHORT is the mirror (closes below, the previous one at or above, four boxes red).

    breakout=False (the first version, kept for the replay comparison): LONG: the GANN level under the close was REGAINED (a close below it within `lookback` candles, now at or above
    it), the four boxes (RSI, ADX, EMA21, EMA50) are green, and the previous candle did not already have all of that,
    so this candle completes the setup (whichever came last: the regain or the last box turning green).
    SHORT is the mirror: the level above the close was LOST and the four boxes are red."""
    last, prev = rows[-1], rows[-2] if len(rows) > 1 else {}
    close, ema50 = last["close"], last.get("ema50")
    history = rows[-lookback - 1:-1]
    checks: dict[str, list[tuple[str, bool]]] = {}
    levels: dict[str, float | None] = {}
    for side in ("LONG", "SHORT"):
        up = side == "LONG"
        level = setup_level(close, side)
        levels[side] = level
        if level is None:
            checks[side] = [("No GANN level", False)] * 6
            continue
        if breakout:
            checks[side] = [*breakout_checks(last, prev, level, side), *alpha_boxes(last, side)]
            continue
        # touch=True: a wick through the level counts (low at/below it for LONG, high at/above it for SHORT)
        key = ("low" if up else "high") if touch else "close"
        word = ("traded" if touch else "closed")
        def through(row: dict[str, Any]) -> bool:
            price = row.get(key, row["close"])
            if up:
                return price <= level if touch else price < level
            return price >= level

        other = [row.get(key, row["close"]) for row in history if through(row)]
        extreme = (min(other) if up else max(other)) if other else None
        regain = (f"{'Regained' if up else 'Lost'} GANN {level:,.0f}: "
                  + (f"{word} {'down to' if up else 'up to'} {extreme:,.2f} in the last "
                     f"{lookback} candles, now {close:,.2f}" if other else
                     f"never {word} {'below' if up else 'above'} it in the last {lookback} candles"), bool(other))
        fresh = (f"Setup completes on this candle (the previous one, close {prev.get('close') or 0:,.2f}, "
                 f"did not already have it)", not _holds(prev, level, side))
        checks[side] = [regain, *alpha_boxes(last, side), fresh]
    signal = next((side for side in ("LONG", "SHORT") if all(ok for _, ok in checks[side])), "")
    nearest, _ = nearest_level(close)
    level = levels[signal] if signal else nearest
    return {
        "time": last["timestamp"], "close": close, "ema50": ema50, "level": level,
        "distance": abs(close - level) if level is not None else None,
        "target": target_level(level, signal) if signal and level is not None else None,
        "checks": checks, "signal": signal,
    }


def stop_hit(side: str, close: float, level: float | None) -> bool:
    """The stop-loss, on a 5-minute close: back below the GANN level for a long, back above it for a short."""
    if not level:
        return False
    return close < level if side == "LONG" else close > level


def max_loss_hit(entry: float, premium: float, qty: int, limit: float = MAX_LOSS_RS) -> bool:
    """The rupee hard stop: the bought option has fallen by `limit` rupees on the whole quantity."""
    return premium > 0 and (entry - premium) * qty >= limit


def target_hit(side: str, spot: float, target: float) -> bool:
    if spot <= 0 or not target:
        return False
    return spot >= target if side == "LONG" else spot <= target


# ===================================================================== state

@dataclass
class State:
    capital: float = CAPITAL
    realized: float = 0.0
    costs: float = 0.0
    legs: list[Leg] = field(default_factory=list)
    started: str = ""
    day: str = ""
    trades_today: int = 0
    side: str = ""                    # LONG / SHORT of the open position
    level: float = 0.0                # the GANN level it set up at
    target: float = 0.0               # NIFTY level that takes profit
    entry_spot: float = 0.0
    last_signal: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> "State":
        if not path.exists():
            return cls(started=now_ist().isoformat(timespec="seconds"))
        data = json.loads(path.read_text(encoding="utf-8"))
        known = set(Leg.__dataclass_fields__)
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__ and k != "legs"},
                   legs=[Leg(**{k: v for k, v in leg.items() if k in known}) for leg in data.get("legs", [])])

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {**asdict(self), "strategy": "Gann Buying NIFTY option buying",
                   "saved_at": now_ist().isoformat(timespec="seconds")}
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        temporary.replace(path)

    def unrealized(self) -> float:
        return sum((leg.last - leg.entry) * leg.side * leg.qty for leg in self.legs)

    def equity(self) -> float:
        return self.capital + self.realized + self.unrealized()


# ===================================================================== bot

class GannBuyingBot:
    def __init__(self, kite: Kite, out_dir: Path = OUT_DIR) -> None:
        self.kite = kite
        self.out = out_dir
        self.out.mkdir(parents=True, exist_ok=True)
        self.state_path = self.out / "state.json"
        self.state = State.load(self.state_path)
        self.candles: list[Candle] = []
        self.builder = CandleBuilder()
        self.first_live: datetime | None = None
        self.instruments: list[dict] | None = None

    def log(self, message: str) -> None:
        line = f"[{now_ist():%Y-%m-%d %H:%M:%S}] {message}"
        print(line, flush=True)
        with (self.out / "bot.log").open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")

    def _ledger(self, row: dict) -> None:
        path = self.out / "trades.csv"
        new = not path.exists()
        with path.open("a", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(row))
            if new:
                writer.writeheader()
            writer.writerow(row)

    def _contracts(self) -> list[dict]:
        if self.instruments is None:
            self.instruments = self.kite.nfo_instruments(self.out / "cache")
        return self.instruments

    # -------------------------------------------------- data
    def warm_up(self) -> None:
        now = now_ist()
        self.candles = yahoo_candles(now)
        self.log(f"History: {len(self.candles)} completed 5-minute NIFTY candles from Yahoo"
                 + (f" (last {self.candles[-1].timestamp:%d %b %H:%M})." if self.candles else "; none, starting from live candles."))

    def on_candle(self, candle: Candle) -> None:
        if candle.timestamp == self.first_live:     # only partly seen live: take Yahoo's full candle
            fresh = [c for c in yahoo_candles(now_ist()) if c.timestamp == candle.timestamp]
            if fresh:
                candle = fresh[0]
        if self.candles and candle.timestamp <= self.candles[-1].timestamp:
            return
        self.candles.append(candle)
        rows = compute_alpha(self.candles)
        if self.state.legs and stop_hit(self.state.side, candle.close, self.state.level):
            leg = self.state.legs[0]
            self.log(f"{candle.timestamp:%H:%M} candle closed {candle.close:,.2f} back "
                     f"{'below' if self.state.side == 'LONG' else 'above'} GANN {self.state.level:,.0f}: STOP-LOSS.")
            self.close_trade(self.kite.quotes([leg.key]).get(leg.key, {}), "STOP_LOSS")
        self.check_entry(candle, rows)

    # -------------------------------------------------- trading
    def check_entry(self, candle: Candle, rows: list[dict[str, Any]]) -> None:
        result = evaluate(rows)
        side = result["signal"]
        self.state.last_signal = {
            "time": f"{candle.timestamp:%Y-%m-%d %H:%M}", "close": round(candle.close, 2), "signal": side,
            "ema50": round(result["ema50"], 2) if result["ema50"] is not None else None,
            "level": result["level"], "distance": round(result["distance"], 2) if result["distance"] is not None else None,
            "checks": {name: [[text, ok] for text, ok in items] for name, items in result["checks"].items()},
        }
        clock = (candle.timestamp + timedelta(minutes=TIMEFRAME_MIN)).time()
        passed = {name: sum(ok for _, ok in items) for name, items in result["checks"].items()}
        note = (f"{candle.timestamp:%H:%M} candle closed {candle.close:,.2f}, EMA50 {result['ema50'] or 0:,.2f}, "
                f"GANN {result['level'] or 0:,.0f} ({result['distance'] or 0:.1f} pts): long {passed['LONG']}/6, short {passed['SHORT']}/6")
        if not side:
            self.log(note + ", no trade.")
        elif self.state.legs:
            self.log(note + f", {side} setup but a position is already open.")
        elif not (ENTRY_START <= clock <= ENTRY_END):
            self.log(note + f", {side} setup outside entry hours ({ENTRY_START:%H:%M}-{ENTRY_END:%H:%M}).")
        elif self.state.trades_today >= MAX_TRADES:
            self.log(note + f", {side} setup but today's {MAX_TRADES} trades are done.")
        elif result["target"] is None:
            self.log(note + f", {side} setup but there is no GANN level to target.")
        else:
            self.log(note + f" -> {side} SETUP: " + "; ".join(text for text, _ in result["checks"][side]))
            self.open_trade(side, result["level"], result["target"])
        self.state.save(self.state_path)

    def open_trade(self, side: str, level: float, target: float) -> None:
        kind = "CE" if side == "LONG" else "PE"
        spot = ltp(self.kite.quotes([SPOT_KEY])[SPOT_KEY])
        contract = pick_option(self._contracts(), spot, kind, now_ist().date())
        key = f"NFO:{contract['tradingsymbol']}"
        quote = self.kite.quotes([key])[key]
        price = fill_price(quote, "BUY")
        if price <= 0:
            self.log(f"SKIP: no price for {contract['tradingsymbol']}.")
            return
        qty = int(float(contract["lot_size"])) * LOTS
        leg = Leg(f"BUY_{kind}", contract["tradingsymbol"], kind, float(contract["strike"]), contract["expiry"],
                  1, qty, price, now_ist().isoformat(timespec="seconds"), price)
        cost = charges(price, qty, "BUY", kind)
        self.state.costs += cost
        self.state.realized -= cost
        self.state.legs = [leg]
        self.state.side, self.state.level, self.state.target, self.state.entry_spot = side, level, target, spot
        self.state.trades_today += 1
        self._ledger({"time": leg.opened, "cycle": f"{now_ist():%Y-%m-%d}#{self.state.trades_today}", "action": "OPEN",
                      "role": leg.role, "symbol": leg.symbol, "side": "BUY", "qty": qty, "price": price,
                      "ltp": ltp(quote), "charges": round(cost, 2), "realized_pnl": round(-cost, 2)})
        self.log(f"BUY {leg.symbol} qty {qty} @ {price:.2f} (NIFTY {spot:,.2f}, {side} at GANN {level:,.0f}): "
                 f"target NIFTY {target:,.0f}, stop-loss a 5-min close back {'below' if side == 'LONG' else 'above'} {level:,.0f} "
                 f"or the option down Rs {MAX_LOSS_RS:,.0f} (at {price - MAX_LOSS_RS / qty:.2f})")
        self.state.save(self.state_path)

    def close_trade(self, quote: dict, reason: str) -> None:
        leg = self.state.legs[0]
        price = fill_price(quote, "SELL") or leg.last
        pnl = (price - leg.entry) * leg.qty
        cost = charges(price, leg.qty, "SELL", leg.kind)
        self.state.costs += cost
        self.state.realized += pnl - cost
        self.state.legs = []
        self._ledger({"time": now_ist().isoformat(timespec="seconds"), "cycle": f"{now_ist():%Y-%m-%d}#{self.state.trades_today}",
                      "action": "CLOSE", "role": reason, "symbol": leg.symbol, "side": "SELL", "qty": leg.qty,
                      "price": price, "ltp": ltp(quote), "charges": round(cost, 2), "realized_pnl": round(pnl - cost, 2)})
        self.log(f"SELL {leg.symbol} qty {leg.qty} @ {price:.2f} ({reason.replace('_', ' ').lower()}): "
                 f"P&L Rs {pnl - cost:+,.0f} ({price - leg.entry:+.2f} points)")
        self.state.side, self.state.level, self.state.target, self.state.entry_spot = "", 0.0, 0.0, 0.0
        self.state.save(self.state_path)

    def watch_position(self, spot: float) -> None:
        if not self.state.legs:
            return
        leg = self.state.legs[0]
        quote = self.kite.quotes([leg.key]).get(leg.key, {})
        premium = ltp(quote)
        if premium > 0:
            leg.last = premium
        if now_ist().time() >= SQUARE_OFF:
            self.close_trade(quote, "SQUARE_OFF")
        elif max_loss_hit(leg.entry, premium, leg.qty):
            self.log(f"{leg.symbol} at {premium:.2f}, down Rs {(leg.entry - premium) * leg.qty:,.0f} "
                     f"from {leg.entry:.2f}: MAX LOSS Rs {MAX_LOSS_RS:,.0f}.")
            self.close_trade(quote, "MAX_LOSS")
        elif target_hit(self.state.side, spot, self.state.target):
            self.log(f"NIFTY {spot:,.2f} reached the GANN target {self.state.target:,.0f}: TARGET.")
            self.close_trade(quote, "TARGET")

    def mark_live(self, spot: float) -> None:
        self.state.save(self.state_path)
        live = {"time": now_ist().isoformat(timespec="seconds"), "spot": spot,
                "unrealized": round(self.state.unrealized(), 2), "equity": round(self.state.equity(), 2),
                "positions": len(self.state.legs)}
        (self.out / "live.json").write_text(json.dumps(live), encoding="utf-8")

    def end_of_day(self, today: date) -> None:
        if self.state.legs:
            leg = self.state.legs[0]
            self.close_trade(self.kite.quotes([leg.key]).get(leg.key, {}), "SQUARE_OFF")
        spot = ltp(self.kite.quotes([SPOT_KEY]).get(SPOT_KEY, {}))
        equity = self.state.equity()
        row = {"date": today.isoformat(), "nifty": spot, "trades": self.state.trades_today,
               "realized": round(self.state.realized, 2), "costs": round(self.state.costs, 2),
               "equity": round(equity, 2), "return_pct": round((equity / self.state.capital - 1) * 100, 2)}
        path = self.out / "daily.csv"
        rows = []
        if path.exists():
            with path.open(newline="", encoding="utf-8") as handle:
                rows = [r for r in csv.DictReader(handle) if r["date"] != row["date"]]
        rows.append({k: str(v) for k, v in row.items()})
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(row))
            writer.writeheader()
            writer.writerows(rows)
        self.mark_live(spot)
        self.log(f"END OF DAY: {self.state.trades_today} trades, equity Rs {equity:,.0f} ({row['return_pct']:+.2f}%).")

    def stop_requested(self) -> bool:
        """The dashboard's Stop button asked this session to end. An open option stays open (Exit closes it)."""
        flag = self.out / STOP_FILE
        if not flag.exists():
            return False
        flag.unlink(missing_ok=True)
        self.log("STOPPED from the dashboard. An open position is kept; nothing is checked until the bot runs again.")
        return True

    def run_session(self) -> None:
        today = now_ist().date()
        if today.weekday() >= 5 or now_ist().time() >= MARKET_CLOSE:
            self.log("Market closed: nothing to do.")
            return
        if self.state.day != today.isoformat():
            self.state.day, self.state.trades_today = today.isoformat(), 0
        (self.out / STOP_FILE).unlink(missing_ok=True)       # an old request must not stop a new session
        self.log("Session started (Gann Buying: NIFTY option buying, paper trading, virtual money, no real orders).")
        while now_ist().time() < MARKET_OPEN:
            if self.stop_requested():
                return
            time.sleep(10)
        spot_quote = self.kite.quotes([SPOT_KEY])[SPOT_KEY]
        if str(spot_quote.get("timestamp") or "")[:10] != today.isoformat():
            self.log("No trading today (holiday): NIFTY price was not updated.")
            return
        self.warm_up()
        last_mark, spot = 0.0, 0.0
        while now_ist().time() < MARKET_CLOSE:
            if self.stop_requested():
                if spot > 0:
                    self.mark_live(spot)
                return
            try:
                now = now_ist()
                spot = ltp(self.kite.quotes([SPOT_KEY])[SPOT_KEY])
                if spot > 0:
                    stamp = now.replace(tzinfo=None)
                    if self.first_live is None:
                        self.first_live = bucket(stamp)
                    done = self.builder.update(stamp, spot)
                    if done is not None:
                        self.on_candle(done)
                self.watch_position(spot)
                if time.time() - last_mark >= LIVE_MARK_SECONDS:
                    self.mark_live(spot)
                    last_mark = time.time()
            except Exception as exc:  # keep the session alive; the next poll retries
                self.log(f"ERROR {type(exc).__name__}: {exc}")
                time.sleep(10)
            time.sleep(POLL_SECONDS)
        self.end_of_day(today)


# ===================================================================== replay (NIFTY points, no option prices)

OPENING_RANGE_CANDLES = 6          # 9:15-9:45: the first 30 minutes


def breakout_filters(rows: Sequence[dict[str, Any]], i: int, side: str) -> dict[str, bool]:
    """Breakout-quality checks on the signal candle rows[i] (from the user's trendline-breakout checklist):
        top_third      the close is in the top third of the candle (bottom third for a short): no long rejection wick
        range          the candle's range is at least 1.5x the average range of the 10 candles before it
        timing         the candle closes between 9:30 and 2:30 pm (skip the first 15 minutes and late breakouts)
        opening_range  the close is beyond the day's first-30-minute high (low for a short)
    Volume and VWAP checks are not possible: the NIFTY index has no volume."""
    row = rows[i]
    up = side == "LONG"
    high, low, close = row["high"], row["low"], row["close"]
    span = high - low
    top_third = span > 0 and ((close - low) if up else (high - close)) >= span * 2 / 3
    previous = [r["high"] - r["low"] for r in rows[max(0, i - 10):i]]
    expansion = bool(previous) and span >= 1.5 * (sum(previous) / len(previous))
    close_time = (row["timestamp"] + timedelta(minutes=TIMEFRAME_MIN)).time()
    timing = dt_time(9, 30) <= close_time <= dt_time(14, 30)
    day = row["timestamp"].date()
    start = i
    while start > 0 and rows[start - 1]["timestamp"].date() == day:
        start -= 1
    opening = rows[start:start + OPENING_RANGE_CANDLES]
    after = i >= start + OPENING_RANGE_CANDLES
    beyond = after and (close > max(r["high"] for r in opening) if up else close < min(r["low"] for r in opening))
    return {"top_third": top_third, "range": expansion, "timing": timing, "opening_range": beyond}


REPLAY_LOT = 65                    # NIFTY lot size, for the rupee estimate
REPLAY_VOL = 0.13                  # implied volatility used to price the past options (Black-76)


def weekly_expiry(day: date) -> date:
    """The contract the bot buys: the nearest NIFTY weekly expiry (Tuesday), the next one on expiry day.
    Exchange holidays that move an expiry are ignored: this is for the replay estimate only."""
    ahead = (1 - day.weekday()) % 7 or 7
    return day + timedelta(days=ahead)


def estimate_premium(kind: str, strike: float, spot: float, when: datetime, expiry: date,
                     vol: float = REPLAY_VOL) -> float:
    """A past option's price from NIFTY (Black-76, forward = spot). An estimate: no intraday option history exists."""
    from strategies.delta_calendar.paper_bot import option_price, years_to
    return max(option_price(spot, strike, years_to(expiry, when), vol, kind), 0.05)


def replay(candles: Sequence[Candle], boxes: bool = True, one_per_level: bool = False,
           entry_start: dt_time = ENTRY_START, max_trades: int = MAX_TRADES,
           stop_buffer: float = 0.0, target_frac: float = 1.0, touch: bool = False,
           near_half: bool = False, filters: Sequence[str] = (), breakout: bool = True,
           max_loss_rs: float | None = None, vol: float = REPLAY_VOL) -> list[dict[str, Any]]:
    """The rules on past 5-minute candles, in index points: entry at the signal candle's close, target when a candle's
    high/low reaches the next GANN level, stop on a close back across the entry level, square-off at the 3:10 close.
    As in the live bot, the candle that exits a trade is also checked for a new entry (a stop-loss close across the
    level is a breakout the other way). `breakout=False` replays the first version of the entry rule (see evaluate).
    Variants for the backtest: `boxes=False` drops the four ALPHA boxes (GANN regain/loss only); `one_per_level`
    allows one trade per GANN level and side a day (no re-entry after a stop-loss there); `touch` counts a wick
    through the level as the regain/loss; `near_half` enters only in the half of the band nearest the level
    (target farther than the stop-loss); `stop_buffer` needs the
    stop-loss close to be that many points beyond the level; `target_frac` puts the target that fraction of the way
    from the level to the next one (1.0 = the next GANN level, 0.5 = halfway).
    No intraday option prices exist for the past, so this measures the setup in NIFTY points. With `max_loss_rs`, each
    trade also gets an ESTIMATED option P&L ("rupees", 1 lot of the ATM weekly option priced by Black-76 at `vol`), and
    the trade is closed as MAX_LOSS when the option, priced at the candle's worst NIFTY price, is down that many rupees."""
    rows = compute_alpha(candles)
    trades: list[dict[str, Any]] = []
    open_trade: dict[str, Any] | None = None
    day, count, used = None, 0, set()
    for i in range(1, len(rows)):
        row = rows[i]
        stamp: datetime = row["timestamp"]
        if stamp.date() != day:
            day, count, used = stamp.date(), 0, set()
        close_time = (stamp + timedelta(minutes=TIMEFRAME_MIN)).time()
        if open_trade:
            long = open_trade["side"] == "LONG"
            exit_price = reason = None
            when = stamp + timedelta(minutes=TIMEFRAME_MIN)
            option = open_trade.get("option")
            if option:
                kind, strike, expiry, paid = option["kind"], option["strike"], option["expiry"], option["entry"]
                floor = paid - max_loss_rs / REPLAY_LOT
                worst = row["low"] if long else row["high"]
                if estimate_premium(kind, strike, worst, when, expiry, vol) <= floor:
                    low, high = sorted((worst, open_trade["entry"]))       # the NIFTY price where the loss hits
                    for _ in range(40):
                        mid = (low + high) / 2
                        below = estimate_premium(kind, strike, mid, when, expiry, vol) <= floor
                        if below == long:
                            low = mid
                        else:
                            high = mid
                    exit_price, reason = (low + high) / 2, "MAX_LOSS"
            if reason:              # the rupee stop first: within one candle the worse outcome is assumed
                pass
            elif (row["high"] >= open_trade["target"]) if long else (row["low"] <= open_trade["target"]):
                exit_price, reason = open_trade["target"], "TARGET"
            elif stop_hit(open_trade["side"], row["close"],
                          open_trade["level"] - stop_buffer if long else open_trade["level"] + stop_buffer):
                exit_price, reason = row["close"], "STOP_LOSS"
            elif close_time >= SQUARE_OFF or (i + 1 < len(rows) and rows[i + 1]["timestamp"].date() != stamp.date()):
                exit_price, reason = row["close"], "SQUARE_OFF"
            if reason:
                points = (exit_price - open_trade["entry"]) * (1 if long else -1)
                closed = {**open_trade, "exit_time": stamp, "exit": exit_price, "reason": reason, "points": points}
                if option:
                    sold = (paid - max_loss_rs / REPLAY_LOT if reason == "MAX_LOSS"
                            else estimate_premium(kind, strike, exit_price, when, expiry, vol))
                    closed["option"] = {**option, "exit": sold}
                    closed["rupees"] = (sold - paid) * REPLAY_LOT
                trades.append(closed)
                open_trade = None
        if open_trade or count >= max_trades or not (entry_start <= close_time <= ENTRY_END) or i < 200:
            continue
        window = rows[max(0, i - REGAIN_LOOKBACK - 1):i + 1]
        result = evaluate(window, touch=touch, breakout=breakout)
        side = result["signal"]
        if not side and not boxes:         # GANN regain/loss alone: the four boxes ignored
            prev = window[-2]
            for s in ("LONG", "SHORT"):
                lvl = setup_level(row["close"], s)
                was = lvl is not None and (prev["close"] >= lvl if s == "LONG" else prev["close"] < lvl)
                if result["checks"][s][0][1] and not was:
                    side = s
                    break
        level = setup_level(row["close"], side) if side else None
        target = target_level(level, side) if level is not None else None
        if target is not None and near_half and abs(row["close"] - level) > abs(target - level) / 2:
            target = None                  # entry in the far half of the band: the stop is farther than the target
        if target is not None:
            target = level + (target - level) * target_frac
            if (target <= row["close"]) if side == "LONG" else (target >= row["close"]):
                target = None              # already past the target: nothing left to make
        if side and filters:
            passed = breakout_filters(rows, i, side)
            if not all(passed[name] for name in filters):
                side = ""
        if side and target is not None and not (one_per_level and (level, side) in used):
            open_trade = {"side": side, "time": stamp, "entry": row["close"], "level": level, "target": target}
            if max_loss_rs is not None:
                kind = "CE" if side == "LONG" else "PE"
                strike = round(row["close"] / 50) * 50
                expiry = weekly_expiry(stamp.date())
                paid = estimate_premium(kind, strike, row["close"], stamp + timedelta(minutes=TIMEFRAME_MIN), expiry, vol)
                open_trade["option"] = {"kind": kind, "strike": strike, "expiry": expiry, "entry": paid}
            used.add((level, side))
            count += 1
    return trades


def summarize(trades: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Count, win rate, total and average points, worst losing streak and the deepest fall in points."""
    if not trades:
        return {"trades": 0}
    wins = [t["points"] for t in trades if t["points"] > 0]
    losses = [t["points"] for t in trades if t["points"] <= 0]
    peak = equity = drawdown = 0.0
    streak = worst = 0
    for t in trades:
        equity += t["points"]
        peak = max(peak, equity)
        drawdown = min(drawdown, equity - peak)
        streak = streak + 1 if t["points"] <= 0 else 0
        worst = max(worst, streak)
    by_reason = {r: (len(g), sum(t["points"] for t in g)) for r in ("TARGET", "STOP_LOSS", "SQUARE_OFF")
                 if (g := [t for t in trades if t["reason"] == r])}
    return {
        "trades": len(trades), "win_rate": len(wins) / len(trades) * 100, "total": sum(t["points"] for t in trades),
        "avg": sum(t["points"] for t in trades) / len(trades),
        "avg_win": sum(wins) / len(wins) if wins else 0.0, "avg_loss": sum(losses) / len(losses) if losses else 0.0,
        "profit_factor": sum(wins) / abs(sum(losses)) if losses and sum(losses) else None,
        "max_drawdown": drawdown, "losing_streak": worst, "by_reason": by_reason,
    }


def print_replay(days: str = "60d", boxes: bool = True) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    candles = yahoo_candles(now_ist(), days)
    trades = replay(candles, boxes, max_loss_rs=MAX_LOSS_RS)
    print(f"Gann Buying replay on {len(candles)} 5-minute NIFTY candles "
          f"({candles[0].timestamp:%d %b} – {candles[-1].timestamp:%d %b %Y}); ALPHA boxes {'required' if boxes else 'ignored'}; "
          f"{MAX_TRADES} trades a day, Rs {MAX_LOSS_RS:,.0f} max loss a trade.\n"
          f"Rupees are ESTIMATES: 1 lot ({REPLAY_LOT}) of the ATM weekly option priced by Black-76 at {REPLAY_VOL:.0%} "
          f"volatility, before charges and spread (no past option prices exist).\n")
    for t in trades:
        print(f"  {t['time']:%d %b %H:%M}  {t['side']:5}  at GANN {t['level']:>7,.0f}  entry {t['entry']:>9,.2f}  "
              f"target {t['target']:>7,.0f}  -> {t['exit_time']:%H:%M} {t['reason']:10} {t['exit']:>9,.2f}  "
              f"{t['points']:+8.2f} pts  Rs {t['rupees']:+7,.0f}")
    if trades:
        wins = [t for t in trades if t["rupees"] > 0]
        total = sum(t["points"] for t in trades)
        rupees = sum(t["rupees"] for t in trades)
        print(f"\n  {len(trades)} trades, {len(wins)} winners ({len(wins) / len(trades) * 100:.0f}%), "
              f"total {total:+,.2f} NIFTY points, about Rs {rupees:+,.0f} ({rupees / len(trades):+,.0f} a trade)")
        for reason in ("TARGET", "MAX_LOSS", "STOP_LOSS", "SQUARE_OFF"):
            group = [t for t in trades if t["reason"] == reason]
            if group:
                print(f"    {reason:10} {len(group):3} trades  {sum(t['points'] for t in group):+9.2f} pts  "
                      f"Rs {sum(t['rupees'] for t in group):+9,.0f}")
    else:
        print("  No setups in this period.")
    return 0


# ===================================================================== entry points

def report(out_dir: Path = OUT_DIR) -> None:
    state = State.load(out_dir / "state.json")
    print("GANN BUYING PAPER ACCOUNT (virtual money)")
    print(f"  equity : Rs {state.equity():,.0f} ({(state.equity() / state.capital - 1) * 100:+.2f}%)   "
          f"booked Rs {state.realized:,.0f}   charges Rs {state.costs:,.0f}   trades today {state.trades_today}")
    for leg in state.legs:
        print(f"  open   : BOUGHT {leg.symbol} qty {leg.qty} @ {leg.entry:.2f}, now {leg.last:.2f}, "
              f"{state.side} from GANN {state.level:,.0f}, target NIFTY {state.target:,.0f}")


def check() -> int:
    """Every condition on the last completed 5-minute candle, without trading."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    result = evaluate(compute_alpha(yahoo_candles(now_ist())))
    print(f"Last completed 5-minute candle: {result['time']:%d %b %H:%M}, close {result['close']:,.2f}, "
          f"EMA50 {result['ema50'] or 0:,.2f}")
    for name, title in (("LONG", "LONG -> buy ATM CALL"), ("SHORT", "SHORT -> buy ATM PUT")):
        print(f"\n{title}:")
        for text, ok in result["checks"][name]:
            print(f"  {'✅' if ok else '❌'} {text}")
    side = result["signal"]
    print(f"\nSignal now: {'BUY ATM CALL' if side == 'LONG' else 'BUY ATM PUT' if side == 'SHORT' else 'none'}"
          + (f", target NIFTY {result['target']:,.0f}" if side and result["target"] else ""))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--report", action="store_true", help="print the paper account and exit")
    parser.add_argument("--check", action="store_true", help="show every condition now, without trading")
    parser.add_argument("--replay", action="store_true", help="run the rules on the last ~60 days of 5-minute NIFTY")
    parser.add_argument("--no-alpha", action="store_true", help="replay: ignore the four ALPHA boxes")
    args = parser.parse_args()
    if args.report:
        report()
        return 0
    if args.check:
        return check()
    if args.replay:
        return print_replay(boxes=not args.no_alpha)
    if now_ist().weekday() >= 5:
        print("Weekend: nothing to do.")
        return 0
    kite = connect(wait_until_close=True, out_dir=OUT_DIR)
    if kite is None:
        print("No valid Zerodha session today; nothing was done.")
        return 1
    GannBuyingBot(kite).run_session()
    return 0


if __name__ == "__main__":
    os.environ.setdefault("SHIV_DISABLE_BACKGROUND_TASKS", "1")
    from strategies.trishul_nifty.paper_bot import run_logged
    sys.exit(run_logged(main, OUT_DIR))
