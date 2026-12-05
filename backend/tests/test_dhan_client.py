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
