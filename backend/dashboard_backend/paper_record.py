"""Track record of a paper bot: its backtest followed by its paper-trading days.

Read-only. Inputs are files the bots and backtests already write:
  backtest_results/<folder>/<run>/daily.csv     date, equity (cumulative P&L in rupees)
  backtest_results/<folder>/<run>/summary.csv   costs, period
  backtest_results/<folder>/<run>/<periods>.csv one row per week / monthly cycle with its P&L
  paper_trading/<folder>/daily.csv              date, equity (account value = capital + P&L)
  paper_trading/<folder>/state.json             started

The paper days are added after the last backtest day, continuing its cumulative P&L,
so one curve shows "before paper trading" and "since paper trading".
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path


@dataclass(frozen=True)
class RecordSource:
    capital: float
    backtest_dir: Path          # backtest_results/<folder>/<run>
    periods_file: str           # weekly.csv / cycles.csv
    period_pnl: str             # column with each period's P&L
    period_name: str            # "week" / "monthly cycle"
    paper_dir: Path             # paper_trading/<folder>


def _rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _number(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _curve(source: RecordSource) -> tuple[list[dict], str | None]:
    """[{date, pnl, phase}] with cumulative P&L; and the first paper-trading day, if any."""
    points: list[dict] = []
    for row in _rows(source.backtest_dir / "daily.csv"):
        value = _number(row.get("equity"))
        if value is not None and row.get("date"):
            points.append({"date": row["date"][:10], "pnl": value, "phase": "backtest"})
    last_day = points[-1]["date"] if points else ""
    offset = points[-1]["pnl"] if points else 0.0
    paper_start: str | None = None
    for row in _rows(source.paper_dir / "daily.csv"):
        value = _number(row.get("equity"))
        day = (row.get("date") or "")[:10]
        if value is None or not day or day <= last_day:
            continue
        paper_start = paper_start or day
        points.append({"date": day, "pnl": offset + value - source.capital, "phase": "paper"})
    if paper_start is None:
        state = source.paper_dir / "state.json"
        try:
            started = json.loads(state.read_text(encoding="utf-8")).get("started", "")[:10] if state.exists() else ""
        except (OSError, ValueError):
            started = ""
        paper_start = started or None
    return points, paper_start


def _monthly(points: list[dict], capital: float) -> list[dict]:
    """P&L of each calendar month: month-end cumulative P&L minus the previous month-end."""
    months: dict[str, dict] = {}
    for point in points:
        key = point["date"][:7]
        entry = months.setdefault(key, {"month": key, "end": 0.0, "paper": False})
        entry["end"] = point["pnl"]
        entry["paper"] = entry["paper"] or point["phase"] == "paper"
    result, previous = [], 0.0
    for key in sorted(months):
        entry = months[key]
        pnl = entry["end"] - previous
        previous = entry["end"]
        result.append({"month": key, "pnl": round(pnl, 2), "pct": round(pnl / capital * 100, 2), "paper": entry["paper"]})
    return result


def _trailing(points: list[dict], days: int, capital: float) -> float | None:
    """Return (% of capital) over the last `days` calendar days; None when the history is shorter."""
    if not points:
        return None
    end = date.fromisoformat(points[-1]["date"])
    start = end - timedelta(days=days)
    if date.fromisoformat(points[0]["date"]) > start + timedelta(days=7):
        return None
    before = [point for point in points if date.fromisoformat(point["date"]) <= start]
    base = before[-1]["pnl"] if before else 0.0
    return round((points[-1]["pnl"] - base) / capital * 100, 2)


def _drawdown(points: list[dict]) -> tuple[float, str | None, str | None]:
    """Deepest fall from a peak (rupees, negative), with the peak and trough dates."""
    peak, peak_day, worst, worst_peak, worst_day = 0.0, points[0]["date"] if points else None, 0.0, None, None
    for point in points:
        if point["pnl"] > peak:
            peak, peak_day = point["pnl"], point["date"]
        if point["pnl"] - peak < worst:
            worst, worst_peak, worst_day = point["pnl"] - peak, peak_day, point["date"]
    return round(worst, 2), worst_peak, worst_day


def build_record(source: RecordSource) -> dict:
    points, paper_start = _curve(source)
    capital = source.capital
    summary = (_rows(source.backtest_dir / "summary.csv") or [{}])[0]
    periods = [value for value in (_number(row.get(source.period_pnl)) for row in _rows(source.backtest_dir / source.periods_file))
               if value is not None]
    wins = [value for value in periods if value > 0]
    losses = [value for value in periods if value <= 0]
    months = _monthly(points, capital)
    drawdown, dd_peak, dd_day = _drawdown(points)
    backtest = [point for point in points if point["phase"] == "backtest"]
    paper = [point for point in points if point["phase"] == "paper"]
    backtest_pnl = backtest[-1]["pnl"] if backtest else 0.0
    paper_pnl = (paper[-1]["pnl"] - backtest_pnl) if paper else 0.0
    total = points[-1]["pnl"] if points else 0.0
    traded_months = [month for month in months if month["pnl"] != 0]
    return {
        "capital": capital,
        "available": bool(points),
        "run": source.backtest_dir.name,
        "curve": [{"date": point["date"], "pnl": round(point["pnl"], 2), "phase": point["phase"]} for point in points],
        "paper_start": paper_start,
        "backtest": {
            "start": backtest[0]["date"] if backtest else None, "end": backtest[-1]["date"] if backtest else None,
            "pnl": round(backtest_pnl, 2), "pct": round(backtest_pnl / capital * 100, 2),
            "costs": _number(summary.get("costs")),
        },
        "paper": {
            "start": paper[0]["date"] if paper else None, "end": paper[-1]["date"] if paper else None,
            "days": len(paper), "pnl": round(paper_pnl, 2), "pct": round(paper_pnl / capital * 100, 2),
        },
        "total": {"pnl": round(total, 2), "pct": round(total / capital * 100, 2)},
        "trailing": {"6m": _trailing(points, 182, capital), "1y": _trailing(points, 365, capital), "2y": _trailing(points, 730, capital)},
        "periods": {
            "name": source.period_name, "count": len(periods), "wins": len(wins),
            "win_rate": round(len(wins) / len(periods) * 100, 2) if periods else None,
            "profit_factor": round(sum(wins) / abs(sum(losses)), 2) if wins and losses and sum(losses) else None,
            "avg_win": round(sum(wins) / len(wins), 2) if wins else None,
            "avg_loss": round(sum(losses) / len(losses), 2) if losses else None,
            "best": max(periods) if periods else None, "worst": min(periods) if periods else None,
        },
        "max_drawdown": {"pnl": drawdown, "pct": round(drawdown / capital * 100, 2), "peak": dd_peak, "trough": dd_day},
        "months": months,
        "month_stats": {
            "count": len(traded_months), "positive": sum(1 for month in traded_months if month["pnl"] > 0),
            "best": max(traded_months, key=lambda month: month["pnl"]) if traded_months else None,
            "worst": min(traded_months, key=lambda month: month["pnl"]) if traded_months else None,
        },
    }
