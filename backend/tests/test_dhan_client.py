import base64
import json
import unittest

from broker.dhan import dhan_client as dhan


def jwt(claims):
    encode = lambda part: base64.urlsafe_b64encode(json.dumps(part).encode()).decode().rstrip("=")
    return f"{encode({'alg': 'HS512'})}.{encode(claims)}.signature"


class Response:
    def __init__(self, status, body):
        self.status_code, self.body = status, body

    def json(self):
        if isinstance(self.body, Exception):
            raise self.body
        return self.body


class Session:
    def __init__(self, response):
        self.response, self.calls = response, []

    def get(self, url, **kwargs):
        self.calls.append(("GET", url, kwargs))
        return self.response

    def post(self, url, **kwargs):
        self.calls.append(("POST", url, kwargs))
        return self.response


class DhanClientTests(unittest.TestCase):
    def test_fund_limit_reads_dhans_spelling_and_sends_the_token(self):
        session = Session(Response(200, {"dhanClientId": "1000000132", "availabelBalance": 98440.0, "sodLimit": 113642,
                                         "collateralAmount": 0.0, "receiveableAmount": 0.0, "utilizedAmount": 15202.0,
                                         "blockedPayoutAmount": 0.0, "withdrawableBalance": 98310.0}))
        funds = dhan.fund_limit("TOKEN", session=session)
        self.assertEqual(funds["available"], 98440.0)
        self.assertEqual(funds["utilized"], 15202.0)
        self.assertEqual(funds["withdrawable"], 98310.0)
        method, url, kwargs = session.calls[0]
        self.assertEqual((method, url), ("GET", "https://api.dhan.co/v2/fundlimit"))
        self.assertEqual(kwargs["headers"]["access-token"], "TOKEN")

    def test_expired_token_gives_a_plain_message(self):
        session = Session(Response(401, {"errorType": "Invalid_Authentication", "errorCode": "DH-901", "errorMessage": "Client ID or access token is invalid"}))
        with self.assertRaisesRegex(dhan.DhanError, "invalid or expired"):
            dhan.fund_limit("OLD", session=session)

    def test_other_errors_keep_dhans_message(self):
        session = Session(Response(400, {"errorType": "Input_Exception", "errorCode": "DH-905", "errorMessage": "Missing required fields"}))
        with self.assertRaisesRegex(dhan.DhanError, r"Missing required fields \(DH-905\)"):
            dhan.fund_limit("T", session=session)
        with self.assertRaisesRegex(dhan.DhanError, "HTTP 500"):
            dhan.fund_limit("T", session=Session(Response(500, ValueError("not json"))))

    def test_renew_and_totp_login_return_the_new_token(self):
        token = jwt({"dhanClientId": "1100003626", "exp": 1767240000})
        body = {"dhanClientId": "1100003626", "dhanClientName": "Shiv", "dhanClientUcc": "ABC123", "givenPowerOfAttorney": True,
                "accessToken": token, "expiryTime": "2026-12-07T09:00:00.000"}
        session = Session(Response(200, body))
        result = dhan.renew_token("OLD", "1100003626", session=session)
        self.assertEqual((result["accessToken"], result["clientName"], result["ucc"], result["ddpi"]), (token, "Shiv", "ABC123", True))
        self.assertEqual(session.calls[0][1], "https://api.dhan.co/v2/RenewToken")
        self.assertEqual(session.calls[0][2]["headers"], {"access-token": "OLD", "dhanClientId": "1100003626"})
        session = Session(Response(200, body))
        dhan.generate_token("1100003626", "1234", "654321", session=session)
        self.assertEqual(session.calls[0][1], "https://auth.dhan.co/app/generateAccessToken")
        self.assertEqual(session.calls[0][2]["params"], {"dhanClientId": "1100003626", "pin": "1234", "totp": "654321"})

    def test_holdings_work_out_value_and_pnl(self):
        session = Session(Response(200, [{"exchange": "ALL", "tradingSymbol": "PARADEEP", "securityId": "9741", "isin": "INE088F01024",
                                          "totalQty": 500, "dpQty": 500, "t1Qty": 0, "availableQty": 500, "collateralQty": 0,
                                          "avgCostPrice": 167.25, "lastTradedPrice": 156.22}]))
        [row] = dhan.holdings("TOKEN", session=session)
        self.assertEqual(session.calls[0][1], "https://api.dhan.co/v2/holdings")
        self.assertEqual((row["symbol"], row["quantity"], row["invested"], row["value"]), ("PARADEEP", 500, 83625.0, 78110.0))
        self.assertAlmostEqual(row["pnl"], -5515.0)

    def test_no_holdings_error_means_an_empty_list(self):
        session = Session(Response(500, {"errorType": "Data_Error", "errorCode": "DH-1111", "errorMessage": "No holdings available"}))
        self.assertEqual(dhan.holdings("TOKEN", session=session), [])
        with self.assertRaises(dhan.DhanError):
            dhan.holdings("TOKEN", session=Session(Response(401, {"errorCode": "DH-901", "errorMessage": "Invalid token"})))

    def test_positions_and_orders(self):
        session = Session(Response(200, [
            {"tradingSymbol": "TCS", "exchangeSegment": "NSE_EQ", "productType": "CNC", "positionType": "CLOSED", "netQty": 0,
             "buyQty": 10, "buyAvg": 3500, "sellQty": 10, "sellAvg": 3510, "realizedProfit": 100, "unrealizedProfit": 0},
            {"tradingSymbol": "SBIN", "exchangeSegment": "NSE_EQ", "productType": "INTRADAY", "positionType": "LONG", "netQty": 20,
             "buyQty": 20, "buyAvg": 800, "realizedProfit": 0, "unrealizedProfit": 40.5, "drvExpiryDate": "0001-01-01"},
        ]))
        rows = dhan.positions("TOKEN", session=session)
        self.assertEqual([row["symbol"] for row in rows], ["SBIN", "TCS"])      # open ones first
        self.assertEqual((rows[0]["netQuantity"], rows[0]["pnl"], rows[0]["expiry"]), (20, 40.5, ""))
        self.assertEqual(rows[1]["pnl"], 100.0)

        session = Session(Response(200, [
            {"orderId": "1", "createTime": "2026-12-18 09:20:00", "tradingSymbol": "SBIN", "transactionType": "BUY", "orderStatus": "TRADED", "quantity": 20, "filledQty": 20},
            {"orderId": "2", "createTime": "2026-12-18 10:05:00", "tradingSymbol": "TCS", "transactionType": "SELL", "orderStatus": "REJECTED", "quantity": 5},
        ]))
        self.assertEqual([row["orderId"] for row in dhan.orders("TOKEN", session=session)], ["2", "1"])

    def test_api_key_login_consent_flow(self):
        session = Session(Response(200, {"consentAppId": "940b0ca1-3ff4", "consentAppStatus": "GENERATED", "status": "success"}))
        self.assertEqual(dhan.generate_consent("1100003626", "KEY", "SECRET", session=session), "940b0ca1-3ff4")
        method, url, kwargs = session.calls[0]
        self.assertEqual((method, url), ("POST", "https://auth.dhan.co/app/generate-consent"))
        self.assertEqual(kwargs["params"], {"client_id": "1100003626"})
        self.assertEqual((kwargs["headers"]["app_id"], kwargs["headers"]["app_secret"]), ("KEY", "SECRET"))
        self.assertEqual(dhan.consent_login_url("940b0ca1-3ff4"), "https://auth.dhan.co/login/consentApp-login?consentAppId=940b0ca1-3ff4")

        token = jwt({"dhanClientId": "1100003626", "exp": 1767240000})
        session = Session(Response(200, {"dhanClientId": "1100003626", "dhanClientName": "Shiv", "dhanClientUcc": "ABC123",
                                         "givenPowerOfAttorney": False, "accessToken": token, "expiryTime": "2026-12-21T09:00:00.000"}))
        result = dhan.consume_consent("TOKENID", "KEY", "SECRET", session=session)
        self.assertEqual((result["accessToken"], result["clientName"]), (token, "Shiv"))
        self.assertEqual(session.calls[0][1], "https://auth.dhan.co/app/consumeApp-consent")
        self.assertEqual(session.calls[0][2]["params"], {"tokenId": "TOKENID"})

    def test_token_id_and_totp_secret_checks(self):
        self.assertEqual(dhan.clean_token_id("http://127.0.0.1:5094/broker/dhan/callback?tokenId=abc-123"), "abc-123")
        self.assertEqual(dhan.clean_token_id("tokenId=abc-123"), "abc-123")
        self.assertEqual(dhan.clean_token_id(" abc-123 "), "abc-123")
        self.assertTrue(dhan.totp_secret_valid("JBSWY3DPEHPK3PXP"))
        self.assertTrue(dhan.totp_secret_valid("jbsw y3dp ehpk 3pxp"))
        self.assertFalse(dhan.totp_secret_valid("123456"))          # the 6-digit code, not the secret
        self.assertFalse(dhan.totp_secret_valid("JBSWY3DPEHPK3PX1"))  # 1 is not Base32

    def test_missing_token_in_reply_is_an_error(self):
        with self.assertRaises(dhan.DhanError):
            dhan.renew_token("OLD", "1", session=Session(Response(200, {"status": "success"})))

    def test_reads_expiry_and_client_from_the_jwt(self):
        token = jwt({"dhanClientId": "1100003626", "exp": 1767240000})
        self.assertEqual(dhan.token_expiry(token), "2026-01-01T04:00:00+00:00")
        self.assertEqual(dhan.token_client_id(token), "1100003626")
        self.assertIsNone(dhan.token_expiry("not-a-jwt"))
        self.assertIsNone(dhan.token_client_id("a.b.c"))


if __name__ == "__main__":
    unittest.main()
