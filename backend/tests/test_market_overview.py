import ast
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from flask import Flask, jsonify, request


class MarketOverviewTests(unittest.TestCase):
    def setUp(self):
        # Load only this route: importing the app starts production background services.
        source = Path(__file__).resolve().parents[1] / "dashboard_backend" / "app.py"
        names = {"MARKET_OVERVIEW_QUOTES", "MARKET_OVERVIEW_TTL", "_market_overview_cache", "market_overview"}
        body = [node for node in ast.parse(source.read_text(encoding="utf-8")).body
                if getattr(node, "name", None) in names
                or getattr(getattr(node, "target", None), "id", None) in names
                or any(getattr(target, "id", None) in names for target in getattr(node, "targets", []))]
        self.calls = 0
        self.quotes: Any = {"NSE:NIFTY 50": {"last_price": 25250.0, "ohlc": {"close": 25000.0}}}
        self.broker = SimpleNamespace(broker="zerodha", access_token="token")
        app = Flask(__name__)
        exec(compile(ast.Module(body=body, type_ignores=[]), "routes", "exec"), dict(
            app=app, login_required=lambda fn: fn, request=request, jsonify=jsonify, Any=Any, time=time, datetime=datetime,
            EXCHANGE_TZ=timezone(timedelta(hours=5, minutes=30)), Broker=object,
            db=SimpleNamespace(session=SimpleNamespace(get=lambda model, broker_id: self.broker)),
            _kite_for=lambda broker: SimpleNamespace(ohlc=self.ohlc),
        ))
        self.client = app.test_client()

    def ohlc(self, keys):
        self.calls += 1
        if isinstance(self.quotes, Exception):
            raise self.quotes
        return self.quotes

    def test_change_from_previous_close_and_missing_index(self):
        rows = self.client.get("/api/market-overview?brokerId=1").get_json()["indices"]
        self.assertEqual(rows[0], {"label": "NIFTY 50", "last": 25250.0, "change": 250.0, "changePct": 1.0})
        self.assertIsNone(rows[-1]["last"])
        self.assertIsNone(rows[-1]["changePct"])

    def test_repeated_requests_share_one_quote_call(self):
        self.client.get("/api/market-overview?brokerId=1")
        self.client.get("/api/market-overview?brokerId=1")
        self.assertEqual(self.calls, 1)

    def test_errors(self):
        self.quotes = RuntimeError("session expired")
        self.assertEqual(self.client.get("/api/market-overview?brokerId=1").status_code, 502)
        self.broker = None
        self.assertEqual(self.client.get("/api/market-overview").status_code, 400)


if __name__ == "__main__":
    unittest.main()
