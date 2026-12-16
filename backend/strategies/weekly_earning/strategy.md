A put broken wing butterfly uses three strikes and four puts, all with the same expiry:

Step Action Strike
1 Sell 2 puts Centre: below the current price, where you think the market could land
2 Buy 1 put Slightly above the centre (narrow wing)
3 Buy 1 put Further below the centre, about 2x the narrow wing's width (wide wing)

Main entry rule: open it only if you receive a net credit. If you have to pay, you lose that amount when the market goes up, so move the strikes or skip the trade.

Example with Nifty at 25,000

These premiums are made up, to show the calculation:

Buy 1 × 24,700 put
Sell 2 × 24,600 puts
Buy 1 × 24,400 put
Net credit: 20 points
Nifty at expiry Result (points)
Above 24,700 +20, you keep the credit
At 24,600 (centre) +120, maximum profit
At 24,480 0, breakeven
Below 24,400 −80, maximum loss

Multiply by the current lot size for rupees, then subtract costs.

Formulas

Maximum profit = narrow width + credit
Maximum loss = wide width − narrow width − credit
Breakeven = centre − narrow width − credit
Other rules
Use when: you expect the market to stay flat, rise, or fall slowly to the centre.
Avoid when: there is a strong downtrend, short buildup or a major event ahead. This is my addition, not from the transcript.
Exit: the transcript gives no specific exit for this trade. My starting values to test are 50% of the credit, or closing 1 day before expiry.
Order: place all four legs together as a basket. If you must enter one at a time, buy the two puts first so you are never holding unprotected short puts.

##############
Glenmark Example
I'll look up Glenmark's current price and F&O contract details first.

Here is how the butterfly rule would look on Glenmark. On my estimates **it fails the credit rule**, so treat it as a paper-trade example, not a recommendation.

**Data used**

- Glenmark finished 16 December at ₹3,125.
- One lot covers 375 shares, and the current series runs to 29 December.
- IV was around 42% on 11 December, so it may have changed.

### The structure (29 December expiry, 1 lot)

| Action          | Strike    | Estimated premium |
| --------------- | --------- | ----------------- |
| Buy 1 put       | 3,060     | ₹62.6             |
| **Sell 2 puts** | **3,000** | ₹41.8 each        |
| Buy 1 put       | 2,880     | ₹15.7             |
| **Net credit**  |           | **about ₹5**      |

I put the centre at 3,000, about 4% below the price, because put open interest was recently heaviest there. The premiums are **my calculations at 42% IV, not live quotes**.

| Glenmark at expiry | Result per lot, before costs      |
| ------------------ | --------------------------------- |
| Above 3,060        | **+₹1,875**                       |
| At 3,000           | **+₹24,375** (maximum)            |
| At 2,935           | **0** (breakeven, about 6% below) |
| Below 2,880        | **−₹20,625** (maximum loss)       |

### Why I would not pass this trade

- **The credit is too small:** it is about 9% of the risk, against about 20% in the transcript. At 35% IV it falls to about ₹2. Slippage of ₹1 on each of the four puts would cost ₹1,500.
- **The risk is too big for the 1% rule:** a ₹20,625 loss is about 4% of ₹5 lakh.
- **It is a single stock:** the transcript uses only indexes and ETFs. One piece of company news, such as a USFDA action, can make the price gap past your strikes.
- **Settlement:** NSE stock options are settled by **delivery of shares**, although one site I found says cash. Margins can rise sharply in expiry week, so close all legs several days early and confirm the dates with your broker.

### Check before 9:15 AM trading decisions

1. Enter these strikes in your broker's strategy builder, using **bid** prices for the puts you sell and **ask** prices for the puts you buy.
2. Skip it if the net credit is below about ₹10, which is my threshold to test.
3. Skip it if the bid-ask gaps are wide or major company news is due.

If you send me the live bid and ask for the 3,060, 3,000 and 2,880 puts, I can recalculate it. Nifty fits this strategy better if you want to compare.

============

I'll get the current Nifty level, volatility and contract details, then work out all three trades.

The chart leaves out the most important row: **a real crash, when all three trades can lose together**. I worked the system out for Nifty's 22 December expiry to show this.

**Starting point**

- Nifty ended Wednesday near 25,667, and I used 25,660.
- A lot is 65 units, with expiry each Tuesday.
- At-the-money IV was recently about 13.5%.

### Example trades, 1 lot each

Premiums are **my estimates, not live quotes**.

| Trade                     | Strikes                                              | Entry (points) | Maximum loss |
| ------------------------- | ---------------------------------------------------- | -------------- | ------------ |
| **Put credit spread**     | Sell 25,300 put, buy 25,100 put                      | +26 credit     | ₹11,300      |
| **Broken wing butterfly** | Buy 25,400 put, sell 2 × 25,300 puts, buy 25,100 put | +5.5 credit    | ₹6,150       |
| **Double calendar**       | Sell 22 Dec, buy 29 Dec: 25,300 put and 26,000 call  | −145 debit     | ₹9,450       |

### Your chart with Nifty numbers

Estimated profit or loss at the 22 December expiry, before costs:

| Nifty move           | Credit spread | Butterfly | Calendar | **Total**    |
| -------------------- | ------------- | --------- | -------- | ------------ |
| Up 3%                | +1,700        | +350      | −4,550   | **−₹2,500**  |
| Up 1%                | +1,700        | +350      | +2,050   | **+₹4,100**  |
| Flat, IV steady      | +1,700        | +350      | −350     | **+₹1,700**  |
| Flat, IV falls       | +1,700        | +350      | −3,100   | **−₹1,050**  |
| Down 1.4% (bullseye) | +1,700        | +6,800    | +4,850   | **+₹13,350** |
| Down 2%              | −8,250        | −3,100    | +500     | **−₹10,850** |
| **Down 4%**          | −11,300       | −6,150    | −6,700   | **−₹24,150** |

I assumed IV rises to 20% in the 4% fall, and the calendar still lost.

### What this means for weekly earnings

- **It is not steady income.** One 4% fall wipes out about 14 flat weeks.
- **The put spread and butterfly are nearly the same bet.** Both lose on a sharp fall, so they don't protect each other.
- **Costs matter.** Slippage of ₹1 per option on entry and exit is about ₹1,300, most of a flat week's profit before brokerage and taxes.
- **Total risk is about ₹27,000.** Under the 3% rule, that needs roughly **₹9 lakh**. On ₹5 lakh, it is over 5%.

### Rules I would test

1. **Don't open all three every week.** Choose the credit spread **or** the butterfly, not both.
2. **Open the calendar only when IV is low.** VIX is now above its level on 56% of days in the past year, so it fails our "below 40" test rule, using VIX as a stand-in for IV.
3. **Skip bullish put trades in a strong downtrend.** Wednesday's fall was about 1%, so check the trend first.
4. **Close by Monday**, before expiry day.

Paper trade one structure for 8–12 weeks first. Your historical Nifty option file still hasn't come through. Once you attach it, I can test whether this made money over real years, including crash weeks.
