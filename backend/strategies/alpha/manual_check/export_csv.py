"""Export, for manual checking: (1) ALPHA green paper positions with the sizing math, (2) price vs EMA 50 table."""
import csv
import json
import math
import os
import runpy
import sys

os.environ.setdefault("SHIV_DISABLE_BACKGROUND_TASKS", "1")
sys.path.insert(0, ".")
from strategies.alpha import paper_bot as pb
from indian_time import now_ist

stamp = now_ist()
out = pb.ROOT_DIR / "exports" / f"{stamp:%Y-%m-%d}"
out.mkdir(parents=True, exist_ok=True)
factor = 1 + pb.STT + pb.STAMP_DUTY + pb.EXCHANGE_AND_GST

# 1. positions ------------------------------------------------------------------------------------
state = json.loads((pb.OUT_DIR / "state.json").read_text(encoding="utf-8"))
trades = {}
if (pb.OUT_DIR / "trades.csv").exists():
    with (pb.OUT_DIR / "trades.csv").open(encoding="utf-8") as handle:
        for index, row in enumerate(csv.DictReader(handle), 1):
            if row["action"] == "BUY":
                trades[row["symbol"]] = (index, row)
rows = []
for leg in state["legs"]:
    tid, buy = trades.get(leg["symbol"], ("", {}))
    entry, qty, last, exit_level = leg["entry"], leg["qty"], leg["last"], leg["exit_level"]
    raw = pb.SLOT_SIZE / (entry * factor)
    rows.append({
        "T.Id": tid, "Symbol": leg["symbol"], "Bought at (IST)": leg["opened"].replace("T", " ")[:19],
        "Buy price (best ask)": entry, "Slot budget": round(pb.SLOT_SIZE, 2),
        "Price x charges factor": round(entry * factor, 4), "Budget / (price x factor)": round(raw, 4),
        "Qty (rounded down)": qty, "Qty check": "OK" if math.floor(raw) == qty else "differs (cash was short?)",
        "Invested (qty x price)": round(entry * qty, 2), "Unused in slot": round(pb.SLOT_SIZE - entry * qty * factor, 2),
        "Buy charges": buy.get("charges", ""), "LTP": last, "P&L": round((last - entry) * qty, 2),
        "ROI %": round((last / entry - 1) * 100, 2), "EMA 50 (at buy)": round(leg.get("ema50") or 0, 2),
        "Exit level (EMA50 x 0.99)": exit_level, "Distance to exit %": round((exit_level / entry - 1) * 100, 2),
        "Loss if exit at level": round((exit_level - entry) * qty, 2), "Reason": buy.get("reason", ""),
        "Prices as of (IST)": state.get("saved_at", "").replace("T", " ")[:19],
    })
positions = out / f"alpha_green_positions_{stamp:%Y-%m-%d_%H%M}.csv"
with positions.open("w", newline="", encoding="utf-8-sig") as handle:      # utf-8-sig: opens cleanly in Excel
    writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
print(positions)

# 2. price vs EMA 50 (reuses the table script's calculation) --------------------------------------
table = runpy.run_path(os.path.join(os.path.dirname(__file__), "ema_table.py"), run_name="ema")
ema_rows = [{
    "No.": i, "Stock": o["symbol"], "Current price": round(o["close"], 2), "50 EMA": round(o["ema50"], 2),
    "Difference Rs": round(o["diff"], 2), "Difference %": round(o["pct"], 2), "RSI 14": round(o["rsi"], 1),
    "ALPHA green BUY": "YES" if o["buy"] else "NO", "What fails": ", ".join(o["fails"]),
    "In bot stock list": "yes" if o["in_cash_list"] else "no",
    "7 Dec close added from Zerodha": "yes" if o["patched"] else "no", "Prices as of (IST)": f"{stamp:%Y-%m-%d %H:%M}",
} for i, o in enumerate(table["ok"], 1)]
ema = out / f"fno_price_vs_ema50_{stamp:%Y-%m-%d_%H%M}.csv"
with ema.open("w", newline="", encoding="utf-8-sig") as handle:
    writer = csv.DictWriter(handle, fieldnames=list(ema_rows[0]))
    writer.writeheader()
    writer.writerows(ema_rows)
print(ema)

