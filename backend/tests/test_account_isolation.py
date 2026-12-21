"""Exercise the real WSGI gateway against disposable databases, without brokers."""
import importlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from werkzeug.test import Client
from werkzeug.wrappers import Response


class AccountIsolationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.env = patch.dict(os.environ, {
            "SHIV_INSTANCE_DIR": str(Path(cls.temp.name) / "instance"),
            "SHIV_TRADES_DIR": str(Path(cls.temp.name) / "trades"),
            "SHIV_DISABLE_BACKGROUND_TASKS": "1",
            "DASHBOARD_ADMIN_USER": "admin", "DASHBOARD_ADMIN_PASSWORD": "1234",
            "DASHBOARD_ADMIN2_PASSWORD": "1234", "DASHBOARD_COOKIE_SECURE": "0",
        })
        cls.env.start()
        cls.primary = importlib.import_module("dashboard_backend.app")
        cls.secondary = cls.primary.account_router.accounts[1]

    @classmethod
    def tearDownClass(cls):
        for account in (cls.primary, cls.secondary):
            with account.app.app_context():
                account.db.session.remove()
                account.db.engine.dispose()
        cls.env.stop()
        cls.temp.cleanup()

    def setUp(self):
        for account in (self.primary, self.secondary):
            with account.app.app_context():
                account.db.drop_all()
                account.db.create_all()
            account.TRADES_DIR.mkdir(parents=True, exist_ok=True)
            for path in account.TRADES_DIR.glob("*.csv"):
                path.unlink()
        self.admin = self.client("admin")
        self.admin2 = self.client("admin2")

    def client(self, username):
        client = Client(self.primary.app, Response)
        response = client.post("/login", data={"username": username, "password": "1234"})
        self.assertEqual(response.status_code, 302)
        return client

    def add_broker(self, client, name):
        response = client.post("/api/brokers", json={
            "name": name, "broker": "zerodha", "apiKey": name, "secretKey": "test-secret",
        })
        self.assertEqual(response.status_code, 201)
        return response.json["broker"]["id"]

    def test_admin_data_stays_in_original_database_and_admin2_starts_empty(self):
        self.add_broker(self.admin, "admin-only")
        self.assertEqual(self.admin.get("/api/dashboard").json["brokers"][0]["name"], "admin-only")
        self.assertEqual(self.admin2.get("/api/dashboard").json["brokers"], [])
        self.assertEqual(self.admin2.get("/api/books").json["orders"], [])
        self.assertEqual(self.primary.INSTANCE_DIR, Path(self.temp.name) / "instance")
        self.assertNotEqual(self.primary.APP_SECRET, self.secondary.APP_SECRET)
        self.assertNotEqual(self.primary.FERNET_KEY, self.secondary.FERNET_KEY)

    def test_broker_connections_use_the_owning_account_outbound_ip(self):
        from networking import ANY_IPV4, SourceAddressAdapter
        with patch.dict(os.environ, {"BROKER_OUTBOUND_IP_ADMIN_ZERODHA": "5.9.131.116",
                                     "BROKER_OUTBOUND_IP_ADMIN_KOTAK": "5.9.131.117"}):
            for client, account in ((self.admin, self.primary), (self.admin2, self.secondary)):
                self.add_broker(client, account.ADMIN_USER)
                with account.app.app_context():
                    broker = account.db.session.get(account.Broker, 1)
                    broker.access_token_enc = account._encrypt("test-token")
                    self.assertEqual(broker.dashboard_user, account.ADMIN_USER)
                    kite = account._kite_for(broker)
                    http = account.build_user_requests_session(1, broker="kotak")
                    for connection, expected in ((kite.reqsession, "5.9.131.116"), (http, "5.9.131.117")):
                        adapter = connection.get_adapter("https://")
                        if account is self.primary:
                            self.assertEqual(adapter.source_address, (expected, 0))
                        elif connection is http:
                            self.assertNotIsInstance(adapter, SourceAddressAdapter)
                        else:                   # Zerodha without an IP of its own: any IPv4 address of this PC
                            self.assertEqual(adapter.source_address, (ANY_IPV4, 0))
                        connection.close()

    def test_overlapping_broker_ids_read_and_delete_only_own_profile(self):
        self.assertEqual(self.add_broker(self.admin, "first"), 1)
        self.assertEqual(self.add_broker(self.admin2, "second"), 1)
        self.assertEqual(self.admin2.get("/api/dashboard").json["brokers"][0]["name"], "second")
        self.assertEqual(self.admin2.delete("/api/brokers/1").status_code, 200)
        self.assertEqual(len(self.admin.get("/api/dashboard").json["brokers"]), 1)
        self.assertEqual(self.admin2.get("/api/dashboard").json["brokers"], [])

    def test_cannot_initialize_or_delete_another_accounts_broker(self):
        self.add_broker(self.admin, "private")
        self.assertEqual(self.admin2.delete("/api/brokers/1").status_code, 404)
        self.assertEqual(self.admin2.get("/brokers/1/initialize").status_code, 404)

    def test_trade_download_is_account_scoped(self):
        path = self.primary._trade_csv_path("live")
        path.write_text("admin-private-ledger\n")
        with self.admin.get("/api/trades/download") as response:
            self.assertIn(b"admin-private-ledger", response.data)
        self.assertEqual(self.admin2.get("/api/trades/download").status_code, 404)
        self.secondary._trade_csv_path("live").write_text("admin2-private-ledger\n")
        with self.admin2.get("/api/trades/download") as response:
            self.assertIn(b"admin2-private-ledger", response.data)
        with self.admin.get("/api/trades/download") as response:
            self.assertNotIn(b"admin2", response.data)

    def test_existing_admin_cookie_keeps_access_to_original_data(self):
        self.add_broker(self.admin, "existing-admin")
        serializer = self.primary.app.session_interface.get_signing_serializer(self.primary.app)
        legacy = Client(self.primary.app, Response)
        legacy.set_cookie("session", serializer.dumps({"admin": True, "_permanent": True}))
        self.assertEqual(legacy.get("/api/dashboard").json["brokers"][0]["name"], "existing-admin")
        # Changing the username inside a signed cookie cannot cross accounts.
        legacy.set_cookie("session", serializer.dumps({"admin": True, "username": "admin2"}))
        self.assertEqual(legacy.get("/api/dashboard").status_code, 401)

    def test_forged_session_or_username_query_cannot_grant_access(self):
        anonymous = Client(self.primary.app, Response)
        self.assertEqual(anonymous.get("/api/dashboard?username=admin2").status_code, 401)
        anonymous.set_cookie("session", "forged-admin2-session")
        self.assertEqual(anonymous.get("/api/dashboard").status_code, 401)
        for username in ("admin", "admin2", "other"):
            self.assertEqual(anonymous.post("/login", data={"username": username, "password": "wrong"}).status_code, 401)

    def test_logout_and_switch_account_in_same_browser(self):
        self.add_broker(self.admin, "private")
        self.assertEqual(self.admin.post("/logout").status_code, 302)
        self.assertEqual(self.admin.get("/api/dashboard").status_code, 401)
        self.assertEqual(self.admin.post("/login", data={"username": " ADMIN2 ", "password": "1234"}).status_code, 302)
        self.assertEqual(self.admin.get("/api/dashboard").json["brokers"], [])
        self.assertIn(b'window.DASHBOARD_USER = "admin2"', self.admin.get("/").data)

    def test_stale_browser_tab_cannot_mutate_new_account(self):
        self.add_broker(self.admin2, "second")
        response = self.admin2.delete("/api/brokers/1", headers={"X-Dashboard-User": "admin"})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(len(self.admin2.get("/api/dashboard").json["brokers"]), 1)
        self.assertEqual(self.admin2.get("/").headers["Cache-Control"], "no-store")

    def test_internal_feed_routes_by_account_secret_without_cookie(self):
        anonymous = Client(self.primary.app, Response)
        for account in (self.primary, self.secondary):
            with patch.object(account.db.session, "get", return_value=None) as lookup:
                response = anonymous.get("/api/internal/market-feed?brokerId=99&token=1",
                    headers={"X-Deepak-Feed-Token": account.MARKET_FEED_INTERNAL_TOKEN})
                self.assertEqual(response.status_code, 404)
                lookup.assert_called_once_with(account.Broker, 99)
        self.assertEqual(anonymous.get("/api/internal/market-feed").status_code, 403)

    def test_strategy_subprocess_uses_own_ledger_state_and_feed_secret(self):
        for account in (self.primary, self.secondary):
            process = account.StrategyProcess.__new__(account.StrategyProcess)
            process.key, process.run_broker_id = "NIFTY50", 1
            process.broker_credentials, process.execution_env = {}, {}
            process.config = dict(underlying="NIFTY", token=1, optionExchange="NFO", quantity=1,
                                  product="MIS", timeframes=[5], hedgePremiumPercent=10,
                                  stoplossHedgePremiumPercent=40)
            env = process._environment()
            self.assertEqual(env["SHIV_TRADES_DIR"], str(account.TRADES_DIR))
            self.assertEqual(env["SHIV_INSTANCE_DIR"], str(account.INSTANCE_DIR))
            self.assertTrue(env["SHIV_LEVELS_PATH"].startswith(str(account.INSTANCE_DIR)))
            self.assertEqual(env["SHIV_SHARED_FEED_TOKEN"], account.MARKET_FEED_INTERNAL_TOKEN)
            self.assertEqual(env["DASHBOARD_ACCOUNT_USERNAME"], account.ADMIN_USER)
        self.assertIsNot(self.primary.processes, self.secondary.processes)
        self.assertIsNot(self.primary.market_feed_registry, self.secondary.market_feed_registry)
        self.assertIsNot(self.primary.app.extensions["manual_protection"], self.secondary.app.extensions["manual_protection"])

    def test_manual_order_and_idempotency_are_account_scoped(self):
        for client, account in ((self.admin, self.primary), (self.admin2, self.secondary)):
            self.add_broker(client, account.ADMIN_USER)
            with account.app.app_context():
                broker = account.db.session.get(account.Broker, 1)
                broker.access_token_enc = account._encrypt("fake-token")
                account.db.session.commit()
            kite = MagicMock()
            kite.ltp.return_value = {"NSE:TEST": {"last_price": 100}}
            with patch.object(account, "KiteConnect", return_value=kite):
                response = client.post("/api/manual-orders", json=dict(
                    requestId="same-request-id", mode="paper", brokerId=1,
                    exchange="NSE", tradingsymbol="TEST", transaction_type="BUY",
                    quantity=1, product="MIS", order_type="MARKET", stoploss_enabled=False))
                self.assertEqual(response.status_code, 200, response.data)
            with account.app.app_context():
                self.assertEqual(account.ManualTicket.query.count(), 1)
        with self.primary.app.app_context():
            first = self.primary.ManualTicket.query.first().order_id
        with self.secondary.app.app_context():
            second = self.secondary.ManualTicket.query.first().order_id
        self.assertNotEqual(first, second)

    # ---- ICICI Direct profile (Breeze calls mocked, no network). Here because the app module can be loaded once per process.
    ICICI_FUNDS = {"free": 75000.0, "bankBalance": 100000.0, "allocatedEquity": 0.0, "allocatedFno": 0.0,
                   "blockedEquity": 5000.0, "blockedFno": 20000.0, "blockedBalance": 0.0, "unallocated": 0.0}
    ICICI_DETAILS = {"sessionToken": "TOKEN", "userId": "379XTZ300", "userName": "TEST USER", "lastLogin": "", "segments": ["Equity"]}

    def add_icici(self, **extra):
        with self.primary.broker_health_lock:      # health is cached per broker id, which every test reuses
            self.primary.broker_health.clear()
        return self.admin.post("/api/brokers", json={"broker": "icici", "name": "ICICI", "apiKey": "KEY", "secretKey": "SECRET", **extra})

    def test_icici_save_without_session_then_paste_the_session(self):
        icici = self.primary.icici
        response = self.add_icici()
        self.assertEqual(response.status_code, 201, response.data)
        broker = response.json["broker"]
        self.assertFalse(broker["initialized"])
        details = self.admin.get(f"/api/brokers/{broker['id']}/icici").json
        self.assertFalse(details["connected"])
        self.assertEqual(details["error"], "Log in at ICICI Direct")
        self.assertTrue(details["redirectUrl"].endswith("/broker/icici/callback"))
        with patch.object(icici, "customer_details", return_value=self.ICICI_DETAILS) as login, \
                patch.object(icici, "funds", return_value=self.ICICI_FUNDS):
            reply = self.admin.post(f"/api/brokers/{broker['id']}/icici/session",
                                    json={"apiSession": "https://127.0.0.1/?apisession=45053422"})
            self.assertEqual(reply.status_code, 200, reply.data)
            login.assert_called_once_with("KEY", "45053422")
            self.assertTrue(reply.json["connected"])
            self.assertEqual(reply.json["funds"]["free"], 75000.0)
            self.assertEqual(reply.json["userId"], "379XTZ300")
        reply = self.admin.post(f"/api/brokers/{broker['id']}/icici/disconnect").json
        self.assertFalse(reply["connected"])
        self.assertEqual(reply["error"], "Disconnected")
        self.assertEqual(self.admin2.get(f"/api/brokers/{broker['id']}/icici").status_code, 404)

    def test_icici_login_redirect_and_callback(self):
        icici = self.primary.icici
        broker_id = self.add_icici().json["broker"]["id"]
        response = self.admin.get(f"/brokers/{broker_id}/icici/login")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "https://api.icicidirect.com/apiuser/login?api_key=KEY")
        with patch.object(icici, "customer_details", return_value=self.ICICI_DETAILS), \
                patch.object(icici, "funds", return_value=self.ICICI_FUNDS):
            response = self.admin.get("/broker/icici/callback?apisession=45053422")
            self.assertEqual(response.status_code, 302)
            self.assertIn("broker_ready=1", response.headers["Location"])
            self.assertTrue(self.admin.get(f"/api/brokers/{broker_id}/icici").json["connected"])

    def test_icici_bad_session_is_reported(self):
        icici = self.primary.icici
        with patch.object(icici, "customer_details", side_effect=icici.IciciError("Invalid session")):
            response = self.add_icici(apiSession="nope")
        self.assertEqual(response.status_code, 400)
        self.assertIn("ICICI login failed: Invalid session", response.json["error"])


if __name__ == "__main__":
    unittest.main()
