"""Zip every paper bot's account (paper_trading/, without the downloaded price caches) and the backtest summaries
into a dated file, kept off git. The newest KEEP files are kept.

Destination: PAPER_BACKUP_DIR from the environment, else OneDrive/AlgoTrading backups (synced off this PC),
else <project>/backups.

    python backend/scripts/backup_paper.py
"""

from __future__ import annotations

import os
import sys
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
KEEP = 30


def destination() -> Path:
    if os.getenv("PAPER_BACKUP_DIR"):
        return Path(os.environ["PAPER_BACKUP_DIR"])
    if os.getenv("OneDrive"):
        return Path(os.environ["OneDrive"]) / "AlgoTrading backups"
    return ROOT / "backups"


def wanted(path: Path, root: Path = ROOT) -> bool:
    parts = path.relative_to(root).parts
    if parts[0] == "paper_trading":
        return "cache" not in parts and path.suffix != ".tmp"
    return parts[0] == "backtest_results" and path.name in ("summary.csv", "trades.csv", "daily.csv")


def backup(root: Path = ROOT, out_dir: Path | None = None, now: datetime | None = None, keep: int = KEEP) -> Path:
    out_dir = out_dir or destination()
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"paper_bots_{(now or datetime.now()):%Y-%m-%d_%H%M}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for folder in ("paper_trading", "backtest_results"):
            for path in sorted((root / folder).rglob("*")) if (root / folder).exists() else []:
                if path.is_file() and wanted(path, root):
                    archive.write(path, path.relative_to(root))
    for old in sorted(out_dir.glob("paper_bots_*.zip"))[:-keep]:
        old.unlink()
    return target


if __name__ == "__main__":
    path = backup()
    print(f"Backed up to {path} ({path.stat().st_size / 1024:,.0f} KB)")
    sys.exit(0)
