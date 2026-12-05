# Future Rollover Strategy (NIFTY)

Status: **draft rules, version 2.** Updated with your answers. Nothing is coded yet.

Items marked **[ASSUMED]** are my guesses. Items marked **[OPEN]** need your answer. Everything else is what you told me.

---

## 1. Basics

| Item | Value |
|---|---|
| Underlying | NIFTY 50 |
| Lot size | 65 |
| Product | NRML (positions carried overnight) |
| Mode | Paper first, then Live |
| Margin needed (example) | about ₹6.7 lakh |

The strategy has three parts:

1. **Futures calendar spread.** Rolled every month on expiry day.
2. **Weekly option calendar.** Sell 2 lots of the next weekly expiry, buy 1 lot of the expiry after that. Rolled every Monday.
3. **Protection.** A stop-loss on one futures leg at the premium breakeven, a ₹100 adjustment on the options, and a maximum-loss exit.

---

## 2. Futures calendar spread (monthly rollover)

**Idea:** the next-month future trades far above the current-month future (for example Jan 26,014.8 vs Dec 25,843.6, a gap of 171 points). Buy the cheaper one and sell the costlier one, and earn as the gap shrinks.

**Rule 2.1. Entry**
- BUY 1 lot of the current-month NIFTY future (example: 29 DEC 2026).
- SELL 1 lot of the next-month NIFTY future (example: 25 JAN 2027).
- Enter every month. There is **no minimum gap** condition.

**Rule 2.2. Rollover on expiry day**
- On the current-month **expiry day**, close both legs and open the next pair: BUY Jan, SELL Feb.
- Example: on Tue 29 Dec, close Dec (long) and Jan (short), then BUY Jan and SELL Feb.
- **[ASSUMED]** The roll is done at 3:00 PM on expiry day.

**Rule 2.3. Profit**
- Profit = the gap at entry − the gap at exit.
- The gap does not fall to zero. On Dec expiry the Jan future still carries about 120 points of carry, so the usual gain is about **40–50 points (₹2,600–3,250) per month**.

---

## 3. Weekly option calendar

**Rule 3.1. Which expiries (rolling weekly calendar)**
- Skip the expiry of the current week.
- **SELL** the next weekly expiry.
- **BUY** the weekly expiry after the one you sell.

| Current week's expiry (skipped) | SELL expiry (2 lots) | BUY expiry (1 lot) |
|---|---|---|
| 8 Dec | 15 Dec | 22 Dec |
| 15 Dec | 22 Dec | 29 Dec |
| 22 Dec | 29 Dec | 5 Jan |
| 29 Dec | 5 Jan | 12 Jan |

This continues every week.

**Rule 3.2. Entry day**
- Monday (example: Mon 7 Dec 2026).
- **[ASSUMED]** Entry time is 9:30 AM, after the opening volatility.
- **[ASSUMED]** If Monday is a market holiday, enter on the next trading day.

**Rule 3.3. SELL: 2 lots CE + 2 lots PE (the SELL expiry)**
- Call: the strike whose LTP is between **₹180 and ₹200**.
- Put: the strike whose LTP is between **₹180 and ₹200**.
- **[ASSUMED]** Use only out-of-the-money strikes (call above spot, put below spot).
- **[ASSUMED]** If several strikes are in the band, take the one closest to ₹190. If none is in the band, take the one closest to the band.

**Rule 3.4. BUY: 1 lot CE + 1 lot PE (the BUY expiry)**
- Call: the strike whose LTP is between **₹150 and ₹160**.
- Put: the strike whose LTP is between **₹150 and ₹160**.
- **[ASSUMED]** Same strike-picking rule as Rule 3.3, aiming at ₹155.

**Rule 3.5. Example credit**
- Sell: 2 × (190 + 190) = 760 points.
- Buy: 1 × (155 + 155) = 310 points.
- Net credit ≈ 450 points × 65 = **≈ ₹29,000**.

**Rule 3.6. Weekly roll (every Monday)**
- On Monday, **close last week's option position** and open the new one (Rule 3.1).
- Example: on Mon 14 Dec, close the 15 Dec sold options (they would otherwise expire on Tuesday) and open SELL 22 Dec + BUY 29 Dec.
- **[ASSUMED]** "Close last week's position" means **all** last week's option legs:
  - the sold 15 Dec options,
  - the ₹100 adjustment options (15 Dec),
  - and the bought 22 Dec options, even though they have one more week to run.
- **[OPEN]** You said you still have doubts about this rule. In particular: keep the old bought 22 Dec options, or close them?

---

## 4. Protection

### 4A. Stop-loss on one futures leg at the premium breakeven (the "secret")

As long as both futures legs are open, they cancel each other and give no protection. Protection comes from closing **one** leg when NIFTY reaches the breakeven of the option position.

**Rule 4A.1. Premium breakeven (recalculated every Monday after the option entry)**
- **[ASSUMED]** Formula:
  - Net credit (points) = 2 × (sold CE + sold PE) − 1 × (bought CE + bought PE)
  - Lower breakeven = sold put strike − net credit
  - Upper breakeven = sold call strike + net credit
- Example: sold 25650 PE / 25950 CE, net credit 450 points.
  - Lower breakeven = 25,650 − 450 = **25,200**
  - Upper breakeven = 25,950 + 450 = **26,400**
  - Opstra shows 25,193 / 26,419 for your screenshot position, which is close.

**Rule 4A.2. Stop-loss on the futures price**
- The stop-loss is placed **on the future**, not on spot. The spot breakeven is converted to a futures price by adding that future's premium over spot at the time the stop is set.
- **Market falls:** SL-SELL on the **long Dec future**.
  - Trigger = lower breakeven + (Dec future − spot).
  - Example: 25,200 + 145 = **25,345**.
  - What remains is the short Jan future, which covers the extra sold put.
- **Market rises:** SL-BUY on the **short Jan future**.
  - Trigger = upper breakeven + (Jan future − spot).
  - Example: 26,400 + 316 = **26,716**.
  - What remains is the long Dec future, which covers the extra sold call.
- Both stop orders stay in place at the same time.
- **[ASSUMED]** Use SL-limit orders with a 20–30 point buffer, so a fast market doesn't leave the order unfilled.
- **[ASSUMED]** The triggers are recalculated and the stop orders modified every Monday after the new option position is opened.

**Rule 4A.3. Re-open the futures leg after a stop**
- If the market comes back, the closed futures leg is **opened again**.
- Example: the long Dec future was stopped at 25,345 and the Dec future later rises back above 25,345. BUY Dec again and put the stop back.
- **[ASSUMED]** Re-open when the future is back **30 points** inside the trigger (above 25,375 in this example), so it doesn't flip in and out on every tick.

### 4B. ₹100 adjustment (lock the profit on the side that decayed)

**Rule 4B.1. Put side**
- When the market goes up, the sold puts decay. When the sold put LTP falls to about **₹100**, BUY **1 lot** put of the **SELL expiry** (example: 15 DEC) at the strike whose LTP is between **₹90 and ₹99**.
- The put side becomes 2 sold vs 2 bought, which is fully covered.

**Rule 4B.2. Call side**
- Same as Rule 4B.1. When the sold call LTP falls to about ₹100, BUY 1 lot call (SELL expiry) at the strike whose LTP is between ₹90 and ₹99.

**Rule 4B.3. Both sides adjusted**
- When both sides are adjusted, the whole option position is hedged.

**Rule 4B.4. How often**
- **[ASSUMED]** At most one adjustment per side per week.

**Example (market goes up):**

| Put side | Lots |
|---|---|
| Sold 15 Dec put (₹187 → ₹100) | −2 |
| Bought 22 Dec put (Rule 3.4) | +1 |
| Bought 15 Dec put at ₹90–99 (Rule 4B.1) | +1 |
| **Net** | **0, fully covered** |

The sold puts have gained about 2 × 87 × 65 ≈ ₹11,300, and the new put costs about ₹6,200.

The side the market is moving **toward** (calls, in this example) is protected by the futures stop in Rule 4A.2.

### 4C. Maximum-loss exit (no profit target)

**Rule 4C.1.**
- There is **no profit target**. Profit is left to run.
- There is a **loss limit**: if the total loss (options + futures, open + booked for the week) reaches **₹X**, close everything for the week.
- **[OPEN]** What is ₹X? For example ₹25,000, about one week's credit.
- **[OPEN]** After a maximum-loss exit, start again normally next Monday?

---

## 5. Calendar for December 2026 (example)

| Date | Day | Action |
|---|---|---|
| 7 Dec | Mon | Futures: BUY Dec fut, SELL Jan fut. Options: SELL 2× 15 Dec CE/PE (₹180–200), BUY 1× 22 Dec CE/PE (₹150–160). Set the futures stops at the breakevens. |
| 8 Dec | Tue | Current weekly expiry. Not traded (skipped). |
| 7–11 Dec | | Watch: futures stops and re-entry (4A), the ₹100 adjustment (4B), the maximum loss (4C). |
| 14 Dec | Mon | Weekly roll: close all last week's options. SELL 2× 22 Dec, BUY 1× 29 Dec. Move the futures stops to the new breakevens. |
| 21 Dec | Mon | Weekly roll: SELL 2× 29 Dec, BUY 1× 5 Jan. |
| 25 Dec | Fri | Market holiday (Christmas). |
| 28 Dec | Mon | Weekly roll: SELL 2× 5 Jan, BUY 1× 12 Jan. |
| 29 Dec | Tue | **Futures roll on expiry:** close Dec long + Jan short, then BUY Jan + SELL Feb. Set the stops again. |
| 25 Jan 2027 | Mon | Jan monthly expiry (moved from Tue 26 Jan, Republic Day). Futures roll: Jan/Feb → Feb/Mar. |

---

## 6. Risks

1. **Gap opening.** NIFTY can open beyond the futures stop, so the stop fills late.
2. **Whipsaw.** The futures leg is stopped out and re-opened several times in a choppy market. Each round trip costs slippage.
3. **Volatility spike.** Sold options gain value even if NIFTY doesn't move much.
4. **Before the ₹100 adjustment.** There is one uncovered sold strangle, and only the futures stop protects it.
5. **Costs.** About 12–16 option orders a week (roll + adjustments) plus 4–6 futures orders a month.

---

## 7. Questions still open

1. Rule 3.6: on Monday, are last week's **bought** options closed as well, or kept until their expiry?
2. Rule 4C.1: what is the maximum loss amount ₹X, and do you restart the next Monday after hitting it?
3. Please check every **[ASSUMED]** item:
   - entry at 9:30 AM, roll at 3:00 PM,
   - the breakeven formula,
   - the 30-point re-entry buffer,
   - one adjustment per side per week.
