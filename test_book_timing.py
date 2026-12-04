import unittest

from dashboard_backend.book_timing import annotate_position_times, book_timestamp
from dashboard_backend.manual_trading import paper_positions


class BookTimingTests(unittest.TestCase):
    def test_naive_broker_timestamps_are_ist_and_utc_is_converted(self):
        expected = "2026-10-01T09:15:32+05:30"
        for value in ("2026-10-01 09:15:32", "01-Oct-2026 09:15:32", "2026/10/01 09:15:32", "2026-10-01T03:45:32Z"):
            self.assertEqual(book_timestamp(value), expected)

    def test_missing_invalid_and_date_only_times_are_unavailable(self):
        for value in (None, "", "2026-10-01", "09:15:32", "2026-02-30 09:15:32", "garbage"):
            self.assertIsNone(book_timestamp(value))

    def payload(self, quantity, fills):
        base = dict(source="Zerodha Live", broker_id=1, exchange="NSE", tradingsymbol="ABC", product="MIS")
        return {"positions": [{**base, "quantity": quantity}], "trades": [
            {**base, "fill_timestamp": f"2026-10-01 {time}", "transaction_type": side, "quantity": qty}
            for time, side, qty in fills
        ]}

    def test_multiple_opening_fills_use_first_opening(self):
        data = self.payload(12, [("09:15:00", "BUY", 10), ("09:16:00", "BUY", 5), ("10:00:00", "SELL", 3)])
        annotate_position_times(data)
        self.assertEqual(data["positions"][0]["opened_at"], "2026-10-01T09:15:00+05:30")
        self.assertEqual(len(data["positions"][0]["fills"]), 3)

    def test_closed_then_reopened_position_uses_new_lifecycle(self):
        data = self.payload(5, [("09:15:00", "BUY", 10), ("10:00:00", "SELL", 10), ("11:00:00", "BUY", 5)])
        annotate_position_times(data)
        row = data["positions"][0]
        self.assertEqual(row["opened_at"], "2026-10-01T11:00:00+05:30")
        self.assertIsNone(row["closed_at"])
        self.assertEqual(len(row["fills"]), 1)

    def test_overlapping_overnight_quantity_does_not_invent_opening_time(self):
        data = self.payload(12, [("09:15:00", "BUY", 2)])
        annotate_position_times(data)
        self.assertIsNone(data["positions"][0]["opened_at"])

    def test_reversal_opens_new_position_at_reversal_fill(self):
        data = self.payload(-5, [("09:15:00", "BUY", 10), ("10:00:00", "SELL", 15)])
        annotate_position_times(data)
        self.assertEqual(data["positions"][0]["opened_at"], "2026-10-01T10:00:00+05:30")

    def test_closed_position_retains_open_and_close_times(self):
        data = self.payload(0, [("09:15:00", "BUY", 10), ("10:00:00", "SELL", 10)])
        annotate_position_times(data)
        self.assertEqual(data["positions"][0]["closed_at"], "2026-10-01T10:00:00+05:30")
        self.assertEqual(data["positions"][0]["opened_at"], "2026-10-01T09:15:00+05:30")

    def test_manual_paper_carries_recorded_overnight_opening_and_fills(self):
        base = dict(source="Paper", status="COMPLETE", broker_id=1, exchange="NSE", tradingsymbol="ABC", product="CNC", average_price=100)
        rows = [{**base, "transaction_type": "BUY", "quantity": 10, "fill_timestamp": "2026-09-30T12:00:00+05:30"},
                {**base, "transaction_type": "SELL", "quantity": 2, "fill_timestamp": "2026-10-01T10:00:00+05:30"}]
        positions, _ = paper_positions(rows, "2026-10-01")
        data = {"positions": positions, "trades": rows[1:]}
        annotate_position_times(data)
        self.assertEqual(positions[0]["opened_at"], "2026-09-30T12:00:00+05:30")
        self.assertEqual(len(positions[0]["fills"]), 2)

    def test_different_account_fills_do_not_establish_position_time(self):
        data = self.payload(10, [("09:15:00", "BUY", 10)])
        data["trades"][0]["broker_id"] = 2
        annotate_position_times(data)
        self.assertNotIn("opened_at", data["positions"][0])

    def test_untimed_fill_sequence_is_not_used_to_guess_opening(self):
        data = self.payload(10, [("09:15:00", "BUY", 10)])
        data["trades"][0]["fill_timestamp"] = "09:15:00"
        annotate_position_times(data)
        self.assertNotIn("opened_at", data["positions"][0])


if __name__ == "__main__":
    unittest.main()
