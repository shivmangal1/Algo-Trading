"""Live price vs daily EMA 50 for a list of NSE stocks, with the ALPHA green buy check (today's candle from Zerodha)."""
import json
import os
import sys
from datetime import date

os.environ.setdefault("SHIV_DISABLE_BACKGROUND_TASKS", "1")
sys.path.insert(0, ".")
sys.stdout.reconfigure(encoding="utf-8")
from indicator.alpha import Candle
from strategies.alpha import backtest as bt
from strategies.alpha import paper_bot as pb

SYMBOLS = """DATAPATTNS BHARATFORG FORCEMOT GODREJPROP ATHERENERG SRF KALYANKJIL TITAN APARINDS JINDALSTEL PGEL BIOCON
CHOLAFIN HEROMOTOCO MAHABANK BAJAJFINSV INFY HCLTECH DIXON ZYDUSLIFE SOLARINDS ASIANPAINT PHOENIXLTD PRESTIGE
OBEROIRLTY NYKAA DLF INDIGO GRASIM LTM EICHERMOT PIDILITIND ULTRACEMCO IOC HINDUNILVR RADICO MARUTI TATACONSUM
PAYTM M&M HAL CIPLA SUNPHARMA UNOMINDA COFORGE DELHIVERY 360ONE WIPRO PERSISTENT TCS NAVINFLUOR""".split()

cash = {m["symbol"] for m in json.load(open(pb.ROOT_DIR / "cache" / "cash_scanner.json", encoding="utf-8"))["matches"]}
kite = pb.connect(wait_until_close=False)
quotes = kite.quotes([pb.NIFTY_KEY] + [f"NSE:{s}" for s in SYMBOLS])
day = pb.session_day(quotes)


def with_previous(history, quote):
    """Yahoo may lack the previous session (7 Dec): add it from Zerodha's previous close (EMA/RSI use closes only)."""
    prev_close = float((quote.get("ohlc") or {}).get("close") or 0)
    done = [c for c in history if c.timestamp.date() < day]
    if done and prev_close and (day - done[-1].timestamp.date()).days > 1 and day.weekday() != 0:
        stamp = done[-1].timestamp.replace(year=day.year, month=day.month, day=day.day - 1)
        if stamp.weekday() < 5 and stamp.date() > done[-1].timestamp.date():
            done.append(Candle(stamp, prev_close, prev_close, prev_close, prev_close, 0.0))
            return done, True
    return done, False


bench_hist, _ = with_previous(bt.download(bt.BENCHMARK, refresh=True), quotes[pb.NIFTY_KEY])
bench = pb.with_today(bench_hist, pb.today_candle(quotes[pb.NIFTY_KEY], day), day)
out = []
for s in SYMBOLS:
    q = quotes.get(f"NSE:{s}")
    if not q:
        out.append({"symbol": s, "error": "no Zerodha quote"})
        continue
    try:
        hist, patched = with_previous(bt.download(s, refresh=True), q)
    except (SystemExit, Exception) as exc:
        out.append({"symbol": s, "error": f"no Yahoo history ({exc})"[:60]})
        continue
    rows = bt.analyse(pb.with_today(hist, pb.today_candle(q, day), day), bench)
    r = rows[-1]
    red = [x for x in bt.alpha_red(r) if x != "VWAP"]
    fails = red + ([] if r["rsi"] and r["rsi"] > 60 else [f"RSI {r['rsi']:.0f}≤60"]) + ([] if r["close"] > r["ema50"] else ["below EMA50"])
    out.append({"symbol": s, "close": r["close"], "ema50": r["ema50"], "diff": r["close"] - r["ema50"],
                "pct": (r["close"] / r["ema50"] - 1) * 100, "rsi": r["rsi"], "buy": bt.buy_signal(r),
                "fails": fails, "in_cash_list": s in cash, "patched": patched})

ok = sorted((o for o in out if "error" not in o), key=lambda o: -o["pct"])
print(f"Session {day}; {len(ok)} stocks priced; {sum(o['buy'] for o in ok)} meet ALPHA green BUY now; "
      f"{sum(o['in_cash_list'] for o in ok)} are in the bots' Cash scanner list; "
      f"{sum(o['patched'] for o in ok)} had 7 Dec added from Zerodha's previous close\n")
print("| # | Stock | Current price | 50 EMA | Difference ₹ | Difference % | RSI | ALPHA green BUY? | What fails | In bot list |")
print("|---|---|---:|---:|---:|---:|---:|---|---|---|")
for i, o in enumerate(ok, 1):
    print(f"| {i} | {o['symbol']} | {o['close']:,.2f} | {o['ema50']:,.2f} | {o['diff']:+,.2f} | {o['pct']:+.2f}% | {o['rsi']:.1f} | "
          f"{'✅ BUY' if o['buy'] else '❌'} | {', '.join(o['fails']) or '—'} | {'yes' if o['in_cash_list'] else 'no'} |")
for o in out:
    if "error" in o:
        print(f"\n{o['symbol']}: {o['error']}")
