import json
import os
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import strategy_runner
from strategies.shiva_ema50 import logic


def daily_candles(closes):
    start = datetime(2026, 1, 1, 15, 30)
    return [
        [(start + timedelta(days=index)).isoformat(), close, close, close, close, 1]
        for index, close in enumerate(closes)
    ]


class DailyEmaTests(unittest.TestCase):
    def test_config_reads_selected_dashboard_timeframe(self):
        with patch.dict(os.environ, {"SHIV_TIMEFRAMES": "45"}, clear=False):
            self.assertEqual(logic.Config.from_env().timeframe_minutes, 45)

    def test_config_reads_post_exit_hedge_budget(self):
        with patch.dict(os.environ, {"SHIV_STOPLOSS_HEDGE_PREMIUM_RATIO": "0.25"}, clear=False):
            self.assertEqual(logic.Config.from_env().stoploss_hedge_ratio, 0.25)
        for ratio in (0, -0.1, 1.01, float("nan"), float("inf")):
            with self.subTest(ratio=ratio), self.assertRaises(ValueError):
                replace(BasketTests.config(), stoploss_hedge_ratio=ratio)

    def test_config_reads_and_validates_fixed_amount_stop(self):
        with patch.dict(os.environ, {"SHIV_STOP_LOSS_AMOUNT_ENABLED": "true", "SHIV_STOP_LOSS_AMOUNT": "100"}):
            config = logic.Config.from_env()
            self.assertTrue(config.stop_loss_amount_enabled)
            self.assertEqual(config.stop_loss_amount, 100)
        for amount in (0, -1, float("nan"), float("inf")):
            with self.subTest(amount=amount), self.assertRaises(ValueError):
                replace(BasketTests.config(), stop_loss_amount_enabled=True, stop_loss_amount=amount)
        disabled = replace(BasketTests.config(), stop_loss_amount=100)
        self.assertEqual(logic._fno_stop_distance(disabled, 23000, 80), 80)
        percent = replace(disabled, stop_loss_percent=2)
        self.assertEqual(logic._fno_stop_distance(percent, 23000, 80), 460)
        self.assertEqual(logic._fno_stop_distance(replace(percent, stop_loss_amount_enabled=True), 23000, 80), 100)

    def test_config_has_no_square_off_time(self):
        with patch.dict(os.environ, {"SHIV_SQUARE_OFF_TIME": "15:29"}, clear=False):
            self.assertFalse(hasattr(logic.Config.from_env(), "end_time"))

    def test_requires_50_completed_daily_candles(self):
        with self.assertRaisesRegex(ValueError, "at least 50"):
            logic.LiveDailyEMA50(daily_candles([100.0] * 49))

    def test_tick_replaces_current_close_and_emits_crosses(self):
        tracker = logic.LiveDailyEMA50(daily_candles([100.0] * 49 + [90.0]))
        previous_ema = tracker.previous_ema

        live_ema, signal = tracker.update(110.0)
        self.assertEqual(signal, "CROSS_ABOVE")
        self.assertAlmostEqual(
            live_ema,
            110.0 * logic.EMA_MULTIPLIER
            + previous_ema * (1.0 - logic.EMA_MULTIPLIER),
        )

        second_ema, second_signal = tracker.update(111.0)
        self.assertIsNone(second_signal)
        self.assertAlmostEqual(
            second_ema,
            111.0 * logic.EMA_MULTIPLIER
            + previous_ema * (1.0 - logic.EMA_MULTIPLIER),
        )

        _, third_signal = tracker.update(80.0)
        self.assertEqual(third_signal, "CROSS_BELOW")

    def test_daily_fetch_discards_current_day_and_returns_latest_500(self):
        selected_time = datetime(2028, 9, 15, 10, 0)
        candles = daily_candles([float(index) for index in range(530)])
        candles.append([selected_time.date().isoformat(), 999, 999, 999, 999, 1])
        with patch.object(logic.historicaldata, "fetch_candles_range", return_value=candles):
            result = logic.fetch_completed_candles(
                256265,
                timeframe_minutes=1440,
                current_time=selected_time,
            )
        self.assertEqual(len(result), 500)
        self.assertEqual(result[-1][4], 529.0)

    def test_uses_all_available_warmup_candles_up_to_500(self):
        tracker = logic.LiveDailyEMA50(daily_candles([100.0] * 550))
        self.assertEqual(tracker.history_candles, 500)
        self.assertEqual(tracker.snapshot()["history_candles"], 500)

    def test_selected_intraday_timeframe_rolls_ema_at_candle_boundary(self):
        tracker = logic.LiveEMA50(daily_candles([100.0] * 50), timeframe_minutes=5)
        first_ema, _ = tracker.update(110.0, "2026-09-17T09:16:00+05:30")
        same_candle_ema, _ = tracker.update(120.0, "2026-09-17T09:19:59+05:30")
        self.assertAlmostEqual(same_candle_ema, 120 * logic.EMA_MULTIPLIER + 100 * (1 - logic.EMA_MULTIPLIER))

        next_candle_ema, _ = tracker.update(130.0, "2026-09-17T09:20:00+05:30")
        self.assertAlmostEqual(tracker.previous_close, 120.0)
        self.assertAlmostEqual(tracker.previous_ema, same_candle_ema)
        self.assertAlmostEqual(
            next_candle_ema,
            130 * logic.EMA_MULTIPLIER + same_candle_ema * (1 - logic.EMA_MULTIPLIER),
        )
        self.assertNotEqual(first_ema, same_candle_ema)

    def test_configurable_ema_length_changes_multiplier_and_snapshot(self):
        tracker = logic.LiveEMA50(daily_candles([100.0] * 20), length=20)
        live_ema, _ = tracker.update(110.0)
        self.assertAlmostEqual(live_ema, 110 * (2 / 21) + 100 * (19 / 21))
        self.assertEqual(tracker.snapshot()["length"], 20)

    def test_intraday_fetch_uses_selected_interval_and_excludes_open_candle(self):
        candles = [
            ["2026-09-17T09:55:00+05:30", 1, 1, 1, 100, 1],
            ["2026-09-17T10:00:00+05:30", 1, 1, 1, 200, 1],
        ]

        def fake_fetch(*args, **kwargs):
            self.assertEqual(logic.historicaldata.time_unit, "minutes")
            self.assertEqual(logic.historicaldata.time_frame, "5")
            return candles

        with patch.object(logic.historicaldata, "fetch_candles_range", side_effect=fake_fetch):
            result = logic.fetch_completed_candles(
                260105,
                timeframe_minutes=5,
                current_time=datetime.fromisoformat("2026-09-17T10:02:00+05:30"),
                limit=50,
            )
        self.assertEqual([row[4] for row in result], [100])


class RunnerSelectionTests(unittest.TestCase):
    def test_runner_loads_only_selected_folder_logic(self):
        with patch.dict(os.environ, {"TRADING_STRATEGY_FOLDER": "shiva_ema50"}, clear=False):
            module = strategy_runner.load_selected_strategy()
        self.assertEqual(module.__name__, "strategies.shiva_ema50.logic")
        self.assertTrue(callable(module.main))

    def test_runner_rejects_paths(self):
        with patch.dict(os.environ, {"TRADING_STRATEGY_FOLDER": "../shiva_ema50"}, clear=False):
            with self.assertRaisesRegex(RuntimeError, "simple folder name"):
                strategy_runner.selected_strategy_folder()


class BasketTests(unittest.TestCase):
    @staticmethod
    def config():
        return logic.Config(
            scope="FNO", underlying="NIFTY", spot_token=256265, option_exchange="NFO",
            lots=1, product="NRML", option_expiry=None, hedge_ratio=0.1,
            paper_mode=True, place_orders=True, force_refresh=False,
            entry_cutoff=datetime.strptime("15:00", "%H:%M").time(),
            strategy_key="NIFTY50",
            state_path=Path("/tmp/unused"), equity_symbol=None, equity_exchange="NSE",
            equity_product="CNC", poll_seconds=0.25,
        )

    def test_bullish_fno_basket_is_hedged_before_core_and_uses_premium_stop(self):
        future = {
            "name": "NIFTY", "instrument_type": "FUT",
            "expiry": (datetime.now() + timedelta(days=30)).strftime("%d%b%Y").upper(),
            "tradingsymbol": "NIFTYSEP26FUT", "exchange": "NFO",
            "instrument_token": 1, "lot_size": 25,
        }
        contracts = [
            {"instrument_type": "CE", "strike": 100, "tradingsymbol": "ATMCE", "exchange": "NFO", "instrument_token": 2, "lot_size": 25},
            {"instrument_type": "PE", "strike": 100, "tradingsymbol": "ATMPE", "exchange": "NFO", "instrument_token": 3, "lot_size": 25},
            {"instrument_type": "CE", "strike": 110, "tradingsymbol": "HEDGECE", "exchange": "NFO", "instrument_token": 4, "lot_size": 25},
            {"instrument_type": "PE", "strike": 90, "tradingsymbol": "HEDGEPE", "exchange": "NFO", "instrument_token": 5, "lot_size": 25},
        ]

        class Client:
            def get_instrument_master(self, *args, **kwargs):
                return [future]

            def get_current_or_next_expiry(self, *args, **kwargs):
                return "24SEP2026"

            def get_option_contracts(self, *args, **kwargs):
                return contracts

            def get_quotes(self, keys):
                prices = {"NFO:NIFTYSEP26FUT": 100, "NFO:ATMCE": 10, "NFO:ATMPE": 11,
                          "NFO:HEDGECE": 1.1, "NFO:HEDGEPE": 0.9}
                return {key: {"last_price": prices[key]} for key in keys}

        class Feed:
            def add_tokens(self, tokens):
                return None

            def get_ltp(self, token, max_age_seconds=5):
                return 100.0

        position = logic._build_fno_position("BULLISH", 100, self.config(), Client(), Feed())

        self.assertEqual([leg.role for leg in position.legs], ["HEDGE_CE", "HEDGE_PE", "FUTURE", "SOLD_OPTION"])
        self.assertEqual(position.legs[-1].symbol, "ATMCE")
        self.assertEqual(position.legs[-1].transaction_type, "SELL")
        self.assertEqual(position.stop_price, 90.0)
        self.assertTrue(all(leg.quantity == 25 for leg in position.legs))

        for direction, quoted_stop, filled_stop in (("BULLISH", 93, 95), ("BEARISH", 107, 109)):
            with self.subTest(direction=direction):
                config = replace(self.config(), stop_loss_amount_enabled=True, stop_loss_amount=7)
                position = logic._build_fno_position(direction, 100, config, Client(), Feed())
                self.assertEqual(position.stop_price, quoted_stop)
                manager = Mock(paper_mode=False)
                manager.place_order.return_value = {"ok": True, "order_id": "test"}
                # Fills differ from quotes for both the future and sold option.
                with patch.object(logic, "_fill_price", side_effect=[1.1, 0.9, 102, 15]), patch.object(logic, "_write_trade_rows"):
                    logic._enter_position(position, manager, Client(), config)
                self.assertEqual(position.future_entry, 102)
                self.assertEqual(position.sold_premium, 15)
                self.assertEqual(position.stop_price, filled_stop)

    def test_strategy_products_allow_carry_forward_delivery_and_intraday_modes(self):
        self.assertEqual(replace(self.config(), product="mis").product, "MIS")
        equity = replace(self.config(), scope="EQUITY", equity_product="mis")
        self.assertEqual(equity.equity_product, "MIS")
        with self.assertRaisesRegex(ValueError, "F&O product"):
            replace(self.config(), product="CNC")
        with self.assertRaisesRegex(ValueError, "Equity product"):
            replace(self.config(), scope="EQUITY", equity_product="NRML")

    def test_stoploss_additions_use_40_percent_budget_without_fixed_otm_step(self):
        contracts = [
            {"instrument_type": "CE", "strike": 100, "tradingsymbol": "ATMCE", "exchange": "NFO", "instrument_token": 2, "lot_size": 25},
            {"instrument_type": "PE", "strike": 100, "tradingsymbol": "ATMPE", "exchange": "NFO", "instrument_token": 3, "lot_size": 25},
            {"instrument_type": "CE", "strike": 110, "tradingsymbol": "CE110", "exchange": "NFO", "instrument_token": 4, "lot_size": 25},
            {"instrument_type": "CE", "strike": 120, "tradingsymbol": "CE120", "exchange": "NFO", "instrument_token": 5, "lot_size": 25},
            {"instrument_type": "PE", "strike": 90, "tradingsymbol": "PE90", "exchange": "NFO", "instrument_token": 6, "lot_size": 25},
            {"instrument_type": "PE", "strike": 80, "tradingsymbol": "PE80", "exchange": "NFO", "instrument_token": 7, "lot_size": 25},
        ]

        class Client:
            def get_current_or_next_expiry(self, *args, **kwargs):
                return "24SEP2026"

            def get_option_contracts(self, *args, **kwargs):
                return contracts

            def get_quotes(self, keys):
                prices = {
                    "NFO:ATMCE": 100, "NFO:ATMPE": 120,
                    "NFO:CE110": 50, "NFO:CE120": 43,
                    "NFO:PE90": 44, "NFO:PE80": 30,
                }
                return {key: {"last_price": prices[key]} for key in keys}

        additions = logic._build_stoploss_additions(100, self.config(), Client())
        self.assertEqual(
            [(leg.role, leg.symbol, leg.transaction_type) for leg in additions],
            [
                ("STOP_HEDGE_CE", "CE120", "BUY"),
                ("STOP_HEDGE_PE", "PE90", "BUY"),
                ("SOLD_CE", "ATMCE", "SELL"),
                ("SOLD_PE", "ATMPE", "SELL"),
            ],
        )
        self.assertLessEqual(sum(leg.entry_quote for leg in additions[:2]), 88)

        # Increasing the budget allows a different, more expensive hedge pair.
        additions = logic._build_stoploss_additions(100, replace(self.config(), stoploss_hedge_ratio=0.5), Client())
        self.assertEqual([leg.symbol for leg in additions[:2]], ["CE110", "PE90"])
        self.assertEqual(sum(leg.entry_quote for leg in additions[:2]), 94)

    def test_future_stop_retains_original_legs_and_adds_required_short_mix(self):
        contracts = [
            {"instrument_type": "CE", "strike": 100, "tradingsymbol": "NEWCE", "exchange": "NFO", "instrument_token": 10, "lot_size": 25},
            {"instrument_type": "PE", "strike": 100, "tradingsymbol": "NEWPE", "exchange": "NFO", "instrument_token": 11, "lot_size": 25},
            {"instrument_type": "CE", "strike": 110, "tradingsymbol": "NEWHEDGECE", "exchange": "NFO", "instrument_token": 12, "lot_size": 25},
            {"instrument_type": "PE", "strike": 90, "tradingsymbol": "NEWHEDGEPE", "exchange": "NFO", "instrument_token": 13, "lot_size": 25},
        ]

        class Client:
            def get_current_or_next_expiry(self, *args, **kwargs):
                return "24SEP2026"

            def get_option_contracts(self, *args, **kwargs):
                return contracts

            def get_quotes(self, keys):
                prices = {
                    "NFO:FUT": 100, "NFO:NEWCE": 10, "NFO:NEWPE": 11,
                    "NFO:NEWHEDGECE": 3, "NFO:NEWHEDGEPE": 3,
                }
                return {key: {"last_price": prices[key]} for key in keys}

        class Manager:
            paper_mode = True

            def __init__(self):
                self.payloads = []

            def place_order(self, payload):
                self.payloads.append(payload)
                return {"ok": True, "order_id": f"PAPER-{len(self.payloads)}"}

        for direction, original_type, future_side, expected in (
            ("BULLISH", "CE", "BUY", (2, 1)),
            ("BEARISH", "PE", "SELL", (1, 2)),
        ):
            with self.subTest(direction=direction):
                legs = [
                    logic.Leg("HEDGE_CE", "HCE", "NFO", 1, "BUY", 25, 1, "NRML", "CE", entry_fill=1),
                    logic.Leg("HEDGE_PE", "HPE", "NFO", 2, "BUY", 25, 1, "NRML", "PE", entry_fill=1),
                    logic.Leg("FUTURE", "FUT", "NFO", 3, future_side, 25, 1, "NRML", "FUT", entry_fill=100),
                    logic.Leg("SOLD_OPTION", f"OLD{original_type}", "NFO", 4, "SELL", 25, 1, "NRML", original_type, entry_fill=12),
                ]
                position = logic.Position("TEST", direction, datetime.now().isoformat(), 100, 12, 99, legs)
                manager = Manager()
                with patch.object(logic, "_write_trade_rows"):
                    converted = logic._convert_stopped_fno_position(
                        position, 100, manager, Client(), self.config(),
                    )
                shorts = [leg for leg in converted.legs if leg.transaction_type == "SELL"]
                self.assertEqual(sum(leg.lots for leg in shorts if leg.instrument_type == "CE"), expected[0])
                self.assertEqual(sum(leg.lots for leg in shorts if leg.instrument_type == "PE"), expected[1])
                self.assertEqual(sum(leg.role == "FUTURE" for leg in converted.legs), 0)
                self.assertEqual(sum(leg.role.startswith("HEDGE_") for leg in converted.legs), 2)
                self.assertEqual(sum(leg.role.startswith("STOP_HEDGE_") for leg in converted.legs), 2)
                self.assertEqual(converted.kind, "STOPLOSS_STRADDLE")

    def test_equity_position_uses_configured_percentage_stop(self):
        config = self.config()
        config.scope = "EQUITY"
        config.equity_symbol = "RELIANCE"
        config.equity_exchange = "NSE"
        config.equity_product = "CNC"
        config.stop_loss_percent = 2.0

        class Client:
            def get_instrument_master(self, *args, **kwargs):
                return [{
                    "tradingsymbol": "RELIANCE", "exchange": "NSE",
                    "instrument_token": 10, "instrument_type": "EQ", "lot_size": 1,
                }]

        from strategies.shiva_ema50_equity.logic import build_equity_position

        position = build_equity_position(config, Client(), 2500.0)
        self.assertEqual(position.legs[0].quantity, 1)
        self.assertEqual(position.legs[0].product, "CNC")
        self.assertEqual(position.stop_price, 2450.0)

    def test_load_state_does_not_restore_position_already_exited_in_ledger(self):
        config = self.config()
        with tempfile.TemporaryDirectory() as directory:
            config.state_path = Path(directory) / "state.json"
            config.state_path.write_text(json.dumps({
                "trade_date": datetime.now().date().isoformat(),
                "traded_today": True,
                "position": {
                    "trade_id": "S50-OLD",
                    "direction": "BEARISH",
                    "opened_at": datetime.now().isoformat(),
                    "future_entry": 23000.0,
                    "sold_premium": 100.0,
                    "stop_price": 23100.0,
                    "legs": [{
                        "role": "FUTURE", "symbol": "NIFTYFUT", "exchange": "NFO",
                        "instrument_token": 1, "transaction_type": "SELL", "quantity": 65,
                        "lots": 1, "product": "NRML", "instrument_type": "FUT",
                    }],
                },
            }), encoding="utf-8")
            with patch.object(logic, "_position_fully_exited_in_ledger", return_value=True):
                traded_today, position = logic._load_today_state(config)
        self.assertTrue(traded_today)
        self.assertIsNone(position)


class StrikeSelectionTests(unittest.TestCase):
    @staticmethod
    def contracts(strikes=(70, 80, 90, 100, 110, 120, 130)):
        return [
            {
                "instrument_type": option_type, "strike": strike,
                "tradingsymbol": f"OPT{strike}{option_type}", "exchange": "NFO",
                "instrument_token": index * 2 + offset + 1, "lot_size": 25,
            }
            for index, strike in enumerate(strikes)
            for offset, option_type in enumerate(("CE", "PE"))
        ]

    def test_environment_defaults_preserve_atm_and_read_selected_strike(self):
        with patch.dict(os.environ, {}, clear=True):
            config = logic.Config.from_env()
            self.assertEqual((config.strike_selection, config.strike_steps, config.strike_price), ("ATM", 1, None))
        with patch.dict(os.environ, {
            "SHIV_STRIKE_SELECTION": " specific ",
            "SHIV_STRIKE_STEPS": "2",
            "SHIV_STRIKE_PRICE": "23150.5",
        }, clear=True):
            config = logic.Config.from_env()
            self.assertEqual((config.strike_selection, config.strike_steps, config.strike_price), ("SPECIFIC", 2, 23150.5))

    def test_environment_rejects_invalid_strike_configuration(self):
        cases = [
            ({"SHIV_STRIKE_SELECTION": "UNKNOWN"}, "SHIV_STRIKE_SELECTION"),
            ({"SHIV_STRIKE_SELECTION": "SPECIFIC"}, "SHIV_STRIKE_PRICE is required"),
        ]
        cases.extend(({"SHIV_STRIKE_STEPS": value}, "SHIV_STRIKE_STEPS") for value in ("0", "-1", "1.5", "abc"))
        cases.extend(({"SHIV_STRIKE_PRICE": value}, "SHIV_STRIKE_PRICE") for value in ("0", "-50", "nan", "inf", "abc"))
        for environment, message in cases:
            with self.subTest(environment=environment), patch.dict(os.environ, environment, clear=True):
                with self.assertRaisesRegex(ValueError, message):
                    logic.Config.from_env()

    def test_call_and_put_moneyness_use_distinct_available_strikes(self):
        contracts = self.contracts((70, 80, 100, 110, 130))
        contracts.append(dict(contracts[6]))  # Duplicate listings must not count as extra steps.
        for selection, option_type, expected in (
            ("ATM", "CE", 100), ("ATM", "PE", 100),
            ("ITM", "CE", 70), ("ITM", "PE", 130),
            ("OTM", "CE", 130), ("OTM", "PE", 70),
        ):
            with self.subTest(selection=selection, option_type=option_type):
                config = replace(BasketTests.config(), strike_selection=selection, strike_steps=2)
                contract = logic._selected_option(contracts, option_type, 103, config)
                self.assertEqual(contract["strike"], expected)

    def test_direct_config_rejects_noninteger_steps_and_boolean_price(self):
        for steps in (True, 1.5, 0, -1):
            with self.subTest(steps=steps), self.assertRaisesRegex(ValueError, "SHIV_STRIKE_STEPS"):
                replace(BasketTests.config(), strike_steps=steps)
        with self.assertRaisesRegex(ValueError, "SHIV_STRIKE_PRICE"):
            replace(BasketTests.config(), strike_price=True)

    def test_atm_tie_keeps_existing_contract_order(self):
        contracts = self.contracts((110, 100))
        selected = logic._selected_option(contracts, "CE", 105, BasketTests.config())
        self.assertEqual(selected["strike"], 110)

    def test_specific_strike_is_exact_and_never_falls_back(self):
        for option_type in ("CE", "PE"):
            with self.subTest(option_type=option_type):
                config = replace(BasketTests.config(), strike_selection="SPECIFIC", strike_price=110)
                self.assertEqual(logic._selected_option(self.contracts(), option_type, 100, config)["strike"], 110)
                unavailable = replace(config, strike_price=115)
                with self.assertRaisesRegex(ValueError, f"No {option_type} contract available at requested strike 115"):
                    logic._selected_option(self.contracts(), option_type, 100, unavailable)

    def test_unavailable_offset_or_option_type_raises(self):
        for selection in ("ITM", "OTM"):
            for option_type in ("CE", "PE"):
                with self.subTest(selection=selection, option_type=option_type):
                    config = replace(BasketTests.config(), strike_selection=selection, strike_steps=4)
                    with self.assertRaisesRegex(ValueError, f"No {selection} {option_type} contract available"):
                        logic._selected_option(self.contracts(), option_type, 100, config)
        with self.assertRaisesRegex(ValueError, "No PE contracts available"):
            logic._selected_option([self.contracts()[0]], "PE", 100, BasketTests.config())

    def test_entry_baskets_apply_selection_and_hedge_relative_to_sold_strike(self):
        client = Mock()
        client.get_quotes.side_effect = lambda keys: {key: {"last_price": 10} for key in keys}
        feed = Mock()
        feed.get_ltp.return_value = 100
        future = {
            "tradingsymbol": "FUT", "exchange": "NFO", "instrument_type": "FUT",
            "instrument_token": 100, "lot_size": 25,
        }
        for selection, direction, expected in (
            ("ITM", "BULLISH", 80), ("ITM", "BEARISH", 120),
            ("OTM", "BULLISH", 120), ("OTM", "BEARISH", 80),
            ("SPECIFIC", "BULLISH", 110), ("SPECIFIC", "BEARISH", 110),
        ):
            with self.subTest(selection=selection, direction=direction):
                config = replace(BasketTests.config(), strike_selection=selection, strike_steps=2, strike_price=110)
                with patch.object(logic, "_future_contract", return_value=future), patch.object(
                    logic, "_option_contracts", return_value=("TEST", self.contracts()),
                ):
                    position = logic._build_fno_position(direction, 100, config, client, feed)
                sold = next(leg for leg in position.legs if leg.role == "SOLD_OPTION")
                ce_hedge = next(leg for leg in position.legs if leg.role == "HEDGE_CE")
                pe_hedge = next(leg for leg in position.legs if leg.role == "HEDGE_PE")
                self.assertEqual(sold.strike, expected)
                self.assertGreater(ce_hedge.strike, sold.strike)
                self.assertLess(pe_hedge.strike, sold.strike)

    def test_configured_buy_hedge_selection_uses_displayed_strike_offset(self):
        client = Mock()
        client.get_quotes.side_effect = lambda keys: {key: {"last_price": 10} for key in keys}
        feed = Mock()
        feed.get_ltp.return_value = 100
        future = {
            "tradingsymbol": "FUT", "exchange": "NFO", "instrument_type": "FUT",
            "instrument_token": 100, "lot_size": 25,
        }
        config = replace(BasketTests.config(), hedge_selection="2OTM")
        with patch.object(logic, "_future_contract", return_value=future), patch.object(
            logic, "_option_contracts", return_value=("TEST", self.contracts()),
        ):
            position = logic._build_fno_position("BULLISH", 100, config, client, feed)
        ce_hedge = next(leg for leg in position.legs if leg.role == "HEDGE_CE")
        pe_hedge = next(leg for leg in position.legs if leg.role == "HEDGE_PE")
        self.assertEqual(ce_hedge.strike, 120)
        self.assertEqual(pe_hedge.strike, 80)

    def test_stoploss_additions_always_sell_current_atm_regardless_of_entry_selection(self):
        client = Mock()
        def quotes(keys):
            prices = {
                "NFO:OPT70CE": 1, "NFO:OPT70PE": 1,
                "NFO:OPT80CE": 2, "NFO:OPT80PE": 2,
                "NFO:OPT90CE": 5, "NFO:OPT90PE": 5,
                "NFO:OPT100CE": 10, "NFO:OPT100PE": 10,
                "NFO:OPT110CE": 8, "NFO:OPT110PE": 5,
                "NFO:OPT120CE": 4, "NFO:OPT120PE": 2,
                "NFO:OPT130CE": 2, "NFO:OPT130PE": 1,
            }
            return {key: {"last_price": prices[key]} for key in keys}
        client.get_quotes.side_effect = quotes
        for selection in ("ITM", "OTM", "SPECIFIC"):
            with self.subTest(selection=selection):
                config = replace(BasketTests.config(), strike_selection=selection, strike_steps=2, strike_price=110)
                with patch.object(logic, "_option_contracts", return_value=("TEST", self.contracts())):
                    additions = logic._build_stoploss_additions(100, config, client)
                sold = [leg for leg in additions if leg.transaction_type == "SELL"]
                hedges = [leg for leg in additions if leg.transaction_type == "BUY"]
                self.assertEqual([leg.strike for leg in sold], [100, 100])
                self.assertEqual(len(hedges), 2)
                self.assertLessEqual(sum(leg.entry_quote for leg in hedges), 8)


if __name__ == "__main__":
    unittest.main()
