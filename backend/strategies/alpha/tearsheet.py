"""Charts and pyfolio statistics for a portfolio backtest's daily equity.

Used by portfolio_backtest.py. Needs `pip install matplotlib pyfolio-reloaded` (pyfolio-reloaded is the maintained
copy of Quantopian's pyfolio; the original no longer works with current pandas).

    returns = daily_returns(daily, capital)                 # account value = capital + equity, day-on-day change
    lines   = report_lines(returns, bench_returns, png...)  # markdown for the report; writes the PNG charts
"""
from __future__ import annotations

import warnings
from pathlib import Path

import pandas as pd


def daily_returns(daily: list[dict], capital: float) -> pd.Series:
    """Daily returns of the whole account (capital + P&L), indexed by date (UTC, as pyfolio expects)."""
    frame = pd.DataFrame(daily)
    value = capital + frame["equity"].astype(float)
    value.index = pd.to_datetime(frame["date"]).dt.tz_localize("UTC")
    return value.pct_change().dropna()


def benchmark_returns(candles: list, index: pd.DatetimeIndex) -> pd.Series:
    """NIFTY daily returns on the backtest's days."""
    closes = pd.Series({pd.Timestamp(c.timestamp.date(), tz="UTC"): float(c.close) for c in candles}).sort_index()
    return closes.pct_change().reindex(index).fillna(0.0)


def _equity_chart(returns: pd.Series, bench: pd.Series, capital: float, path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    value = capital * (1 + returns).cumprod()
    nifty = capital * (1 + bench).cumprod()
    drawdown = value / value.cummax() - 1
    fig, (top, bottom) = plt.subplots(2, 1, figsize=(11, 6.5), sharex=True, gridspec_kw={"height_ratios": [3, 1]})
    top.plot(value.index, value / 1e5, color="#1f8a5b", lw=1.6, label="ALPHA green")
    top.plot(nifty.index, nifty / 1e5, color="#7a7a7a", lw=1.2, label="NIFTY 50 (same ₹10 lakh)")
    top.axhline(capital / 1e5, color="#999", lw=0.8, ls=":")
    top.set_ylabel("Account value (₹ lakh)")
    top.set_title("Equity curve vs NIFTY 50")
    top.legend(loc="upper left", frameon=False)
    top.grid(alpha=0.3)
    bottom.fill_between(drawdown.index, drawdown * 100, 0, color="#d9534f", alpha=0.5, lw=0)
    bottom.set_ylabel("Drawdown (%)")
    bottom.set_title("Drawdown from the previous peak")
    bottom.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def _pyfolio_tearsheet(returns: pd.Series, bench: pd.Series, path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import pyfolio as pf

    with warnings.catch_warnings():       # pyfolio's own deprecation noise; our numbers are checked separately
        warnings.simplefilter("ignore")
        fig = pf.create_returns_tear_sheet(returns, benchmark_rets=bench, return_fig=True)
    fig.savefig(path, dpi=80)
    plt.close(fig)


def report_lines(returns: pd.Series, bench: pd.Series, capital: float, equity_png: Path, tear_png: Path) -> list[str]:
    """Write both charts and return the report's markdown section. Returns [] with a note if pyfolio is missing."""
    try:
        import empyrical as ep
        import pyfolio as pf
    except ImportError:
        return ["## Risk report", "", "_Skipped: run `pip install matplotlib pyfolio-reloaded` for charts and pyfolio stats._", ""]

    _equity_chart(returns, bench, capital, equity_png)
    _pyfolio_tearsheet(returns, bench, tear_png)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        stats = pf.timeseries.perf_stats(returns, factor_returns=bench)
        nifty_stats = pf.timeseries.perf_stats(bench)
        drawdowns = pf.timeseries.gen_drawdown_table(returns, top=5)
        monthly = ep.aggregate_returns(returns, "monthly").unstack()
        yearly = ep.aggregate_returns(returns, "yearly")

    pct = lambda v: f"{v * 100:+.1f}%"
    num = lambda v: f"{v:.2f}"
    rows = [
        ("Annual return (CAGR)", "Annual return", pct, "Yearly growth, compounded"),
        ("Total return", "Cumulative returns", pct, "Whole period"),
        ("Annual volatility", "Annual volatility", lambda v: f"{v * 100:.1f}%", "How much daily returns swing, per year"),
        ("Sharpe ratio", "Sharpe ratio", num, "Return per unit of risk; above 1 is good"),
        ("Sortino ratio", "Sortino ratio", num, "Like Sharpe, but counts only falls"),
        ("Calmar ratio", "Calmar ratio", num, "Annual return ÷ max drawdown"),
        ("Max drawdown", "Max drawdown", pct, "Deepest fall from a peak of account value"),
        ("Stability", "Stability", num, "How straight the equity curve is (0–1)"),
        ("Omega ratio", "Omega ratio", num, "Gains ÷ losses, all days"),
        ("Tail ratio", "Tail ratio", num, "Size of best days ÷ worst days"),
        ("Daily value at risk", "Daily value at risk", pct, "A bad day (5% worst case)"),
        ("Alpha vs NIFTY", "Alpha", pct, "Yearly return not explained by NIFTY"),
        ("Beta vs NIFTY", "Beta", num, "1 = moves with NIFTY, 0 = unrelated"),
    ]
    table = ["| Measure | ALPHA green | NIFTY 50 | Meaning |", "|---|---|---|---|"]
    for label, key, fmt, meaning in rows:
        mine = fmt(stats[key]) if key in stats and pd.notna(stats[key]) else "—"
        theirs = fmt(nifty_stats[key]) if key in nifty_stats and pd.notna(nifty_stats[key]) else "—"
        table.append(f"| {label} | {mine} | {theirs} | {meaning} |")

    dd = ["| # | Fall | Peak | Bottom | Recovered | Days |", "|---|---|---|---|---|---|"]
    for i, row in drawdowns.iterrows():
        recovered = row["Recovery date"]
        recovered = f"{recovered:%d %b %Y}" if pd.notna(recovered) else "not yet"
        days = f"{int(row['Duration'])}" if pd.notna(row["Duration"]) else "—"
        dd.append(f"| {i + 1} | -{row['Net drawdown in %']:.1f}% | {row['Peak date']:%d %b %Y} | "
                  f"{row['Valley date']:%d %b %Y} | {recovered} | {days} |")

    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    month_table = ["| Year | " + " | ".join(months) + " | Year |", "|---" * 14 + "|"]
    for year, row in monthly.iterrows():
        cells = [f"{row[m] * 100:+.1f}" if m in row and pd.notna(row[m]) else "" for m in range(1, 13)]
        month_table.append(f"| {year} | " + " | ".join(cells) + f" | **{yearly[year] * 100:+.1f}** |")

    return [
        "## Risk report (pyfolio)", "",
        f"![Equity curve vs NIFTY]({equity_png.name})", "",
        "Measured on the whole account's daily value (₹10 lakh + P&L). Max drawdown here is a % of the peak "
        "account value, so it differs from the ₹ drawdown above, which is a % of starting capital.", "",
        *table, "",
        "### Top 5 drawdowns", "", *dd, "",
        "### Monthly returns (%)", "", *month_table, "",
        f"Full pyfolio tear sheet (rolling Sharpe, rolling beta, return quantiles): [{tear_png.name}]({tear_png.name})", "",
    ]
