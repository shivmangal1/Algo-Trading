# Future Rollover Strategy (NIFTY)

Status: **rules version 3** (6 Dec 2026). Coded in `paper_bot.py` (paper trading) and `backtest.py`.

What changed from version 2:
- Options: **sell 4 lots** of call and put (was 2). Buy stays at 1 lot of each.
- New exit on the sold options: **2 of the 4 lots** close at a **35% stop-loss** or a **45% target**.
- **New premium ranges:** sell ₹180–190 (was 180–200), buy ₹160–170 (was 150–160).
- **No stop-loss on the futures** and **no stop-loss on the bought call and put.** The futures stop at the breakeven and its re-entry are removed.
- The **₹100 adjustment is removed.**

Items marked **[ASSUMED]** are my guesses; please check them.

---

## 1. Basics

| Item | Value |
|---|---|
| Underlying | NIFTY 50 |
| Lot size | 65 |
| Product | NRML (positions carried overnight) |
| Mode | Paper first, then Live |

The strategy has three parts:

1. **Futures calendar spread.** Rolled every month on expiry day. No stop-loss.
2. **Weekly options.** Sell 4 lots of the next weekly expiry (₹180–190) and buy 1 lot of the expiry after that. Rolled every Monday.
3. **Exit on the sold options.** 2 of the 4 sold lots on each side close at a 35% stop-loss or a 45% target.

---

## 2. Futures calendar spread (monthly rollover)

**Rule 2.1. Entry**
- BUY 1 lot of the current-month NIFTY future (example: 29 DEC 2026).
- SELL 1 lot of the next-month NIFTY future (example: 25 JAN 2027).
- Enter every month. There is no minimum gap condition.

**Rule 2.2. Rollover on expiry day**
- On the current-month expiry day at **3:00 PM** **[ASSUMED]**, close both legs and open the next pair: BUY Jan, SELL Feb.

**Rule 2.3. No stop-loss**
- The futures have **no stop-loss**. Both legs are held until the monthly roll.

**Rule 2.4. Profit**
- Profit = the gap at entry − the gap at exit. The usual gain is about **40–50 points (₹2,600–3,250) a month**.

---

## 3. Weekly options

**Rule 3.1. Which expiries**
- Skip the expiry of the current week.
- **SELL** the next weekly expiry. **BUY** the weekly expiry after it.

| Current week's expiry (skipped) | SELL expiry (4 lots) | BUY expiry (1 lot) |
|---|---|---|
| 8 Dec | 15 Dec | 22 Dec |
| 15 Dec | 22 Dec | 29 Dec |
| 22 Dec | 29 Dec | 5 Jan |
| 29 Dec | 5 Jan | 12 Jan |

**Rule 3.2. Entry day**
- Monday at **9:30 AM** **[ASSUMED]**. If Monday is a holiday, the next trading day.

**Rule 3.3. SELL: 4 lots CE + 4 lots PE (the SELL expiry)**
- Call and put: the out-of-the-money strike whose LTP is between **₹180 and ₹190** (closest to ₹185; if none is in the band, the closest to it).

**Rule 3.4. BUY: 1 lot CE + 1 lot PE (the BUY expiry)**
- Call and put: the out-of-the-money strike whose LTP is between **₹160 and ₹170** (closest to ₹165; if none is in the band, the closest to it).
- **No stop-loss** on the bought options.

**Rule 3.5. Example premium**
- Sell: 4 × (185 + 185) = 1,480 points.
- Buy: 1 × (165 + 165) = 330 points.
- Net credit ≈ 1,150 points × 65 = **≈ ₹74,750**.
- Margin for the full position is about **₹7 lakh** (7 Dec 2026 entry: ₹7.03 lakh).

**Rule 3.6. Weekly roll (every Monday)**
- Close **all** last week's option legs (sold and bought) and open the new week (Rule 3.1).

---

## 4. Exit on the sold options (stop-loss and target)

Each side (call and put) is handled on its own.

**Rule 4.1. Levels** (set from the price the option was sold at)
- **Stop-loss:** the sold option rises **35%**. Sold at ₹185 → SL at **₹249.75**.
- **Target:** the sold option falls **45%**. Sold at ₹185 → target at **₹101.75**.

**Rule 4.2. What is closed**
- When the stop-loss **or** the target is hit, buy back **2 of the 4 sold lots** on that side.
- The other **2 sold lots have no stop-loss or target**. They are held until the Monday roll.
- Each side exits at most **once a week**. After the exit, nothing new is sold on that side until the Monday roll.

**Rule 4.3. Example: NIFTY falls**
- The put rises to ₹249.75: stop-loss, 2 put lots bought back (loss ≈ 64.75 × 130 = **₹8,420**).
- The call falls to ₹101.75: target, 2 call lots bought back (profit ≈ 83.25 × 130 = **₹10,820**).

| Position after both exits | Lots |
|---|---|
| Long near-month future + short next-month future | 1 + 1 |
| Sold call | 2 |
| Sold put | 2 |
| Bought call | 1 |
| Bought put | 1 |

---

## 5. Calendar for December 2026 (example)

| Date | Day | Action |
|---|---|---|
| 7 Dec | Mon | Futures: BUY Dec fut, SELL Jan fut. Options: SELL 4× 15 Dec CE/PE (₹180–190), BUY 1× 22 Dec CE/PE (₹160–170). |
| 7–11 Dec | | Watch the 35% stop-loss and 45% target on 2 lots of each sold side. |
| 14 Dec | Mon | Weekly roll: close all last week's options. SELL 4× 22 Dec, BUY 1× 29 Dec. |
| 21 Dec | Mon | Weekly roll: SELL 4× 29 Dec, BUY 1× 5 Jan. |
| 28 Dec | Mon | Weekly roll: SELL 4× 5 Jan, BUY 1× 12 Jan. |
| 29 Dec | Tue | **Futures roll on expiry:** close Dec long + Jan short, then BUY Jan + SELL Feb. |

---

## 6. Risks

1. **The last 2 sold lots have no stop.** After the stop-loss closes 2 lots, 2 sold lots stay open until Monday. Only the 1 bought lot of the following week protects them.
2. **No futures stop.** The futures calendar no longer limits the option loss in a big move.
3. **Gap opening.** The option can open beyond the stop-loss, so it fills worse.
4. **Volatility spike.** Sold options gain value even if NIFTY doesn't move much, which can hit the stop-loss.
5. **Margin.** 4 sold lots per side need more margin than version 2.

---

## 7. Backtest (Dec 2025 – Dec 2026, end-of-day option prices)

`python backend/strategies/future_rollover/backtest.py` (stop-loss and target checked on the daily close):

| Result | Value |
|---|---|
| Weeks | 53 (34 winning, 19 losing) |
| Total P&L after costs | ₹63,573 (₹80,054 with the old 180–200 / 150–160 ranges) |
| Costs (charges + slippage) | ₹1,06,248 |
| Best / worst week | +₹59,138 / −₹1,07,993 |
| Maximum drawdown | −₹2,39,431 |
| Stop-losses / targets hit | 37 / 61 |
