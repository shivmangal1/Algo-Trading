import ast
import json
import tempfile
import threading
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
import unittest
from unittest import mock

from flask import Flask, jsonify, request


class FakeKite:
    def __init__(self, api_key):
        self.api_key = api_key
        self.token = None

    def set_access_token(self, token):
        self.token = token


class ScannerRouteTests(unittest.TestCase):
    def setUp(self):
        # Load only the scanner routes and helpers: importing the app starts production background services.
        source = Path(__file__).resolve().parents[1] / "dashboard_backend" / "app.py"
        tree = ast.parse(source.read_text(encoding="utf-8"))
        wanted = {"_scanner_segment", "_scanner_saved_result", "_scanner_worker", "_scanner_busy", "scanner_status", "scanner_run", "scanner_stop"}
        constants = {"SCANNER_SEGMENTS", "SCANNER_LOCK", "SCANNER_STATE"}
        body = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in wanted]
        body += [node for node in tree.body if (isinstance(node, ast.Assign) and any(getattr(t, "id", "") in constants for t in node.targets))
                 or (isinstance(node, ast.AnnAssign) and getattr(node.target, "id", "") in constants)]
        self.folder = tempfile.TemporaryDirectory()
        self.broker = SimpleNamespace(api_key="key", access_token="token")
        app = Flask(__name__)
        self.namespace = dict(
            app=app, login_required=lambda fn: fn, request=request, jsonify=jsonify, Any=Any, json=json,
            threading=threading, datetime=datetime, KiteConnect=FakeKite, Broker=object,
            SCANNER_RESULT_PATHS={segment: Path(self.folder.name) / "cache" / f"{segment}_scanner.json"
                                  for segment in ("fno", "cash", "alpha", "intraday", "swing")},
            db=SimpleNamespace(session=SimpleNamespace(get=lambda model, broker_id: self.broker)),
        )
        exec(compile(ast.Module(body=body, type_ignores=[]), "routes", "exec"), self.namespace)
        self.client = app.test_client()

    def tearDown(self):
        self.folder.cleanup()

    def wait_for_scan(self):
        for thread in threading.enumerate():
            if thread.name.endswith("-scanner"):
                thread.join(5)

    def test_no_result_before_the_first_scan(self):
        data = self.client.get("/api/scanner").get_json()
        self.assertFalse(data["running"])
        self.assertIsNone(data["result"])

    def test_run_saves_matches_and_reports_progress(self):
        calls = []

        def run_scan(kite, progress=None, should_stop=None, segment="fno"):
            calls.append((kite.api_key, kite.token))
            progress(1, 2)
            progress(2, 2)
            return {"session": "2026-12-04", "universe": 2, "conditions": ["c"], "rsPeriod": 123,
                    "matches": [{"symbol": "SBIN", "name": "STATE BANK OF INDIA", "close": 900.0, "change_pct": 1.5,
                                 "volume": 1e6, "rs": 0.12, "passed": True, "failed": []}],
                    "failures": [{"symbol": "TCS", "failed": ["close > SMA 50"]}]}

        with mock.patch("indicator.fno_screener.run_scan", run_scan):
            response = self.client.post("/api/scanner/run", json={"brokerId": 1})
            self.assertEqual(response.status_code, 202)
            self.wait_for_scan()
        self.assertEqual(calls, [("key", "token")])
        data = self.client.get("/api/scanner").get_json()
        self.assertFalse(data["running"])
        self.assertIsNone(data["error"])
        self.assertEqual((data["done"], data["total"]), (2, 2))
        result = data["result"]
        self.assertEqual(result["session"], "2026-12-04")
        self.assertEqual([row["symbol"] for row in result["matches"]], ["SBIN"])
        self.assertNotIn("failed", result["matches"][0])
        self.assertNotIn("failures", result)
        self.assertIn("scannedAt", result)

    def test_failed_scan_keeps_the_previous_result_and_reports_the_error(self):
        path = self.namespace["SCANNER_RESULT_PATHS"]["fno"]
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"session": "2026-12-03", "matches": []}), encoding="utf-8")

        def run_scan(kite, progress=None, should_stop=None, segment="fno"):
            raise RuntimeError("Token expired")

        with mock.patch("indicator.fno_screener.run_scan", run_scan):
            self.client.post("/api/scanner/run", json={"brokerId": 1})
            self.wait_for_scan()
        data = self.client.get("/api/scanner").get_json()
        self.assertEqual(data["error"], "Token expired")
        self.assertEqual(data["result"]["session"], "2026-12-03")

    def test_second_run_while_one_is_running_is_refused(self):
        self.namespace["SCANNER_STATE"]["fno"]["running"] = True
        self.assertEqual(self.client.post("/api/scanner/run", json={"brokerId": 1}).status_code, 409)
        # the cash scan shares Zerodha's rate limit: refused too, with a message naming the running scan
        response = self.client.post("/api/scanner/run", json={"brokerId": 1, "segment": "cash"})
        self.assertEqual(response.status_code, 409)
        self.assertIn("F&O", response.get_json()["error"])

    def test_swing_scan_may_overlap_only_the_intraday_scan(self):
        state, busy = self.namespace["SCANNER_STATE"], self.namespace["_scanner_busy"]
        state["swing"]["running"] = True
        self.assertIsNone(busy("intraday"))
        self.assertEqual(busy("swing"), "swing")
        self.assertEqual(busy("alpha"), "swing")
        state["swing"]["running"], state["intraday"]["running"] = False, True
        self.assertIsNone(busy("swing"))
        self.assertEqual(busy("cash"), "intraday")

    def test_needs_an_initialized_broker(self):
        self.broker.access_token = None
        self.assertEqual(self.client.post("/api/scanner/run", json={"brokerId": 1}).status_code, 400)
        self.assertFalse(self.namespace["SCANNER_STATE"]["fno"]["running"])

    def test_cash_scan_is_saved_apart_from_the_fno_result(self):
        fno_path = self.namespace["SCANNER_RESULT_PATHS"]["fno"]
        fno_path.parent.mkdir(parents=True)
        fno_path.write_text(json.dumps({"session": "2026-12-04", "matches": [{"symbol": "SBIN"}]}), encoding="utf-8")
        segments = []

        def run_scan(kite, progress=None, should_stop=None, segment="fno"):
            segments.append(segment)
            progress(0, 3161, "prices")
            progress(1196, 1196, "history")
            return {"segment": segment, "session": "2026-12-04", "universe": 3161, "checked": 1196, "conditions": ["c"],
                    "rsPeriod": 123, "matches": [{"symbol": "SYNCOMF", "fno": False}, {"symbol": "TATACHEM", "fno": True}],
                    "failures": []}

        with mock.patch("indicator.fno_screener.run_scan", run_scan):
            self.assertEqual(self.client.post("/api/scanner/run", json={"brokerId": 1, "segment": "cash"}).status_code, 202)
            self.wait_for_scan()
        self.assertEqual(segments, ["cash"])
        cash = self.client.get("/api/scanner?segment=cash").get_json()
        self.assertEqual((cash["segment"], cash["phase"], cash["done"], cash["total"]), ("cash", "history", 1196, 1196))
        self.assertEqual([row["symbol"] for row in cash["result"]["matches"]], ["SYNCOMF", "TATACHEM"])
        self.assertEqual(cash["segments"]["cash"]["matches"], 2)
        self.assertEqual(cash["segments"]["fno"]["matches"], 1)
        fno = self.client.get("/api/scanner").get_json()   # no segment: the F&O result, unchanged
        self.assertEqual([row["symbol"] for row in fno["result"]["matches"]], ["SBIN"])

    def test_stop_asks_the_running_scan_to_end(self):
        self.assertEqual(self.client.post("/api/scanner/stop", json={"segment": "cash"}).status_code, 409)
        self.namespace["SCANNER_STATE"]["cash"]["running"] = True
        self.assertEqual(self.client.post("/api/scanner/stop", json={"segment": "cash"}).status_code, 200)
        self.assertTrue(self.namespace["SCANNER_STATE"]["cash"]["stopping"])

    def test_unknown_segment_is_refused(self):
        self.assertEqual(self.client.get("/api/scanner?segment=mcx").status_code, 400)
        self.assertEqual(self.client.post("/api/scanner/run", json={"brokerId": 1, "segment": "mcx"}).status_code, 400)


if __name__ == "__main__":
    unittest.main()
