import os
import unittest
from unittest.mock import patch

from networking import SourceAddressAdapter, build_user_requests_session, get_assigned_outbound_ip, configure_kite_client


class OutboundNetworkingTests(unittest.TestCase):
    def test_broker_specific_account_ip_overrides_account_and_global_defaults(self):
        env = {
            "BROKER_OUTBOUND_IP_ADMIN_ZERODHA": "5.9.131.116",
            "BROKER_OUTBOUND_IP_ADMIN_KOTAK": "5.9.131.117",
            "BROKER_OUTBOUND_IP_ADMIN": "192.0.2.10",
            "BROKER_OUTBOUND_IP": "192.0.2.11",
        }
        with patch.dict(os.environ, env, clear=True):
            for broker, expected in (("zerodha", "5.9.131.116"), ("kotak", "5.9.131.117")):
                with build_user_requests_session(1, broker=broker, username="admin") as session:
                    self.assertEqual(session.get_adapter("https://").source_address, (expected, 0))
                    self.assertFalse(session.trust_env)
                self.assertEqual(get_assigned_outbound_ip(1, broker=broker, username="admin2"), "192.0.2.11")

    def test_strategy_order_manager_selects_ip_by_execution_broker(self):
        from order import OrderManger
        env = {"BROKER_OUTBOUND_IP_ADMIN_ZERODHA": "5.9.131.116",
               "BROKER_OUTBOUND_IP_ADMIN_KOTAK": "5.9.131.117",
               "DASHBOARD_ACCOUNT_USERNAME": "admin"}
        with patch.dict(os.environ, env, clear=True):
            for broker, expected in (("zerodha", "5.9.131.116"), ("kotak", "5.9.131.117")):
                manager = OrderManger(broker=broker, api_key="test", access_token="test")
                self.assertEqual(manager.http.get_adapter("https://").source_address, (expected, 0))
                manager.http.close()

    def test_account_binding_does_not_leak_to_other_accounts(self):
        with patch.dict(os.environ, {"BROKER_OUTBOUND_IP_ADMIN": "5.9.131.117"}, clear=True):
            admin = build_user_requests_session(1, broker="kotak", username="admin")
            secondary = build_user_requests_session(1, broker="kotak", username="admin2")
        self.assertEqual(admin.get_adapter("https://").source_address, ("5.9.131.117", 0))
        self.assertFalse(admin.trust_env)
        self.assertNotIsInstance(secondary.get_adapter("https://"), SourceAddressAdapter)

    def test_strategy_subprocess_uses_its_account(self):
        env = {"BROKER_OUTBOUND_IP_ADMIN": "5.9.131.117", "DASHBOARD_ACCOUNT_USERNAME": "admin"}
        with patch.dict(os.environ, env, clear=True):
            session = build_user_requests_session(broker="zerodha")
        self.assertEqual(session.get_adapter("https://").source_address, ("5.9.131.117", 0))

    def test_kite_sdk_session_is_bound(self):
        from kiteconnect import KiteConnect
        with patch.dict(os.environ, {"BROKER_OUTBOUND_IP_ADMIN": "5.9.131.117"}, clear=True):
            kite = configure_kite_client(KiteConnect(api_key="test"), username="admin")
        self.assertEqual(kite.reqsession.get_adapter("https://").source_address, ("5.9.131.117", 0))

    def test_zerodha_stays_on_ipv4_when_no_source_ip_is_configured(self):
        from kiteconnect import KiteConnect
        with patch.dict(os.environ, {}, clear=True):
            session = build_user_requests_session(broker="zerodha")
            kite = configure_kite_client(KiteConnect(api_key="test"))
        for item in (session, kite.reqsession):
            self.assertEqual(item.get_adapter("https://api.kite.trade").source_address, ("0.0.0.0", 0))

    def test_an_ipv6_address_is_skipped_for_the_ipv4_one(self):
        import socket
        import threading
        from urllib3.util import connection
        with socket.create_server(("127.0.0.1", 0)) as server:
            port = server.getsockname()[1]
            threading.Thread(target=lambda: server.accept()[0].close(), daemon=True).start()
            found = [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::1", port, 0, 0)),
                     (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]
            with patch("urllib3.util.connection.socket.getaddrinfo", return_value=found):
                with connection.create_connection(("broker.test", port), 5, source_address=("0.0.0.0", 0)) as sock:
                    self.assertEqual(sock.family, socket.AF_INET)

    def test_kotak_uses_default_route_when_no_source_ip_is_configured(self):
        with patch.dict(os.environ, {}, clear=True):
            session = build_user_requests_session(broker="kotak")

        self.assertNotIsInstance(session.get_adapter("https://"), SourceAddressAdapter)

    def test_generic_source_ip_is_bound_when_configured(self):
        with patch.dict(os.environ, {"BROKER_OUTBOUND_IP": "192.0.2.10"}, clear=True):
            session = build_user_requests_session(broker="kotak")

        adapter = session.get_adapter("https://")
        self.assertIsInstance(adapter, SourceAddressAdapter)
        self.assertEqual(adapter.source_address, ("192.0.2.10", 0))

    def test_legacy_source_ip_name_remains_supported(self):
        with patch.dict(os.environ, {"SHIV_OUTBOUND_IP": "192.0.2.11"}, clear=True):
            self.assertEqual(get_assigned_outbound_ip(broker="kotak"), "192.0.2.11")

    def test_configured_required_ip_must_match(self):
        env = {
            "BROKER_OUTBOUND_IP": "192.0.2.10",
            "KOTAK_REQUIRED_OUTBOUND_IP": "192.0.2.11",
        }
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaisesRegex(RuntimeError, "outbound IP mismatch"):
                get_assigned_outbound_ip(broker="kotak")


if __name__ == "__main__":
    unittest.main()
