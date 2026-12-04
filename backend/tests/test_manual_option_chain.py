import ast
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
import unittest
from zoneinfo import ZoneInfo

from flask import Flask, jsonify, request
import requests
from option_chain import ZerodhaOptionChainClient


class ManualOptionChainTests(unittest.TestCase):
    def setUp(self):
        today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
        self.expiries = [(today + timedelta(days=i)).strftime("%d%b%Y").upper() for i in range(-1, 12)]
        self.contracts = [dict(name="NIFTY", exchange="NFO", expiry=expiry,
                               tradingsymbol=f"NIFTY{expiry}25000{side}",
                               instrument_type=side, strike=25000, lot_size=65)
                          for expiry in reversed(self.expiries) for side in ("CE", "PE")]
        contracts = self.contracts
        self.queries = []
        queries = self.queries

        class Client(ZerodhaOptionChainClient):
            def __init__(self, **kwargs):
                pass

            def get_instrument_master(self, exchange="NFO", **kwargs):
                return contracts if exchange == "NFO" else []

            def get_option_contracts(self, underlying, exchange="NFO", **kwargs):
                return [row for row in contracts if row["name"] == underlying and row["exchange"] == exchange]

            def get_quotes(self, instruments):
                queries.extend(instruments)
                return {key: {"last_price": 25010 if key == "NSE:NIFTY 50" else 100} for key in instruments}

        # Load only the routes: importing the app starts production background services.
        tree = ast.parse((Path(__file__).resolve().parents[1] / "dashboard_backend" / "app.py").read_text())
        routes = [node for node in tree.body if isinstance(node, ast.FunctionDef)
                  and node.name in {"manual_option_chain", "strategy_expiries", "strategy_strikes"}]
        app = Flask(__name__)
        broker = SimpleNamespace(api_key="test", access_token="test")
        namespace = dict(app=app, login_required=lambda fn: fn, request=request, jsonify=jsonify,
                         db=SimpleNamespace(session=SimpleNamespace(get=lambda *args: broker)),
                         Broker=object, ZerodhaOptionChainClient=Client, datetime=datetime,
                         EXCHANGE_TZ=ZoneInfo("Asia/Kolkata"), requests=requests,
                         INDEX_DEFAULTS={"NIFTY50": {"underlying": "NIFTY", "exchange": "NFO", "label": "Nifty 50"}},
                         _safe_float=lambda value: float(value) if value is not None else None,
                         _strike_selection_choices=lambda contracts, reference: [{"value": "ATM", "label": "ATM"}])
        exec(compile(ast.Module(body=routes, type_ignores=[]), "routes", "exec"), namespace)
        self.client = app.test_client()

    def chain(self, symbol="NIFTY 50", exchange="NSE", **kwargs):
        return self.client.get("/api/manual-option-chain", query_string=dict(symbol=symbol, exchange=exchange, brokerId=1, **kwargs))

    def test_nifty_cash_index_and_aliases_return_chain_and_ten_sorted_expiries(self):
        for symbol in ("NIFTY 50", "NIFTY50", "NIFTY"):
            response = self.chain(symbol)
            self.assertEqual(response.status_code, 200)
            data = response.get_json()
            self.assertEqual(data["underlying"], "NIFTY")
            self.assertEqual(data["exchange"], "NFO")
            self.assertEqual(data["expiries"], self.expiries[1:11])
            self.assertEqual(data["expiry"], self.expiries[1])
            self.assertEqual(data["rows"][0]["call"]["lotSize"], 65)
            self.assertTrue(data["rows"][0]["atm"])
        self.assertIn("NSE:NIFTY 50", self.queries)

    def test_selected_expiry_loads_exact_contracts(self):
        expiry = self.expiries[5]
        data = self.chain(expiry=expiry).get_json()
        self.assertEqual(data["expiry"], expiry)
        self.assertIn(expiry, data["rows"][0]["call"]["symbol"])
        self.assertIn(expiry, data["rows"][0]["put"]["symbol"])

    def test_invalid_expired_and_unlisted_expiries_are_rejected_before_quotes(self):
        for expiry in ("invalid", self.expiries[0], self.expiries[-1]):
            self.assertEqual(self.chain(expiry=expiry).status_code, 400)
        self.assertEqual(self.queries, [])

    def test_derivative_symbol_uses_master_underlying(self):
        symbol = self.contracts[0]["tradingsymbol"]
        response = self.chain(symbol, "NFO")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["underlying"], "NIFTY")

    def test_sold_strikes_default_to_nearest_and_list_available_expiries(self):
        response = self.client.get("/api/strategies/NIFTY50/strikes?brokerId=1")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["expiry"], self.expiries[1])
        self.assertEqual(data["expiries"], self.expiries[1:11])

    def test_sold_strikes_use_selected_expiry_for_both_option_prices(self):
        expiry = self.expiries[5]
        response = self.client.get("/api/strategies/NIFTY50/strikes", query_string=dict(brokerId=1, expiry=expiry))
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["expiry"], expiry)
        for side in ("call", "put"):
            self.assertIn(expiry, data["rows"][0][side]["symbol"])
            self.assertEqual(data["rows"][0][side]["ltp"], 100)

    def test_sold_strikes_reject_unavailable_expiries_before_fetching_quotes(self):
        for expiry in ("invalid", self.expiries[0], self.expiries[-1]):
            response = self.client.get("/api/strategies/NIFTY50/strikes", query_string=dict(brokerId=1, expiry=expiry))
            self.assertEqual(response.status_code, 400)
        self.assertEqual(self.queries, [])

    def test_strategy_expiry_list_also_returns_ten(self):
        response = self.client.get("/api/strategies/NIFTY50/expiries?brokerId=1")
        self.assertEqual(response.get_json()["expiries"], self.expiries[1:11])

    def test_other_index_names_resolve_and_short_lists_are_not_padded(self):
        for symbol, underlying in (("NIFTY BANK", "BANKNIFTY"), ("NIFTY FIN SERVICE", "FINNIFTY"),
                                   ("NIFTY MID SELECT", "MIDCPNIFTY"), ("NIFTY NEXT 50", "NIFTYNXT50"),
                                   ("SENSEX", "SENSEX"), ("RELIANCE", "RELIANCE")):
            self.assertEqual(ZerodhaOptionChainClient.resolve_underlying(symbol), underlying)
        self.assertEqual(ZerodhaOptionChainClient.upcoming_expiries(
            [{"expiry": "13OCT2026"}, {"expiry": "13OCT2026"}], date(2026, 10, 12)), ["13OCT2026"])


if __name__ == "__main__":
    unittest.main()
