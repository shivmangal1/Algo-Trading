"""Start / stop handshake between the dashboard and a running bot session, shared by every bot (paper and live).

The dashboard starts a bot as a background process (dashboard_backend/app.py, /api/paper-bot/<bot>/start) and
stops it by writing STOP_FILE into the bot's folder. The bot's session loop calls stop_requested() on every poll
and while it waits for the market to open, so it ends cleanly at the next poll, with its state already saved.
If a bot does not answer within 15 s (for example while it waits for the Zerodha login) the dashboard kills it.

Usage: a bot class with `self.out` (its folder) and `self.log(message)` inherits SessionControl, calls
clear_stop_request() when its session starts, and returns from its loops when stop_requested() is True.
"""
from __future__ import annotations

from pathlib import Path

STOP_FILE = "stop.request"      # written by the dashboard's Stop button
STOP_NOTE = "STOPPED from the dashboard. Open positions are kept; nothing is checked until the bot runs again."


class SessionControl:
    out: Path

    def log(self, message: str) -> None:       # every bot defines its own
        raise NotImplementedError

    def clear_stop_request(self) -> None:
        """An old request must not stop a new session."""
        (self.out / STOP_FILE).unlink(missing_ok=True)

    def stop_requested(self) -> bool:
        """True once when the dashboard asked this session to end (the request is consumed and logged)."""
        flag = self.out / STOP_FILE
        if not flag.exists():
            return False
        flag.unlink(missing_ok=True)
        self.log(STOP_NOTE)
        return True
