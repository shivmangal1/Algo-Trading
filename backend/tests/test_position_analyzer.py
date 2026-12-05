import ast
import re
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
import unittest
from zoneinfo import ZoneInfo

from flask import Flask, jsonify, request
import requests
from option_chain import ZerodhaOptionChainClient


class PositionAnalyzerTests(unittest.TestCase):
    def setUp(self):
        today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
        self.near = today + timedelta(days=10)
        self.far = today + timedelta(days=38)
        near, far = (day.strftime("%d%b%Y").upper() for day in (self.near, self.far))
        rows = [dict(name="BANKNIFTY", exchange="NFO", expiry=expiry, tradingsymbol=f"BANKNIFTY{expiry}{strike}{side}",
                     instrument_type=side, strike=strike, lot_size="30")
                for expiry in (near, far) for strike in range(60000, 68100, 100) for side in ("CE", "PE")]
        rows += [dict(name="BANKNIFTY", exchange="NFO", expiry=near, tradingsymbol="BANKNIFTYNEARFUT", instrument_type="FUT", strike=0, lot_size="30")]
        self.near_code = near
        self.queries = []
        queries = self.queries

        def quote(key):
            if key == "NSE:NIFTY BANK":
                return {"last_price": 64118.75, "ohlc": {"close": 63280}}
            if key.endswith("FUT"):
                return {"last_price": 64400}
            return {"last_price": 120.5, "oi": 1000 if key.endswith("CE") else 2000}

        class Client(ZerodhaOptionChainClient):
            def __init__(self, **kwargs):
                pass

            def get_instrument_master(self, exchange="NFO", **kwargs):
                return [row for row in rows if row["exchange"] == exchange]

            def get_option_contracts(self, underlying, exchange="NFO", **kwargs):
                return [row for row in rows if row["name"] == underlying and row["instrument_type"] in ("CE", "PE")]

            def get_quotes(self, instruments):
                queries.append(list(instruments))
                return {key: quote(key) for key in instruments}

        # Load only the route and its helpers: importing the app starts production background services.
        source = Path(__file__).resolve().parents[1] / "dashboard_backend" / "app.py"
        tree = ast.parse(source.read_text(encoding="utf-8"))
        wanted = {"position_analyzer", "_option_chain_broker", "_quote_change", "_safe_float"}
        constants = {"POSITION_ANALYZER_MAX_LEGS", "POSITION_ANALYZER_OI_STRIKES"}
        body = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in wanted]
        body += [node for node in tree.body if isinstance(node, ast.Assign) and any(getattr(t, "id", "") in constants for t in node.targets)]
        app = Flask(__name__)
        broker = SimpleNamespace(api_key="test", access_token="test")
        namespace = dict(app=app, login_required=lambda fn: fn, request=request, jsonify=jsonify, Any=object, re=re,
                         db=SimpleNamespace(session=SimpleNamespace(get=lambda *args: broker)), Broker=object,
                         ZerodhaOptionChainClient=Client, datetime=datetime, EXCHANGE_TZ=ZoneInfo("Asia/Kolkata"), requests=requests)
        exec(compile(ast.Module(body=body, type_ignores=[]), "routes", "exec"), namespace)
        self.client = app.test_client()

    def analyze(self, symbols, **kwargs):
        args = dict(underlying="BANKNIFTY", exchange="NFO", brokerId=1, symbols=",".join(symbols))
        return self.client.get("/api/position-analyzer", query_string={**args, **kwargs})

    def test_describes_each_contract_with_live_prices_spot_and_oi(self):
        legs = ["BANKNIFTYNEARFUT", f"BANKNIFTY{self.near_code}62500PE", f"BANKNIFTY{self.near_code}63500CE"]
        response = self.analyze(legs)
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual((data["underlying"], data["spot"]), ("BANKNIFTY", 64118.75))
        self.assertEqual(data["spotChange"]["points"], 838.75)
        fut = data["instruments"]["BANKNIFTYNEARFUT"]
        self.assertEqual((fut["type"], fut["strike"], fut["expiry"], fut["lotSize"], fut["ltp"]), ("FUT", None, self.near.isoformat(), 30, 64400))
        put = data["instruments"][legs[1]]
        self.assertEqual((put["type"], put["strike"], put["ltp"]), ("PE", 62500, 120.5))
        self.assertEqual(data["oiExpiry"], self.near.isoformat())
        self.assertEqual(len(data["oi"]), 41)
        self.assertEqual(data["oi"][20]["strike"], 64100)
        self.assertEqual((data["oi"][0]["callOi"], data["oi"][0]["putOi"]), (1000, 2000))
        # One quote call for the spot and the legs, one for open interest.
        self.assertEqual(len(self.queries), 2)
        self.assertEqual(self.queries[0][0], "NSE:NIFTY BANK")

    def test_unknown_contracts_are_skipped_and_all_unknown_is_an_error(self):
        data = self.analyze(["BANKNIFTYNEARFUT", "NOSUCHFUT"]).get_json()
        self.assertEqual(list(data["instruments"]), ["BANKNIFTYNEARFUT"])
        self.assertEqual(data["oi"], [])           # futures only: no option expiry to show open interest for
        self.assertEqual(self.analyze(["NOSUCHFUT"]).status_code, 400)

    def test_bad_input_is_rejected_before_any_quote(self):
        self.assertEqual(self.analyze([]).status_code, 400)
        self.assertEqual(self.analyze(["A;DROP"]).status_code, 400)
        self.assertEqual(self.analyze(["BANKNIFTYNEARFUT"], exchange="NSE").status_code, 400)
        self.assertEqual(self.queries, [])


if __name__ == "__main__":
    unittest.main()
