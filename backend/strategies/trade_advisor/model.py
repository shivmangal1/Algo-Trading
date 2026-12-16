"""Trade Advisor model: builds the data set, trains, and tests walk-forward (never on data it was trained on).

    python backend/strategies/trade_advisor/model.py --build      # features + outcomes for every instrument -> parquet
    python backend/strategies/trade_advisor/model.py --test       # walk-forward test, quarter by quarter
    python backend/strategies/trade_advisor/model.py --train      # final model on all data -> model.pkl

Two classifiers (gradient-boosted trees): P(a CALL bought now reaches its target before its stop) and the same
for a PUT. A trade is advised when the probability is high enough that the expected result, after option costs,
is positive. Results are in R (1 R = the stop distance on the underlying, 0.25 x daily ATR).
"""

from __future__ import annotations

import argparse
import pickle
import sys
from pathlib import Path

import numpy as np
import pandas as pd

BACKEND_DIR = Path(__file__).resolve().parents[2]
ROOT_DIR = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from strategies.trade_advisor import features as F  # noqa: E402
from strategies.trade_advisor.data import DATA_DIR  # noqa: E402

import os
TAG = f"t{F.TARGET_ATR:g}_s{F.STOP_ATR:g}"
OUT_DIR = ROOT_DIR / "data" / "advisor_model"
DATASET = OUT_DIR / f"dataset_{TAG}.pkl"
MODEL = OUT_DIR / "model.pkl"
REGRESS = os.getenv("ADVISOR_REGRESS", "0") == "1"     # predict the trade's R directly instead of target-first
# option spread + charges + time decay as a share of the stop: about 0.09% (NIFTY) / 0.08% (stocks) of the price
COST_R = {"index": 0.35 * 0.25 / F.STOP_ATR, "stock": 0.30 * 0.25 / F.STOP_ATR}
MAX_PER_DAY = 5                           # advised trades a day, all instruments together
PAYOFF = F.TARGET_ATR / F.STOP_ATR         # a target pays 2 R


def build() -> pd.DataFrame:
    nifty = F.instrument_frame(F.load(DATA_DIR / "NIFTY.csv"))
    vix = F.instrument_frame(F.load(DATA_DIR / "INDIAVIX.csv"))
    parts = [F.add_context(nifty, nifty, vix, True).assign(symbol="NIFTY")]
    files = sorted(p for p in DATA_DIR.glob("*.csv") if p.stem not in ("NIFTY", "INDIAVIX"))
    for n, path in enumerate(files, 1):
        try:
            frame = F.instrument_frame(F.load(path))
        except Exception as exc:  # a short or broken history
            print(f"  skip {path.stem}: {exc}")
            continue
        if len(frame) < 19 * 120:                      # under ~6 months of complete days
            continue
        parts.append(F.add_context(frame, nifty, vix, False).assign(symbol=path.stem))
        if n % 25 == 0:
            print(f"  {n}/{len(files)} instruments", flush=True)
    data = pd.concat(parts, ignore_index=True)
    for col in F.FEATURES + ["call_r", "put_r", "price", "stop_pct"]:
        data[col] = data[col].astype("float32")
    data = data.replace([np.inf, -np.inf], np.nan)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    data.to_pickle(DATASET)
    print(f"Data set: {len(data):,} decisions, {data.symbol.nunique()} instruments, "
          f"{data.day.min():%d %b %Y} - {data.day.max():%d %b %Y} -> {DATASET}")
    return data


def classifier():
    from sklearn.ensemble import HistGradientBoostingClassifier
    return HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, max_leaf_nodes=31, min_samples_leaf=500,
                                          l2_regularization=1.0, early_stopping=False, random_state=1)


def fit(train: pd.DataFrame) -> dict:
    models = {}
    if REGRESS:
        from sklearn.ensemble import HistGradientBoostingRegressor
        for side in ("call", "put"):
            model = HistGradientBoostingRegressor(max_iter=300, learning_rate=0.05, max_leaf_nodes=31,
                                                  min_samples_leaf=1000, l2_regularization=1.0, random_state=1)
            model.fit(train[F.FEATURES], train[f"{side}_r"])
            models[f"{side}_reg"] = model
    for side in ("call", "put"):
        model = classifier()
        model.fit(train[F.FEATURES], train[f"{side}_win"])
        models[side] = model
        models[f"{side}_loss_r"] = float(train.loc[train[f"{side}_win"] == 0, f"{side}_r"].mean())  # stops + 3:15 exits
    return models


def score(models: dict, frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame.copy()
    for side in ("call", "put"):
        frame[f"p_{side}"] = models[side].predict_proba(frame[F.FEATURES])[:, 1]
    cost = np.where(frame["is_index"] > 0, COST_R["index"], COST_R["stock"])
    # expected R of each side: a win pays PAYOFF, otherwise the training data's average of stops and 3:15 exits
    for side in ("call", "put"):
        if REGRESS:
            frame[f"e_{side}"] = models[f"{side}_reg"].predict(frame[F.FEATURES]) - cost
        else:
            frame[f"e_{side}"] = frame[f"p_{side}"] * PAYOFF + (1 - frame[f"p_{side}"]) * models[f"{side}_loss_r"] - cost
    return frame


def pick(scored: pd.DataFrame, min_edge: float, max_per_day: int = MAX_PER_DAY, index_only: bool = False) -> pd.DataFrame:
    """The advice rule: at each decision, the side with the higher expected R if above `min_edge`; one trade per
    instrument a day (its first), at most `max_per_day` a day, the best expected R first at the same time."""
    s = scored if not index_only else scored[scored["is_index"] > 0]
    side = np.where(s["e_call"] >= s["e_put"], "call", "put")
    edge = np.maximum(s["e_call"], s["e_put"])
    cand = s.assign(side=side, edge=edge)
    cand = cand[cand["edge"] > min_edge].sort_values(["day", "bar", "edge"], ascending=[True, True, False])
    cand = cand.drop_duplicates(["day", "symbol"])
    cand = cand.groupby("day", group_keys=False).head(max_per_day)
    cost = np.where(cand["is_index"] > 0, COST_R["index"], COST_R["stock"])
    cand["r"] = np.where(cand["side"] == "call", cand["call_r"], cand["put_r"]) - cost
    return cand


def walk_forward(data: pd.DataFrame, start: str = "2025-01-01", gap_days: int = 2) -> pd.DataFrame:
    """Retrain every quarter on everything before it, then predict that quarter."""
    quarters = pd.period_range(start, data.day.max(), freq="Q")
    out = []
    for q in quarters:
        lo, hi = q.start_time, q.end_time
        train = data[data.day < lo - pd.Timedelta(days=gap_days)]
        test = data[(data.day >= lo) & (data.day <= hi)]
        if test.empty:
            continue
        models = fit(train)
        out.append(score(models, test))
        print(f"  {q}: trained on {len(train):,}, tested {len(test):,}", flush=True)
    return pd.concat(out, ignore_index=True)


def report(scored: pd.DataFrame) -> None:
    from sklearn.metrics import roc_auc_score
    print("\nHow well it ranks (AUC: 0.50 = no skill):")
    for side in ("call", "put"):
        for name, part in (("NIFTY", scored[scored.is_index > 0]), ("stocks", scored[scored.is_index == 0])):
            if part[f"{side}_win"].nunique() > 1:
                print(f"  {side:4} {name:6}  AUC {roc_auc_score(part[f'{side}_win'], part[f'p_{side}']):.3f}   "
                      f"base win rate {part[f'{side}_win'].mean():.1%}")
    print("\nBy confidence band (all decisions, before costs):")
    for side in ("call", "put"):
        bands = pd.qcut(scored[f"p_{side}"], 10, labels=False, duplicates="drop")
        g = scored.groupby(bands).agg(p=(f"p_{side}", "mean"), win=(f"{side}_win", "mean"), r=(f"{side}_r", "mean"))
        print(f"  {side}: " + "  ".join(f"[{i}] p {row.p:.2f} won {row.win:.2f} R {row.r:+.2f}" for i, row in g.tail(4).iterrows()))
    print(f"\nThe advice rule (target {F.TARGET_ATR} / stop {F.STOP_ATR} ATR, "
          f"{'regression' if REGRESS else 'classifier'}, after costs {COST_R['index']:.2f}/{COST_R['stock']:.2f} R):")
    for index_only in (False, True):
        for edge in (0.0, 0.05, 0.1, 0.2, 0.3):
            t = pick(scored, edge, index_only=index_only)
            if t.empty:
                continue
            months = t.groupby(t.day.dt.to_period("M"))["r"].sum()
            print(f"  {'NIFTY only' if index_only else 'all      '}  edge > {edge:.1f}: {len(t):5} trades, "
                  f"win {(t.r > 0).mean():.0%}, avg {t.r.mean():+.3f} R, total {t.r.sum():+8.1f} R, "
                  f"months up {(months > 0).sum()}/{len(months)}")
    print(f"\n  (for reference, ALL decisions, calls {scored.call_r.mean():+.3f} R and puts {scored.put_r.mean():+.3f} R "
          f"before costs)")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--train", action="store_true")
    args = parser.parse_args()
    data = build() if args.build else pd.read_pickle(DATASET)
    if args.test:
        scored = walk_forward(data)
        scored.to_pickle(OUT_DIR / f"walk_forward_{TAG}{'_reg' if REGRESS else ''}.pkl")
        report(scored)
    if args.train:
        models = fit(data)
        with MODEL.open("wb") as handle:
            pickle.dump({"models": models, "features": F.FEATURES, "trained_to": str(data.day.max().date())}, handle)
        print(f"Model saved: {MODEL}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
