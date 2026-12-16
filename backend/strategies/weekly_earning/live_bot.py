"""Weekly Earning LIVE bot: the paper bot's three structures, with REAL Zerodha orders (NFO, NRML, 1 lot each).

REAL MONEY. Every rule, time and limit is the paper bot's (paper_bot.py): credit spread, broken-wing put butterfly
and double calendar, entered once a week at 3:15 pm, targets checked every few seconds, time exit at 3:15 pm on the
last weekday before the short expiry. Only the fills differ (the Straddle Trend live bot's order code):

    ORDERS     a LIMIT order at the touch (ask to buy, bid to sell). Not filled in 10 s: it is cancelled and the rest
               sent as a MARKET order with Zerodha's market protection. Bought legs are opened before sold legs, and
               sold legs are bought back first on an exit, so the account is never naked short.
    MARGIN     before a structure is opened, Zerodha's margin for it is compared with the free margin; too little:
               that structure is skipped for the week (no order is sent).
    SAVED      the account (state.json) is saved after every real fill.
    HALT       an order rejected or not filled, or any error after an order was sent: halt.json is written, HALTED is
               logged and the bot stops trading until the halt is cleared from the dashboard (check Kite first).
    CHECK      at start, the open legs are compared with the Zerodha positions; a leg missing in Kite halts the bot.

Its account is separate from the paper bot's: paper_trading/weekly_earning_live/. The two can run side by side.

Run (from the project root):
    python backend/strategies/weekly_earning/live_bot.py            # today's session, until 3:30 pm
    python backend/strategies/weekly_earning/live_bot.py --check    # entry plans + Zerodha positions check; no order
    python backend/strategies/weekly_earning/live_bot.py --exit     # close every open leg NOW with real orders
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[2]
ROOT_DIR = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from indian_time import now_ist  # noqa: E402
from order import OrderManager  # noqa: E402
from strategies.straddle_trend.live_bot import PRODUCT, Broker, LiveOrderError  # noqa: E402  (limit, then market)
from strategies.trishul_nifty.paper_bot import API, Kite, Leg, connect, credentials  # noqa: E402
from strategies.weekly_earning.paper_bot import WeeklyEarningBot, print_plans, week_key  # noqa: E402

OUT_DIR = Path(os.getenv("WEEKLY_EARNING_LIVE_DIR") or ROOT_DIR / "paper_trading" / "weekly_earning_live")
HALT_FILE = "halt.json"
TAG = "WEEKLYEARN"                   # shown on every order in Kite (max 20 characters)


class LiveWeeklyEarningBot(WeeklyEarningBot):
    """The paper rules with real fills. Every fill goes through open_leg / close_leg, so only they change."""

    mode_label = "LIVE: REAL orders on Zerodha (NFO, NRML, tag WEEKLYEARN)"

    def __init__(self, kite: Kite, orders: OrderManager, out_dir: Path = OUT_DIR) -> None:
        super().__init__(kite, out_dir)
        self.broker = Broker(orders, self.log, TAG)
        self.sent = 0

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
            if exc.filled:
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
            if exc.filled:
                leg.qty -= exc.filled
                part = replace(leg, qty=exc.filled)
                self.state.legs.append(part)
                super().close_leg(part, {"last_price": exc.average}, reason)
                self.state.save(self.state_path)
            raise
        pnl = super().close_leg(leg, {"last_price": price}, reason)
        self.state.save(self.state_path)
        return pnl

    # -------------------------------------------------- margin before an entry
    def free_margin(self) -> float:
        response = self.kite.session.get(f"{API}/user/margins/equity", timeout=20)
        response.raise_for_status()
        return float((response.json().get("data") or {}).get("net") or 0.0)

    def open_structure(self, plan: dict) -> None:
        need = self.margin_of([(row, side, qty) for _, row, side, qty, _ in plan["legs"]])
        free = self.free_margin()
        if need <= 0 or free < need:
            self.state.entered[plan["code"]] = week_key(self.now().date())
            self.log(f"{plan['name']}: NOT opened: margin needed Rs {need:,.0f}, free Rs {free:,.0f}"
                     f"{' (Zerodha gave no margin figure)' if need <= 0 else ''}. No order sent; next try next week.")
            self.state.save(self.state_path)
            return
        super().open_structure(plan)

    def step(self) -> None:
        sent = self.sent
        try:
            super().step()
        except LiveOrderError as exc:
            self.halt(f"order failed: {exc}")
        except Exception as exc:
            if self.sent != sent:
                self.halt(f"{type(exc).__name__} after an order was sent: {exc}")
            else:
                raise

    # -------------------------------------------------- Zerodha positions check
    def positions(self) -> dict[str, int]:
        response = self.kite.session.get(f"{API}/portfolio/positions", timeout=20)
        response.raise_for_status()
        net = response.json().get("data", {}).get("net", [])
        return {row["tradingsymbol"]: int(row.get("quantity") or 0)
                for row in net if row.get("exchange") == "NFO" and row.get("product") == PRODUCT}

    def reconcile(self) -> list[str]:
        """Open legs missing or smaller in Kite. Several structures may hold the same contract: summed first."""
        held = self.positions()
        want: dict[str, int] = {}
        for leg in self.state.legs:
            want[leg.symbol] = want.get(leg.symbol, 0) + leg.side * leg.qty
        problems = []
        for symbol, qty in want.items():
            have = held.get(symbol, 0)
            if qty * have <= 0 or abs(have) < abs(qty):
                problems.append(f"{symbol}: the bot holds {qty:+d}, Kite shows {have:+d}")
            elif have != qty:
                self.log(f"Note: Kite shows {have:+d} {symbol}, the bot holds {qty:+d} (the rest is not the bot's).")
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
    bot = LiveWeeklyEarningBot(kite, order_manager())
    print(f"Halted: {bot.halt_path.read_text(encoding='utf-8') if bot.halt_path.exists() else 'no'}")
    problems = bot.reconcile()
    print("Zerodha positions: " + ("match the open legs" if not problems else "; ".join(problems)))
    try:
        print(f"Free margin: Rs {bot.free_margin():,.0f}")
    except Exception as exc:
        print(f"Free margin: not read ({exc})")
    print_plans(bot)
    return 0


def exit_all() -> dict[str, Any]:
    """Close every open structure now with real orders (the dashboard's Exit button). Prints one JSON line."""
    kite = connect(wait_until_close=False)
    if kite is None:
        return {"ok": False, "error": "No valid Zerodha session: log in from the dashboard first."}
    bot = LiveWeeklyEarningBot(kite, order_manager())
    held, before = len(bot.state.legs), bot.state.realized
    if held:
        bot.log("EXIT asked from the dashboard: closing every open structure with real orders.")
        try:
            bot.close_all(bot.refresh(), "CLOSED_BY_HAND")
        except Exception as exc:
            bot.halt(f"exit failed: {exc}")
            return {"ok": False, "error": f"Exit failed and the bot is halted: {exc}. Check the positions in Kite.",
                    "left_open": len(bot.state.legs)}
    return {"ok": True, "closed": held, "left_open": len(bot.state.legs), "pnl": round(bot.state.realized - before, 2),
            "equity": round(bot.state.equity(), 2), "capital": bot.state.capital}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="entry plans and the Zerodha positions check; no order")
    parser.add_argument("--exit", action="store_true", help="close every open leg now with real orders")
    args = parser.parse_args()
    if args.check:
        return check()
    if args.exit:
        try:
            result = exit_all()
        except Exception as exc:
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
    LiveWeeklyEarningBot(kite, order_manager()).run_session()
    return 0


if __name__ == "__main__":
    os.environ.setdefault("SHIV_DISABLE_BACKGROUND_TASKS", "1")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if "--exit" in sys.argv or "--check" in sys.argv:
        sys.exit(main())
    from strategies.trishul_nifty.paper_bot import run_logged
    sys.exit(run_logged(main, OUT_DIR))
