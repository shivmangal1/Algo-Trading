import base64
import io
import tempfile
import time
import unittest
import zipfile
from datetime import date
from pathlib import Path

from broker.icici import live_feed as live
from broker.icici.breeze_client import IciciError

# Ticks as ICICI sent them on 22 Dec 2026 (NIFTY index, NIFTY 22 Dec 25500 CE).
SPOT = ['4.1!NIFTY 50', 25570.9, 25429.7, 25609.55, 25419.15, -0.52, '', '', '', '', '', '', '', '', '', '', '-', '', '',
        1797913024, 25562.55]
OPTION = ['4.1!58588', 121.05, 26.85, 132.5, 24.75, -77.15, 27.45, 65, 27.5, 4030, 65, 45.57, 40362010, '', 199291755,
          54656160, 5320185, '90817.25C', '', 0.05, 534.4, 1797913460, 119.9]
MASTER = ('"Token","InstrumentName","ShortName","Series","ExpiryDate","StrikePrice","OptionType","LotSize"\n'
          '"58588","OPTIDX","NIFTY","OPTION","22-Dec-2026","25500","CE",65\n'
          '"58589","OPTIDX","NIFTY","OPTION","22-Dec-2026","25500","PE",65\n'
          '"40001","FUTIDX","NIFTY","FUTURE","29-Dec-2026","0","XX",65\n'
          '"11111","EQ","NIFTY","EQ","","0","",1\n')


def master_zip() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(live.MASTER_FILE, MASTER)
    return buffer.getvalue()


class FakeClient:
    def __init__(self):
        self.handlers, self.joined, self.connected_with = {}, [], None

    def on(self, event, handler):
        self.handlers[event] = handler

    def connect(self, url, **kwargs):
        self.connected_with = (url, kwargs)

    def emit(self, event, data):
        if event == "join":
            self.joined.extend(data)

    def disconnect(self):
        pass


def wait_for(check, seconds=3.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.02)
    return False


class LiveFeedTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.downloads = 0

        def fetch():
            self.downloads += 1
            return master_zip()
        self.contracts = live.ContractTokens(Path(self.folder.name), fetch=fetch)
        self.token = base64.b64encode(b"USER1234:secretkey").decode()

    def test_stream_login_splits_the_session_token(self):
        self.assertEqual(live.stream_login(self.token), ("USER1234", "secretkey"))
        with self.assertRaisesRegex(IciciError, "Log in"):
            live.stream_login("not base64!")

    def test_parse_tick_reads_index_and_option_quotes(self):
        spot = live.parse_tick(SPOT)
        self.assertEqual((spot["stream"], spot["ltp"], spot["previousClose"]), ("4.1!NIFTY 50", 25429.7, 25562.55))
        self.assertTrue(spot["time"].startswith("2026-12-22T09:47"))
        option = live.parse_tick(OPTION)
        self.assertEqual((option["ltp"], option["previousClose"], option["high"]), (26.85, 119.9, 132.5))
        self.assertIsNone(live.parse_tick("hello"))
        self.assertIsNone(live.parse_tick(['4.1!1', 0, '', 0, 0, 0]))

    def test_contract_keys_match_on_both_sides(self):
        self.assertEqual(live.contract_key("NIFTY", "2026-12-22", 25500.0, "Call"), "NIFTY|2026-12-22|25500|CE")
        self.assertEqual(live.contract_key("nifty", "2026-12-22", "25500", "PE"), "NIFTY|2026-12-22|25500|PE")
        self.assertEqual(live.contract_key("NIFTY", "2026-12-29", 0, "Others"), "NIFTY|2026-12-29|0|FUT")
        self.assertEqual(live.contract_key("NIFTY", "2026-12-22", 25512.5, "put"), "NIFTY|2026-12-22|25512.5|PE")

    def test_master_is_read_once_a_day_and_kept_on_disk(self):
        tokens = self.contracts.tokens(date(2026, 12, 22))
        self.assertEqual(tokens["NIFTY|2026-12-22|25500|CE"], "58588")
        self.assertEqual(tokens["NIFTY|2026-12-29|0|FUT"], "40001")
        self.assertEqual(len(tokens), 3)
        again = live.ContractTokens(Path(self.folder.name), fetch=lambda: b"")
        self.assertEqual(again.tokens(date(2026, 12, 22)), tokens)      # from the saved file
        self.assertEqual(self.downloads, 1)

    def test_feed_joins_the_wanted_contracts_and_keeps_their_ticks(self):
        client = FakeClient()
        feed = live.LiveFeed(self.token, self.contracts, client_factory=lambda: client)
        self.addCleanup(feed.stop)
        spot_key = feed.watch_spot("NIFTY")
        leg_key = feed.watch_contract("NIFTY", "2026-12-22", 25500.0, "Call")
        self.assertTrue(wait_for(lambda: len(client.joined) == 2), client.joined)
        self.assertEqual(sorted(client.joined), ["4.1!58588", "4.1!NIFTY 50"])
        self.assertEqual(client.connected_with[0], live.LIVE_URL)
        self.assertEqual(client.connected_with[1]["auth"], {"user": "USER1234", "token": "secretkey"})

        client.handlers["stock"](SPOT)
        client.handlers["stock"](OPTION)
        client.handlers["stock"](['4.1!99999', 1, 2, 3, 4, 5, '', '', 0, 1])      # not followed: ignored
        snap = feed.snapshot()
        self.assertTrue(snap["connected"])
        self.assertEqual(snap["ticks"][spot_key]["ltp"], 25429.7)
        self.assertEqual(snap["ticks"][leg_key]["ltp"], 26.85)
        self.assertEqual(len(snap["ticks"]), 2)

    def test_reconnect_joins_again_and_unknown_contract_is_reported(self):
        clients = []

        def factory():
            clients.append(FakeClient())
            return clients[-1]
        feed = live.LiveFeed(self.token, self.contracts, client_factory=factory)
        self.addCleanup(feed.stop)
        feed.watch_spot("NIFTY")
        feed.watch_contract("NIFTY", "2026-12-22", 99999, "Call")
        self.assertTrue(wait_for(lambda: "No live price" in str(feed.snapshot()["error"])))
        self.assertEqual(clients[0].joined, ["4.1!NIFTY 50"])
        clients[0].handlers["disconnect"]()
        self.assertTrue(wait_for(lambda: len(clients) == 2 and clients[1].joined == ["4.1!NIFTY 50"], seconds=8))

    def test_feed_closes_itself_when_nobody_asks(self):
        feed = live.LiveFeed(self.token, self.contracts, client_factory=FakeClient, idle_seconds=0.2)
        feed.watch_spot("NIFTY")
        self.assertTrue(wait_for(lambda: not feed.running, seconds=4))
        self.assertIs(live.follow(feed, self.token, self.contracts) is feed, False)   # a closed feed is replaced

    def test_follow_keeps_the_feed_for_the_same_login_only(self):
        feed = live.LiveFeed(self.token, self.contracts, client_factory=FakeClient)
        self.addCleanup(feed.stop)
        self.assertIs(live.follow(feed, self.token, self.contracts), feed)
        other = live.follow(feed, base64.b64encode(b"USER1234:newday").decode(), self.contracts)
        self.addCleanup(other.stop)
        self.assertIsNot(other, feed)


if __name__ == "__main__":
    unittest.main()
