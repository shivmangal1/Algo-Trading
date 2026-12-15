"""Paper bot backup (scripts/backup_paper.py): what goes in the zip, and old zips are pruned."""

import sys
import tempfile
import unittest
import zipfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import backup_paper  # noqa: E402


class BackupTests(unittest.TestCase):
    def test_accounts_and_summaries_without_caches(self):
        root = Path(tempfile.mkdtemp())
        for name in ("paper_trading/om/state.json", "paper_trading/om/bot.log", "paper_trading/om/cache/nfo.csv",
                     "paper_trading/om/state.tmp", "backtest_results/om/base/summary.csv", "backtest_results/om/base/bot.log"):
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text("x", encoding="utf-8")
        out = root / "out"
        for day in range(1, 5):
            path = backup_paper.backup(root, out, datetime(2026, 12, day, 16, 0), keep=3)
        names = sorted(zipfile.ZipFile(path).namelist())
        self.assertEqual(names, ["backtest_results/om/base/summary.csv", "paper_trading/om/bot.log", "paper_trading/om/state.json"])
        self.assertEqual(len(list(out.glob("*.zip"))), 3)
        self.assertFalse((out / "paper_bots_2026-12-01_1600.zip").exists())


if __name__ == "__main__":
    unittest.main()
