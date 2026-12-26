# ALPHA + EMA50 swing system

Long-only swing trading on **daily candles** for NSE stocks. It uses the **ALPHA** indicator to time entries
and the **50-day EMA** to time exits and re-entries.

| In this folder | What it is |
|---|---|
| `README.md` | The rules (this file) |
| `backtest.py` | Runs the backtests, writes the reports and checks any date's conditions |
| `results/summary.md` | **All stocks tested so far in one table**, with the current position in each |
| `results/<STOCK>.md` | One report per stock: status, every version's results, every trade, every EMA50 crossover |
| `data/` | Cached daily prices (Yahoo Finance; not in git; re-downloaded automatically) |
| `entry_study.py` | Compares buy conditions on the NIFTY 50 stocks → `results/entry_study_nifty50.md` |
| `paper_bot.py` | **The "ALPHA green" paper-trading bot** (virtual money, live Zerodha prices, no real orders) |
| `lab.py` | **Strategy lab** behind the dashboard's Backtest → Equity tab: any mix of entry conditions (ALPHA, EMAs, RSI, ADX, RS, 52-week high, volume) and exits, on one stock or a list |
| `swing_advisory.py` | The dashboard's Advisory page, **Daily and Weekly tabs**. Daily: the ALPHA green buy rule on every F&O stock (calls) and the Cash scanner list (shares), and its untested mirror (F&O puts). Weekly: two lists, the ALPHA green buy rule on weekly candles (shares; "ALPHA green weekly" of `portfolio_compare.py`) and Cash scanner stocks whose weekly close is 0–8% above EMA 50 |
| `portfolio_backtest.py` | The bot's exact rules on every F&O stock, ₹10 lakh / 10 slots → `results/portfolio_fno.md` |

The ALPHA indicator itself is `backend/indicator/alpha.py`, a port of the TradingView Pine Script that
gives the same table and colours.

---

## Official strategy: "ALPHA green" (chosen 8 Dec 2026)

The rule set below in sections 1–3 was the starting point. After the NIFTY 50 entry study
(`results/entry_study_nifty50.md`) the official rules are:

| | Rule |
|---|---|
| **BUY** (every entry, re-entries too) | Every ALPHA box green except **RS 123 and VWAP** (EMA200 too while a new listing has none) **and RSI > 60**, close above EMA50 |
| **SELL** | A daily close **more than 1% below EMA50** |
| Code | `backtest.buy_signal()` / `backtest.exit_signal()`; version `green` in every stock report |

**Paper bot** (`paper_bot.py`): equity only. The stocks it checks are the latest **Cash scanner** result of the
dashboard (`cache/cash_scanner.json`, run from the Scanner page; the bot warns when it is over 5 days old),
plus the stocks it holds. ₹10 lakh in 10 slots of ₹1 lakh. Every trading
day at 3:20 pm it uses the 3:20 price as the close: sells first, then fills free slots with the qualifying
stocks with the highest RS 65. Delivery charges included. Files in `paper_trading/alpha_green/`; shown on
the dashboard's Paper bots page.

    python backend/strategies/alpha/paper_bot.py --scan     # what it would do now (changes nothing)
    python backend/strategies/alpha/paper_bot.py --report   # the paper account
    python backend/strategies/alpha/paper_bot.py            # run today's session (scheduled 9:00 weekdays)

Yahoo publishes candles late (sometimes a day or more), so the bot saves each session's candle from Zerodha
quotes (`candles.csv`) and fills the days Yahoo lacks.

**Portfolio backtest, Jan 2022 – Dec 2026** (`results/portfolio_fno.md`): +149.5% (₹14.95 lakh) after charges
vs NIFTY +45.8%; max drawdown −24.5%; 242 trades, 40% winners, profit factor 2.29. The last 1 year
made only +12.6%. Today's F&O list is used, so stocks that left F&O are missing (flatters the result).
The bot's real list (the Cash scanner) changes every day and has no history, so it cannot be backtested
fairly: backtesting today's scanner stocks would only test stocks already known to be strong.

---

## 1. Entry: ALPHA turns all green (RS 123 ignored)

Buy at the close when **all 11 of these ALPHA boxes are green on the same day**:

| # | Box | Green when |
|---|---|---|
| 1 | MACD Hist | MACD histogram ≥ 0 |
| 2 | RSI (14) | RSI > 50 |
| 3 | ADX (14) | DI+ > DI− (the "Buy+" label; the ADX **value** does not matter) |
| 4 | RS 65 | Stock beat NIFTY over the last 65 days (> 0%) |
| 5 | RS 21 | Stock beat NIFTY over the last 21 days (> 0%) |
| 6 | EMA9 | Close ≥ EMA9 |
| 7 | EMA21 | Close ≥ EMA21 |
| 8 | EMA50 | Close ≥ EMA50 |
| 9 | EMA100 | Close ≥ EMA100 |
| 10 | EMA200 | Close ≥ EMA200 |
| 11 | VWAP | Today's typical price ≥ yesterday's (on a daily chart) |

**Ignore RS 123.** It is slow to turn green. On Force Motors (Nov 2026) waiting for it cost about ₹3,000
a share (₹18,148 → ₹21,137).

**New listings (under about 200 trading days of history):** EMA200 does not exist yet, so ignore that box
as well. Otherwise ALPHA can never turn green. Ather Energy is an example: it listed in May 2025.

**Do not wait for ADX above 25.** In every stock tested, ADX > 25 was the last condition to qualify. It
arrived 5–12 trading days late and cost 7–20% of the move:

| Stock / move | ALPHA entry | Entry if waiting for ADX > 25 | Cost of waiting |
|---|---|---|---|
| Force Motors, Nov 2026 | ₹18,148 (4 Nov) | ₹19,600 (13 Nov) | 8.0% |
| HCLTECH, Oct 2026 | ₹1,326 (13 Oct) | ₹1,422 (22 Oct) | 7.2% |
| Eternal, Jun 2026 | ₹264.30 (19 Jun) | ₹289.40 (7 Jul) | 9.5% |
| Eternal, Oct 2026 | ₹337.85 (29 Oct) | ₹371.10 (16 Nov) | 9.8% |
| Ather, Mar 2026 | ₹723.75 (17 Mar) | ₹866.10 (16 Apr) | 19.7% |
| ICICI Bank, Oct 2026 | ₹1,389.40 (15 Oct) | ₹1,424.10 (4 Nov) | 2.5% |

### Optional checklist (the original 8 rules)

Use this as a second opinion, not as the entry trigger:
RS 21 > 0, RS 51 > 0, close above EMA10, EMA20 and EMA50, MACD line > 0, ADX > 25, RSI > 60.

It is stricter, so it usually enters later. On young stocks (Ather in 2025) it can enter earlier,
because it does not need EMA100 or EMA200.

---

## 2. Exit: a daily close below EMA50

Sell when the stock **closes below its 50-day EMA**. An intraday dip below EMA50 does not count; only the
close does.

- This keeps losses small. The worst single trade across all stocks tested is about **−9%**, and most
  losing trades are **−1% to −5%**.
- The trade-off: in a strong trend EMA50 sits far below the price, so the exit gives back about **8–10%
  from the top**. Example: TVS Motor peaked at ₹4,475 (10 Aug 2026), and the exit came at ₹4,050 (15 Sep).

---

## 3. Re-entry: a daily close back above EMA50

After an exit, buy again when the stock **closes back above EMA50**. You don't need to wait for ALPHA to
turn fully green again.

- This is how the system caught big moves after shake-outs:
  - ICICI Bank: 10 Jun 2026 at ₹1,293.30 → sold 8 Sep at ₹1,399.40 (+8.2%).
  - Paytm: 25 Jun 2026 at ₹1,124.80 → ₹1,616 (+43.7%).
  - Ather: 10 Mar 2026 at ₹695.75 → ₹1,455 (+109%).
- **Weakness: sideways markets.** When the price moves back and forth around EMA50, this gives a run of
  small losses. Examples: Paytm April–June 2026 (7 losses in a row), Force Motors March–October 2026
  (13 losses), and ICICI Bank January–May 2026 (6 losses).

### Filters tested for sideways markets (none won on every stock)

| Version | What changes | Where it helped |
|---|---|---|
| B | Re-enter only when ALPHA is fully green again | Eternal, Force Motors |
| E | Re-enter only after **2 closes** above EMA50 | Paytm |
| **F** | Exit only on a close **more than 1% below** EMA50 | **ICICI Bank (+79% vs +57%, half the trades), Eternal, TVS Motor, Paytm** |
| G | E and F together | Paytm; fewest trades |

The simple rule is the default. **F (the 1% exit buffer) is the most promising change**, especially for
slow-moving large caps like banks. It has not been tested broadly enough yet to replace the default.

---

## 4. Results so far

See **[results/summary.md](results/summary.md)** for the full, current table. As of 4 Dec 2026:

| Stock | Period | This system | Buy and hold | Worst trade |
|---|---|---|---|---|
| Eternal | 2022 – | **+414%** | +163% | −4.0% |
| HCLTECH | 2022 – | **+62.6%** | +8.5% | −8.0% |
| Force Motors | 2022 – | +715% | +1,716% | −8.5% |
| TVS Motor | 2022 – | +309% | +595% | −5.1% |
| ICICI Bank | 2022 – | +57.3% | +117.5% | −3.8% |
| Paytm | 2025 – | +39.4% | +76.7% | −7.2% |
| Ather Energy | May 2025 – | +163% | +544% | −4.2% |

What the results show:

1. **It is a risk-control system.** Losses stay small, and it keeps you out of big falls. That is why it
   beat buy and hold on HCLTECH and Eternal.
2. **In long bull runs it makes about half of buy and hold.** Each exit and re-entry gives up part of the
   move.
3. **Win rate is low (20–40%).** A few large winners pay for many small losers. The system only works if
   every signal is taken and every exit is respected.
4. These stocks were picked after seeing their charts. A test across all F&O stocks, with costs, is still
   needed before trusting the numbers.

---

## 5. Daily routine

1. **Not holding:**
   - If all 11 ALPHA boxes are green (RS 123 ignored) → **buy at the close**.
   - If you exited this stock earlier and it closes back above EMA50 → **buy again**.
2. **Holding:** if the stock closes below EMA50 → **sell**. Otherwise hold. ALPHA boxes turning red while
   the price is still above EMA50 is a warning, not an exit.
3. Watch for sideways trading around EMA50. Three or more exits in a few weeks means the stock is not
   trending. Consider waiting for ALPHA to turn fully green again before re-entering.

---

## 6. Running the backtests

From the project root:

```
python backend/strategies/alpha/backtest.py                       # re-run every stock tested so far
python backend/strategies/alpha/backtest.py SBIN TATAMOTORS       # test new stocks (from 2022)
python backend/strategies/alpha/backtest.py PAYTM --from 2025     # choose the start year
python backend/strategies/alpha/backtest.py HCLTECH --date 2026-10-13 --date 2026-07-20
                                                                  # every condition on those dates, ✅ / ❌
python backend/strategies/alpha/backtest.py --refresh             # download fresh prices first
```

New stocks are added to `results/summary.md` automatically and re-run with the rest from then on. Prices
come from Yahoo Finance because the Zerodha app has no historical-data access. Values can differ slightly
from TradingView (for example around special sessions), so treat a box that is within a few tenths of a
percent of its threshold as uncertain.
