"""Replace a file with a freshly written temporary copy, safely on Windows.

Every bot saves state.json by writing state.tmp and renaming it over state.json, so a reader never sees half a file.
On Windows that rename fails with PermissionError [WinError 5] "Access is denied" while another process has
state.json open: the dashboard reading it, the OneDrive backup zipping it, or antivirus scanning it. Those opens last
milliseconds, so the rename is retried for a few seconds before giving up (seen on Gann Buying, 17 Dec 2026).
"""

from __future__ import annotations

import time
from pathlib import Path

RETRY_SECONDS = 5.0
RETRY_GAP = 0.1


def replace_file(temporary: Path, path: Path, retry_seconds: float = RETRY_SECONDS) -> None:
    """`temporary.replace(path)`, retried while Windows reports the target as in use."""
    deadline = time.monotonic() + retry_seconds
    while True:
        try:
            temporary.replace(path)
            return
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(RETRY_GAP)
