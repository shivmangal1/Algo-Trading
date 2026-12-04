from __future__ import annotations

import os
import time
from datetime import date, datetime
from zoneinfo import ZoneInfo


INDIAN_TIMEZONE = ZoneInfo(os.getenv("SHIV_EXCHANGE_TIMEZONE", "Asia/Kolkata"))


def now_ist() -> datetime:
    return datetime.now(INDIAN_TIMEZONE)


def today_ist() -> date:
    return now_ist().date()


def from_timestamp_ist(timestamp: float | int) -> datetime:
    return datetime.fromtimestamp(timestamp, INDIAN_TIMEZONE)


def configure_process_timezone() -> None:
    os.environ.setdefault("TZ", "Asia/Kolkata")
    if hasattr(time, "tzset"):
        time.tzset()
