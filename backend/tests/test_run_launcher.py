"""run.py: one dashboard at a time, and what --restart stops."""

import importlib.util
import socket
import unittest
from pathlib import Path
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location("run_launcher", Path(__file__).resolve().parents[2] / "run.py")
launcher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(launcher)


class LauncherTests(unittest.TestCase):
    def test_a_dashboard_on_the_port_blocks_a_second_one(self):
        with socket.create_server(("127.0.0.1", 0)) as server, patch.object(launcher, "PORT", server.getsockname()[1]):
            self.assertTrue(launcher.already_running())

    def test_restart_stops_dashboards_then_workers_and_nothing_else(self):
        exe = r'"C:\Shiv\new 2026\Algo-Trading\venv\Scripts\pythonw.exe" '
        root = r'"C:\Shiv\new 2026\Algo-Trading\backend'
        lines = [exe + root + r'\strategy_runner.py"', exe + "run.py", "python  run.py ", exe + root + r'\strategies\om\paper_bot.py"',
                 "python run.py --restart", exe + root + r'\strategies\straddle_trend\live_bot.py"', "python other_run.py", None]
        rows = [{"ProcessId": i, "CommandLine": line} for i, line in enumerate(lines)]
        self.assertEqual(launcher.to_stop(rows, {99}), [1, 2, 0])
        self.assertEqual(launcher.to_stop(rows, {1}), [2, 0])


if __name__ == "__main__":
    unittest.main()
