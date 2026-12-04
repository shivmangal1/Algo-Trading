"""Start the dashboard from the project root:  python run.py

The Python code lives in backend/ and the HTML/JS in frontend/. This launcher
puts backend/ on the import path and runs dashboard_backend.app exactly as
``python -m dashboard_backend.app`` would.
"""

import runpy
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent / "backend"
sys.path.insert(0, str(BACKEND_DIR))

runpy.run_module("dashboard_backend.app", run_name="__main__", alter_sys=True)
