import hashlib
import json
import unittest

from broker.icici import breeze_client as icici


class Response:
    def __init__(self, status, body):
        self.status_code, self.body = status, body

    def json(self):
        if isinstance(self.body, Exception):
            raise self.body
        return self.body


class Session:
    """Answers each request with the next response (the last one repeats)."""
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]


class IciciClientTests(unittest.TestCase):
    def test_clean_session_takes_the_value_or_the_whole_address(self):
        self.assertEqual(icici.clean_session(" 45053422 "), "45053422")
        self.assertEqual(icici.clean_session("https://127.0.0.1/?apisession=45053422"), "45053422")
        self.assertEqual(icici.clean_session("http://x/broker/icici/callback?API_Session=777&a=b"), "777")
        self.assertEqual(icici.clean_session("apisession=12345678"), "12345678")
        self.assertEqual(icici.clean_session("?apisession=12345678"), "12345678")
        with self.assertRaises(icici.IciciError):
            icici.clean_session("https://127.0.0.1/?other=1")

    def test_login_url_encodes_the_api_key(self):
        self.assertEqual(icici.login_url("a+b/c"), "https://api.icicidirect.com/apiuser/login?api_key=a%2Bb%2Fc")

    def test_customer_details_returns_the_session_token(self):
        session = Session(Response(200, {"Success": {
            "idirect_userid": "379XTZ300", "session_token": "QUgzNzkzMDA6NDUwNTM0MjI=", "idirect_user_name": "TEST USER",
            "idirect_lastlogin_time": "17-Apr-2025 11:50:42",
            "segments_allowed": {"Trading": "Y", "Equity": "Y", "Derivatives": "N", "Currency": "N"}},
            "Status": 200, "Error": None}))
        result = icici.customer_details("KEY", "45053422", session=session)
        self.assertEqual(result["sessionToken"], "QUgzNzkzMDA6NDUwNTM0MjI=")
        self.assertEqual(result["userId"], "379XTZ300")
        self.assertEqual(result["segments"], ["Trading", "Equity"])
        method, url, kwargs = session.calls[0]
        self.assertEqual((method, url), ("GET", "https://api.icicidirect.com/breezeapi/api/v1/customerdetails"))
        self.assertEqual(json.loads(kwargs["data"]), {"SessionToken": "45053422", "AppKey": "KEY"})

    def test_funds_signs_the_request_and_reads_the_fields(self):
        # Shaped like a real account on 20 Dec 2026: no bank cash, F&O margin from pledged shares
        session = Session(
            Response(200, {"Success": {
                "total_bank_balance": 0.0, "allocated_equity": 0.0, "allocated_fno": 0.0,
                "block_by_trade_equity": 0.0, "block_by_trade_fno": 60701.25, "block_by_trade_balance": 60701.25,
                "unallocated_balance": "0"}, "Status": 200, "Error": None}),
            Response(200, {"Success": {"limit_list": [], "cash_limit": 1631717.04, "amount_allocated": 0.0,
                                       "block_by_trade": 60701.25, "isec_margin": 0.0}, "Status": 200, "Error": None}))
        funds = icici.funds("KEY", "SECRET", "TOKEN", session=session)
        self.assertEqual(funds["bankBalance"], 0.0)
        self.assertEqual(funds["fnoLimit"], 1631717.04)
        self.assertAlmostEqual(funds["free"], 1571015.79)
        self.assertEqual(session.calls[1][1], "https://api.icicidirect.com/breezeapi/api/v1/margin")
        self.assertEqual(session.calls[1][2]["data"], '{"exchange_code":"NFO"}')
        method, url, kwargs = session.calls[0]
        self.assertEqual((method, url), ("GET", "https://api.icicidirect.com/breezeapi/api/v1/funds"))
        headers = kwargs["headers"]
        self.assertEqual(kwargs["data"], "{}")
        expected = hashlib.sha256((headers["X-Timestamp"] + "{}" + "SECRET").encode()).hexdigest()
        self.assertEqual(headers["X-Checksum"], "token " + expected)
        self.assertEqual((headers["X-AppKey"], headers["X-SessionToken"]), ("KEY", "TOKEN"))
        self.assertRegex(headers["X-Timestamp"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.000Z$")

    def test_demat_holdings(self):
        session = Session(Response(200, {"Success": [
            {"stock_code": "RELIND", "stock_ISIN": "INE002A01018", "quantity": "10", "demat_avail_quantity": "8",
             "blocked_quantity": "2"}], "Status": 200, "Error": None}))
        rows = icici.demat_holdings("KEY", "SECRET", "TOKEN", session=session)
        self.assertEqual(rows, [{"symbol": "RELIND", "isin": "INE002A01018", "quantity": 10.0, "available": 8.0, "blocked": 2.0}])

    def test_errors_are_readable(self):
        session = Session(Response(200, {"Success": None, "Status": 500, "Error": "Session key is expired"}))
        with self.assertRaisesRegex(icici.IciciError, "Log in at ICICI Direct again"):
            icici.funds("KEY", "SECRET", "TOKEN", session=session)
        with self.assertRaisesRegex(icici.IciciError, "expired"):
            icici.funds("KEY", "SECRET", "TOKEN", session=Session(Response(401, {})))
        with self.assertRaisesRegex(icici.IciciError, "session token"):
            icici.customer_details("KEY", "S", session=Session(Response(200, {"Success": {}, "Status": 200, "Error": None})))


if __name__ == "__main__":
    unittest.main()
