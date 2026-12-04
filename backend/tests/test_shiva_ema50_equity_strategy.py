"""The equity EMA strategy: its rules, and its run loop driven by simulated ticks."""

import os
import sys
import unittest
from datetime import date, datetime, time as dt_time
from unittest.mock import Mock, patch

import strategy_runner
from strategies.shiva_ema50 import logic as core
from strategies.shiva_ema50_equity import logic as equity


class StopLoop(Exception):
    """Raised by the fake sleep to end the otherwise endless strategy loop."""


EQUITY_ENV = {
    "SHIV_INSTRUMENT_SCOPE": "EQUITY",
    "SHIV_EQUITY_SYMBOL": "RELIANCE",
    "SHIV_UNDERLYING_TOKEN": "738561",
    "SHIV_TIMEFRAMES": "5",
    "SHIV_ENTRY_CUTOFF_TIME": "15:00",
    "SHIV_STOP_LOSS_PERCENT": "10",
}
TODAY = date.today()


def flat_candles(close=100.0, count=60):
    return [{"timestamp": datetime(2026, 12, 1, 9, 15).isoformat(), "close": close} for _ in range(count)]


class EquityRulesTests(unittest.TestCase):
    def config(self):
        with patch.dict(os.environ, EQUITY_ENV, clear=True):
            return core.Config.from_env()

    def test_position_is_one_buy_leg_with_percentage_stop(self):
        class Client:
            def get_instrument_master(self, exchange, force_refresh=False):
                return [{"tradingsymbol": "RELIANCE", "exchange": exchange, "instrument_token": 738561,
                         "lot_size": 1, "instrument_type": "EQ"}]

        position = equity.build_equity_position(self.config(), Client(), 2500.0)
        self.assertEqual(position.direction, "BULLISH")
        self.assertEqual([(leg.role, leg.transaction_type, leg.product) for leg in position.legs], [("EQUITY", "BUY", "CNC")])
        self.assertAlmostEqual(position.stop_price, 2250.0)

    def test_missing_symbol_is_rejected(self):
        config = self.config()
        config.equity_symbol = None
        with self.assertRaisesRegex(ValueError, "SHIV_EQUITY_SYMBOL"):
            equity.build_equity_position(config, Mock(), 100.0)

    def test_rule_helpers(self):
        self.assertTrue(equity.closed_below_ema(99.0, 100.0))
        self.assertFalse(equity.closed_below_ema(101.0, 100.0))
        self.assertFalse(equity.closed_below_ema(None, 100.0))
        self.assertEqual(equity.entry_signal("CROSS_ABOVE"), "CROSS_ABOVE")
        self.assertIsNone(equity.entry_signal("CROSS_BELOW"))

    def test_runner_loads_equity_folder(self):
        # The runner re-registers the module in sys.modules; restore it so later tests patch the same object.
        with patch.dict(os.environ, {"TRADING_STRATEGY_FOLDER": "shiva_ema50_equity"}, clear=False), patch.dict(sys.modules):
            module = strategy_runner.load_selected_strategy()
        self.assertEqual(module.__name__, "strategies.shiva_ema50_equity.logic")
        self.assertTrue(callable(module.main))

    def test_equity_run_refuses_fno_scope(self):
        with patch.dict(os.environ, {"SHIV_INSTRUMENT_SCOPE": "FNO"}, clear=True), patch.object(core, "configure_process_timezone"):
            with self.assertRaisesRegex(ValueError, "EQUITY"):
                equity.run()


class EquityLoopTests(unittest.TestCase):
    """Drive the run loop with scripted ticks. `entry` names the function whose run() is called."""

    entry = staticmethod(lambda: equity.run())

    def run_loop(self, ticks, *, saved=(False, None), candles=None, at=dt_time(10, 0)):
        # Today's date, so the loop's "a new day has started" reset does not fire.
        clock = datetime.combine(TODAY, at)
        events = []
        feed = Mock()
        state = {"callback": None, "spot": None, "step": 0}

        def start_feed(config, callback):
            state["callback"] = callback
            return feed

        feed.get_ltp.side_effect = lambda token, max_age_seconds=5: state["spot"]

        def fake_sleep(_seconds):
            if state["step"] >= len(ticks):
                raise StopLoop
            price = ticks[state["step"]]
            state["step"] += 1
            state["spot"] = price
            state["callback"]({"instrument_token": 738561, "last_price": price, "exchange_timestamp": clock})

        def enter(position, manager, client, config):
            events.append(("ENTRY", position.legs[0].symbol, position.stop_price))

        def exit_(position, manager, client, config, reason):
            events.append(("EXIT", reason))

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return clock

        instrument = {"tradingsymbol": "RELIANCE", "exchange": "NSE", "instrument_token": 738561, "lot_size": 1, "instrument_type": "EQ"}
        client = Mock()
        client.get_instrument_master.return_value = [instrument]
        with patch.dict(os.environ, EQUITY_ENV, clear=True), \
                patch.object(core, "configure_process_timezone"), \
                patch.object(core, "fetch_completed_candles", return_value=candles or flat_candles()), \
                patch.object(core, "ZerodhaOptionChainClient", return_value=client), \
                patch.object(core, "OrderManger"), \
                patch.object(core, "_load_today_state", return_value=saved), \
                patch.object(core, "_save_state"), \
                patch.object(core, "_start_feed", side_effect=start_feed), \
                patch.object(core, "_enter_position", side_effect=enter), \
                patch.object(core, "_exit_position", side_effect=exit_), \
                patch.object(core, "_log", side_effect=lambda message: events.append(("LOG", message))), \
                patch.object(core.time, "sleep", side_effect=fake_sleep), \
                patch.object(equity, "datetime", Clock), patch.object(core, "datetime", Clock):
            with self.assertRaises(StopLoop):
                self.entry()
        return [event for event in events if event[0] != "LOG" or "accepted" in event[1] or "NOT PLACED" in event[1]]

    def test_cross_above_buys_and_cross_below_sells(self):
        # EMA starts at 100. 105 crosses above; 99 crosses back below but stays above the 10% stop (94.5).
        events = self.run_loop([105.0, 105.5, 99.0, 98.5])
        self.assertEqual(events[0], ("ENTRY", "RELIANCE", 105.0 * 0.9))
        self.assertIn("CROSS_ABOVE accepted", events[1][1])
        self.assertEqual(events[2:], [("EXIT", "PRICE_CROSS_BELOW_EMA")])

    def test_percentage_stop_is_checked_before_the_ema_cross(self):
        # 90 is both a cross below and under the 94.5 stop: the stop is the recorded reason.
        events = self.run_loop([105.0, 105.0, 90.0, 90.0])
        self.assertEqual(events[0][0], "ENTRY")
        self.assertEqual(events[2:], [("EXIT", "EQUITY_PERCENT_STOP")])

    def test_cross_below_never_opens_a_short(self):
        events = self.run_loop([95.0, 94.0, 93.0])
        self.assertEqual(events, [])

    def test_only_one_entry_per_day(self):
        events = self.run_loop([105.0, 105.0, 99.0, 99.0, 106.0, 106.0])
        self.assertEqual([event[0] for event in events if event[0] in {"ENTRY", "EXIT"}], ["ENTRY", "EXIT"])

    def test_no_entry_after_cutoff(self):
        events = self.run_loop([105.0, 105.0], at=dt_time(15, 5))
        self.assertEqual(events, [])

    def test_carried_position_exits_when_last_candle_closed_below_ema(self):
        candles = flat_candles(100.0, 59) + [{"timestamp": datetime(2026, 12, 3, 15, 25).isoformat(), "close": 90.0}]
        carried = core.Position(trade_id="T1", direction="BULLISH", opened_at="2026-12-01T10:00:00",
                                future_entry=100.0, sold_premium=None, stop_price=None, legs=[])
        events = self.run_loop([91.0, 91.0], saved=(False, carried), candles=candles)
        self.assertEqual(events[0], ("EXIT", "PRIOR_CANDLE_CLOSE_BELOW_EMA"))


class LegacyEquityLaunchTests(EquityLoopTests):
    """Launching the F&O folder with SHIV_INSTRUMENT_SCOPE=EQUITY must behave exactly the same."""

    entry = staticmethod(lambda: core.run())


if __name__ == "__main__":
    unittest.main()
