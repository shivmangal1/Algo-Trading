"""ALPHA green equity paper-trading bot: virtual money, live Zerodha prices, NO real orders.

Strategy "ALPHA green" (README.md in this folder), daily candles, long only, equity delivery.
Stocks checked: the latest Cash scanner result of the dashboard (cache/cash_scanner.json), plus the stocks held.
  BUY    every ALPHA box green except RS 123 and VWAP (EMA200 too for a new listing without one),
         RSI above 60 and the close above EMA50. The same test applies to every entry and re-entry.
  SELL   a close more than 1% below EMA50.

Account: Rs 10 lakh in 10 slots of Rs 1 lakh. At most 10 stocks are held; when more stocks qualify than
there are free slots, the ones with the highest RS 65 (strength against NIFTY over 65 days) are bought.

Each trading day the bot decides at 3:20 pm, using the 3:20 price as today's close: sells first, then
buys with the freed slots. Paper fills: BUY at the best ask, SELL at the best bid (LTP if the book is
empty). Charges: equity delivery estimate (STT, stamp duty, exchange fees, DP charge; no brokerage).

Prices: Yahoo Finance daily history (cached in data/) plus today's candle from Zerodha quotes.
This file contains no order-placement code. It only reads prices.

Usage (from the project root):
    python backend/strategies/alpha/paper_bot.py            # run today's session (scheduled for 9:00)
    python backend/strategies/alpha/paper_bot.py --report   # print the paper account
    python backend/strategies/alpha/paper_bot.py --check    # test the Zerodha login, universe and quotes
    python backend/strategies/alpha/paper_bot.py --scan     # what the bot would do right now (changes nothing)

Files: paper_trading/alpha_green/ (state.json, trades.csv, daily.csv, live.json, signals.json, bot.log)
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import os
import sys
import time
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time as dt_time, timedelta
from pathlib import Path
from typing import Any, Sequence

BACKEND_DIR = Path(__file__).resolve().parents[2]
ROOT_DIR = BACKEND_DIR.parent
for extra in (BACKEND_DIR, BACKEND_DIR / "scripts"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from indian_time import now_ist  # noqa: E402
from indicator.alpha import Candle  # noqa: E402
from strategies.alpha import backtest as bt  # noqa: E402
from strategies.trishul_nifty.paper_bot import API, Kite, connect, fill_price, ltp  # noqa: E402

OUT_DIR = Path(os.getenv("ALPHA_GREEN_PAPER_DIR") or ROOT_DIR / "paper_trading" / "alpha_green")
OUT_DIR_1M = ROOT_DIR / "paper_trading" / "alpha_green_1m"     # test account: decisions every minute
CAPITAL = 1_000_000.0
SLOTS = 10
SLOT_SIZE = CAPITAL / SLOTS
NIFTY_KEY = "NSE:NIFTY 50"
SCANNER_FILE = ROOT_DIR / "cache" / "cash_scanner.json"   # the dashboard's Cash scanner result: the stocks to check
SCANNER_STALE_DAYS = 5
INDEX_FUTURES = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "NIFTYFPI", "SENSEX", "BANKEX"}
HISTORY_CANDLES = 1000          # daily candles fed to ALPHA (EMA200 is settled well within this)
MARKET_OPEN = dt_time(9, 16)
DECISION_TIME = dt_time(15, 20)
MARKET_CLOSE = dt_time(15, 30)
POLL_SECONDS = 5.0
LIVE_MARK_SECONDS = 60.0
HISTORY_RETRY_TIME = dt_time(15, 5)   # last try to get the previous session from Yahoo before the 3:20 decision

# Equity delivery charges (Zerodha: no brokerage on delivery). Rough estimate per order.
STT = 0.001                     # both sides
STAMP_DUTY = 0.00015            # buy side
EXCHANGE_AND_GST = 0.0000345    # NSE transaction charge + SEBI fee, with 18% GST
DP_CHARGE = 15.93               # per stock sold


# ===================================================================== rules (pure, tested)

def charges(value: float, side: str) -> float:
    cost = value * (STT + EXCHANGE_AND_GST)
    cost += value * STAMP_DUTY if side == "BUY" else DP_CHARGE
    return round(cost, 2)


def quantity(price: float, cash: float, slot: float = SLOT_SIZE) -> int:
    """Shares for one slot, leaving room for the buy charges; 0 when one share costs more than the slot."""
    if price <= 0:
        return 0
    budget = min(slot, cash)
    return max(0, math.floor(budget / (price * (1 + STT + STAMP_DUTY + EXCHANGE_AND_GST))))


def today_candle(quote: dict, day: date) -> Candle | None:
    """Today's daily candle so far from a Zerodha quote; its close is the current price."""
    price = ltp(quote)
    if price <= 0:
        return None
    ohlc = quote.get("ohlc") or {}
    open_ = float(ohlc.get("open") or price)
    high = max(float(ohlc.get("high") or price), price)
    low = min(float(ohlc.get("low") or price), price)
    return Candle(datetime(day.year, day.month, day.day), open_, high, low, price, float(quote.get("volume") or 0))


def with_today(history: Sequence[Candle], candle: Candle | None, day: date) -> list[Candle]:
    """Completed daily candles before `day` (the last HISTORY_CANDLES), plus today's candle."""
    past = [c for c in history if c.timestamp.date() < day][-HISTORY_CANDLES:]
    return past + ([candle] if candle else [])


def snapshot(row: bt.Row) -> dict[str, Any]:
    """What the bot needs from today's ALPHA row."""
    red = [x for x in bt.alpha_red(row) if x != "VWAP"]
    return {
        "date": row["timestamp"].date().isoformat(), "close": row["close"], "ema50": row["ema50"],
        "rsi": row["rsi"], "rs65": row["rs65"], "red": red,
        "buy": bt.buy_signal(row), "exit": bt.exit_signal(row),
    }


def plan(held: Sequence[str], signals: dict[str, dict], slots: int = SLOTS) -> tuple[list[str], list[str], list[str]]:
    """(sell, buy, waiting): held stocks to sell, stocks to buy in order, and qualifying stocks left without a slot.

    Sells come first and free their slots. Candidates are ranked by RS 65, strongest first."""
    sell = [s for s in held if signals.get(s, {}).get("exit")]
    keep = [s for s in held if s not in sell]
    candidates = sorted((s for s, v in signals.items() if v.get("buy") and s not in held),
                        key=lambda s: -(signals[s].get("rs65") or 0.0))
    free = max(0, slots - len(keep))
    return sell, candidates[:free], candidates[free:]


# ===================================================================== state

@dataclass
class Position:
    symbol: str
    qty: int
    entry: float
    opened: str
    last: float = 0.0
    ema50: float = 0.0
    entry_note: str = ""
    prev_close: float = 0.0          # yesterday's close, for today's P&L on the dashboard
    # Shape shared with the option bots, so the dashboard can list positions as "legs".
    role: str = "ALPHA"
    kind: str = "EQ"
    strike: float | None = None
    expiry: str = ""
    side: int = 1

    @property
    def key(self) -> str:
        return f"NSE:{self.symbol}"

    @property
    def exit_level(self) -> float:
        return round(self.ema50 * (1 - bt.EXIT_BUFFER), 2)


@dataclass
class State:
    capital: float = CAPITAL
    realized: float = 0.0           # booked P&L after all charges
    costs: float = 0.0
    legs: list[Position] = field(default_factory=list)
    started: str = ""
    last_decision: str = ""

    @classmethod
    def load(cls, path: Path) -> "State":
        if not path.exists():
            return cls(started=now_ist().isoformat(timespec="seconds"))
        data = json.loads(path.read_text(encoding="utf-8"))
        known = set(Position.__dataclass_fields__)
        return cls(capital=data.get("capital", CAPITAL), realized=data.get("realized", 0.0),
                   costs=data.get("costs", 0.0), started=data.get("started", ""),
                   last_decision=data.get("last_decision", ""),
                   legs=[Position(**{k: v for k, v in leg.items() if k in known}) for leg in data.get("legs", [])])

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "strategy": "ALPHA green", "capital": self.capital, "slots": SLOTS, "slot_size": SLOT_SIZE,
            "realized": round(self.realized, 2), "costs": round(self.costs, 2), "started": self.started,
            "last_decision": self.last_decision, "cash": round(self.cash(), 2), "invested": round(self.invested(), 2),
            "legs": [{**asdict(p), "exit_level": p.exit_level} for p in self.legs],
            "saved_at": now_ist().isoformat(timespec="seconds"),
        }
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        temporary.replace(path)

    def invested(self) -> float:
        return sum(p.entry * p.qty for p in self.legs)

    def cash(self) -> float:
        return self.capital + self.realized - self.invested()

    def unrealized(self) -> float:
        return sum((p.last - p.entry) * p.qty for p in self.legs)

    def equity(self) -> float:
        return self.capital + self.realized + self.unrealized()

    def held(self) -> list[str]:
        return [p.symbol for p in self.legs]


# ===================================================================== market data

def fno_universe(kite: Kite, cache_dir: Path) -> list[str]:
    """Every stock with futures on NFO (index futures left out). Cached for the day; the last list is kept
    in universe.txt so --scan works without a Zerodha login."""
    cache = cache_dir / f"nfo_{now_ist():%Y-%m-%d}.csv"
    if not cache.exists():
        cache_dir.mkdir(parents=True, exist_ok=True)
        response = kite.session.get(f"{API}/instruments/NFO", timeout=90)
        response.raise_for_status()
        cache.write_text(response.text, encoding="utf-8")
        for old in cache_dir.glob("nfo_*.csv"):
            if old != cache:
                old.unlink(missing_ok=True)
    names = sorted({row["name"].upper() for row in csv.DictReader(io.StringIO(cache.read_text(encoding="utf-8")))
                    if row.get("instrument_type") == "FUT" and row.get("segment") == "NFO-FUT"} - INDEX_FUTURES)
    (cache_dir / "universe.txt").write_text("\n".join(names), encoding="utf-8")
    return names


def scanner_universe(path: Path | None = None) -> tuple[list[str], str]:
    """The stocks in the dashboard's Cash scanner result (cache/cash_scanner.json), and that scan's session date.
    The scanner is run from the dashboard's Scanner page; the bot uses its latest saved result."""
    path = path or SCANNER_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], ""
    names = sorted({str(m.get("symbol") or "").upper() for m in data.get("matches", [])} - {""})
    return names, str(data.get("session") or data.get("scannedAt") or "")[:10]


def saved_universe(cache_dir: Path) -> list[str]:
    path = cache_dir / "universe.txt"
    return path.read_text(encoding="utf-8").split() if path.exists() else []


def load_history(names: Sequence[str], log=print, refresh: bool = False) -> dict[str, list[Candle]]:
    """Yahoo daily candles for each stock (cached for 20 hours); stocks Yahoo cannot find are skipped."""
    history: dict[str, list[Candle]] = {}
    missing = []
    for name in names:
        try:
            history[name] = bt.download(name, refresh)
        except (SystemExit, Exception):  # renamed / delisted / not on Yahoo
            missing.append(name)
    if missing:
        log(f"No Yahoo history for {len(missing)} stocks (skipped): {', '.join(missing)}")
    return history


BENCH_NAME = "^NSEI"


def session_day(quotes: dict[str, dict]) -> date | None:
    """The trading day the quotes belong to (before 9:15 they still show the previous session)."""
    days = Counter(str(q.get("last_trade_time") or "")[:10] for k, q in quotes.items() if k != NIFTY_KEY)
    days.pop("", None)
    return date.fromisoformat(days.most_common(1)[0][0]) if days else None


def load_recorded(path: Path) -> dict[str, list[Candle]]:
    """Daily candles the bot saved from Zerodha quotes, by symbol (^NSEI for NIFTY)."""
    out: dict[str, list[Candle]] = {}
    if path.exists():
        with path.open(newline="", encoding="utf-8") as handle:
            for r in csv.DictReader(handle):
                out.setdefault(r["symbol"], []).append(Candle(datetime.fromisoformat(r["date"]), float(r["open"]),
                                                             float(r["high"]), float(r["low"]), float(r["close"]),
                                                             float(r["volume"] or 0)))
    for candles in out.values():
        candles.sort(key=lambda c: c.timestamp)
    return out


def record_session(path: Path, quotes: dict[str, dict], day: date, keep_days: int = 40) -> int:
    """Save `day`'s candle for every quoted stock and NIFTY (replacing that day's earlier save)."""
    rows = {}
    if path.exists():
        with path.open(newline="", encoding="utf-8") as handle:
            rows = {(r["symbol"], r["date"]): r for r in csv.DictReader(handle)}
    count = 0
    for key, quote in quotes.items():
        candle = today_candle(quote, day)
        if candle is None:
            continue
        symbol = BENCH_NAME if key == NIFTY_KEY else key.split(":", 1)[1]
        rows[(symbol, day.isoformat())] = {"symbol": symbol, "date": day.isoformat(), "open": candle.open,
                                           "high": candle.high, "low": candle.low, "close": candle.close,
                                           "volume": candle.volume}
        count += 1
    dates = sorted({d for _, d in rows})[-keep_days:]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["symbol", "date", "open", "high", "low", "close", "volume"])
        writer.writeheader()
        writer.writerows(r for (_, d), r in sorted(rows.items()) if d in dates)
    return count


def merge(yahoo: list[Candle], recorded: list[Candle] | None) -> list[Candle]:
    """Yahoo history plus the recorded candles for days Yahoo does not have yet."""
    if not recorded:
        return yahoo
    last = yahoo[-1].timestamp if yahoo else datetime.min
    return yahoo + [c for c in recorded if c.timestamp > last]


def evaluate(history: dict[str, list[Candle]], benchmark: list[Candle], quotes: dict[str, dict],
             day: date) -> dict[str, dict]:
    """Today's signals for every stock with a live price. Without quotes (scan with no login) the last
    Yahoo candle is used as it stands."""
    bench_today = today_candle(quotes.get(NIFTY_KEY, {}), day) if quotes else None
    bench = with_today(benchmark, bench_today, day) if quotes else benchmark[-HISTORY_CANDLES:]
    signals: dict[str, dict] = {}
    for name, candles in history.items():
        if quotes:
            candle = today_candle(quotes.get(f"NSE:{name}", {}), day)
            if candle is None:
                continue
            series = with_today(candles, candle, day)
        else:
            series = list(candles[-HISTORY_CANDLES:])
        if len(series) < 60:
            continue
        signals[name] = snapshot(bt.analyse(series, bench)[-1])
    return signals


# ===================================================================== bot

class PaperBot:
    def __init__(self, kite: Kite, out_dir: Path = OUT_DIR) -> None:
        self.kite = kite
        self.out = out_dir
        self.out.mkdir(parents=True, exist_ok=True)
        self.state_path = self.out / "state.json"
        self.state = State.load(self.state_path)
        self.history: dict[str, list[Candle]] = {}
        self.benchmark: list[Candle] = []
        self.names: list[str] = []
        self.every: float | None = None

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
    @property
    def candle_file(self) -> Path:
        return self.out / "candles.csv"

    def prepare(self) -> None:
        """Yahoo history for every F&O stock, plus the candles Yahoo has not published yet. Before 9:15 the
        quotes still hold the previous session's full candle, which is saved first."""
        universe, scanned = scanner_universe()
        if not universe:
            self.log("WARNING: no Cash scanner result (cache/cash_scanner.json). Run the Cash scan from the dashboard; "
                     "only the stocks already held are checked today.")
        else:
            self.log(f"Stocks to check: {len(universe)} from the Cash scanner (session {scanned}).")
            if scanned and (now_ist().date() - date.fromisoformat(scanned)).days > SCANNER_STALE_DAYS:
                self.log(f"WARNING: the Cash scan is from {scanned}. Run it again from the dashboard's Scanner page.")
        names = sorted(set(universe) | set(self.state.held()))
        quotes = self.kite.quotes([NIFTY_KEY] + [f"NSE:{n}" for n in names])
        previous = session_day(quotes)
        if previous and previous < now_ist().date():
            saved = record_session(self.candle_file, quotes, previous)
            self.log(f"Saved {previous:%d %b} candles of {saved} symbols from Zerodha.")
        self.names = names
        self.load(refresh=False)
        if self.history_gap():
            self.log("The cached history misses the last session: downloading it again from Yahoo...")
            self.load(refresh=True)
        if self.history_gap():
            self.log(f"WARNING: no candle for {self.history_gap():%d %b} yet; ALPHA will skip that day.")

    def load(self, refresh: bool) -> None:
        self.log(f"Loading daily history for {len(self.names)} stocks (Yahoo Finance{', fresh' if refresh else ''})...")
        recorded = load_recorded(self.candle_file)
        self.benchmark = merge(bt.download(bt.BENCHMARK, refresh), recorded.get(BENCH_NAME))
        self.history = {n: merge(c, recorded.get(n)) for n, c in load_history(self.names, self.log, refresh).items()}
        today = now_ist().date()
        latest = Counter(max((c.timestamp.date() for c in s if c.timestamp.date() < today), default=None)
                         for s in self.history.values())
        common = latest.most_common(1)[0][0] if latest else None
        self.log(f"History ready for {len(self.history)} stocks, most up to {common:%d %b %Y}." if common else "No history.")

    def history_gap(self) -> date | None:
        """The last weekday before today when the completed history has no candle for it (holidays look like gaps too)."""
        day = now_ist().date()
        previous = day - timedelta(days=1)
        while previous.weekday() >= 5:
            previous -= timedelta(days=1)
        def missing(candles: Sequence[Candle]) -> bool:
            done = [c.timestamp.date() for c in candles if c.timestamp.date() < day]
            return not done or done[-1] < previous
        stale = sum(missing(c) for c in self.history.values())
        return previous if missing(self.benchmark) or stale * 2 > len(self.history) else None

    # -------------------------------------------------- trading
    def buy(self, symbol: str, quote: dict, signal: dict, how: str = "") -> None:
        price = fill_price(quote, "BUY")
        qty = quantity(price, self.state.cash())
        if qty < 1:
            self.log(f"SKIP BUY {symbol}: one share at {price:,.2f} does not fit a slot / the cash left.")
            return
        value = price * qty
        cost = charges(value, "BUY")
        self.state.realized -= cost
        self.state.costs += cost
        note = f"ALPHA green, RSI {signal['rsi']:.1f}, RS65 {signal['rs65']:+.1f}%" + (f", {how}" if how else "")
        self.state.legs.append(Position(symbol, qty, price, now_ist().isoformat(timespec="seconds"), price,
                                        signal["ema50"] or 0.0, note,
                                        float((quote.get("ohlc") or {}).get("close") or 0)))
        self._ledger({"time": now_ist().isoformat(timespec="seconds"), "action": "BUY", "symbol": symbol, "qty": qty,
                      "price": price, "value": round(value, 2), "charges": cost, "pnl": "", "reason": note,
                      "equity": round(self.state.equity(), 2)})
        self.log(f"BUY  {symbol} {qty} @ {price:,.2f} = Rs {value:,.0f} ({note}); exit below {self.state.legs[-1].exit_level:,.2f}")

    def buy_now(self, symbols: list[str]) -> None:
        """Buy these stocks right away at live prices (asked for by hand), after checking each against the rule."""
        today = now_ist().date()
        names = [s.upper() for s in symbols]
        quotes = self.kite.quotes([NIFTY_KEY] + [f"NSE:{n}" for n in names])
        if session_day(quotes) != today:
            raise RuntimeError("the market is not open today: no live prices to buy at")
        signals = evaluate({n: self.history[n] for n in names if n in self.history}, self.benchmark, quotes, today)
        for name in names:
            signal = signals.get(name)
            if name in self.state.held():
                self.log(f"MANUAL BUY {name}: already held, skipped.")
            elif signal is None:
                self.log(f"MANUAL BUY {name}: no price or history, skipped.")
            elif not signal["buy"]:
                self.log(f"MANUAL BUY {name}: does not meet the ALPHA green rule now ({', '.join(signal['red']) or 'RSI/EMA50'}), skipped.")
            elif len(self.state.legs) >= SLOTS:
                self.log(f"MANUAL BUY {name}: all {SLOTS} slots are full, skipped.")
            else:
                self.buy(name, quotes.get(f"NSE:{name}", {}), signal, "manual buy (asked by hand)")
        self.state.save(self.state_path)

    def sell(self, position: Position, quote: dict, reason: str) -> None:
        price = fill_price(quote, "SELL") or position.last
        value = price * position.qty
        cost = charges(value, "SELL")
        pnl = (price - position.entry) * position.qty
        self.state.realized += pnl - cost
        self.state.costs += cost
        self.state.legs.remove(position)
        self._ledger({"time": now_ist().isoformat(timespec="seconds"), "action": "SELL", "symbol": position.symbol,
                      "qty": position.qty, "price": price, "value": round(value, 2), "charges": cost,
                      "pnl": round(pnl - cost, 2), "reason": reason, "equity": round(self.state.equity(), 2)})
        self.log(f"SELL {position.symbol} {position.qty} @ {price:,.2f}: P&L Rs {pnl - cost:+,.0f} "
                 f"({(price / position.entry - 1) * 100:+.1f}%), {reason}")

    def decide(self, today: date) -> None:
        names = sorted(self.history)
        quotes = self.kite.quotes([NIFTY_KEY] + [f"NSE:{n}" for n in names])
        if session_day(quotes) != today:
            raise RuntimeError(f"quotes are from {session_day(quotes)}, not today; retrying")
        started = time.time()
        signals = evaluate(self.history, self.benchmark, quotes, today)
        sell, buy, waiting = plan(self.state.held(), signals)
        self.log(f"{now_ist():%H:%M} DECISION: {len(signals)} stocks checked in {time.time() - started:.0f}s; "
                 f"{sum(v['buy'] for v in signals.values())} qualify; sell {len(sell)}, buy {len(buy)}, "
                 f"{len(waiting)} without a free slot.")
        for position in list(self.state.legs):
            signal = signals.get(position.symbol)
            if signal:
                position.ema50 = signal["ema50"] or position.ema50
            if position.symbol in sell:
                self.sell(position, quotes.get(position.key, {}),
                          f"close {signal['close']:,.2f} more than 1% below EMA50 {signal['ema50']:,.2f}")
        for symbol in buy:
            self.buy(symbol, quotes.get(f"NSE:{symbol}", {}), signals[symbol])
        self.state.last_decision = today.isoformat()
        self.state.save(self.state_path)
        board = {
            "date": today.isoformat(), "time": now_ist().isoformat(timespec="seconds"),
            "checked": len(signals), "sold": sell, "bought": buy,
            "waiting": [{"symbol": s, "rs65": signals[s]["rs65"], "rsi": signals[s]["rsi"], "close": signals[s]["close"]}
                        for s in waiting],
            "near": sorted(({"symbol": s, "red": v["red"], "rsi": v["rsi"], "rs65": v["rs65"]}
                            for s, v in signals.items() if not v["buy"] and len(v["red"]) <= 1 and s not in self.state.held()),
                           key=lambda x: -(x["rs65"] or 0))[:20],
        }
        (self.out / "signals.json").write_text(json.dumps(board, indent=1), encoding="utf-8")

    # -------------------------------------------------- marking
    def mark_live(self) -> None:
        quotes = self.kite.quotes([NIFTY_KEY] + [p.key for p in self.state.legs])
        for position in self.state.legs:
            quote = quotes.get(position.key, {})
            price = ltp(quote)
            if price > 0:
                position.last = price
            previous = float((quote.get("ohlc") or {}).get("close") or 0)
            if previous > 0:
                position.prev_close = previous
        self.state.save(self.state_path)
        live = {"time": now_ist().isoformat(timespec="seconds"), "spot": ltp(quotes.get(NIFTY_KEY, {})),
                "unrealized": round(self.state.unrealized(), 2), "equity": round(self.state.equity(), 2),
                "cash": round(self.state.cash(), 2), "positions": len(self.state.legs)}
        (self.out / "live.json").write_text(json.dumps(live), encoding="utf-8")

    def log_live(self, today: date) -> None:
        """One line a minute for the dashboard's live log."""
        state = self.state
        held = ", ".join(f"{p.symbol} {(p.last / p.entry - 1) * 100:+.1f}%" for p in state.legs[:10]) or "no stocks"
        wait = "" if state.last_decision == today.isoformat() else f" · decision at {DECISION_TIME:%H:%M}"
        if self.every:
            wait = " · checks every minute"
        self.log(f"LIVE: {len(state.legs)}/{SLOTS} held ({held}) · open P&L Rs {state.unrealized():+,.0f} · "
                 f"equity Rs {state.equity():,.0f}{wait}")

    def end_of_day(self, today: date) -> None:
        self.mark_live()
        quotes = self.kite.quotes([NIFTY_KEY] + [f"NSE:{n}" for n in sorted(self.history)])
        if session_day(quotes) == today:  # tomorrow's run replaces these with the final closes before 9:15
            record_session(self.candle_file, quotes, today)
        spot = ltp(self.kite.quotes([NIFTY_KEY]).get(NIFTY_KEY, {}))
        equity = self.state.equity()
        row = {"date": today.isoformat(), "nifty": spot, "positions": len(self.state.legs),
               "invested": round(self.state.invested(), 2), "cash": round(self.state.cash(), 2),
               "realized": round(self.state.realized, 2), "unrealized": round(self.state.unrealized(), 2),
               "costs": round(self.state.costs, 2), "equity": round(equity, 2),
               "return_pct": round((equity / self.state.capital - 1) * 100, 2)}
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
        self.state.save(self.state_path)
        self.log(f"END OF DAY: equity Rs {equity:,.0f} ({row['return_pct']:+.2f}%), {len(self.state.legs)} stocks held.")

    # -------------------------------------------------- session
    def market_open_today(self, today: date) -> bool:
        stamp = str(self.kite.quotes([NIFTY_KEY]).get(NIFTY_KEY, {}).get("timestamp") or "")
        return stamp[:10] == today.isoformat()

    def run_session(self, every: float | None = None) -> None:
        """Today's session. Normally one decision at 3:20 pm; with `every` (seconds) a decision that often (test account)."""
        self.every = every
        today = now_ist().date()
        if today.weekday() >= 5:
            self.log("Weekend: nothing to do.")
            return
        if now_ist().time() >= MARKET_CLOSE:
            self.log("Market already closed: nothing to do today.")
            return
        self.log("Session started (ALPHA green, paper trading, virtual money, no real orders).")
        self.prepare()
        while now_ist().time() < MARKET_OPEN:
            time.sleep(20)
        if not self.market_open_today(today):
            self.log("No trading today (holiday): NIFTY price was not updated.")
            return
        last_mark = last_decide = 0.0
        refreshed = False
        while now_ist().time() < MARKET_CLOSE:
            try:
                if not refreshed and now_ist().time() >= HISTORY_RETRY_TIME and self.history_gap():
                    refreshed = True       # Yahoo usually publishes the last session during the day
                    self.load(refresh=True)
                if every:
                    if time.time() - last_decide >= every:
                        last_decide = time.time()
                        self.decide(today)
                        last_mark = 0.0    # show the new positions' prices right away
                elif now_ist().time() >= DECISION_TIME and self.state.last_decision != today.isoformat():
                    self.decide(today)
                if time.time() - last_mark >= LIVE_MARK_SECONDS:
                    self.mark_live()
                    last_mark = time.time()
                    self.log_live(today)
            except Exception as exc:  # keep the session alive; the next poll retries
                self.log(f"ERROR {type(exc).__name__}: {exc}")
                time.sleep(15)
            time.sleep(POLL_SECONDS)
        self.end_of_day(today)


# ===================================================================== entry points

def report(out_dir: Path = OUT_DIR) -> None:
    state = State.load(out_dir / "state.json")
    print("ALPHA GREEN PAPER ACCOUNT (equity, virtual money)")
    print(f"  started          : {state.started or '-'}")
    print(f"  virtual capital  : Rs {state.capital:,.0f} in {SLOTS} slots of Rs {SLOT_SIZE:,.0f}")
    print(f"  equity           : Rs {state.equity():,.0f}  ({(state.equity() / state.capital - 1) * 100:+.2f}%)")
    print(f"  cash             : Rs {state.cash():,.0f}   booked P&L: Rs {state.realized:,.0f}   charges: Rs {state.costs:,.0f}")
    print(f"  last decision    : {state.last_decision or '-'}")
    print(f"  holdings ({len(state.legs)}/{SLOTS}):" + ("" if state.legs else " none"))
    for p in state.legs:
        pnl = (p.last - p.entry) * p.qty
        print(f"    {p.symbol:12} qty {p.qty:5}  entry {p.entry:10,.2f}  last {p.last:10,.2f}  "
              f"P&L {pnl:+10,.0f}  exit below {p.exit_level:,.2f}  since {p.opened[:10]}")


def scan(out_dir: Path = OUT_DIR) -> int:
    """Today's signals, without changing the paper account."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    kite = connect(wait_until_close=False)
    universe, scanned = scanner_universe()
    source = "Zerodha live prices" if kite else "Yahoo only (no Zerodha login): last Yahoo candle"
    if not universe:
        print("No Cash scanner result yet: run the Cash scan from the dashboard's Scanner page, then --scan again.")
        return 1
    state = State.load(out_dir / "state.json")
    names = sorted(set(universe) | set(state.held()))
    print(f"Scanning {len(names)} stocks from the Cash scanner (session {scanned}; {source})...")
    recorded = load_recorded(out_dir / "candles.csv")
    history = {n: merge(c, recorded.get(n)) for n, c in load_history(names, refresh=kite is None).items()}
    quotes = kite.quotes([NIFTY_KEY] + [f"NSE:{n}" for n in history]) if kite else {}
    day = session_day(quotes) or now_ist().date()
    if quotes:
        print(f"Prices of the {day:%a %d %b} session{' so far' if day == now_ist().date() else ' (market not open yet)'}.")
    benchmark = merge(bt.download(bt.BENCHMARK, refresh=kite is None), recorded.get(BENCH_NAME))
    started = time.time()
    signals = evaluate(history, benchmark, quotes, day)
    sell, buy, waiting = plan(state.held(), signals)
    print(f"{len(signals)} stocks evaluated in {time.time() - started:.0f}s; {sum(v['buy'] for v in signals.values())} "
          f"meet the BUY rule today.\n")
    print(f"Held: {', '.join(state.held()) or 'none'}. Would SELL: {', '.join(sell) or 'none'}.")
    print(f"Would BUY ({len(buy)}): {', '.join(buy) or 'none'}")
    print(f"Qualify but no free slot ({len(waiting)}): {', '.join(waiting) or 'none'}\n")
    ranked = sorted((s for s, v in signals.items() if v["buy"]), key=lambda s: -(signals[s]["rs65"] or 0))
    print(f"{'Stock':<12}{'Date':>12}{'Close':>11}{'EMA50':>11}{'RSI':>7}{'RS65':>9}")
    for s in ranked:
        v = signals[s]
        print(f"{s:<12}{v['date']:>12}{v['close']:>11,.2f}{v['ema50']:>11,.2f}{v['rsi']:>7.1f}{v['rs65']:>+8.1f}%")
    return 0


# -------------------------------------------------- test run in the live market

TEST_BACKUP = "test_backup"
TEST_FILES = ("state.json", "trades.csv", "live.json", "signals.json", "daily.csv", "bot.log", "candles.csv")
TEST_LATEST_END = dt_time(15, 10)    # a test must give the account back before the real 3:20 decision


def backup_account(out_dir: Path = OUT_DIR) -> Path:
    """Copy the paper account aside before a test run (kept if a backup already exists: never overwrite it)."""
    folder = out_dir / TEST_BACKUP
    if folder.exists():
        return folder
    folder.mkdir(parents=True)
    present = [name for name in TEST_FILES if (out_dir / name).exists()]
    for name in present:
        (folder / name).write_bytes((out_dir / name).read_bytes())
    (folder / "manifest.json").write_text(json.dumps({"files": present, "saved_at": now_ist().isoformat(timespec="seconds")}),
                                          encoding="utf-8")
    return folder


def restore_account(out_dir: Path = OUT_DIR) -> bool:
    """Put the paper account back exactly as it was before the test (files the test created are removed)."""
    folder = out_dir / TEST_BACKUP
    manifest = folder / "manifest.json"
    if not manifest.exists():
        return False
    present = set(json.loads(manifest.read_text(encoding="utf-8"))["files"])
    for name in TEST_FILES:
        target = out_dir / name
        if name in present:
            target.write_bytes((folder / name).read_bytes())
        elif target.exists():
            target.unlink()
    for item in folder.iterdir():
        item.unlink()
    folder.rmdir()
    return True


def test_now(minutes: int, out_dir: Path = OUT_DIR) -> int:
    """Run the 3:20 decision right now on live prices, keep marking prices every minute, then restore the account."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    now = now_ist()
    if now.weekday() >= 5 or not (MARKET_OPEN <= now.time() < TEST_LATEST_END):
        print(f"A test runs only while the market is open, before {TEST_LATEST_END:%H:%M} (the real decision is at 3:20 pm).")
        return 1
    kite = connect(wait_until_close=False)
    if kite is None:
        print("Zerodha session is NOT valid. Log in from the dashboard first.")
        return 1
    folder = backup_account(out_dir)
    end = min(time.time() + minutes * 60,
              datetime.combine(now.date(), TEST_LATEST_END, tzinfo=now.tzinfo).timestamp())
    bot = PaperBot(kite, out_dir)
    bot.log(f"TEST RUN: the paper account was copied to {folder.name}/ and is restored at "
            f"{datetime.fromtimestamp(end, now.tzinfo):%H:%M}. Virtual money, no real orders.")
    try:
        bot.prepare()
        bot.decide(now.date())
        while time.time() < end:
            try:
                bot.mark_live()
                bot.log_live(now.date())
            except Exception as exc:  # keep going; the next minute retries
                bot.log(f"ERROR {type(exc).__name__}: {exc}")
            time.sleep(LIVE_MARK_SECONDS)
    except KeyboardInterrupt:
        bot.log("TEST RUN interrupted (Ctrl+C).")
    except BaseException as exc:
        bot.log(f"TEST RUN stopped by {type(exc).__name__}: {exc}")
        raise
    finally:
        restore_account(out_dir)
        print("Test finished: the paper account is back as it was before the test.")
    return 0


def check() -> int:
    kite = connect(wait_until_close=False)
    if kite is None:
        print("Zerodha session is NOT valid. Log in from the dashboard, then run --check again.")
        return 1
    universe, scanned = scanner_universe()
    quotes = kite.quotes([NIFTY_KEY] + [f"NSE:{n}" for n in universe])
    priced = sum(1 for n in universe if ltp(quotes.get(f"NSE:{n}", {})) > 0)
    print("Zerodha session valid.")
    print(f"Cash scanner stocks: {len(universe)} (session {scanned or '-'}); live prices for {priced}. "
          f"NIFTY {ltp(quotes.get(NIFTY_KEY, {})):,.2f}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--report", action="store_true", help="print the paper account and exit")
    parser.add_argument("--check", action="store_true", help="test the Zerodha session, F&O list and quotes")
    parser.add_argument("--scan", action="store_true", help="show today's signals without trading")
    parser.add_argument("--test-now", type=int, metavar="MINUTES", nargs="?", const=30,
                        help="test in the live market: decide now, show live positions for MINUTES (default 30), "
                             "then restore the paper account")
    parser.add_argument("--restore", action="store_true", help="restore the paper account saved by --test-now")
    parser.add_argument("--every-minute", action="store_true",
                        help="the 1-minute test account (paper_trading/alpha_green_1m): the same rules checked every minute")
    parser.add_argument("--buy", nargs="+", metavar="SYMBOL",
                        help="buy these stocks now at live prices in the paper account (each must meet the rule); "
                             "stop the running bot first, it keeps the account in memory")
    args = parser.parse_args()
    if args.buy:
        kite = connect(wait_until_close=False)
        if kite is None:
            print("Zerodha session is NOT valid. Log in from the dashboard first.")
            return 1
        bot = PaperBot(kite)
        bot.names = sorted({s.upper() for s in args.buy} | set(bot.state.held()))
        bot.load(refresh=False)
        if bot.history_gap():
            bot.load(refresh=True)
        bot.buy_now(args.buy)
        report()
        return 0
    if args.every_minute:
        if now_ist().weekday() >= 5:
            print("Weekend: nothing to do.")
            return 0
        kite = connect(wait_until_close=True, out_dir=OUT_DIR_1M)
        if kite is None:
            print("No valid Zerodha session today; nothing was done.")
            return 1
        PaperBot(kite, OUT_DIR_1M).run_session(every=60.0)
        return 0
    if args.restore:
        print("Paper account restored." if restore_account() else "No test backup to restore.")
        return 0
    if args.test_now is not None:
        return test_now(args.test_now)
    if args.report:
        report()
        return 0
    if args.check:
        return check()
    if args.scan:
        return scan()
    if now_ist().weekday() >= 5:
        print("Weekend: nothing to do.")
        return 0
    kite = connect(wait_until_close=True, out_dir=OUT_DIR)
    if kite is None:
        print("No valid Zerodha session today; nothing was done.")
        return 1
    PaperBot(kite).run_session()
    return 0


if __name__ == "__main__":
    os.environ.setdefault("SHIV_DISABLE_BACKGROUND_TASKS", "1")
    from strategies.trishul_nifty.paper_bot import run_logged
    sys.exit(run_logged(main, OUT_DIR_1M if "--every-minute" in sys.argv else OUT_DIR))
