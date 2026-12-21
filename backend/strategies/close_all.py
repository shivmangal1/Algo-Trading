"""Close every open position of one paper bot at live prices, using that bot's own exit code.

PAPER TRADING ONLY: virtual money, no real orders. Fills, charges, trades.csv and bot.log are written exactly
as when the bot closes a position itself; the reason recorded is CLOSED_BY_HAND.

Stop the bot first (the dashboard's "Close strategy" button does): a running bot keeps its account in memory
and would write the closed positions back. Started again later, a bot follows its own rules from a flat account.

Run (from the project root or backend):
    python backend/strategies/close_all.py delta-calendar        # prints one JSON line with the result
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Callable

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

REASON = "CLOSED_BY_HAND"


def _quotes(bot: Any) -> dict[str, dict]:
    """Live quotes of the open legs, with each leg's last price refreshed (the fallback when a book is empty)."""
    from strategies.trishul_nifty.paper_bot import ltp

    quotes = bot.kite.quotes([leg.key for leg in bot.state.legs])
    for leg in bot.state.legs:
        price = ltp(quotes.get(leg.key, {}))
        if price > 0:
            leg.last = price
    return quotes


def _leg_by_leg(bot: Any, close: Callable[[Any, dict], Any]) -> None:
    quotes = _quotes(bot)
    for leg in list(bot.state.legs):
        close(leg, quotes.get(leg.key, {}))


def _trishul(kite):
    from strategies.trishul_nifty.paper_bot import PaperBot

    bot = PaperBot(kite)
    _leg_by_leg(bot, lambda leg, quote: bot.close_leg(leg, quote, REASON))
    bot.state.cycle = None          # flat until the next monthly rollover
    return bot


def _future_rollover(kite):
    from strategies.future_rollover.paper_bot import FutureRolloverBot

    bot = FutureRolloverBot(kite)
    _leg_by_leg(bot, lambda leg, quote: bot.close_leg(leg, quote, REASON))
    bot.state.week = bot.state.pair = None
    return bot


def _advisory_trader(kite):
    from strategies.advisory_trader.paper_bot import AdvisoryTraderBot

    bot = AdvisoryTraderBot(kite)
    _leg_by_leg(bot, lambda leg, quote: bot.close_leg(leg, quote, REASON))
    return bot


def _alpha(kite):
    from strategies.alpha.paper_bot import OUT_DIR, PaperBot

    bot = PaperBot(kite, OUT_DIR)
    _leg_by_leg(bot, lambda leg, quote: bot.sell(leg, quote, "closed by hand (Close strategy)"))
    return bot


def _single(module: str, cls: str):
    """Bots that hold one option at a time and close it with close_trade(quote, reason)."""
    def run(kite):
        import importlib

        bot = getattr(importlib.import_module(module), cls)(kite)
        if bot.state.legs:
            leg = bot.state.legs[0]
            bot.close_trade(_quotes(bot).get(leg.key, {}), REASON)
        return bot
    return run


def _whole(module: str, cls: str, method: str):
    """Bots that close their whole position in one call: method(quotes, reason)."""
    def run(kite):
        import importlib

        bot = getattr(importlib.import_module(module), cls)(kite)
        if bot.state.legs:
            getattr(bot, method)(_quotes(bot), REASON)
        return bot
    return run


CLOSERS: dict[str, Callable[[Any], Any]] = {
    "trishul": _trishul,
    "future-rollover": _future_rollover,
    "alpha-green": _alpha,
    "nifty-intraday": _single("strategies.nifty_intraday.paper_bot", "IntradayBot"),
    "gann-buying": _single("strategies.gann_buying.paper_bot", "GannBuyingBot"),
    "blaze-butterfly": _whole("strategies.blaze_butterfly.paper_bot", "ButterflyBot", "close_butterfly"),
    "om": _whole("strategies.om.paper_bot", "OmBot", "close_spread"),
    "delta-calendar": _whole("strategies.delta_calendar.paper_bot", "DeltaCalendarBot", "close_legs"),
    "straddle-trend": _whole("strategies.straddle_trend.paper_bot", "StraddleTrendBot", "close_position"),
    "weekly-earning": _whole("strategies.weekly_earning.paper_bot", "WeeklyEarningBot", "close_all"),
    "advisory-trader": _advisory_trader,
}


def close_strategy(bot_id: str) -> dict[str, Any]:
    from strategies.trishul_nifty.paper_bot import connect

    if bot_id not in CLOSERS:
        return {"ok": False, "error": f"Unknown paper bot: {bot_id}"}
    kite = connect(wait_until_close=False)
    if kite is None:
        return {"ok": False, "error": "No valid Zerodha session: log in from the dashboard first."}
    before_realized = None

    def opened(bot) -> int:
        return len(bot.state.legs)

    # Count what is open, then close it with the bot's own code.
    probe = CLOSERS[bot_id]
    bot = probe.__call__  # noqa: F841  (kept simple: the closer loads the account itself)
    from strategies.trishul_nifty.paper_bot import now_ist  # noqa: F401  (same clock as the bots)

    state_file = _state_file(bot_id)
    held = len(json.loads(state_file.read_text(encoding="utf-8")).get("legs", [])) if state_file.exists() else 0
    if state_file.exists():
        before_realized = float(json.loads(state_file.read_text(encoding="utf-8")).get("realized", 0.0))
    bot = CLOSERS[bot_id](kite)
    bot.state.save(bot.state_path)
    if held:
        bot.log(f"CLOSE STRATEGY (asked by hand from the dashboard): {held} position(s) closed. "
                f"Equity Rs {bot.state.equity():,.0f}.")
    _write_live(bot)
    return {"ok": True, "closed": held, "left_open": opened(bot),
            "pnl": round(bot.state.realized - (before_realized or 0.0), 2),
            "equity": round(bot.state.equity(), 2), "capital": bot.state.capital}


def _state_file(bot_id: str) -> Path:
    folders = {"trishul": "trishul_nifty", "future-rollover": "future_rollover", "alpha-green": "alpha_green",
               "nifty-intraday": "nifty_intraday", "gann-buying": "gann_buying",
               "blaze-butterfly": "blaze_butterfly", "om": "om", "delta-calendar": "delta_calendar",
               "straddle-trend": "straddle_trend", "weekly-earning": "weekly_earning",
               "advisory-trader": "advisory_trader"}
    return BACKEND_DIR.parent / "paper_trading" / folders[bot_id] / "state.json"


def _write_live(bot: Any) -> None:
    """Refresh live.json so the dashboard shows the flat account straight away."""
    from strategies.trishul_nifty.paper_bot import now_ist

    path = bot.out / "live.json"
    try:
        live = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError):
        live = {}
    live.update(time=now_ist().isoformat(timespec="seconds"), unrealized=0.0, equity=round(bot.state.equity(), 2),
                positions=len(bot.state.legs))
    path.write_text(json.dumps(live), encoding="utf-8")


def main() -> int:
    if len(sys.argv) != 2:
        print(json.dumps({"ok": False, "error": f"usage: close_all.py <{'|'.join(CLOSERS)}>"}))
        return 2
    try:
        result = close_strategy(sys.argv[1])
    except Exception as exc:  # reported to the dashboard as JSON
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    print(json.dumps(result))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    os.environ.setdefault("SHIV_DISABLE_BACKGROUND_TASKS", "1")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
