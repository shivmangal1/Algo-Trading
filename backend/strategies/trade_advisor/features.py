"""Features and outcomes for the Trade Advisor, from 5-minute candles.

A DECISION is taken at the close of a 5-minute candle every 15 minutes, 9:30 am to 2:00 pm (19 a day). For each one:
    features  what was known at that moment: price momentum, the four ALPHA boxes (RSI, DI+/DI-, EMA21, EMA50),
              VWAP, volume, the day's gap and range, yesterday, daily ATR, NIFTY and India VIX for context,
              and the distance to the Linear GANN level for NIFTY
    outcome   what a bought option would have done: the trade is a CALL (or a PUT) with a target of
              TARGET_ATR x daily ATR and a stop of STOP_ATR x daily ATR on the underlying, held until 3:15 pm.
              First touch decides; a candle that touches both counts as the stop (the worse case).
Outcomes are in R (1 R = the stop distance): +TARGET/STOP for a target, -1 for a stop, the move at 3:15 otherwise.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

BARS_PER_DAY = 75                       # 9:15 ... 15:25 (5-minute candles)
DECISION_BARS = list(range(2, 57, 3))   # candle closes 9:30, 9:45, ... 2:00 pm
EXIT_BAR = 71                           # the candle that closes at 3:15 pm
import os
TARGET_ATR = float(os.getenv("ADVISOR_TARGET_ATR", "0.5"))
STOP_ATR = float(os.getenv("ADVISOR_STOP_ATR", "0.25"))

FEATURES = [
    "minute", "weekday", "ret1", "ret3", "ret6", "ret12", "ret_open", "gap", "range_pos", "from_high", "from_low",
    "ema21", "ema50", "rsi", "di", "adx", "alpha", "vwap", "vol_ratio", "atr_pct", "day_range_atr", "realized",
    "prev_ret", "prev_pos", "to_prev_high", "to_prev_low",
    "n_ret_open", "n_ret6", "n_ema21", "n_alpha", "vix", "vix_chg", "rel_open", "rel6", "gann", "is_index",
]


def load(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    df["timestamp"] = pd.to_datetime(df["timestamp"].str.slice(0, 19))
    return df.set_index("timestamp").sort_index()


def wilder(series: pd.Series, n: int = 14) -> pd.Series:
    return series.ewm(alpha=1 / n, adjust=False).mean()


def indicators(df: pd.DataFrame) -> pd.DataFrame:
    """5-minute indicators on the continuous series (as TradingView computes them)."""
    c, h, l = df["close"], df["high"], df["low"]
    out = pd.DataFrame(index=df.index)
    out["ema21"] = c / c.ewm(span=21, adjust=False).mean() - 1
    out["ema50"] = c / c.ewm(span=50, adjust=False).mean() - 1
    delta = c.diff()
    gain, loss = wilder(delta.clip(lower=0)), wilder(-delta.clip(upper=0))
    out["rsi"] = 100 - 100 / (1 + gain / loss.replace(0, np.nan))
    up, down = h.diff(), -l.diff()
    plus = np.where((up > down) & (up > 0), up, 0.0)
    minus = np.where((down > up) & (down > 0), down, 0.0)
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    atr = wilder(tr)
    pdi = 100 * wilder(pd.Series(plus, index=df.index)) / atr
    mdi = 100 * wilder(pd.Series(minus, index=df.index)) / atr
    out["di"] = pdi - mdi
    out["adx"] = wilder(100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan))
    out["alpha"] = (np.sign(out["rsi"] - 50) + np.sign(out["di"]) + np.sign(out["ema21"]) + np.sign(out["ema50"]))
    for n in (1, 3, 6, 12):
        out[f"ret{n}"] = c.pct_change(n)
    out["realized"] = c.pct_change().rolling(12).std()
    out["vol_ratio"] = df["volume"] / df["volume"].rolling(20).mean()
    return out


def instrument_frame(df: pd.DataFrame) -> pd.DataFrame:
    """One row per complete trading day x decision, with features and both outcomes (call and put)."""
    df = df[(df.index.time >= pd.Timestamp("09:15").time()) & (df.index.time <= pd.Timestamp("15:25").time())]
    ind = indicators(df)
    day = df.index.normalize()
    bar = ((df.index - day) / pd.Timedelta(minutes=5)).astype(int) - 111       # 9:15 -> 0
    daily = df.groupby(day).agg(open=("open", "first"), high=("high", "max"), low=("low", "min"),
                                close=("close", "last"), bars=("close", "size"))
    prev_close = daily["close"].shift()
    tr = pd.concat([daily["high"] - daily["low"], (daily["high"] - prev_close).abs(),
                    (daily["low"] - prev_close).abs()], axis=1).max(axis=1)
    atr = (tr.rolling(14).mean() / daily["close"]).shift()                       # known before the day opens
    full = daily.index[(daily["bars"] >= BARS_PER_DAY - 1) & atr.notna()]

    frame = df.assign(bar=bar, day=day)
    frame = frame[frame["day"].isin(full) & (frame["bar"] >= 0) & (frame["bar"] < BARS_PER_DAY)]
    grid = frame.reset_index().pivot_table(index="day", columns="bar", values=["open", "high", "low", "close", "volume"])
    grid = grid.reindex(columns=pd.MultiIndex.from_product([["open", "high", "low", "close", "volume"],
                                                            range(BARS_PER_DAY)])).ffill(axis=1, limit=2)
    H, L, C = grid["high"].to_numpy(), grid["low"].to_numpy(), grid["close"].to_numpy()
    O, V = grid["open"].to_numpy(), grid["volume"].to_numpy()
    days = grid.index
    d_atr = atr.reindex(days).to_numpy()
    p_close = prev_close.reindex(days).to_numpy()
    p_high, p_low = daily["high"].shift().reindex(days).to_numpy(), daily["low"].shift().reindex(days).to_numpy()
    p_ret = (daily["close"] / prev_close - 1).shift().reindex(days).to_numpy()
    p_pos = ((daily["close"] - daily["low"]) / (daily["high"] - daily["low"])).shift().reindex(days).to_numpy()
    ind_at = ind.copy()
    ind_at["day"], ind_at["bar"] = day, bar
    ind_at = ind_at[ind_at["day"].isin(days)].set_index(["day", "bar"])

    rows = []
    for b in DECISION_BARS:
        price = C[:, b]
        hi = np.nanmax(H[:, :b + 1], axis=1)
        lo = np.nanmin(L[:, :b + 1], axis=1)
        pv = np.nansum(((H[:, :b + 1] + L[:, :b + 1] + C[:, :b + 1]) / 3) * V[:, :b + 1], axis=1)
        vol = np.nansum(V[:, :b + 1], axis=1)
        stop = STOP_ATR * d_atr * price
        target = TARGET_ATR * d_atr * price
        vwap = np.divide(pv, vol, out=np.full_like(pv, np.nan), where=vol > 0)
        r = {"day": days, "bar": b, "price": price, "minute": 5 * b + 5, "weekday": days.weekday,
             "ret_open": price / O[:, 0] - 1, "gap": O[:, 0] / p_close - 1,
             "range_pos": (price - lo) / np.where(hi > lo, hi - lo, np.nan),
             "from_high": (hi - price) / (d_atr * price), "from_low": (price - lo) / (d_atr * price),
             "vwap": price / vwap - 1,
             "atr_pct": d_atr, "day_range_atr": (hi - lo) / (d_atr * price),
             "prev_ret": p_ret, "prev_pos": p_pos,
             "to_prev_high": (price - p_high) / (d_atr * price), "to_prev_low": (price - p_low) / (d_atr * price)}
        for side, sign in (("call", 1), ("put", -1)):
            fh, fl, exit_close = H[:, b + 1:EXIT_BAR + 1], L[:, b + 1:EXIT_BAR + 1], C[:, EXIT_BAR]
            if sign > 0:
                win, lose = fh >= (price + target)[:, None], fl <= (price - stop)[:, None]
            else:
                win, lose = fl <= (price - target)[:, None], fh >= (price + stop)[:, None]
            n = fh.shape[1]
            first_win = np.where(win.any(axis=1), win.argmax(axis=1), n)
            first_lose = np.where(lose.any(axis=1), lose.argmax(axis=1), n)
            drift = sign * (exit_close - price) / stop
            outcome = np.where(first_lose <= first_win, np.where(first_lose < n, -1.0, drift),
                               TARGET_ATR / STOP_ATR)
            r[f"{side}_r"] = np.clip(outcome, -1.0, TARGET_ATR / STOP_ATR)
            r[f"{side}_win"] = (first_win < first_lose).astype(int)
        r["stop_pct"] = STOP_ATR * d_atr
        rows.append(pd.DataFrame(r))
    out = pd.concat(rows, ignore_index=True)
    feats = ind_at.reindex(pd.MultiIndex.from_arrays([out["day"], out["bar"]]))
    for col in ["ema21", "ema50", "rsi", "di", "adx", "alpha", "ret1", "ret3", "ret6", "ret12", "realized", "vol_ratio"]:
        out[col] = feats[col].to_numpy()
    return out.dropna(subset=["price", "call_r", "put_r", "ret12"])


def add_context(frame: pd.DataFrame, nifty: pd.DataFrame, vix: pd.DataFrame | None, is_index: bool) -> pd.DataFrame:
    """NIFTY and India VIX at the same decision, and the instrument's strength against NIFTY."""
    n = nifty.set_index(["day", "bar"])
    key = pd.MultiIndex.from_arrays([frame["day"], frame["bar"]])
    ctx = n.reindex(key)
    frame = frame.copy()
    frame["n_ret_open"], frame["n_ret6"] = ctx["ret_open"].to_numpy(), ctx["ret6"].to_numpy()
    frame["n_ema21"], frame["n_alpha"] = ctx["ema21"].to_numpy(), ctx["alpha"].to_numpy()
    frame["rel_open"] = frame["ret_open"] - frame["n_ret_open"]
    frame["rel6"] = frame["ret6"] - frame["n_ret6"]
    if vix is not None:
        v = vix.set_index(["day", "bar"]).reindex(key)
        frame["vix"] = v["price"].to_numpy()
        frame["vix_chg"] = ((1 + v["gap"]) * (1 + v["ret_open"])).to_numpy() - 1      # VIX vs yesterday's close
    else:
        frame["vix"] = frame["vix_chg"] = np.nan
    frame["is_index"] = int(is_index)
    if is_index:
        from indicator.linear_gann import gann_zone
        def dist(p: float) -> float:
            z = gann_zone(p, 1)
            levels = [x for x in (z["support"], z["resistance"]) if x is not None]
            return min((p - x for x in levels), key=abs) / p if levels else np.nan
        frame["gann"] = frame["price"].map(dist)
    else:
        frame["gann"] = np.nan
    return frame
