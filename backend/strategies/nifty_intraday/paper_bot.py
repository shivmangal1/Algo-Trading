"""NIFTY intraday option-selling paper bot: directional, on 5-minute candles.

PAPER TRADING ONLY: live Zerodha prices, virtual money, no real orders are ever placed.

Rules, checked when each 5-minute NIFTY candle closes (9:30 am to 2:45 pm), one position at a time:
    BULLISH  RSI(14) > 70, MACD line > 0, Supertrend(10, 3) up, close > EMA 20, ADX(14) > 25,
             NIFTY above yesterday's close                       -> SELL the ATM PUT  (1 lot)
    BEARISH  RSI(14) < 30, MACD line < 0, Supertrend(10, 3) down, close < EMA 20, ADX(14) > 25,
             NIFTY below yesterday's close                       -> SELL the ATM CALL (1 lot)
Exits, on the option premium (checked every few seconds):
    STOP-LOSS  premium rises 30 points above the sold price  (sold 190 -> stop 220)
    TARGET     premium falls 60 points below the sold price  (sold 190 -> target 130)
               (2:1; changed from 20/40 on 8 Dec 2026 after a 60-session replay: the 20-point stop was hit by noise)
    SQUARE-OFF anything still open at 3:15 pm
At most MAX_TRADES trades a day; after an exit the next entry needs a new candle.
Contract: the nearest weekly NIFTY expiry (the next one on expiry day), strike nearest to NIFTY spot.
Fills: sells at the best bid, buys back at the best ask (LTP when the book is empty); charges as the other bots.

Candles: the indicators need history, and the Zerodha app has no historical-data access. The bot starts from
Yahoo Finance 5-minute NIFTY candles (the last 5 days, completed candles only) and then builds each new 5-minute
candle itself from the live Zerodha NIFTY price.

Run (from the project root or backend):
    python backend/strategies/nifty_intraday/paper_bot.py            # today's session, until 3:30 pm
    python backend/strategies/nifty_intraday/paper_bot.py --check    # conditions right now, no trade
    python backend/strategies/nifty_intraday/paper_bot.py --report   # the paper account
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time as dt_time, timedelta, timezone
from pathlib import Path
from typing import Any, Sequence

BACKEND_DIR = Path(__file__).resolve().parents[2]
ROOT_DIR = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from indian_time import now_ist  # noqa: E402
from indicator.alpha import Candle, dmi, ema, macd, rsi  # noqa: E402
from indicator.supertrend import supertrend  # noqa: E402
from strategies.session_control import SessionControl  # noqa: E402
from strategies.trishul_nifty.paper_bot import (  # noqa: E402  (read-only Zerodha client, fills, charges)
    SPOT_KEY, Kite, Leg, charges, connect, fill_price, ltp, nearest_strike,
)

OUT_DIR = Path(os.getenv("NIFTY_INTRADAY_PAPER_DIR") or ROOT_DIR / "paper_trading" / "nifty_intraday")
CAPITAL = 200_000.0              # virtual money: about one lot's selling margin plus room for losses
LOTS = 1
TIMEFRAME_MIN = 5
RSI_LEN, RSI_BULL, RSI_BEAR = 14, 70.0, 30.0
ADX_LEN, ADX_MIN = 14, 25.0
EMA_LEN = 20
ST_PERIOD, ST_MULT = 10, 3.0
SL_POINTS = 30.0                 # on the option premium
TARGET_POINTS = 60.0
MAX_TRADES = 3
ENTRY_START = dt_time(9, 30)
ENTRY_END = dt_time(14, 45)
SQUARE_OFF = dt_time(15, 15)
MARKET_OPEN = dt_time(9, 15)
MARKET_CLOSE = dt_time(15, 30)
POLL_SECONDS = 3.0
LIVE_MARK_SECONDS = 30.0
IST = timezone(timedelta(hours=5, minutes=30))


# ===================================================================== rules (pure, tested)

def bucket(stamp: datetime, minutes: int = TIMEFRAME_MIN) -> datetime:
    """Start of the 5-minute candle a time falls in (candles start at 9:15, 9:20, ...)."""
    return stamp.replace(minute=stamp.minute - stamp.minute % minutes, second=0, microsecond=0)


class CandleBuilder:
    """Builds 5-minute candles from live prices; `update` returns a candle when its 5 minutes are over."""

    def __init__(self, minutes: int = TIMEFRAME_MIN) -> None:
        self.minutes = minutes
        self.current: Candle | None = None

    def update(self, stamp: datetime, price: float) -> Candle | None:
        start = bucket(stamp, self.minutes)
        done = None
        if self.current is not None and start > self.current.timestamp:
            done, self.current = self.current, None
        if self.current is None:
            self.current = Candle(start, price, price, price, price, 0.0)
        else:
            c = self.current
            self.current = Candle(c.timestamp, c.open, max(c.high, price), min(c.low, price), price, 0.0)
        return done


def indicators(candles: Sequence[Candle]) -> dict[str, Any]:
    """The last completed candle's RSI, MACD line, Supertrend, EMA 20 and ADX."""
    close = [c.close for c in candles]
    high = [c.high for c in candles]
    low = [c.low for c in candles]
    line, _, _ = macd(close)
    _, _, adx = dmi(high, low, close, ADX_LEN, ADX_LEN)
    st = supertrend(candles, ST_PERIOD, ST_MULT)
    return {"time": candles[-1].timestamp, "close": close[-1], "rsi": rsi(close, RSI_LEN)[-1], "macd": line[-1],
            "supertrend": st[-1]["trend"], "st_line": st[-1]["line"], "ema20": ema(close, EMA_LEN)[-1], "adx": adx[-1]}


def checklist(ind: dict[str, Any], prev_close: float) -> dict[str, list[tuple[str, bool]]]:
    """Every condition of both setups, each with pass/fail."""
    ok = lambda value: value is not None
    c = ind["close"]
    bull = [
        (f"RSI {ind['rsi']:.1f} > {RSI_BULL:g}" if ok(ind["rsi"]) else "RSI", ok(ind["rsi"]) and ind["rsi"] > RSI_BULL),
        (f"MACD {ind['macd']:+.2f} > 0" if ok(ind["macd"]) else "MACD", ok(ind["macd"]) and ind["macd"] > 0),
        ("Supertrend up", ind["supertrend"] == 1 and ok(ind["st_line"])),
        (f"Close {c:,.2f} > EMA20 {ind['ema20']:,.2f}" if ok(ind["ema20"]) else "EMA20", ok(ind["ema20"]) and c > ind["ema20"]),
        (f"ADX {ind['adx']:.1f} > {ADX_MIN:g}" if ok(ind["adx"]) else "ADX", ok(ind["adx"]) and ind["adx"] > ADX_MIN),
        (f"NIFTY {c:,.2f} above yesterday's close {prev_close:,.2f}", prev_close > 0 and c > prev_close),
    ]
    bear = [
        (f"RSI {ind['rsi']:.1f} < {RSI_BEAR:g}" if ok(ind["rsi"]) else "RSI", ok(ind["rsi"]) and ind["rsi"] < RSI_BEAR),
        (f"MACD {ind['macd']:+.2f} < 0" if ok(ind["macd"]) else "MACD", ok(ind["macd"]) and ind["macd"] < 0),
        ("Supertrend down", ind["supertrend"] == -1 and ok(ind["st_line"])),
        (f"Close {c:,.2f} < EMA20 {ind['ema20']:,.2f}" if ok(ind["ema20"]) else "EMA20", ok(ind["ema20"]) and c < ind["ema20"]),
        (f"ADX {ind['adx']:.1f} > {ADX_MIN:g}" if ok(ind["adx"]) else "ADX", ok(ind["adx"]) and ind["adx"] > ADX_MIN),
        (f"NIFTY {c:,.2f} below yesterday's close {prev_close:,.2f}", prev_close > 0 and c < prev_close),
    ]
    return {"BULL": bull, "BEAR": bear}


def signal(checks: dict[str, list[tuple[str, bool]]]) -> str | None:
    """"BULL" (sell the PUT), "BEAR" (sell the CALL) or None."""
    for side in ("BULL", "BEAR"):
        if all(passed for _, passed in checks[side]):
            return side
    return None


def exit_reason(sold_at: float, premium: float) -> str | None:
    """Exit of a SOLD option on its premium: stop-loss SL_POINTS up, target TARGET_POINTS down."""
    if premium <= 0:
        return None
    if premium >= sold_at + SL_POINTS:
        return "STOP_LOSS"
    if premium <= sold_at - TARGET_POINTS:
        return "TARGET"
    return None


def pick_option(instruments: Sequence[dict], spot: float, kind: str, today: date) -> dict:
    """ATM option of the nearest weekly expiry (the next one on expiry day)."""
    options = [r for r in instruments if r["instrument_type"] == kind and r.get("segment", "NFO-OPT") == "NFO-OPT"]
    expiries = sorted({date.fromisoformat(r["expiry"]) for r in options if date.fromisoformat(r["expiry"]) > today})
    if not expiries:
        raise ValueError("No NIFTY option expiry after today")
    expiry = expiries[0].isoformat()
    chain = [r for r in options if r["expiry"] == expiry]
    strike = nearest_strike(sorted({float(r["strike"]) for r in chain}), spot)
    return next(r for r in chain if float(r["strike"]) == strike)


def yahoo_candles(now: datetime, days: str = "5d") -> list[Candle]:
    """Completed 5-minute NIFTY candles from Yahoo Finance, IST times without tzinfo, like the live candles."""
    import requests

    response = requests.get("https://query1.finance.yahoo.com/v8/finance/chart/%5ENSEI",
                            params={"range": days, "interval": f"{TIMEFRAME_MIN}m"},
                            headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
    response.raise_for_status()
    result = response.json()["chart"]["result"][0]
    quote = result["indicators"]["quote"][0]
    naive_now = now.replace(tzinfo=None)
    out = []
    for i, stamp in enumerate(result.get("timestamp") or []):
        start = datetime.fromtimestamp(stamp, IST).replace(tzinfo=None)
        values = [quote[k][i] for k in ("open", "high", "low", "close")]
        if None in values or start.minute % TIMEFRAME_MIN or start.second:
            continue                                   # gaps, and Yahoo's odd 1-minute "current price" stub
        if start + timedelta(minutes=TIMEFRAME_MIN) > naive_now:
            continue                                   # still forming
        out.append(Candle(start, *[float(v) for v in values], 0.0))
    return out


# ===================================================================== state

@dataclass
class State:
    capital: float = CAPITAL
    realized: float = 0.0
    costs: float = 0.0
    legs: list[Leg] = field(default_factory=list)
    started: str = ""
    day: str = ""                     # the session the counters below belong to
    trades_today: int = 0
    stop: float = 0.0                 # premium levels of the open position
    target: float = 0.0
    side: str = ""                    # BULL / BEAR of the open position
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
        payload = {**asdict(self), "strategy": "NIFTY intraday option selling",
                   "saved_at": now_ist().isoformat(timespec="seconds")}
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        from atomic_file import replace_file
        replace_file(temporary, path)

    def unrealized(self) -> float:
        return sum((leg.last - leg.entry) * leg.side * leg.qty for leg in self.legs)

    def equity(self) -> float:
        return self.capital + self.realized + self.unrealized()


# ===================================================================== bot

class IntradayBot(SessionControl):
    def __init__(self, kite: Kite, out_dir: Path = OUT_DIR) -> None:
        self.kite = kite
        self.out = out_dir
        self.out.mkdir(parents=True, exist_ok=True)
        self.state_path = self.out / "state.json"
        self.state = State.load(self.state_path)
        self.candles: list[Candle] = []
        self.builder = CandleBuilder()
        self.first_live: datetime | None = None   # the candle the bot started in (only partly seen live)
        self.instruments: list[dict] | None = None
        self.prev_close = 0.0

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

    # -------------------------------------------------- data
    def warm_up(self) -> None:
        now = now_ist()
        self.candles = yahoo_candles(now)
        today = [c for c in self.candles if c.timestamp.date() == now.date()]
        self.log(f"History: {len(self.candles)} completed 5-minute NIFTY candles from Yahoo "
                 f"({len(today)} from today, last {self.candles[-1].timestamp:%d %b %H:%M})." if self.candles
                 else "WARNING: no 5-minute history from Yahoo; the indicators start from today's live candles.")

    def on_candle(self, candle: Candle) -> None:
        """A 5-minute candle closed: keep it (Yahoo's copy for the first, partly seen one), then check the setups."""
        if candle.timestamp == self.first_live:
            fresh = [c for c in yahoo_candles(now_ist()) if c.timestamp == candle.timestamp]
            if fresh:
                candle = fresh[0]
        if self.candles and candle.timestamp <= self.candles[-1].timestamp:
            return
        self.candles.append(candle)
        self.check_entry(candle)

    # -------------------------------------------------- trading
    def _contracts(self) -> list[dict]:
        if self.instruments is None:
            self.instruments = self.kite.nfo_instruments(self.out / "cache")
        return self.instruments

    def evaluate(self) -> tuple[dict[str, Any], dict[str, list[tuple[str, bool]]], str | None]:
        ind = indicators(self.candles)
        checks = checklist(ind, self.prev_close)
        return ind, checks, signal(checks)

    def check_entry(self, candle: Candle) -> None:
        ind, checks, side = self.evaluate()
        passed = {name: sum(ok for _, ok in rows) for name, rows in checks.items()}
        self.state.last_signal = {
            "time": f"{candle.timestamp:%Y-%m-%d %H:%M}", "close": round(candle.close, 2), "signal": side or "",
            "checks": {name: [[text, ok] for text, ok in rows] for name, rows in checks.items()},
        }
        clock = (candle.timestamp + timedelta(minutes=TIMEFRAME_MIN)).time()
        note = f"{candle.timestamp:%H:%M} candle closed {candle.close:,.2f}: bullish {passed['BULL']}/6, bearish {passed['BEAR']}/6"
        if side is None:
            self.log(note + ", no trade.")
        elif self.state.legs:
            self.log(note + f", {side} setup but a position is already open.")
        elif not (ENTRY_START <= clock <= ENTRY_END):
            self.log(note + f", {side} setup outside entry hours ({ENTRY_START:%H:%M}-{ENTRY_END:%H:%M}).")
        elif self.state.trades_today >= MAX_TRADES:
            self.log(note + f", {side} setup but today's {MAX_TRADES} trades are done.")
        else:
            self.log(note + f" -> {side} SETUP: " + ", ".join(text for text, _ in checks[side]))
            self.open_trade(side)
        self.state.save(self.state_path)

    def open_trade(self, side: str) -> None:
        kind = "PE" if side == "BULL" else "CE"
        spot = ltp(self.kite.quotes([SPOT_KEY])[SPOT_KEY])
        contract = pick_option(self._contracts(), spot, kind, now_ist().date())
        key = f"NFO:{contract['tradingsymbol']}"
        quote = self.kite.quotes([key])[key]
        price = fill_price(quote, "SELL")
        if price <= 0:
            self.log(f"SKIP: no price for {contract['tradingsymbol']}.")
            return
        qty = int(float(contract["lot_size"])) * LOTS
        leg = Leg(f"SELL_{kind}", contract["tradingsymbol"], kind, float(contract["strike"]), contract["expiry"],
                  -1, qty, price, now_ist().isoformat(timespec="seconds"), price)
        cost = charges(price, qty, "SELL", kind)
        self.state.costs += cost
        self.state.realized -= cost
        self.state.legs = [leg]
        self.state.side, self.state.trades_today = side, self.state.trades_today + 1
        self.state.stop, self.state.target = round(price + SL_POINTS, 2), round(price - TARGET_POINTS, 2)
        self._ledger({"time": leg.opened, "cycle": f"{now_ist():%Y-%m-%d}#{self.state.trades_today}", "action": "OPEN",
                      "role": leg.role, "symbol": leg.symbol, "side": "SELL", "qty": qty, "price": price,
                      "ltp": ltp(quote), "charges": round(cost, 2), "realized_pnl": round(-cost, 2)})
        self.log(f"SELL {leg.symbol} qty {qty} @ {price:.2f} (NIFTY {spot:,.2f}, {'bullish' if side == 'BULL' else 'bearish'}): "
                 f"stop-loss {self.state.stop:.2f}, target {self.state.target:.2f}")
        self.state.save(self.state_path)

    def close_trade(self, quote: dict, reason: str) -> None:
        leg = self.state.legs[0]
        price = fill_price(quote, "BUY") or leg.last
        pnl = (leg.entry - price) * leg.qty
        cost = charges(price, leg.qty, "BUY", leg.kind)
        self.state.costs += cost
        self.state.realized += pnl - cost
        self.state.legs = []
        self._ledger({"time": now_ist().isoformat(timespec="seconds"), "cycle": f"{now_ist():%Y-%m-%d}#{self.state.trades_today}",
                      "action": "CLOSE", "role": reason, "symbol": leg.symbol, "side": "BUY", "qty": leg.qty,
                      "price": price, "ltp": ltp(quote), "charges": round(cost, 2), "realized_pnl": round(pnl - cost, 2)})
        self.log(f"BUY BACK {leg.symbol} qty {leg.qty} @ {price:.2f} ({reason.replace('_', ' ').lower()}): "
                 f"P&L Rs {pnl - cost:+,.0f} ({leg.entry - price:+.2f} points)")
        self.state.side, self.state.stop, self.state.target = "", 0.0, 0.0
        self.state.save(self.state_path)

    def watch_position(self) -> None:
        if not self.state.legs:
            return
        leg = self.state.legs[0]
        quote = self.kite.quotes([leg.key]).get(leg.key, {})
        premium = ltp(quote)
        if premium > 0:
            leg.last = premium
        if now_ist().time() >= SQUARE_OFF:
            self.close_trade(quote, "SQUARE_OFF")
            return
        reason = exit_reason(leg.entry, premium)
        if reason:
            self.close_trade(quote, reason)

    def mark_live(self, spot: float) -> None:
        self.state.save(self.state_path)
        live = {"time": now_ist().isoformat(timespec="seconds"), "spot": spot,
                "unrealized": round(self.state.unrealized(), 2), "equity": round(self.state.equity(), 2),
                "positions": len(self.state.legs)}
        (self.out / "live.json").write_text(json.dumps(live), encoding="utf-8")

    def end_of_day(self, today: date) -> None:
        if self.state.legs:      # never carry an intraday position overnight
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

    # -------------------------------------------------- session
    def run_session(self) -> None:
        today = now_ist().date()
        if today.weekday() >= 5 or now_ist().time() >= MARKET_CLOSE:
            self.log("Market closed: nothing to do.")
            return
        if self.state.day != today.isoformat():
            self.state.day, self.state.trades_today = today.isoformat(), 0
        self.clear_stop_request()
        self.log("Session started (NIFTY intraday option selling, paper trading, virtual money, no real orders).")
        while now_ist().time() < MARKET_OPEN:
            if self.stop_requested():
                return
            time.sleep(10)
        spot_quote = self.kite.quotes([SPOT_KEY])[SPOT_KEY]
        if str(spot_quote.get("timestamp") or "")[:10] != today.isoformat():
            self.log("No trading today (holiday): NIFTY price was not updated.")
            return
        self.prev_close = float((spot_quote.get("ohlc") or {}).get("close") or 0)
        self.warm_up()
        last_mark = 0.0
        spot = 0.0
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
                self.watch_position()
                if time.time() - last_mark >= LIVE_MARK_SECONDS:
                    self.mark_live(spot)
                    last_mark = time.time()
            except Exception as exc:  # keep the session alive; the next poll retries
                self.log(f"ERROR {type(exc).__name__}: {exc}")
                time.sleep(10)
            time.sleep(POLL_SECONDS)
        self.end_of_day(today)


# ===================================================================== entry points

def report(out_dir: Path = OUT_DIR) -> None:
    state = State.load(out_dir / "state.json")
    print("NIFTY INTRADAY OPTION SELLING PAPER ACCOUNT (virtual money)")
    print(f"  equity : Rs {state.equity():,.0f} ({(state.equity() / state.capital - 1) * 100:+.2f}%)   "
          f"booked Rs {state.realized:,.0f}   charges Rs {state.costs:,.0f}   trades today {state.trades_today}")
    for leg in state.legs:
        print(f"  open   : SOLD {leg.symbol} qty {leg.qty} @ {leg.entry:.2f}, now {leg.last:.2f}, "
              f"stop {state.stop:.2f}, target {state.target:.2f}")


def check() -> int:
    """The conditions on the last completed 5-minute candle, without trading."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    kite = connect(wait_until_close=False)
    candles = yahoo_candles(now_ist())
    prev_close = 0.0
    if kite:
        quote = kite.quotes([SPOT_KEY])[SPOT_KEY]
        prev_close = float((quote.get("ohlc") or {}).get("close") or 0)
    ind = indicators(candles)
    checks = checklist(ind, prev_close)
    print(f"Last completed 5-minute candle: {ind['time']:%d %b %H:%M}, close {ind['close']:,.2f}")
    for name, title in (("BULL", "BULLISH -> sell ATM PUT"), ("BEAR", "BEARISH -> sell ATM CALL")):
        print(f"\n{title}:")
        for text, ok in checks[name]:
            print(f"  {'✅' if ok else '❌'} {text}")
    side = signal(checks)
    print(f"\nSignal now: {'SELL ATM PUT' if side == 'BULL' else 'SELL ATM CALL' if side == 'BEAR' else 'none'}")
    if kite and side:
        spot = ltp(kite.quotes([SPOT_KEY])[SPOT_KEY])
        contract = pick_option(kite.nfo_instruments(OUT_DIR / "cache"), spot, "PE" if side == "BULL" else "CE",
                               now_ist().date())
        print(f"Contract: {contract['tradingsymbol']} (expiry {contract['expiry']}, lot {contract['lot_size']})")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--report", action="store_true", help="print the paper account and exit")
    parser.add_argument("--check", action="store_true", help="show the conditions now, without trading")
    args = parser.parse_args()
    if args.report:
        report()
        return 0
    if args.check:
        return check()
    if now_ist().weekday() >= 5:
        print("Weekend: nothing to do.")
        return 0
    kite = connect(wait_until_close=True, out_dir=OUT_DIR)
    if kite is None:
        print("No valid Zerodha session today; nothing was done.")
        return 1
    IntradayBot(kite).run_session()
    return 0


if __name__ == "__main__":
    os.environ.setdefault("SHIV_DISABLE_BACKGROUND_TASKS", "1")
    from strategies.trishul_nifty.paper_bot import run_logged
    sys.exit(run_logged(main, OUT_DIR))
