"""Straddle Trend LIVE bot: the paper bot's rules, with REAL Zerodha orders (NFO, NRML, 1 lot).

REAL MONEY. Every rule, time and limit is the paper bot's (paper_bot.py): iron fly with 1000-point wings, 2 rolls,
then up to 2 futures hedges, time exit 7 days before expiry, hard stop -Rs 40,000. Only the fills differ:

    ORDERS     a LIMIT order at the touch (ask to buy, bid to sell). Not filled in LIMIT_WAIT_SECONDS: it is cancelled
               and the rest is sent as a MARKET order with Zerodha's market protection. The fill price recorded is
               the broker's average price. Wings are bought before the short legs are sold; on an exit the short
               legs are bought back first (the paper bot's order), so the account is never naked short.
    SAVED      the account (state.json) is saved after every real fill, so a crash never loses one.
    HALT       an order rejected or not filled, or any error after an order was sent: the bot writes halt.json,
               logs HALTED and stops trading. It will not trade again until the halt is cleared from the dashboard
               (after checking the positions in Kite).
    CHECK      at start, the open legs are compared with the Zerodha positions; a leg missing in Kite halts the bot.

Its account is separate from the paper bot's: paper_trading/straddle_trend_live/. The two can run side by side.

Run (from the project root):
    python backend/strategies/straddle_trend/live_bot.py            # today's session, until 3:30 pm
    python backend/strategies/straddle_trend/live_bot.py --check    # rules + Zerodha positions check; no order
    python backend/strategies/straddle_trend/live_bot.py --exit     # close every open leg NOW with real orders
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[2]
ROOT_DIR = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from indian_time import now_ist  # noqa: E402
from order import OrderManager  # noqa: E402  (static-IP session, Zerodha market protection)
from strategies.straddle_trend.paper_bot import StraddleTrendBot  # noqa: E402
from strategies.trishul_nifty.paper_bot import API, Kite, Leg, connect, credentials, fill_price, ltp  # noqa: E402

OUT_DIR = Path(os.getenv("STRADDLE_TREND_LIVE_DIR") or ROOT_DIR / "paper_trading" / "straddle_trend_live")
HALT_FILE = "halt.json"
TAG = "STRADDLETREND"                # shown on every order in Kite (max 20 characters)
PRODUCT = "NRML"
TICK = 0.05
LIMIT_WAIT_SECONDS = 10.0
MARKET_WAIT_SECONDS = 30.0
POLL_ORDER_SECONDS = 1.0
DONE = {"COMPLETE", "CANCELLED", "REJECTED"}


class LiveOrderError(RuntimeError):
    """An order did not fully fill. `filled` units were filled at `average` before it failed."""

    def __init__(self, message: str, filled: int = 0, average: float = 0.0) -> None:
        super().__init__(message)
        self.filled, self.average = filled, average


def tick(price: float) -> float:
    return round(round(price / TICK) * TICK, 2)


class Broker:
    """Places one order and waits for it: limit at the touch, then market for what is left."""

    def __init__(self, orders: OrderManager, log, tag: str = TAG) -> None:
        self.orders, self.log, self.tag = orders, log, tag

    def _status(self, order_id: str) -> dict:
        rows = self.orders.get_order_history(order_id).get("history") or []
        return rows[-1] if rows else {}

    def _wait(self, order_id: str, seconds: float) -> dict:
        deadline = time.time() + seconds
        status = self._status(order_id)
        while str(status.get("status", "")).upper() not in DONE and time.time() < deadline:
            time.sleep(POLL_ORDER_SECONDS)
            status = self._status(order_id)
        return status

    def _send(self, symbol: str, action: str, qty: int, order_type: str, price: float = 0.0) -> str:
        order = {"tradingsymbol": symbol, "exchange": "NFO", "transaction_type": action, "quantity": qty,
                 "product": PRODUCT, "order_type": order_type, "validity": "DAY", "variety": "regular", "tag": self.tag}
        if order_type == "LIMIT":
            order["price"] = price
        order_id = self.orders.place_order(order).get("order_id")
        if not order_id:
            raise LiveOrderError(f"Zerodha returned no order id for {action} {symbol} x{qty}")
        self.log(f"  ORDER {order_type} {action} {symbol} x{qty}{f' @ {price:.2f}' if order_type == 'LIMIT' else ''} -> {order_id}")
        return str(order_id)

    def execute(self, symbol: str, action: str, qty: int, quote: dict) -> float:
        """Fill `qty` units; return the average price. Raises LiveOrderError (with what was filled) on failure."""
        filled, value = 0, 0.0
        limit = tick(fill_price(quote, action))
        if limit > 0:
            order_id = self._send(symbol, action, qty, "LIMIT", limit)
            status = self._wait(order_id, LIMIT_WAIT_SECONDS)
            state = str(status.get("status", "")).upper()
            if state == "REJECTED":
                raise LiveOrderError(f"{action} {symbol} rejected: {status.get('status_message') or 'no reason given'}")
            if state not in DONE:
                self.orders.cancel_order(order_id)
                status = self._wait(order_id, MARKET_WAIT_SECONDS)
            filled = int(status.get("filled_quantity") or 0)
            value = filled * float(status.get("average_price") or 0)
        left = qty - filled
        if left > 0:
            order_id = self._send(symbol, action, left, "MARKET")
            status = self._wait(order_id, MARKET_WAIT_SECONDS)
            got = int(status.get("filled_quantity") or 0)
            filled, value = filled + got, value + got * float(status.get("average_price") or 0)
            if filled < qty:
                average = value / filled if filled else 0.0
                raise LiveOrderError(f"{action} {symbol}: only {filled} of {qty} filled "
                                     f"({status.get('status')}: {status.get('status_message') or '-'})", filled, average)
        return value / filled


class LiveStraddleTrendBot(StraddleTrendBot):
    """The paper rules with real fills. Every fill goes through open_leg / close_leg, so only they change."""

    def __init__(self, kite: Kite, orders: OrderManager, out_dir: Path = OUT_DIR) -> None:
        super().__init__(kite, out_dir)
        self.broker = Broker(orders, self.log)
        self.sent = 0                      # orders sent in this session (to tell a price error from an order error)

    # -------------------------------------------------- halt
    @property
    def halt_path(self) -> Path:
        return self.out / HALT_FILE

    def halt(self, reason: str) -> None:
        self.state.save(self.state_path)
        self.halt_path.write_text(json.dumps({"time": self.stamp(), "reason": reason}), encoding="utf-8")
        self.log(f"HALTED: {reason}. No more orders until the halt is cleared from the dashboard. "
                 "Check the NIFTY positions in Kite first.")

    def stop_requested(self) -> bool:
        return self.halt_path.exists() or super().stop_requested()

    # -------------------------------------------------- real fills
    def open_leg(self, row: dict, side: int, role: str, qty: int, quote: dict | None = None) -> Leg:
        key = f"NFO:{row['tradingsymbol']}"
        quote = quote if quote is not None else self.kite.quotes([key]).get(key, {})
        self.sent += 1
        try:
            price = self.broker.execute(row["tradingsymbol"], "BUY" if side > 0 else "SELL", qty, quote)
        except LiveOrderError as exc:
            if exc.filled:                 # record what is really held
                super().open_leg(row, side, role, exc.filled, {"last_price": exc.average})
                self.state.save(self.state_path)
            raise
        leg = super().open_leg(row, side, role, qty, {"last_price": price})
        self.state.save(self.state_path)
        return leg

    def close_leg(self, leg: Leg, quote: dict, reason: str) -> float:
        self.sent += 1
        try:
            price = self.broker.execute(leg.symbol, "SELL" if leg.side > 0 else "BUY", leg.qty, quote)
        except LiveOrderError as exc:
            if exc.filled:                 # book the part that closed; the rest stays open
                leg.qty -= exc.filled
                part = replace(leg, qty=exc.filled)
                self.state.legs.append(part)
                super().close_leg(part, {"last_price": exc.average}, reason)
                self.state.save(self.state_path)
            raise
        pnl = super().close_leg(leg, {"last_price": price}, reason)
        self.state.save(self.state_path)
        return pnl

    def step(self) -> None:
        sent = self.sent
        try:
            super().step()
        except LiveOrderError as exc:
            self.halt(f"order failed: {exc}")
        except Exception as exc:
            if self.sent != sent:          # an order went out in this step: the account may be half-adjusted
                self.halt(f"{type(exc).__name__} after an order was sent: {exc}")
            else:
                raise                      # a price error before any order: the paper loop retries at the next poll

    # -------------------------------------------------- Zerodha positions check
    def positions(self) -> dict[str, int]:
        response = self.kite.session.get(f"{API}/portfolio/positions", timeout=20)
        response.raise_for_status()
        net = response.json().get("data", {}).get("net", [])
        return {row["tradingsymbol"]: int(row.get("quantity") or 0)
                for row in net if row.get("exchange") == "NFO" and row.get("product") == PRODUCT}

    def reconcile(self) -> list[str]:
        """Problems with the open legs against Kite: a leg missing or smaller there. More in Kite is only noted
        (another strategy may hold the same contract)."""
        held = self.positions()
        problems = []
        for leg in self.state.legs:
            want, have = leg.side * leg.qty, held.get(leg.symbol, 0)
            if want * have <= 0 or abs(have) < abs(want):
                problems.append(f"{leg.symbol}: the bot holds {want:+d}, Kite shows {have:+d}")
            elif have != want:
                self.log(f"Note: Kite shows {have:+d} {leg.symbol}, the bot holds {want:+d} (the rest is not the bot's).")
        return problems

    def run_session(self) -> None:
        if self.halt_path.exists():
            self.log(f"Not started: HALTED since {json.loads(self.halt_path.read_text(encoding='utf-8')).get('time')}. "
                     "Clear the halt from the dashboard after checking the positions in Kite.")
            return
        problems = self.reconcile()
        if problems:
            self.halt("open legs do not match Kite: " + "; ".join(problems))
            return
        self.log("LIVE session: REAL orders on Zerodha (NFO, NRML, tag STRADDLETREND).")
        super().run_session()


# ===================================================================== entry points

def order_manager() -> OrderManager:
    api_key, token = credentials()
    return OrderManager(broker="zerodha", api_key=api_key, access_token=token, paper_mode=False, timeout=15)


def check() -> int:
    kite = connect(wait_until_close=False)
    if kite is None:
        print("No valid Zerodha session: log in from the dashboard first.")
        return 1
    bot = LiveStraddleTrendBot(kite, order_manager())
    print(f"Halted: {bot.halt_path.read_text(encoding='utf-8') if bot.halt_path.exists() else 'no'}")
    problems = bot.reconcile()
    print("Zerodha positions: " + ("match the open legs" if not problems else "; ".join(problems)))
    if not bot.state.legs:
        p = bot.entry_plan()
        print(f"Flat. At a decision time it would sell the {p['expiry']} iron fly at {p['atm']:g} ({p['qty']} per leg):")
        for text, ok in p["checks"]:
            print(f"  {'✅' if ok else '❌'} {text}")
        return 0
    bot.refresh()
    a = bot.assess(bot.future_price())
    print(f"Open: position P&L Rs {bot.state.mtm():+,.0f}. At a decision time now it would: {a['action']}")
    for text, ok in a["checks"]:
        print(f"  {'✅' if ok else '❌'} {text}")
    return 0


def exit_all() -> dict[str, Any]:
    """Close every open leg now with real orders (the dashboard's Exit button). Prints one JSON line."""
    kite = connect(wait_until_close=False)
    if kite is None:
        return {"ok": False, "error": "No valid Zerodha session: log in from the dashboard first."}
    bot = LiveStraddleTrendBot(kite, order_manager())
    held, before = len(bot.state.legs), bot.state.realized
    if held:
        bot.log("EXIT asked from the dashboard: closing every open leg with real orders.")
        try:
            bot.close_position(bot.refresh(), "CLOSED_BY_HAND")
        except Exception as exc:
            bot.halt(f"exit failed: {exc}")
            return {"ok": False, "error": f"Exit failed and the bot is halted: {exc}. Check the positions in Kite.",
                    "left_open": len(bot.state.legs)}
    return {"ok": True, "closed": held, "left_open": len(bot.state.legs), "pnl": round(bot.state.realized - before, 2),
            "equity": round(bot.state.equity(), 2), "capital": bot.state.capital}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="rules and the Zerodha positions check; no order")
    parser.add_argument("--exit", action="store_true", help="close every open leg now with real orders")
    args = parser.parse_args()
    if args.check:
        return check()
    if args.exit:
        try:
            result = exit_all()
        except Exception as exc:  # reported to the dashboard as JSON
            result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        print(json.dumps(result))
        return 0 if result.get("ok") else 1
    if now_ist().weekday() >= 5:
        print("Weekend: nothing to do.")
        return 0
    kite = connect(wait_until_close=True, out_dir=OUT_DIR)
    if kite is None:
        print("No valid Zerodha session today; nothing was done.")
        return 1
    LiveStraddleTrendBot(kite, order_manager()).run_session()
    return 0


if __name__ == "__main__":
    os.environ.setdefault("SHIV_DISABLE_BACKGROUND_TASKS", "1")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if "--exit" in sys.argv or "--check" in sys.argv:
        sys.exit(main())
    from strategies.trishul_nifty.paper_bot import run_logged
    sys.exit(run_logged(main, OUT_DIR))
