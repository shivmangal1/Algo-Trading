"""EMA-50 equity strategy: buy a stock when its price crosses above the EMA, sell when it falls back.

Rules
-----
Entry (at most one per day, before the entry cut-off, only when flat):
    * The live price crosses ABOVE the live EMA  ->  BUY the stock (CNC or MIS).
    * A cross below never opens a position: equity is long only.

Exit (whichever happens first; the position may be carried across days):
    1. PRIOR_CANDLE_CLOSE_BELOW_EMA - at start-up, or when a new day begins, the last
       candle closed below its EMA.
    2. EQUITY_PERCENT_STOP - the price falls to the optional percentage stop.
    3. PRICE_CROSS_BELOW_EMA - the live price crosses below the live EMA.

The EMA calculation, order placement, trade ledger and saved state are shared with the
F&O strategy and imported from ``strategies/shiva_ema50/logic.py``. Only the equity rules
live here. The dashboard's "Equity EMA 50" slot runs this file, one process per stock.
"""

from __future__ import annotations

import os
import queue
import threading
import time
from datetime import date, datetime
from typing import Any

from strategies.shiva_ema50 import logic as core

STRATEGY_SCOPE = "EQUITY"


# ------------------------------------------------------------------ rules

def build_equity_position(config: core.Config, client: Any, price: float) -> core.Position:
    """A one-leg BUY of the configured stock, with the optional percentage stop below the entry price."""
    if not config.equity_symbol:
        raise ValueError("SHIV_EQUITY_SYMBOL is required for EQUITY scope")
    matches = [
        row for row in client.get_instrument_master(config.equity_exchange, force_refresh=config.force_refresh)
        if str(row.get("tradingsymbol") or "").upper() == config.equity_symbol
    ]
    if not matches:
        raise ValueError(f"Equity instrument not found: {config.equity_exchange}:{config.equity_symbol}")
    contract = matches[0]
    leg = core._leg_from_contract(
        "EQUITY", contract, "BUY", config.lots, config.equity_product, price,
    )
    return core.Position(
        trade_id=f"S50-{config.underlying}-{date.today().isoformat()}-{time.time_ns()}",
        direction="BULLISH",
        opened_at=datetime.now().isoformat(),
        future_entry=price,
        sold_premium=None,
        stop_price=(
            price * (1.0 - config.stop_loss_percent / 100.0)
            if config.stop_loss_percent > 0 else None
        ),
        legs=[leg],
    )


def closed_below_ema(price: float | None, ema_value: float | None) -> bool:
    """True when a candle's close is below its EMA, which forces an exit of a carried position."""
    return price is not None and ema_value is not None and price < ema_value


def percent_stop_hit(position: core.Position, spot: float) -> bool:
    return position.stop_price is not None and spot <= position.stop_price


def entry_signal(signal: str | None) -> str | None:
    """Only a cross above opens an equity position."""
    return signal if signal == "CROSS_ABOVE" else None


# ------------------------------------------------------------------ runner

def run() -> None:
    core.configure_process_timezone()
    config = core.Config.from_env()
    if config.scope != STRATEGY_SCOPE:
        raise ValueError("The equity EMA strategy needs SHIV_INSTRUMENT_SCOPE=EQUITY")
    candles = core.fetch_completed_candles(
        config.spot_token,
        timeframe_minutes=config.timeframe_minutes,
        limit=max(core.EMA_HISTORY_CANDLES, config.ema_length),
    )
    ema = core.LiveEMA50(
        candles,
        timeframe_minutes=config.timeframe_minutes,
        length=config.ema_length,
    )
    client = core.ZerodhaOptionChainClient()
    manager = core.OrderManger(
        broker="zerodha",
        api_key=str(os.getenv("ZERODHA_API_KEY") or ""),
        access_token=str(os.getenv("ZERODHA_ACCESS_TOKEN") or ""),
        paper_mode=config.paper_mode,
        cooldown_seconds=0,
    )
    traded_today, position = core._load_today_state(config)
    # Exit rule 1, at start-up: a carried position whose last completed candle closed below the EMA.
    close_exit_due = position is not None and closed_below_ema(ema.previous_close, ema.previous_ema)
    trading_day = date.today()
    signals: queue.Queue[str] = queue.Queue()
    state_lock = threading.Lock()

    def on_tick(tick: dict[str, Any]) -> None:
        if int(tick.get("instrument_token") or -1) != config.spot_token:
            return
        price = tick.get("last_price")
        if price is None:
            return
        _, signal = ema.update(
            float(price),
            tick.get("exchange_timestamp") or tick.get("received_at") or tick.get("_received_at"),
        )
        with state_lock:
            may_enter = not traded_today and position is None
            may_exit = position is not None and signal == "CROSS_BELOW"
        if signal and (may_enter or may_exit):
            signals.put(signal)

    feed = core._start_feed(config, on_tick)
    core._log(
        f"EMA-{config.ema_length} strategy ready scope={config.scope} "
        f"timeframe={core._timeframe_label(config.timeframe_minutes)} "
        f"history={ema.history_candles} "
        f"previous_close={ema.previous_close:.2f} previous_ema={ema.previous_ema:.2f} "
        f"mode={'PAPER' if config.paper_mode else 'LIVE'}"
    )
    last_snapshot = 0.0

    def close_position(reason: str) -> None:
        nonlocal position, close_exit_due, traded_today
        core._exit_position(position, manager, client, config, reason)
        position = None
        close_exit_due = False
        traded_today = True

    try:
        while True:
            now = datetime.now()
            if now.date() != trading_day:
                # The process stays alive across sessions so a carried position keeps being
                # managed. Reset the daily entry guard and re-check exit rule 1.
                trading_day = now.date()
                traded_today = False
                close_exit_due = position is not None and closed_below_ema(ema.current_price, ema.current_ema)
            spot = feed.get_ltp(config.spot_token, max_age_seconds=5)
            if spot is None:
                time.sleep(config.poll_seconds)
                continue

            if position is not None and close_exit_due:
                close_position("PRIOR_CANDLE_CLOSE_BELOW_EMA")

            if position is not None and percent_stop_hit(position, spot):
                close_position("EQUITY_PERCENT_STOP")

            try:
                signal = signals.get_nowait()
            except queue.Empty:
                signal = None
            if signal == "CROSS_BELOW" and position is not None:
                close_position("PRICE_CROSS_BELOW_EMA")
                signal = None

            if (
                signal is not None
                and now.time() < config.entry_cutoff
                and not traded_today
                and position is None
            ):
                signal = entry_signal(signal)
                if signal is not None:
                    try:
                        candidate = build_equity_position(config, client, spot)
                        core._enter_position(candidate, manager, client, config)
                        position = candidate
                        traded_today = True
                        core._log(
                            f"{signal} accepted spot={spot:.2f} live_ema={ema.snapshot()['current_ema']:.2f} "
                            f"stop={position.stop_price}"
                        )
                    except Exception as exc:
                        traded_today = True
                        core._log(f"ORDER NOT PLACED signal={signal} error={exc}")

            if time.monotonic() - last_snapshot >= 1.0:
                core._save_state(config, ema, traded_today=traded_today, position=position)
                last_snapshot = time.monotonic()
            time.sleep(config.poll_seconds)
    finally:
        feed.stop()


def main() -> None:
    run()


if __name__ == "__main__":
    main()
