import os
import time as time_module
from datetime import date, datetime, time, timedelta

import requests
from dotenv import load_dotenv

# -------------------------dotenv-config-------------------------------
load_dotenv()

api_key = os.getenv("ZERODHA_API_KEY", "")
access_token = os.getenv("ZERODHA_ACCESS_TOKEN", "")
instrument_token = os.getenv("ZERODHA_INSTRUMENT_TOKEN", "738561")
today = date.today()
from_date = today - timedelta(days=10)
to_date = today

time_unit = "minutes"  # minutes, day
time_frame = "1"  # Native: 1, 3, 5, 10, 15, 30, 60; other minute frames are aggregated.

limit_needed = 600

# ----------------------------------URL--------------------------------------------------------
base_url = "https://api.kite.trade/instruments/historical"

# ---------------------------headers--------------------------------------------------------------
headers = {
    "Content-Type": "application/json",
    "Accept": "application/json",
    "X-Kite-Version": "3",
    "Authorization": f"token {api_key}:{access_token}",
}

INTERVAL_MAP = {
    ("minutes", "1"): "minute",
    ("minutes", "3"): "3minute",
    ("minutes", "5"): "5minute",
    ("minutes", "10"): "10minute",
    ("minutes", "15"): "15minute",
    ("minutes", "30"): "30minute",
    ("minutes", "60"): "60minute",
    ("day", "1"): "day",
}

# Kite Connect has no native 45-minute historical interval. Requests for 45
# minutes therefore use Zerodha's one-minute candles and aggregate them below.


def get_interval_name():
    interval_name = INTERVAL_MAP.get((time_unit, time_frame))
    # Zerodha does not expose every minute multiple (for example 2-minute
    # candles). Fetch one-minute data for those frames and aggregate it below.
    if interval_name is None and time_unit == "minutes":
        try:
            if int(time_frame) > 1:
                return "minute"
        except (TypeError, ValueError):
            pass
    if not interval_name:
        raise ValueError(f"Unsupported Zerodha interval: {time_unit=} {time_frame=}")
    return interval_name


def format_dt(value):
    return value.strftime("%Y-%m-%d %H:%M:%S")


def _aggregate_minute_candles(candles, frame):
    """Build non-native minute candles, aligned to the 09:15 market open."""
    frame = int(frame)
    if frame <= 1:
        return candles

    buckets = {}
    for candle in candles:
        if not isinstance(candle, (list, tuple)) or len(candle) < 6:
            continue
        timestamp = datetime.fromisoformat(candle[0]) if isinstance(candle[0], str) else candle[0]
        if not isinstance(timestamp, datetime):
            continue
        session_open = timestamp.replace(hour=9, minute=15, second=0, microsecond=0)
        minutes_from_open = int((timestamp - session_open).total_seconds() // 60)
        if minutes_from_open < 0:
            continue
        bucket_start = session_open + timedelta(minutes=(minutes_from_open // frame) * frame)
        key = (timestamp.date(), bucket_start)
        row = buckets.get(key)
        if row is None:
            row = [bucket_start.isoformat(), candle[1], candle[2], candle[3], candle[4], candle[5]]
            if len(candle) > 6:
                row.append(candle[6])
            buckets[key] = row
            continue
        row[2] = max(float(row[2]), float(candle[2]))
        row[3] = min(float(row[3]), float(candle[3]))
        row[4] = candle[4]
        row[5] = float(row[5]) + float(candle[5])
        if len(candle) > 6:
            if len(row) == 6:
                row.append(candle[6])
            else:
                row[6] = candle[6]

    return list(buckets.values())


def fetch_candles_range(start_dt, end_dt, instrument_token_override=None):
    interval_name = get_interval_name()
    selected_instrument_token = str(instrument_token_override or instrument_token)
    url = f"{base_url}/{selected_instrument_token}/{interval_name}"
    params = {
        "from": format_dt(start_dt),
        "to": format_dt(end_dt),
        "continuous": 0,
        "oi": 0,
    }

    response = requests.get(url, params=params, headers=headers, timeout=30)
    print(f"zerodha=> {response.status_code} {params['from']} -> {params['to']}")
    response.raise_for_status()

    data = response.json()
    if data.get("status") != "success":
        raise RuntimeError(data.get("message", "Zerodha candle request failed"))

    candles = data.get("data", {}).get("candles", [])
    if time_unit == "minutes" and interval_name == "minute" and int(time_frame) > 1:
        return _aggregate_minute_candles(candles, time_frame)
    return candles


# ------------------------------------historical-candle--------------------------------------------
def historical_candle(instrument_token_override=None):
    start_dt = datetime.combine(from_date, time(9, 15))
    end_dt = datetime.combine(max(from_date, to_date - timedelta(days=1)), time(15, 30))

    if start_dt >= end_dt:
        return []

    return fetch_candles_range(start_dt, end_dt, instrument_token_override=instrument_token_override)


# ------------------------------------intraday-candle-----------------------------------------------
def intraday_candle(instrument_token_override=None):
    start_dt = datetime.combine(to_date, time(9, 15))
    end_dt = datetime.now()

    if end_dt <= start_dt:
        end_dt = datetime.combine(to_date, time(15, 30))

    return fetch_candles_range(start_dt, end_dt, instrument_token_override=instrument_token_override)


def merge_latest_candles(limit=600, instrument_token_override=None):
    historical = historical_candle(instrument_token_override=instrument_token_override)
    intraday = intraday_candle(instrument_token_override=instrument_token_override)

    # combine
    combine = historical + intraday

    # duplicate timestamp
    unique = {}
    for candle in combine:
        ts = candle[0]
        unique[ts] = candle

    # sort ascending timestamp
    merge_sorted = sorted(unique.values(), key=lambda x: x[0])

    # Take n latest candles
    latest_n = merge_sorted[-limit:]

    return latest_n


def get_poll_interval_seconds():
    frame = max(int(time_frame), 1)
    if time_unit == "minutes":
        return frame * 60
    if time_unit == "day":
        return frame * 24 * 60 * 60
    return 60


def get_sleep_until_next_candle(sleep_buffer_seconds=2):
    now = datetime.now()

    if time_unit == "minutes":
        frame = max(int(time_frame), 1)
        current_bucket = (now.minute // frame) * frame
        next_boundary = now.replace(minute=current_bucket, second=0, microsecond=0) + timedelta(minutes=frame)
        return max((next_boundary - now).total_seconds() + sleep_buffer_seconds, 1)

    return max(get_poll_interval_seconds() + sleep_buffer_seconds, 1)


def run_forever(limit=600, sleep_buffer_seconds=2, instrument_token_override=None):
    historical = historical_candle(instrument_token_override=instrument_token_override)
    intraday = intraday_candle(instrument_token_override=instrument_token_override)
    combined = historical + intraday
    unique = {}
    for candle in combined:
        unique[candle[0]] = candle
    candles = sorted(unique.values(), key=lambda x: x[0])[-limit:]
    print(f"Initial candles loaded: {len(candles)}")
    if candles:
        print("Initial first candle:", candles[0])
        print("Initial last candle :", candles[-1])

    latest_ts = candles[-1][0] if candles else None

    while True:
        poll_interval = get_sleep_until_next_candle(sleep_buffer_seconds)
        time_module.sleep(poll_interval)

        updated_candles = intraday_candle(instrument_token_override=instrument_token_override)
        if not updated_candles:
            continue

        new_candles = []
        for candle in updated_candles:
            if latest_ts is None or candle[0] > latest_ts:
                new_candles.append(candle)

        if new_candles:
            candles.extend(new_candles)
            candles = candles[-limit:]
            latest_ts = candles[-1][0]
            print("Latest candle:", new_candles[-1])

    return candles


#  _________MAIN______________
if __name__ == "__main__":
    candles = merge_latest_candles(limit_needed)
    print(f"Total merged candles: {len(candles)}")

    if candles:
        print("First candle:", candles[0])
        print("Last candle :", candles[-1])
