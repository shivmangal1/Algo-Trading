import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from livedatafeed import ZerodhaWebSocketLTPFeed, _market_is_open


INDIA = ZoneInfo("Asia/Kolkata")


class ZerodhaFeedRecoveryTests(unittest.TestCase):
    def test_market_hours_are_limited_to_weekday_session(self):
        self.assertTrue(_market_is_open(datetime(2026, 9, 25, 10, 30, tzinfo=INDIA)))
        self.assertFalse(_market_is_open(datetime(2026, 9, 25, 16, 0, tzinfo=INDIA)))
        self.assertFalse(_market_is_open(datetime(2026, 9, 26, 10, 30, tzinfo=INDIA)))

    def test_silent_open_market_feed_forces_reconnect(self):
        feed = ZerodhaWebSocketLTPFeed(
            [256265], api_key_override="key", access_token_override="token", silent_timeout=5
        )
        with self.assertRaisesRegex(RuntimeError, "received no ticks"):
            feed._raise_if_silent(
                100.0,
                None,
                monotonic_now=106.0,
                exchange_now=datetime(2026, 9, 25, 10, 30, tzinfo=INDIA),
            )

    def test_silent_closed_market_feed_does_not_reconnect(self):
        feed = ZerodhaWebSocketLTPFeed(
            [256265], api_key_override="key", access_token_override="token", silent_timeout=5
        )
        feed._raise_if_silent(
            100.0,
            None,
            monotonic_now=1000.0,
            exchange_now=datetime(2026, 9, 25, 16, 0, tzinfo=INDIA),
        )

    def test_connected_only_after_a_tick_is_stored(self):
        feed = ZerodhaWebSocketLTPFeed(
            [256265], api_key_override="key", access_token_override="token"
        )
        self.assertFalse(feed.wait_connected(0))
        feed._store_ticks([{"instrument_token": 256265, "last_price": 25000.0}], 123.0)
        self.assertTrue(feed.wait_connected(0))


if __name__ == "__main__":
    unittest.main()
