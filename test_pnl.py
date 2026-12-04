import unittest

from dashboard_backend.manual_trading import paper_positions
from dashboard_backend.pnl import build_pnl_rows


class PnlBreakdownTests(unittest.TestCase):
    def test_broker_realized_and_open_pnl_are_separate(self):
        rows = build_pnl_rows({"positions": [
            dict(source="Zerodha Live", broker_id=1, exchange="NFO", tradingsymbol="NIFTY", product="NRML", realised=100, pnl=140),
            dict(source="Zerodha Live", broker_id=1, exchange="NFO", tradingsymbol="CLOSED", product="NRML", quantity=0, realised=-20, pnl=-20),
        ]})
        self.assertEqual([(r["realized"], r["unrealized"]) for r in rows], [(100, 40), (-20, 0)])

    def test_paper_closed_trades_join_open_instrument_without_double_counting(self):
        base = dict(source="Paper", broker_id=1, exchange="NFO", tradingsymbol="NIFTY", product="NRML")
        rows = build_pnl_rows({"positions": [{**base, "pnl": 25}], "trades": [
            {**base, "realized_pnl": 75}, {**base, "realized_pnl": -10}, base,
        ]})
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["realized"], 65)
        self.assertEqual(rows[0]["unrealized"], 25)

    def test_accounts_modes_and_products_are_kept_separate(self):
        base = dict(exchange="NSE", tradingsymbol="ABC", product="MIS", pnl=10)
        rows = build_pnl_rows({"positions": [
            {**base, "source": "Paper", "broker_id": 1},
            {**base, "source": "Paper", "broker_id": 2},
            {**base, "source": "Zerodha Live", "broker_id": 1},
            {**base, "source": "Paper", "broker_id": 1, "product": "CNC"},
        ]})
        self.assertEqual(len(rows), 4)
        self.assertEqual(sum(r["unrealized"] for r in rows), 40)

    def test_manual_paper_overnight_entry_partial_close_and_reversal(self):
        base = dict(status="COMPLETE", source="Paper", broker_id=1, exchange="NSE", tradingsymbol="ABC", product="MIS")
        orders = [
            {**base, "transaction_type": "BUY", "quantity": 10, "average_price": 100, "fill_timestamp": "2026-09-30 12:00:00"},
            {**base, "transaction_type": "SELL", "quantity": 4, "average_price": 110, "fill_timestamp": "2026-10-01 10:00:00"},
            {**base, "transaction_type": "SELL", "quantity": 8, "average_price": 90, "fill_timestamp": "2026-10-01 11:00:00"},
        ]
        positions, realized = paper_positions(orders, "2026-10-01")
        self.assertEqual(realized, -20)
        self.assertEqual(orders[1]["realized_pnl"], 40)
        self.assertEqual(orders[2]["realized_pnl"], -60)
        self.assertEqual(positions[0]["quantity"], -2)
        self.assertEqual(positions[0]["average_price"], 90)
        rows = build_pnl_rows({"positions": positions, "trades": orders[1:]})
        self.assertEqual(rows[0]["realized"], realized)

    def test_kotak_average_cost_partial_close_and_short_reversal(self):
        base = dict(source="Kotak Live", broker_id=2, exchange="NFO", tradingsymbol="NIFTY")
        trades = [
            {**base, "order_id": "1", "transaction_type": "BUY", "quantity": 10, "average_price": 100, "fill_timestamp": "10:00"},
            {**base, "order_id": "2", "transaction_type": "SELL", "quantity": 15, "average_price": 110, "fill_timestamp": "11:00"},
            {**base, "order_id": "3", "transaction_type": "BUY", "quantity": 5, "average_price": 90, "fill_timestamp": "12:00"},
        ]
        rows = build_pnl_rows({"trades": trades, "orders": [{**base, "order_id": str(i), "product": "NRML"} for i in range(1, 4)]})
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["product"], "NRML")
        self.assertEqual(rows[0]["realized"], 200)
        self.assertEqual(rows[0]["unrealized"], 0)

    def test_fully_closed_paper_trade_is_present(self):
        rows = build_pnl_rows({"trades": [dict(source="Paper", tradingsymbol="CLOSED", realized_pnl=-50)]})
        self.assertEqual(rows[0]["realized"], -50)
        self.assertEqual(rows[0]["unrealized"], 0)


if __name__ == "__main__":
    unittest.main()
