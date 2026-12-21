"""Dashboard upkeep (dashboard_backend/app.py): the restart check and the paper bots' auto-start task definition."""

import ast
import time
import unittest
import xml.etree.ElementTree as ET
from datetime import date, datetime
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "dashboard_backend" / "app.py"


def load(*names: str, **context) -> dict:
    """Run only the named definitions of app.py: importing the app starts production background services."""
    body = [node for node in ast.parse(APP.read_text(encoding="utf-8")).body
            if getattr(node, "name", None) in names
            or any(getattr(target, "id", None) in names for target in getattr(node, "targets", []))]
    scope = {"Path": Path, "date": date, "datetime": datetime, "time": time, "__file__": str(APP), **context}
    exec(compile(ast.Module(body=body, type_ignores=[]), "app", "exec"), scope)
    return scope


class RestartCheckTests(unittest.TestCase):
    def test_code_changed_after_start_is_reported(self):
        check = load("SERVER_STARTED", "code_changed_since_start")["code_changed_since_start"]
        newest = max(p.stat().st_mtime for p in APP.parents[1].glob("dashboard_backend/*.py"))
        self.assertIsNotNone(check(newest - 60))          # started before the last edit
        self.assertIsNone(check(time.time() + 60))        # started after every edit


class AutoStartTaskTests(unittest.TestCase):
    def test_task_runs_the_bot_with_pythonw_at_nine_on_weekdays(self):
        scope = load("PAPER_BOT_SCRIPTS", "paper_bot_task_xml", PROJECT_ROOT=r"C:\Shiv\new 2026\Algo-Trading")
        self.assertEqual(set(scope["PAPER_BOT_SCRIPTS"]), {"trishul", "future-rollover", "alpha-green", "straddle-trend",
                                                         "gann-buying", "weekly-earning", "advisory-trader"})
        text = scope["paper_bot_task_xml"]("alpha-green", Path(r"C:\venv\Scripts"), date(2026, 12, 16))
        ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
        root = ET.fromstring(text.split("\n", 1)[1])      # the UTF-16 declaration is for the file schtasks reads
        self.assertEqual(root.find(".//t:Command", ns).text, r"C:\venv\Scripts\pythonw.exe")
        self.assertEqual(root.find(".//t:Arguments", ns).text,
                         r'"C:\Shiv\new 2026\Algo-Trading\backend\strategies\alpha\paper_bot.py"')
        self.assertEqual(root.find(".//t:StartBoundary", ns).text, "2026-12-16T09:00:00+05:30")
        self.assertEqual(len(root.find(".//t:DaysOfWeek", ns)), 5)


if __name__ == "__main__":
    unittest.main()
