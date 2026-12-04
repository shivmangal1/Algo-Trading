import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from dashboard_backend import manual_orders
from order import OrderManger


class ZerodhaMarketProtectionTests(unittest.TestCase):
    def setUp(self):
        self.order = dict(tradingsymbol="TEST", exchange="NFO", transaction_type="BUY",
                          quantity=1, product="NRML", order_type="MARKET")
        self.profile = SimpleNamespace(id=1, broker="zerodha")
        self.kite = Mock()
        self.kite.place_order.return_value = "123"
        self.kite.modify_order.return_value = "123"
        self.manager = OrderManger("zerodha", "test", "test", paper_mode=False)
        self.addCleanup(self.manager.http.close)
        self.manager.http.request = Mock()
        response = self.manager.http.request.return_value
        response.status_code = 200
        response.json.return_value = {"status": "success", "data": {"order_id": "123"}}

    def test_strategy_market_requests_have_protection(self):
        for order_type in ("MARKET", "SL-M"):
            for protection in (None, 0, "0", -1, 2):
                with self.subTest(order_type=order_type, protection=protection):
                    order = dict(self.order, order_type=order_type, trigger_price=100,
                                 market_protection=protection)
                    self.manager._recent_orders.clear()
                    self.manager.place_order(order)
                    sent = self.manager.http.request.call_args.kwargs["data"]
                    self.assertEqual(sent["market_protection"], 2 if protection == 2 else -1)
                    self.assertEqual(order["market_protection"], protection)

    def test_strategy_limit_and_stop_limit_do_not_gain_protection(self):
        for order_type in ("LIMIT", "SL"):
            self.manager.place_order(dict(self.order, order_type=order_type, price=100, trigger_price=100))
            self.assertNotIn("market_protection", self.manager.http.request.call_args.kwargs["data"])

    def test_strategy_market_conversion_has_protection(self):
        for order_type in ("MARKET", "SL-M"):
            self.manager.modify_order("123", {"order_type": order_type})
            self.assertEqual(self.manager.http.request.call_args.kwargs["data"]["market_protection"], -1)
        self.manager.modify_order("123", {"order_type": "MARKET", "market_protection": 3})
        self.assertEqual(self.manager.http.request.call_args.kwargs["data"]["market_protection"], 3)

    def test_dashboard_place_and_conversion_have_protection(self):
        for order_type in ("MARKET", "SL-M", "LIMIT", "SL"):
            with self.subTest(order_type=order_type):
                order = dict(self.order, order_type=order_type, price=100, trigger_price=100)
                manual_orders.place_order(self.profile, order, kite=self.kite)
                sent = self.kite.place_order.call_args.kwargs
                self.assertEqual(sent.get("market_protection"), -1 if order_type in {"MARKET", "SL-M"} else None)
                existing = dict(order, order_id="123", status="OPEN", broker_id=1, filled_quantity=0)
                manual_orders.modify_order(self.profile, existing, {"order_type": order_type}, kite=self.kite)
                sent = self.kite.modify_order.call_args.kwargs
                self.assertEqual(sent.get("market_protection"), -1 if order_type in {"MARKET", "SL-M"} else None)


if __name__ == "__main__":
    unittest.main()
