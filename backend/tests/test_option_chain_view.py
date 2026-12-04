import ast
import re
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
import unittest
from zoneinfo import ZoneInfo

from flask import Flask, jsonify, request
import requests
from option_chain import ZerodhaOptionChainClient
from unified_option_chain import enrich_leg_with_calculated_greeks


class OptionChainViewTests(unittest.TestCase):
    def setUp(self):
        today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
        self.expiries = [(today + timedelta(days=7 * i + 3)).strftime("%d%b%Y").upper() for i in range(3)]
        strikes = range(24000, 26050, 50)
        self.contracts = [dict(name="NIFTY", exchange="NFO", expiry=expiry, tradingsymbol=f"NIFTY{expiry}{strike}{side}",
                               instrument_type=side, strike=strike, lot_size=65)
                          for expiry in self.expiries for strike in strikes for side in ("CE", "PE")]
        self.contracts += [dict(name="PAYTM", exchange="NFO", expiry=self.expiries[0], tradingsymbol=f"PAYTM{self.expiries[0]}{strike}{side}",
                                instrument_type=side, strike=strike, lot_size=725)
                           for strike in range(1100, 1420, 20) for side in ("CE", "PE")]
        self.contracts += [dict(name="PAYTM", exchange="NFO", expiry=self.expiries[0], tradingsymbol="PAYTM26DECFUT",
                                instrument_type="FUT", strike=0, lot_size=725),
                           dict(name="SENSEX", exchange="BFO", expiry=self.expiries[0], tradingsymbol="SENSEX26DEC81000CE",
                                instrument_type="CE", strike=81000, lot_size=20)]
        contracts = self.contracts
        self.queries = []
        queries = self.queries
        self.masters = []
        masters = self.masters

        def quote(key):
            if key == "NSE:NIFTY 50":
                return {"last_price": 25010, "ohlc": {"close": 25000}}
            if key == "NSE:INDIA VIX":
                return {"last_price": 15.1, "ohlc": {"close": 15.4}}
            if key == "NSE:PAYTM":
                return {"last_price": 1263.4, "ohlc": {"close": 1250}}
            spot = 1263.4 if "PAYTM" in key else 25010
            strike = int(key[-6:-2]) if "PAYTM" in key else int(key[-7:-2])
            call = key.endswith("CE")
            intrinsic = max(spot - strike, 0) if call else max(strike - spot, 0)
            return {"last_price": intrinsic + 60, "ohlc": {"close": intrinsic + 50}, "oi": 120000, "volume": 5000}

        class Client(ZerodhaOptionChainClient):
            def __init__(self, **kwargs):
                pass

            def get_option_contracts(self, underlying, exchange="NFO", **kwargs):
                return [row for row in contracts if row["name"] == underlying and row["exchange"] == exchange
                        and row["instrument_type"] in ("CE", "PE")]

            def get_instrument_master(self, exchange="NFO", **kwargs):
                masters.append(exchange)
                return [row for row in contracts if row["exchange"] == exchange]

            def get_quotes(self, instruments):
                queries.append(list(instruments))
                return {key: quote(key) for key in instruments}

        # Load only the route and its helpers: importing the app starts production background services.
        source = Path(__file__).resolve().parents[1] / "dashboard_backend" / "app.py"
        tree = ast.parse(source.read_text(encoding="utf-8"))
        wanted = {"option_chain_view", "option_chain_underlyings", "_option_chain_broker", "_quote_change", "_safe_float"}
        constants = {"OPTION_CHAIN_VIX_QUOTE", "OPTION_UNDERLYINGS_CACHE", "OPTION_UNDERLYINGS_TTL_SECONDS"}
        body = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in wanted]
        body += [node for node in tree.body if (isinstance(node, ast.Assign) and any(getattr(t, "id", "") in constants for t in node.targets))
                 or (isinstance(node, ast.AnnAssign) and getattr(node.target, "id", "") in constants)]
        app = Flask(__name__)
        broker = SimpleNamespace(api_key="test", access_token="test")
        namespace = dict(app=app, login_required=lambda fn: fn, request=request, jsonify=jsonify, Any=object, re=re, time=time,
                         db=SimpleNamespace(session=SimpleNamespace(get=lambda *args: broker)),
                         Broker=object, ZerodhaOptionChainClient=Client, datetime=datetime,
                         EXCHANGE_TZ=ZoneInfo("Asia/Kolkata"), requests=requests,
                         enrich_leg_with_calculated_greeks=enrich_leg_with_calculated_greeks,
                         INDEX_DEFAULTS={"NIFTY50": {"underlying": "NIFTY", "exchange": "NFO", "label": "Nifty 50"},
                                         "SENSEX": {"underlying": "SENSEX", "exchange": "BFO", "label": "Sensex"}})
        exec(compile(ast.Module(body=body, type_ignores=[]), "routes", "exec"), namespace)
        self.client = app.test_client()

    def chain(self, **kwargs):
        return self.client.get("/api/option-chain", query_string=dict(index="NIFTY50", brokerId=1, **kwargs))

    def test_returns_strikes_around_atm_with_oi_and_greeks(self):
        response = self.chain(strikes=5)
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["expiry"], self.expiries[0])
        self.assertEqual(data["expiries"], self.expiries)
        self.assertEqual(data["spot"], 25010)
        self.assertEqual(data["spotChange"], {"points": 10, "percent": 0.04})
        self.assertEqual(data["vix"], 15.1)
        self.assertEqual([row["strike"] for row in data["rows"]], [float(s) for s in range(24750, 25300, 50)])
        atm = next(row for row in data["rows"] if row["atm"])
        self.assertEqual(atm["strike"], 25000)
        for side in ("call", "put"):
            leg = atm[side]
            self.assertEqual(leg["oi"], 120000)
            self.assertEqual(leg["lotSize"], 65)
            self.assertEqual(leg["change"]["points"], 10)
            for greek in ("iv", "delta", "gamma", "theta", "vega"):
                self.assertIsNotNone(leg[greek], f"{side} {greek}")
        self.assertGreater(atm["call"]["delta"], 0)
        self.assertLess(atm["put"]["delta"], 0)
        # One quote call for the index and VIX, one for the visible strikes only.
        self.assertEqual(len(self.queries), 2)
        self.assertEqual(len(self.queries[1]), 22)

    def test_selected_expiry_and_strike_width_limits(self):
        data = self.chain(expiry=self.expiries[2], strikes=100).get_json()
        self.assertEqual(data["expiry"], self.expiries[2])
        self.assertIn(self.expiries[2], data["rows"][0]["call"]["symbol"])
        self.assertLessEqual(len(data["rows"]), 81)

    def test_stock_chain_uses_cash_quote_for_spot(self):
        response = self.client.get("/api/option-chain", query_string=dict(underlying="paytm", exchange="NFO", brokerId=1, strikes=5))
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual((data["index"], data["label"], data["underlying"]), ("PAYTM", "PAYTM", "PAYTM"))
        self.assertEqual(data["spot"], 1263.4)
        self.assertEqual(self.queries[0][0], "NSE:PAYTM")
        atm = next(row for row in data["rows"] if row["atm"])
        self.assertEqual(atm["strike"], 1260)
        self.assertEqual(atm["call"]["lotSize"], 725)

    def test_underlying_that_is_an_index_keeps_its_label(self):
        data = self.client.get("/api/option-chain", query_string=dict(underlying="NIFTY", exchange="NFO", brokerId=1)).get_json()
        self.assertEqual((data["index"], data["label"]), ("NIFTY50", "Nifty 50"))

    def test_bad_underlying_or_exchange_is_rejected(self):
        for args in (dict(underlying="PAYTM", exchange="NSE"), dict(underlying="PAY TM;DROP", exchange="NFO")):
            self.assertEqual(self.client.get("/api/option-chain", query_string=dict(brokerId=1, **args)).status_code, 400)
        self.assertEqual(self.queries, [])

    def test_underlyings_list_indices_first_then_stocks_and_is_cached(self):
        response = self.client.get("/api/option-chain/underlyings?brokerId=1")
        self.assertEqual(response.status_code, 200)
        rows = response.get_json()["underlyings"]
        self.assertEqual([(row["symbol"], row["exchange"], row["kind"]) for row in rows],
                         [("NIFTY", "NFO", "index"), ("SENSEX", "BFO", "index"), ("PAYTM", "NFO", "stock")])
        self.assertEqual(rows[0]["label"], "Nifty 50")
        self.client.get("/api/option-chain/underlyings?brokerId=1")
        self.assertEqual(self.masters, ["NFO", "BFO"])

    def test_unknown_index_and_unlisted_expiry_are_rejected_before_quotes(self):
        self.assertEqual(self.client.get("/api/option-chain?index=NOPE").status_code, 404)
        self.assertEqual(self.chain(expiry="01JAN2020").status_code, 400)
        self.assertEqual(self.queries, [])


if __name__ == "__main__":
    unittest.main()
