"""Start the dashboard from the project root:  python run.py
Restart it after a code change:             python run.py --restart

The Python code lives in backend/ and the HTML/JS in frontend/. This launcher
puts backend/ on the import path and runs dashboard_backend.app exactly as
``python -m dashboard_backend.app`` would.

Only one dashboard may run: every copy resumes the active LIVE strategies, so two copies would place each order twice,
and Windows lets both listen on the same port. --restart stops the running dashboard and its strategy workers (the
workers resume with the new one; paper bots are not touched) and starts the "Shiv Algo Dashboard" task again.
"""

import json
import os
import re
import runpy
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = ROOT_DIR / "backend"
TASK = "Shiv Algo Dashboard"
PORT = int(os.getenv("PORT", "5094"))
_LOCK = None                     # kept open while this process lives


def already_running() -> bool:
    """Another dashboard answers on the port, or is just starting (it holds the lock, freed when it ends)."""
    global _LOCK
    with socket.socket() as probe:
        probe.settimeout(1)
        if probe.connect_ex(("127.0.0.1", PORT)) == 0:
            return True
    if os.name != "nt":
        return False             # elsewhere the port itself can only be taken once
    import msvcrt

    folder = ROOT_DIR / "instance"
    folder.mkdir(exist_ok=True)
    _LOCK = (folder / f"dashboard_{PORT}.lock").open("a+")
    try:
        _LOCK.seek(0)
        msvcrt.locking(_LOCK.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        return True
    return False


def _powershell(script: str) -> str:
    return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                          capture_output=True, text=True, timeout=60).stdout.strip()


def _processes() -> list[dict]:
    rows = json.loads(_powershell("Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | "
                                  "Select-Object ProcessId, ParentProcessId, CommandLine | ConvertTo-Json -Compress") or "[]")
    return rows if isinstance(rows, list) else [rows]


def to_stop(rows: list[dict], own: set[int]) -> list[int]:
    """The running dashboards first (they would start their workers again), then the strategy workers."""
    def matching(pattern: str) -> list[int]:
        return [row["ProcessId"] for row in rows
                if row["ProcessId"] not in own and re.search(pattern, row.get("CommandLine") or "")]
    return matching(r'(^|[\\/\s"])run\.py"?\s*$') + matching(r'[\\/]strategy_runner\.py"?\s*$')


def restart() -> int:
    own = {os.getpid(), os.getppid()}
    for _ in range(5):
        pids = to_stop(_processes(), own)
        if not pids:
            break
        _powershell("; ".join(f"Stop-Process -Id {pid} -Force -ErrorAction SilentlyContinue" for pid in pids))
        time.sleep(2)
    else:
        print("The old dashboard could not be stopped; nothing was started.")
        return 1
    _powershell(f"for($i=0; $i -lt 15 -and (Get-ScheduledTask '{TASK}').State -eq 'Running'; $i++) {{ Start-Sleep 1 }}; "
                f"Start-ScheduledTask '{TASK}'")
    for _ in range(45):
        time.sleep(1)
        with socket.socket() as probe:
            probe.settimeout(1)
            if probe.connect_ex(("127.0.0.1", PORT)) == 0:
                print(f"Dashboard restarted: http://127.0.0.1:{PORT}")
                return 0
    print("The old dashboard is stopped but the new one did not start. Start it here with: python run.py")
    return 1


if __name__ == "__main__":
    if "--restart" in sys.argv[1:]:
        sys.exit(restart() if os.name == "nt" else "--restart needs Windows")
    if already_running():
        sys.exit(f"The dashboard is already running: http://127.0.0.1:{PORT}\n"
                 "A second copy would place live orders twice, so this one was not started.\n"
                 "To load changed code: python run.py --restart")
    sys.path.insert(0, str(BACKEND_DIR))
    runpy.run_module("dashboard_backend.app", run_name="__main__", alter_sys=True)
