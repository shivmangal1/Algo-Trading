"""Paper bot track record: backtest curve + paper days, months, drawdown, win rate."""

import csv
import tempfile
import unittest
from pathlib import Path

from dashboard_backend.paper_record import RecordSource, build_record


def write(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


class RecordTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        root = Path(self.folder.name)
        self.source = RecordSource(100000.0, root / "bt", "weekly.csv", "week_pnl", "week", root / "paper")
        write(root / "bt" / "daily.csv", [
            {"date": "2026-01-05", "equity": "1000"},
            {"date": "2026-01-30", "equity": "5000"},     # Jan +5,000
            {"date": "2026-02-10", "equity": "-3000"},    # peak 5,000 -> trough -3,000
            {"date": "2026-02-27", "equity": "2000"},     # Feb -3,000
        ])
        write(root / "bt" / "summary.csv", [{"costs": "700"}])
        write(root / "bt" / "weekly.csv", [{"week_pnl": v} for v in ("4000", "-2000", "1000", "-1000")])
        write(root / "paper" / "daily.csv", [
            {"date": "2026-02-27", "equity": "999999"},   # overlaps the backtest: ignored
            {"date": "2026-03-02", "equity": "101500"},   # paper +1,500 on 1 lakh
        ])

    def tearDown(self):
        self.folder.cleanup()

    def test_record(self):
        record = build_record(self.source)
        self.assertEqual([point["phase"] for point in record["curve"]], ["backtest"] * 4 + ["paper"])
        self.assertEqual(record["curve"][-1]["pnl"], 3500.0)               # continues the backtest's 2,000
        self.assertEqual(record["paper_start"], "2026-03-02")
        self.assertEqual(record["paper"]["pnl"], 1500.0)
        self.assertEqual(record["total"], {"pnl": 3500.0, "pct": 3.5})
        self.assertEqual([(m["month"], m["pnl"], m["paper"]) for m in record["months"]],
                         [("2026-01", 5000.0, False), ("2026-02", -3000.0, False), ("2026-03", 1500.0, True)])
        self.assertEqual(record["max_drawdown"], {"pnl": -8000.0, "pct": -8.0, "peak": "2026-01-30", "trough": "2026-02-10"})
        periods = record["periods"]
        self.assertEqual((periods["count"], periods["wins"], periods["win_rate"]), (4, 2, 50.0))
        self.assertEqual(periods["profit_factor"], round(5000 / 3000, 2))
        self.assertEqual(record["month_stats"]["positive"], 2)
        self.assertIsNone(record["trailing"]["1y"])                          # history shorter than a year

    def test_missing_files(self):
        empty = RecordSource(100000.0, Path(self.folder.name) / "none", "weekly.csv", "week_pnl", "week",
                             Path(self.folder.name) / "none")
        record = build_record(empty)
        self.assertFalse(record["available"])
        self.assertEqual(record["months"], [])


if __name__ == "__main__":
    unittest.main()
