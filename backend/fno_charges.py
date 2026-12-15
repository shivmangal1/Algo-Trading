"""Charges on one NSE F&O order (NIFTY options and futures), as a broker's contract note adds them up.

Every paper bot and backtest that trades options or futures uses this one schedule (through
strategies.trishul_nifty.paper_bot.charges), so their results stay comparable.

    brokerage   Rs 20 per executed order (Zerodha and Dhan); futures: the lower of Rs 20 and 0.03% of turnover
    STT         sell side only, on the premium (options) or the contract value (futures):
                    before 1 Apr 2026: options 0.10%, futures 0.02%
                    from 1 Apr 2026 (Union Budget 2026): options 0.15%, futures 0.05%
    exchange    NSE transaction charge: options 0.03553% of premium, futures 0.00183%
    SEBI        Rs 10 per crore of turnover
    stamp duty  buy side only: options 0.003%, futures 0.002%
    GST         18% on brokerage + exchange charge + SEBI fee
Exercise and assignment at expiry (STT on intrinsic value) are not modelled: the bots close positions before.
"""

from __future__ import annotations

from datetime import date

BROKERAGE = 20.0
FUTURES_BROKERAGE_PCT = 0.0003
STT_CHANGE = date(2026, 4, 1)
STT = {"OPT": (0.0010, 0.0015), "FUT": (0.0002, 0.0005)}        # (before, from) STT_CHANGE
EXCHANGE = {"OPT": 0.0003553, "FUT": 0.0000183}
STAMP = {"OPT": 0.00003, "FUT": 0.00002}
SEBI = 10 / 10_000_000
GST = 0.18


def breakdown(price: float, qty: int, side: str, kind: str, day: date | None = None) -> dict[str, float]:
    """Each charge in rupees. side: BUY / SELL; kind: CE / PE / FUT; day: trade date (default today)."""
    group = "FUT" if kind == "FUT" else "OPT"
    turnover = abs(price) * qty
    brokerage = min(BROKERAGE, turnover * FUTURES_BROKERAGE_PCT) if group == "FUT" else BROKERAGE
    brokerage = brokerage if turnover > 0 else 0.0
    before, after = STT[group]
    stt = turnover * (after if (day or date.today()) >= STT_CHANGE else before) if side == "SELL" else 0.0
    exchange = turnover * EXCHANGE[group]
    sebi = turnover * SEBI
    stamp = turnover * STAMP[group] if side == "BUY" else 0.0
    gst = (brokerage + exchange + sebi) * GST
    return {"brokerage": brokerage, "stt": stt, "exchange": exchange, "sebi": sebi, "stamp": stamp, "gst": gst}


def fno_charges(price: float, qty: int, side: str, kind: str, day: date | None = None) -> float:
    return round(sum(breakdown(price, qty, side, kind, day).values()), 2)
