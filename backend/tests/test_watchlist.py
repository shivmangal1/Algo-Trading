import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from flask import Flask

from dashboard_backend.watchlist import check_alerts, register_watchlist


class AlertTests(unittest.TestCase):
    def item(self, **extra):
        return {"symbol": "SBIN", "above": 110.0, "below": 90.0, "freq": "every", "status": "active", **extra}

    def test_every_time_fires_once_per_crossing(self):
        item = self.item()
        fired = [len(check_alerts(item, price, "t")) for price in (100, 110, 112, 109.9, 110.5, 109, 111, 90)]
        # 109.9 is too close to the level to count as "back inside"; 109 is, so 111 fires again.
        self.assertEqual(fired, [0, 1, 0, 0, 0, 0, 1, 1])
        self.assertEqual(item["hits"], 3)
        self.assertEqual(item["status"], "active")

    def test_once_stops_both_sides(self):
        item = self.item(freq="once")
        self.assertEqual(check_alerts(item, 89, "t")[0]["side"], "below")
        self.assertEqual(item["status"], "triggered")
        self.assertEqual(check_alerts(item, 100, "t") + check_alerts(item, 120, "t"), [])

    def test_missing_price_never_fires(self):
        self.assertEqual(check_alerts(self.item(), 0, "t"), [])


class WatchlistRouteTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = Path(self.folder.name) / "watchlist.json"
        self.price = 100.0
        self.fail = None
        self.broker = SimpleNamespace(broker="zerodha", access_token="token")
        app = Flask(__name__)
        db = SimpleNamespace(session=SimpleNamespace(get=lambda model, broker_id: self.broker))
        # QUOTE_TTL would hide price changes between requests.
        import dashboard_backend.watchlist as module
        self.ttl, module.QUOTE_TTL, self.module = module.QUOTE_TTL, 0, module
        register_watchlist(app, db, object, lambda broker: SimpleNamespace(quote=self.quote), lambda fn: fn,
                           ZoneInfo("Asia/Kolkata"), self.path)
        self.client = app.test_client()

    def tearDown(self):
        self.module.QUOTE_TTL = self.ttl
        self.folder.cleanup()

    def quote(self, keys):
        if self.fail:
            raise self.fail
        return {key: {"last_price": self.price, "volume": 5, "ohlc": {"close": 80.0}} for key in keys if "NOPE" not in key}

    def add(self, **extra):
        return self.client.post("/api/watchlist", json={"brokerId": 1, "symbol": "SBIN", "above": 110, "below": 90, **extra})

    def get(self):
        return self.client.get("/api/watchlist?brokerId=1").get_json()

    def test_add_list_alert_and_remove(self):
        self.assertEqual(self.add(notes="swing").status_code, 201)
        row = self.get()["items"][0]
        self.assertEqual((row["price"], row["change"], row["changePct"], row["volume"]), (100.0, 20.0, 25.0, 5))
        self.price = 111
        data = self.get()
        self.assertEqual((data["lastAlertId"], data["alerts"][0]["side"], data["alerts"][0]["notes"]), (1, "above", "swing"))
        self.assertEqual(self.get()["lastAlertId"], 1)
        self.client.delete(f"/api/watchlist/{row['id']}")
        self.assertEqual(self.get()["items"], [])

    def test_rejects_bad_input(self):
        for extra in ({"above": 95}, {"below": 105}, {"above": "x"}, {"above": -1}, {"freq": "daily"},
                      {"notes": "x" * 201}, {"symbol": "NOPE"}, {"symbol": "A B"}, {"above": "nan"}):
            self.assertEqual(self.add(**extra).status_code, 400, extra)
        self.add()
        self.assertEqual(self.add().status_code, 409)

    def test_edit_restarts_a_triggered_alert_but_a_note_does_not(self):
        item_id = self.add(freq="once").get_json()["item"]["id"]
        self.price = 111
        self.get()
        edit = lambda **body: self.client.put(f"/api/watchlist/{item_id}", json={"brokerId": 1, **body})
        self.assertEqual(edit(above=110, below=90, freq="once", notes="hi").status_code, 200)
        self.assertEqual(self.get()["items"][0]["status"], "triggered")
        self.assertEqual(edit(above=120, below=90, freq="once").status_code, 200)
        self.assertEqual(self.get()["items"][0]["status"], "active")
        self.assertEqual(self.client.put("/api/watchlist/none", json={}).status_code, 404)

    def test_list_survives_a_price_failure_and_a_logout(self):
        self.add()
        self.fail = RuntimeError("timeout")
        data = self.get()
        self.assertIn("timeout", data["error"])
        self.assertIsNone(data["items"][0]["price"])
        self.broker = None
        self.assertIn("Zerodha", self.get()["error"])

    def test_a_damaged_file_is_not_overwritten(self):
        self.path.write_text("{broken", encoding="utf-8")
        self.assertEqual(self.client.get("/api/watchlist?brokerId=1").status_code, 500)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{broken")


if __name__ == "__main__":
    unittest.main()
