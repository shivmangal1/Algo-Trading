# Trishul (NIFTY) Strategy

Status: **rules version 5.** The future re-entry rule is dropped. All questions are answered. Nothing is coded yet.

Items marked **[ASSUMED]** are my reading of your notes. Items marked **[OPEN]** need your answer.

---

## 1. Basics

| Item | Value |
|---|---|
| Strategy name | Trishul (NIFTY) |
| Script | NIFTY |
| Cycle | **15th of one month → 15th of the next month** (e.g. 15 Nov → 15 Dec, 15 Dec → 15 Jan) |
| Contracts used | **Monthly** expiry only (futures and options): the monthly expiry that falls **after** the cycle ends |
| Rollover day | The **15th**: close the old cycle's position and open the new one |
| Entry time | **9:30 AM** |
| Quantity | 1 lot (65) per leg |
| Product | NRML (carried overnight) |

**Rule 1.1. Which expiry each cycle uses**

| Cycle | Monthly expiry used | Days to expiry at entry |
|---|---|---|
| 15 Nov → 15 Dec 2026 | **29 DEC 2026** | ≈ 44 |
| 15 Dec 2026 → 15 Jan 2027 | **25 JAN 2027** | ≈ 41 |
| 15 Jan → 15 Feb 2027 | **23 FEB 2027** | ≈ 39 |

- The position is closed on the 15th, about 2 weeks **before** its expiry, so it never runs into expiry.
- This matches screenshot 1: the 15 Nov → 15 Dec cycle uses the **29 DEC 2026** contracts.

**Rule 1.2. Rollover day = the 15th, or the trading day nearest to it**
- Roll on the **15th** at 9:30.
- If the 15th is a weekend or holiday, roll on the **nearest trading day**.
- If the trading day before and the trading day after are equally near, roll on the **day after**. **[ASSUMED]**
- The 15th falls in about the 3rd weekly-expiry week of the month, so it matches your "3rd expiry week" idea. Because the strategy is positional, a day either way doesn't matter much.

| 15th of the month | Day | Rollover day |
|---|---|---|
| 15 Nov 2026 | Sunday | **Mon 16 Nov** (1 day after, nearer than Fri 13) |
| 15 Dec 2026 | Tuesday | **Tue 15 Dec** |
| 15 Jan 2027 | Friday | **Fri 15 Jan** |
| 15 Feb 2027 | Monday | **Mon 15 Feb** |
| 15 May 2027 | Saturday | **Fri 14 May** (1 day before, nearer than Mon 17) |

---

## 2. Entry condition (checked once, at 9:30 on the rollover day)

| Condition | Trade |
|---|---|
| NIFTY is **above** its **daily** 50 EMA | **LONG** basket (Rule 3) |
| NIFTY is **below** its **daily** 50 EMA | **SHORT** basket (Rule 4) |

- **EMA:** 50-period EMA on **daily** NIFTY 50 spot candles.
- This is a **position check, not a crossover**. At 9:30 on the rollover day, the question is only whether NIFTY is above or below the EMA.
- **[ASSUMED]** The value compared is the NIFTY spot price at 9:30. The EMA uses the completed daily candles plus today's price as the current candle, the same way the existing code calculates it.
- The direction can change from one cycle to the next. Example: LONG in 15 Nov → 15 Dec, then SHORT in 15 Dec → 15 Jan if NIFTY is below the EMA on 15 Dec.
- **Before the stop**, an opposite EMA cross does nothing.
- **After the stop**, the EMA is not used either. The future is not re-entered (Rule 6.3).

---

## 3. LONG basket (NIFTY above the daily 50 EMA)

| # | Leg | Strike rule |
|---|---|---|
| 1 | **BUY** 1 lot NIFTY future (monthly) | - |
| 2 | **SELL** 1 lot ATM CALL (monthly) | Strike nearest the futures price |
| 3 | **BUY** 1 lot OTM CALL (hedge) | Premium nearest **10%** of the sold call premium |
| 4 | **BUY** 1 lot OTM PUT (hedge) | Premium nearest **10%** of the sold call premium |

**Example (screenshot 1).** NIFTY spot 25,698.9, Dec future 25,843.6.

| Leg | Price |
|---|---|
| BUY 29DEC2026 FUTURE | 25,843.6 |
| SELL 29DEC2026 25850 CE | ₹369.6 |
| BUY 29DEC2026 27100 CE | ₹37.7 (10% of 369.6 = 37.0 → nearest is 37.7) |
| BUY 29DEC2026 24400 PE | ₹38.5 (nearest to 37.0 on the put side) |

- **Max profit (future + sold call):** about ₹24,440, if NIFTY is at or above 25,850.
- **Breakeven / stop level:** 25,843.6 − 369.6 = **25,474** (on the future).
- **Margin:** about ₹2.2 lakh.
- Buying a future and selling an ATM call is like **selling an ATM put**. It makes money if NIFTY stays flat or rises, and loses if NIFTY falls. The 10% hedges only protect against very large moves.

---

## 4. SHORT basket (NIFTY below the daily 50 EMA)

| # | Leg | Strike rule |
|---|---|---|
| 1 | **SELL** 1 lot NIFTY future (monthly) | - |
| 2 | **SELL** 1 lot ATM PUT (monthly) | Strike nearest the futures price |
| 3 | **BUY** 1 lot OTM CALL (hedge) | Premium nearest **10%** of the sold put premium |
| 4 | **BUY** 1 lot OTM PUT (hedge) | Premium nearest **10%** of the sold put premium |

This is the mirror of the long basket. It is like **selling an ATM call**: it makes money if NIFTY stays flat or falls.

---

## 5. Stop-loss (one stop only)

**Rule 5.1. Stop level (fixed at entry, measured on the NIFTY future)**

| Position | Stop level |
|---|---|
| LONG | Future entry price − sold CALL premium |
| SHORT | Future entry price + sold PUT premium |

- Example (long): 25,843.6 − 369.6 = **25,474**. The stop is hit when the Dec future falls to 25,474.
- This is the same as the Opstra breakeven of the long basket.

**Rule 5.2. One stop per cycle**
- There is **only this one stop**.
- There is **no profit target**, **no second stop** after the conversion, and **no maximum-loss exit**.
- After the conversion, everything is held until the rollover on the 15th.

---

## 6. When the stop is hit: convert, don't exit

**Rule 6.1. At the same moment:**
1. **Close the future.**
2. **SELL a straddle at the strike nearest the stop price:** SELL 1 CALL + SELL 1 PUT at that strike (same monthly expiry).
   - Example: the stop is hit at **25,474**. NIFTY strikes are 50 points apart, so the nearest strike is **25450** (24 points away; 25500 is 26 points away).
3. **BUY a hedge for each sold straddle leg, at 40% of that leg's premium:**
   - BUY 1 OTM CALL whose premium is nearest **40% of the sold straddle CALL premium**.
   - BUY 1 OTM PUT whose premium is nearest **40% of the sold straddle PUT premium**.
4. **Keep everything else open:** the original sold option and the **original 10% hedges**.

**Rule 6.2. Position after the conversion (8 legs)**

| | After the stop on a LONG | After the stop on a SHORT |
|---|---|---|
| Future | Closed | Closed |
| Sold calls | **2** (original ATM CE + straddle CE) | **1** (straddle CE) |
| Sold puts | **1** (straddle PE) | **2** (original ATM PE + straddle PE) |
| Bought calls | **2** (10% hedge CE + 40% hedge CE) | **2** (10% hedge CE + 40% hedge CE) |
| Bought puts | **2** (10% hedge PE + 40% hedge PE) | **2** (10% hedge PE + 40% hedge PE) |

**Example: the stop on the LONG basket is hit at 25,474 (future)**

Prices are approximate. Screenshot 2 only shows the shape of the straddle; its strikes were at today's price.

| Step | Leg | Price (approx.) |
|---|---|---|
| Close | SELL the 29DEC2026 future (bought at 25,843.6) | 25,474 → loss 369.6 × 65 ≈ **₹24,024** |
| Sell straddle | SELL 29DEC2026 **25450 CE** (24 points in the money) | ≈ ₹381 |
| Sell straddle | SELL 29DEC2026 **25450 PE** | ≈ ₹357 |
| Hedge | BUY 29DEC2026 OTM CE, premium nearest 40% × 381 = **₹152** | ≈ ₹152 |
| Hedge | BUY 29DEC2026 OTM PE, premium nearest 40% × 357 = **₹143** | ≈ ₹143 |
| Kept | Sold 25850 CE (from entry) | has fallen in value |
| Kept | Bought 27100 CE and 24400 PE (10% hedges from entry) | - |

- **Net credit of the conversion:** (381 + 357) − (152 + 143) = **≈ 443 points × 65 ≈ ₹28,800**.
- The original **sold 25850 CE** has lost value because NIFTY dropped about 370 points. That gain offsets part of the futures loss.

---

**Rule 6.3. No future re-entry**
- After the stop, the future is **not** bought or sold again during the cycle, even if NIFTY regains the 50 EMA.
- The converted position (straddle, hedges, original sold option) is held unchanged until the rollover on the 15th.
- *(A re-entry rule was tested and dropped. In the 2026 backtest it added costs and an extra loss in Jan–Feb, and gained almost nothing overall.)*

## 7. Monthly rollover (the only exit)

**Rule 7.1. On the 15th at 9:30**
1. **Close every open leg** of the old cycle:
   - the future (if the stop wasn't hit),
   - every sold option,
   - every hedge,
   - and the straddle legs (if the stop was hit).
2. **Check NIFTY vs the daily 50 EMA** and open the new LONG or SHORT basket on the next monthly expiry (Rule 1.1).
3. Set the new stop (Rule 5.1).

**Rule 7.2. Nothing else closes a position during the cycle**
- No profit target.
- No second stop.
- No exit on an EMA cross, and no future re-entry (Rule 6.3). The EMA is used only on the rollover day.

---

## 8. Cycle calendar (example)

| Date | Action |
|---|---|
| Mon 16 Nov 2026, 9:30 (15th was a Sunday) | NIFTY above the daily 50 EMA → open the LONG basket on the **29 DEC 2026** contracts. Stop at future entry − sold premium (25,474 in the example). |
| 16 Nov – 15 Dec | Watch the stop. If hit: close the future, sell the 25450 straddle, buy the 40% hedges, and keep the other legs. |
| Tue 15 Dec 2026, 9:30 | **Rollover:** close all 29 DEC legs. Check the EMA → open the new basket on the **25 JAN 2027** contracts. |
| Fri 15 Jan 2027, 9:30 | **Rollover:** close all 25 JAN legs → open the new basket on the **23 FEB 2027** contracts. |
| Mon 15 Feb 2027, 9:30 | **Rollover:** close all 23 FEB legs → open the new basket on the **MAR 2027** contracts. |

---

## 9. Comparison with the existing code (copied into `trishul_nifty/logic.py`)

| Item | Existing code | Trishul (your rules) |
|---|---|---|
| Entry trigger | EMA **crossover**, any day, at most one per day | NIFTY **above/below** the **daily** EMA, only on the **15th at 9:30** |
| EMA timeframe | Set in the dashboard (60 minutes now) | **Daily** |
| Expiry | Fixed in settings, or nearest **weekly** | **Monthly**, the one after the cycle ends |
| Stop level | Future entry ∓ sold premium | Same |
| Straddle strike after the stop | Nearest strike to the futures price | Nearest strike to the stop price (same) |
| Hedges after the stop | One pair, up to 20% of the combined straddle premium | **Each leg separately: 40% of that leg's premium** |
| Original 10% hedges after the stop | Kept | Kept (same) |
| Exit | Only the manual Exit button | **Rollover on the 15th** closes everything |
| New entry after a trade | Blocked until you press Exit | Automatic every 15th |
| Future after the stop | Not re-entered | Not re-entered (same) |

---

## 10. Questions

All questions are answered:
- The rollover is on the **15th**, or the nearest trading day (Rule 1.2).
- The straddle strike is the **nearest strike** to the stop price (Rule 6.1).
- No future re-entry after the stop (Rule 6.3).
