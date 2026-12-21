"""Option investment page (option_investment.py): INV / CURR / profit, PCR, max strike, buildup, saved days."""

import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import option_history as history
import option_investment as oi
import requests
from broker.icici import breeze_client as icici

DAY, BEFORE = "2025-11-04", "2025-11-03"


def bar(day, time, price, volume, interest, open_=None):
    return {"day": day, "time": time, "open": open_ or price, "high": price, "low": price, "close": price,
            "volume": volume, "oi": interest}


class CalculationTests(unittest.TestCase):
    def test_inv_uses_the_days_average_price_and_curr_the_last(self):
        series = oi.readings([bar(DAY, "09:15", 100.0, 300, 1000), bar(DAY, "09:45", 200.0, 100, 2000)])
        self.assertEqual(series["09:15"], (100_000.0, 100_000.0, 1000))
        self.assertEqual(series["09:45"], (2000 * 125.0, 2000 * 200.0, 2000))
        self.assertEqual(oi.at_time(series, "10:15"), series["09:45"])         # no trade in a half hour: the last reading
        self.assertEqual(oi.at_time(series, "09:00"), (0.0, 0.0, 0.0))

    def test_strikes_are_the_23_of_the_photo(self):
        strikes = oi.strikes_around(25874.7)                                   # the future's open on 4 Nov 2025
        self.assertEqual((strikes[0], strikes[-1], len(strikes)), (25300, 26400, 23))

    def test_buildup_table(self):
        self.assertEqual([oi.buildup(p, o) for p, o in ((1, 5), (-1, 5), (1, -5), (-1, -5), (1, 0.1))],
                         ["Long buildup", "Short buildup", "Short covering", "Long unwinding", "No clear buildup"])

    def test_day_summary(self):
        options = {
            (100, "put"): [bar(BEFORE, "15:15", 10.0, 1, 1e6), bar(DAY, "15:15", 20.0, 1, 1e6)],
            (150, "put"): [bar(BEFORE, "15:15", 5.0, 1, 1e6), bar(DAY, "09:15", 10.0, 1, 4e6), bar(DAY, "15:15", 30.0, 1, 4e6)],
            (100, "call"): [bar(BEFORE, "15:15", 50.0, 1, 1e6), bar(DAY, "09:15", 40.0, 1, 1e6), bar(DAY, "15:15", 20.0, 1, 1e6)],
        }
        future = [bar(BEFORE, "15:15", 110.0, 1, 1000), bar(DAY, "09:15", 105.0, 1, 1010, open_=108.0), bar(DAY, "15:15", 100.0, 1, 1050)]
        data = oi.summarize(DAY, options, future, [])
        self.assertEqual((data["previousDay"], data["complete"], [s["time"] for s in data["snapshots"]]), (BEFORE, True, ["09:45", "15:30"]))
        last = data["snapshots"][-1]
        put, call = last["put"], last["call"]
        self.assertEqual((put["inv"], put["curr"], put["profit"]), (10.0, 14.0, -4.0))      # 1e6*20 + 4e6*20; 2 + 12 Cr
        self.assertEqual((call["inv"], call["curr"], call["profit"]), (3.0, 2.0, 1.0))
        self.assertEqual((last["pcrInv"], last["pcrCurr"]), (3.33, 7.0))
        self.assertEqual((put["maxStrike"], put["maxStrikeBefore"], put["shift"], put["maxInvBefore"]), (150, 100, 50, 0.5))
        self.assertEqual((last["future"]["change"], last["future"]["fromOpen"], last["future"]["oiChangePct"], last["buildup"]),
                         (-10.0, -8.0, 5.0, "Short buildup"))
        self.assertIsNone(last["spot"])


class LoadDayTests(unittest.TestCase):
    def setUp(self):
        folder = mock.patch.object(oi, "CACHE_DIR", Path(tempfile.mkdtemp()))
        folder.start()
        self.addCleanup(folder.stop)
        month = mock.patch.object(oi, "future_expiry", return_value="2025-11-25")
        month.start()
        self.addCleanup(month.stop)
        files = mock.patch.object(oi, "BHAVCOPY_DIR", oi.CACHE_DIR)
        files.start()
        self.addCleanup(files.stop)
        self.calls = []

    def test_nse_open_replaces_icicis(self):
        (oi.CACHE_DIR / f"NIFTY_{DAY}.csv").write_text(
            "FinInstrmTp,XpryDt,OpnPric,StrkPric,OptnTp,ClsPric,OpnIntrst\n"
            "IDO,2025-11-11,1,26000.00,PE,300,2000000\nIDF,2025-11-25,25874.70,,,25708.30,105\n", encoding="utf-8")
        data = oi.load_day("2025-11-11", DAY, self.fetch, datetime(2026, 12, 22))
        self.assertEqual((data["strikes"][0]["strike"], data["strikes"][-1]["strike"]), (25300, 26400))
        last = data["snapshots"][-1]
        self.assertEqual((last["future"]["fromOpen"], last["future"]["oiChangePct"]), (-166.4, 5.0))      # NSE's close and OI
        put = next(row["put"] for row in data["strikes"] if row["strike"] == 26000)
        self.assertEqual((put["curr"], put["inv"]), (60.0, 5160.0))        # NSE's OI x its close; x the traded average

    def fetch(self, product, expiry, right, strike, start, end):
        self.calls.append((product, expiry, right, strike, start, end))
        return [bar(BEFORE, "15:15", 25800.0, 1, 100), bar(DAY, "15:15", 25800.0, 1, 100)]

    def test_a_finished_day_is_fetched_once(self):
        now = datetime(2026, 12, 22, 10, 0)
        first = oi.load_day("2025-11-11", DAY, self.fetch, now)
        self.assertEqual(len(self.calls), 2 + 46)
        self.assertEqual(self.calls[0], ("futures", "2025-11-25", "", 0, "2025-10-29", DAY))
        self.assertEqual(oi.load_day("2025-11-11", DAY, self.fetch, now, refresh=True), first)
        self.assertEqual(len(self.calls), 48)

    def test_today_is_fetched_again_on_refresh(self):
        now = datetime(2025, 11, 4, 11, 0)
        oi.load_day("2025-11-11", DAY, self.fetch, now)
        oi.load_day("2025-11-11", DAY, self.fetch, now)
        self.assertEqual(len(self.calls), 48)                                  # within five minutes
        oi.load_day("2025-11-11", DAY, self.fetch, now, refresh=True)
        self.assertEqual(len(self.calls), 96)

    def test_a_holiday_says_so_and_is_not_saved(self):
        with self.assertRaisesRegex(LookupError, "holiday"):
            oi.load_day("2025-11-11", "2025-11-05", self.fetch, datetime(2026, 12, 22))
        self.assertEqual(list(oi.CACHE_DIR.glob("*.json")), [])


class ExpiryTests(unittest.TestCase):
    def test_moved_expiry_is_listed_once_and_dates_stop_at_the_expiry(self):
        index = {"2025-11-03": {"o": ["2025-11-04", "2025-11-11"], "f": ["2025-11-25"]},
                 "2025-11-04": {"o": ["2025-11-04", "2025-11-11"], "f": ["2025-11-25"]},
                 "2025-11-10": {"o": ["2025-11-10", "2025-11-18"], "f": ["2025-11-25"]},     # the 11th became the 10th
                 "2025-11-11": {"o": ["2025-11-18"], "f": ["2025-11-25"]}}
        with mock.patch.object(oi, "_index", return_value=index), \
                mock.patch.object(oi, "_coming", return_value={"o": {"2025-11-18", "2026-06-30"}, "f": {"2025-11-25"}}):
            found = oi.choices(datetime(2025, 11, 12, 10, 0))
            early = oi.choices(datetime(2025, 11, 12, 8, 0))
            self.assertEqual(oi.future_expiry("2025-11-04"), "2025-11-25")
        self.assertEqual([row["expiry"] for row in found], ["2025-11-18", "2025-11-10", "2025-11-04"])
        self.assertEqual(found[0]["dates"][0], "2025-11-12")
        self.assertEqual(early[0]["dates"][0], "2025-11-11")                   # not before the market opens
        self.assertEqual(found[2]["dates"], ["2025-11-04", "2025-11-03"])


class HistoryTests(unittest.TestCase):
    class Session:
        def __init__(self, body):
            self.body, self.calls = body, []

        def get(self, url, **kwargs):
            self.calls.append((url, kwargs))
            return type("R", (), {"status_code": 200, "json": lambda _: self.body})()

    def test_candles_are_read_with_open_interest(self):
        session = self.Session({"Error": None, "Status": 200, "Success": [
            {"datetime": "2025-11-04 09:45:00", "open": 1, "high": "3", "low": 1, "close": 2, "volume": 75, "open_interest": 150},
            {"datetime": "2025-11-04 09:15:00", "open": 1, "high": 1, "low": 1, "close": 1, "volume": 75, "open_interest": None}]})
        rows = icici.candles("KEY", "TOKEN", "options", "2025-11-11", "put", 26000, "2025-11-03", "2025-11-04", session=session)
        self.assertEqual([row["time"] for row in rows], ["09:15", "09:45"])
        self.assertEqual((rows[1]["day"], rows[1]["high"], rows[1]["oi"], rows[0]["oi"]), (DAY, 3.0, 150.0, 0.0))
        params = session.calls[0][1]["params"]
        self.assertEqual((params["exch_code"], params["strike_price"], params["right"], params["interval"]), ("NFO", "26000", "put", "30minute"))

    def test_a_dropped_connection_is_tried_again(self):
        good = self.Session({"Error": None, "Status": 200, "Success": []})
        answers = [requests.ConnectionError("reset"), requests.ConnectionError("reset")]

        class Flaky:
            def get(self, *args, **kwargs):
                if answers:
                    raise answers.pop()
                return good.get(*args, **kwargs)

        class Down:
            def get(self, *args, **kwargs):
                raise requests.ConnectionError("reset")

        with mock.patch.object(icici.time, "sleep"):
            self.assertEqual(icici.candles("K", "T", "cash", "", "", 0, BEFORE, DAY, session=Flaky()), [])
            with self.assertRaisesRegex(icici.IciciError, "dropped"):
                icici.candles("K", "T", "cash", "", "", 0, BEFORE, DAY, session=Down())

    def test_saved_files_are_used_before_icici(self):
        with mock.patch.object(history, "FOLDER", Path(tempfile.mkdtemp())):
            rows = [bar("2025-10-20", "15:15", 9.0, 1, 5), bar(DAY, "15:15", 10.0, 1, 5)]
            history._save(history.FOLDER / "NIFTY_2025-11-11.csv", [{**row, "right": "put", "strike": 26000} for row in rows])
            asked = []
            look = history.saved_first(lambda *args: asked.append(args) or [])
            found = look("options", "2025-11-11", "put", 26000, "2025-10-29", DAY)
            self.assertEqual([(row["day"], row["close"], row["oi"]) for row in found], [(DAY, 10.0, 5.0)])
            self.assertEqual(asked, [])
            look("options", "2025-11-11", "put", 27000, "2025-10-29", DAY)
            look("futures", "2025-11-25", "", 0, "2025-10-29", DAY)
            look("cash", "", "", 0, "2025-10-29", DAY)
            self.assertEqual([row[0] for row in asked], ["options", "futures", "cash"])

    def test_no_data_is_an_empty_list_and_an_expired_login_an_error(self):
        nothing = self.Session({"Error": "No Data Found", "Status": 200, "Success": None})
        self.assertEqual(icici.candles("K", "T", "cash", "", "", 0, "2025-11-03", "2025-11-04", session=nothing), [])
        expired = self.Session({"Error": "Session key is expired", "Status": 500, "Success": None})
        with self.assertRaisesRegex(icici.IciciError, "Log in at ICICI Direct again"):
            icici.candles("K", "T", "cash", "", "", 0, "2025-11-03", "2025-11-04", session=expired)


if __name__ == "__main__":
    unittest.main()
