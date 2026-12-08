# TVSMOTOR: ALPHA + EMA50 swing backtest

Generated 08 Dec 2026 06:58 by `backtest.py`. Daily candles from Yahoo Finance (TVSMOTOR.NS, benchmark NIFTY 50). Test period **03 Jan 2022 – 04 Dec 2026**. Fills at the close; no brokerage or taxes.

## Current status

- **Holding** since 27 Oct 2026 at 4,087.00: +7.0% at 4,375.00.
- EMA50 (exit level): 4,312.54; the close is +1.45% from it.
- ALPHA (RS 123 ignored): red: MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 65, RS 21, EMA9, EMA21, VWAP. Checklist: 2/8.

| Condition | 04 Dec 2026 (close 4,375.00) |
|---|---|
| **ALPHA boxes** | |
| MACD Hist | ❌ -32.68 |
| RSI (14) > 50 | ❌ 48.4 |
| ADX: DI+ > DI- | ❌ DI+ 13.8 / DI- 22.2 (ADX 21) |
| RS 123 | ➖ +18.65% (ignored) |
| RS 65 | ❌ -4.38% |
| RS 21 | ❌ -5.80% |
| EMA9 | ❌ 4,452.70 (-1.74%) |
| EMA21 | ❌ 4,429.24 (-1.22%) |
| EMA50 | ✅ 4,312.54 (+1.45%) |
| EMA100 | ✅ 4,165.08 (+5.04%) |
| EMA200 | ✅ 3,946.22 (+10.87%) |
| VWAP | ❌ -0.44% |
| **ALPHA without RS 123** | red: MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 65, RS 21, EMA9, EMA21, VWAP |
| **8-condition checklist** | |
| RS 21 > 0 | ❌ -5.80% |
| RS 51 > 0 | ❌ -4.72% |
| Close > EMA10 | ❌ 4,455.38 |
| Close > EMA20 | ❌ 4,433.60 |
| Close > EMA50 | ✅ 4,312.54 |
| MACD > 0 | ✅ 50.18 |
| ADX > 25 | ❌ 20.9 |
| RSI > 60 | ❌ 48.4 |
| **Checklist** | 2/8 |

## Results

| Version | Trades | Winners | Total | Best | Worst | Days in market |
|---|---|---|---|---|---|---|
| ALPHA green (official): buy on ALPHA green + RSI > 60 every time, exit 1% below EMA50 | 14 | 6 | **+274.6%** | +84.9% | -8.5% | 797 of 1216 |
| Your system: ALPHA entry, exit below EMA50, re-enter 1 close above | 37 | 10 | **+308.5%** | +91.5% | -5.1% | 884 of 1216 |
| B: re-enter only when ALPHA is green again | 16 | 7 | **+312.8%** | +90.5% | -5.4% | 791 of 1216 |
| C: your 8-condition checklist for entry and re-entry | 9 | 6 | **+132.4%** | +66.5% | -6.1% | 548 of 1216 |
| E: re-enter after 2 closes above EMA50 | 29 | 9 | **+265.3%** | +91.8% | -5.7% | 848 of 1216 |
| F: exit only on a close more than 1% below EMA50 | 26 | 8 | **+329.3%** | +88.2% | -5.1% | 907 of 1216 |
| G: E + F (2 closes to re-enter, 1% exit buffer) | 22 | 7 | **+287.9%** | +88.6% | -5.7% | 872 of 1216 |
| Buy and hold | — | — | **+595.3%** | — | — | 1216 of 1216 |

## Trades: your system

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 06 Apr 2022 | 647.90 | ALPHA green | 04 May 2022 | 627.50 | -3.1% | 17 |
| 2 | 13 May 2022 | 634.65 | close back above EMA50 | 21 Nov 2022 | 1,048.45 | **+65.2%** | 130 |
| 3 | 19 Dec 2022 | 1,056.10 | close back above EMA50 | 21 Dec 2022 | 1,033.35 | -2.2% | 2 |
| 4 | 28 Dec 2022 | 1,082.70 | close back above EMA50 | 03 Jan 2023 | 1,041.55 | -3.8% | 4 |
| 5 | 25 Jan 2023 | 1,037.90 | close back above EMA50 | 01 Feb 2023 | 1,018.35 | -1.9% | 4 |
| 6 | 03 Feb 2023 | 1,035.60 | close back above EMA50 | 13 Mar 2023 | 1,048.70 | +1.3% | 25 |
| 7 | 29 Mar 2023 | 1,079.20 | close back above EMA50 | 15 Mar 2024 | 2,066.45 | **+91.5%** | 236 |
| 8 | 26 Mar 2024 | 2,082.95 | close back above EMA50 | 05 Apr 2024 | 2,069.40 | -0.7% | 7 |
| 9 | 08 Apr 2024 | 2,132.95 | close back above EMA50 | 12 Apr 2024 | 2,046.85 | -4.0% | 3 |
| 10 | 30 Apr 2024 | 2,060.00 | close back above EMA50 | 07 May 2024 | 1,979.60 | -3.9% | 4 |
| 11 | 09 May 2024 | 2,063.60 | close back above EMA50 | 04 Oct 2024 | 2,687.50 | **+30.2%** | 101 |
| 12 | 08 Oct 2024 | 2,740.55 | close back above EMA50 | 17 Oct 2024 | 2,679.25 | -2.2% | 7 |
| 13 | 21 Oct 2024 | 2,737.70 | close back above EMA50 | 22 Oct 2024 | 2,662.50 | -2.7% | 1 |
| 14 | 03 Dec 2024 | 2,556.20 | close back above EMA50 | 04 Dec 2024 | 2,518.70 | -1.5% | 1 |
| 15 | 02 Jan 2025 | 2,501.45 | close back above EMA50 | 03 Jan 2025 | 2,482.95 | -0.7% | 1 |
| 16 | 29 Jan 2025 | 2,464.75 | close back above EMA50 | 14 Feb 2025 | 2,401.40 | -2.6% | 13 |
| 17 | 21 Mar 2025 | 2,413.85 | close back above EMA50 | 07 Apr 2025 | 2,368.15 | -1.9% | 10 |
| 18 | 08 Apr 2025 | 2,437.65 | close back above EMA50 | 11 Jul 2025 | 2,754.50 | **+13.0%** | 64 |
| 19 | 14 Jul 2025 | 2,802.20 | close back above EMA50 | 22 Jul 2025 | 2,795.40 | -0.2% | 6 |
| 20 | 23 Jul 2025 | 2,802.60 | close back above EMA50 | 25 Jul 2025 | 2,774.40 | -1.0% | 2 |
| 21 | 28 Jul 2025 | 2,798.90 | close back above EMA50 | 30 Jul 2025 | 2,793.60 | -0.2% | 2 |
| 22 | 31 Jul 2025 | 2,801.80 | close back above EMA50 | 14 Nov 2025 | 3,386.50 | **+20.9%** | 71 |
| 23 | 17 Nov 2025 | 3,475.40 | close back above EMA50 | 21 Nov 2025 | 3,441.90 | -1.0% | 4 |
| 24 | 25 Nov 2025 | 3,447.80 | close back above EMA50 | 20 Jan 2026 | 3,615.70 | +4.9% | 39 |
| 25 | 28 Jan 2026 | 3,728.40 | close back above EMA50 | 04 Mar 2026 | 3,746.70 | +0.5% | 24 |
| 26 | 05 Mar 2026 | 3,818.40 | close back above EMA50 | 09 Mar 2026 | 3,627.80 | -5.0% | 2 |
| 27 | 10 Mar 2026 | 3,785.10 | close back above EMA50 | 11 Mar 2026 | 3,600.80 | -4.9% | 1 |
| 28 | 08 Apr 2026 | 3,701.40 | close back above EMA50 | 23 Apr 2026 | 3,513.00 | -5.1% | 10 |
| 29 | 06 May 2026 | 3,617.90 | close back above EMA50 | 11 May 2026 | 3,613.70 | -0.1% | 3 |
| 30 | 22 Jun 2026 | 3,488.70 | close back above EMA50 | 23 Jun 2026 | 3,456.20 | -0.9% | 1 |
| 31 | 25 Jun 2026 | 3,569.70 | close back above EMA50 | 29 Jun 2026 | 3,456.80 | -3.2% | 1 |
| 32 | 01 Jul 2026 | 3,494.00 | close back above EMA50 | 15 Sep 2026 | 4,050.00 | **+15.9%** | 53 |
| 33 | 17 Sep 2026 | 4,101.70 | close back above EMA50 | 24 Sep 2026 | 4,091.00 | -0.3% | 5 |
| 34 | 25 Sep 2026 | 4,157.30 | close back above EMA50 | 28 Sep 2026 | 4,095.00 | -1.5% | 1 |
| 35 | 30 Sep 2026 | 4,106.00 | close back above EMA50 | 01 Oct 2026 | 4,021.00 | -2.1% | 1 |
| 36 | 16 Oct 2026 | 4,095.10 | close back above EMA50 | 21 Oct 2026 | 3,992.60 | -2.5% | 2 |
| 37 | 27 Oct 2026 | 4,087.00 | close back above EMA50 | **open** (04 Dec 2026) | 4,375.00 | +7.0% | 26 |

## EMA50 crossovers and when each signal confirmed

| Crossed above EMA50 | Close | ALPHA red that day (RS 123 ignored) | ALPHA all green | 8-condition checklist | High in next 40 days | Low in next 40 days |
|---|---|---|---|---|---|---|
| 06 Jan 2022 | 648.90 | RS 21 | — | — | 681.60 (+5.0%, 18 Feb 2022) | -14.8% |
| 10 Jan 2022 | 649.80 | RS 21 | — | — | 681.60 (+4.9%, 18 Feb 2022) | -21.1% |
| 03 Feb 2022 | 657.25 | RS 65 | — | — | 681.60 (+3.7%, 18 Feb 2022) | -21.9% |
| 08 Feb 2022 | 656.50 | RS 65 | 06 Apr 2022 at 647.90 | — | 681.60 (+3.8%, 18 Feb 2022) | -21.9% |
| 15 Feb 2022 | 663.30 | ADX: DI+ > DI-, RS 65 | 06 Apr 2022 at 647.90 | — | 681.60 (+2.8%, 18 Feb 2022) | -22.7% |
| 30 Mar 2022 | 621.80 | RS 65, RS 21, EMA100 | 06 Apr 2022 at 647.90 | — | 729.90 (+17.4%, 27 May 2022) | -5.3% |
| 13 May 2022 | 634.65 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, EMA21 | 17 May 2022 at 676.15 | 03 Jun 2022 at 730.30 | 886.30 (+39.7%, 01 Jul 2022) | -4.5% |
| 19 Dec 2022 | 1,056.10 | ADX: DI+ > DI-, RS 65, RS 21 | 29 Dec 2022 at 1,101.00 | — | 1,135.50 (+7.5%, 29 Dec 2022) | -8.4% |
| 28 Dec 2022 | 1,082.70 | RS 65 | 29 Dec 2022 at 1,101.00 | — | 1,138.95 (+5.2%, 21 Feb 2023) | -10.6% |
| 25 Jan 2023 | 1,037.90 | RS 65 | 14 Feb 2023 at 1,078.35 | 23 Feb 2023 at 1,117.30 | 1,138.95 (+9.7%, 21 Feb 2023) | -4.6% |
| 03 Feb 2023 | 1,035.60 | RS 65 | 14 Feb 2023 at 1,078.35 | 23 Feb 2023 at 1,117.30 | 1,138.95 (+10.0%, 21 Feb 2023) | -3.5% |
| 29 Mar 2023 | 1,079.20 | MACD Hist, ADX: DI+ > DI- | 03 Apr 2023 at 1,084.75 | 10 May 2023 at 1,241.05 | 1,306.95 (+21.1%, 30 May 2023) | -4.6% |
| 26 Mar 2024 | 2,082.95 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA9, EMA21 | 09 May 2024 at 2,063.60 | — | 2,264.40 (+8.7%, 27 May 2024) | -10.1% |
| 08 Apr 2024 | 2,132.95 | MACD Hist, RS 21 | 09 May 2024 at 2,063.60 | — | 2,409.95 (+13.0%, 06 Jun 2024) | -12.2% |
| 30 Apr 2024 | 2,060.00 | RS 65, RS 21 | 09 May 2024 at 2,063.60 | — | 2,519.00 (+22.3%, 14 Jun 2024) | -6.9% |
| 09 May 2024 | 2,063.60 | none (all green) | 09 May 2024 at 2,063.60 | — | 2,519.00 (+22.1%, 14 Jun 2024) | -4.3% |
| 08 Oct 2024 | 2,740.55 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA9, EMA21 | — | — | 2,848.00 (+3.9%, 15 Oct 2024) | -14.0% |
| 21 Oct 2024 | 2,737.70 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, EMA9, EMA21 | — | — | 2,771.90 (+1.2%, 23 Oct 2024) | -13.9% |
| 03 Dec 2024 | 2,556.20 | RS 65 | — | — | 2,572.80 (+0.6%, 03 Dec 2024) | -15.1% |
| 02 Jan 2025 | 2,501.45 | RS 65, RS 21, EMA100 | 29 Jan 2025 at 2,464.75 | 01 Feb 2025 at 2,555.10 | 2,720.00 (+8.7%, 04 Feb 2025) | -13.2% |
| 29 Jan 2025 | 2,464.75 | none (all green) | 29 Jan 2025 at 2,464.75 | 01 Feb 2025 at 2,555.10 | 2,720.00 (+10.4%, 04 Feb 2025) | -11.0% |
| 21 Mar 2025 | 2,413.85 | none (all green) | 21 Mar 2025 at 2,413.85 | 05 May 2025 at 2,782.60 | 2,878.90 (+19.3%, 19 May 2025) | -8.0% |
| 08 Apr 2025 | 2,437.65 | ADX: DI+ > DI- | 11 Apr 2025 at 2,513.30 | 05 May 2025 at 2,782.60 | 2,878.90 (+18.1%, 19 May 2025) | -3.2% |
| 14 Jul 2025 | 2,802.20 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, EMA9, EMA21 | 04 Aug 2025 at 2,942.50 | 19 Aug 2025 at 3,251.90 | 3,602.70 (+28.6%, 08 Sep 2025) | -2.6% |
| 23 Jul 2025 | 2,802.60 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 65, RS 21, EMA9, EMA21 | 04 Aug 2025 at 2,942.50 | 19 Aug 2025 at 3,251.90 | 3,602.70 (+28.5%, 08 Sep 2025) | -2.6% |
| 28 Jul 2025 | 2,798.90 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 65, RS 21, EMA9, EMA21 | 04 Aug 2025 at 2,942.50 | 19 Aug 2025 at 3,251.90 | 3,602.70 (+28.7%, 08 Sep 2025) | -1.7% |
| 31 Jul 2025 | 2,801.80 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA9, EMA21 | 04 Aug 2025 at 2,942.50 | 19 Aug 2025 at 3,251.90 | 3,602.70 (+28.6%, 08 Sep 2025) | -1.7% |
| 17 Nov 2025 | 3,475.40 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA21 | 01 Dec 2025 at 3,661.80 | — | 3,909.00 (+12.5%, 05 Jan 2026) | -2.6% |
| 25 Nov 2025 | 3,447.80 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA9, EMA21 | 01 Dec 2025 at 3,661.80 | — | 3,909.00 (+13.4%, 05 Jan 2026) | -0.4% |
| 28 Jan 2026 | 3,728.40 | MACD Hist | 11 Feb 2026 at 3,865.10 | — | 3,970.00 (+6.5%, 26 Feb 2026) | -12.0% |
| 05 Mar 2026 | 3,818.40 | MACD Hist, ADX: DI+ > DI-, EMA9 | 08 Apr 2026 at 3,701.40 | — | 3,850.50 (+0.8%, 10 Apr 2026) | -14.0% |
| 10 Mar 2026 | 3,785.10 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, EMA21 | 08 Apr 2026 at 3,701.40 | — | 3,850.50 (+1.7%, 10 Apr 2026) | -13.3% |
| 08 Apr 2026 | 3,701.40 | none (all green) | 08 Apr 2026 at 3,701.40 | — | 3,850.50 (+4.0%, 10 Apr 2026) | -12.8% |
| 06 May 2026 | 3,617.90 | MACD Hist, ADX: DI+ > DI-, RS 21 | 07 May 2026 at 3,706.70 | — | 3,730.00 (+3.1%, 07 May 2026) | -10.8% |
| 22 Jun 2026 | 3,488.70 | EMA100 | 06 Jul 2026 at 3,705.00 | 28 Jul 2026 at 3,993.50 | 4,475.00 (+28.3%, 10 Aug 2026) | -3.2% |
| 25 Jun 2026 | 3,569.70 | RS 65 | 06 Jul 2026 at 3,705.00 | 28 Jul 2026 at 3,993.50 | 4,475.00 (+25.4%, 10 Aug 2026) | -3.9% |
| 01 Jul 2026 | 3,494.00 | RS 65, EMA100 | 06 Jul 2026 at 3,705.00 | 28 Jul 2026 at 3,993.50 | 4,475.00 (+28.1%, 10 Aug 2026) | -0.9% |
| 17 Sep 2026 | 4,101.70 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA9, EMA21 | 28 Oct 2026 at 4,239.90 | 29 Oct 2026 at 4,280.00 | 4,636.10 (+13.0%, 11 Nov 2026) | -8.8% |
| 25 Sep 2026 | 4,157.30 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA21 | 28 Oct 2026 at 4,239.90 | 29 Oct 2026 at 4,280.00 | 4,636.10 (+11.5%, 11 Nov 2026) | -10.0% |
| 30 Sep 2026 | 4,106.00 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, EMA9, EMA21 | 28 Oct 2026 at 4,239.90 | 29 Oct 2026 at 4,280.00 | 4,636.10 (+12.9%, 11 Nov 2026) | -8.9% |
| 16 Oct 2026 | 4,095.10 | ADX: DI+ > DI- | 28 Oct 2026 at 4,239.90 | 29 Oct 2026 at 4,280.00 | 4,636.10 (+13.2%, 11 Nov 2026) | -5.4% |
| 27 Oct 2026 | 4,087.00 | ADX: DI+ > DI- | 28 Oct 2026 at 4,239.90 | 29 Oct 2026 at 4,280.00 | 4,636.10 (+13.4%, 11 Nov 2026) | -2.4% |

<details><summary>Trades: ALPHA green (official): buy on ALPHA green + RSI > 60 every time, exit 1% below EMA50</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 06 Apr 2022 | 647.90 | ALPHA green + RSI > 60 | 04 May 2022 | 627.50 | -3.1% | 17 |
| 2 | 17 May 2022 | 676.15 | ALPHA green + RSI > 60 again | 21 Nov 2022 | 1,048.45 | **+55.1%** | 128 |
| 3 | 29 Dec 2022 | 1,101.00 | ALPHA green + RSI > 60 again | 03 Jan 2023 | 1,041.55 | -5.4% | 3 |
| 4 | 14 Feb 2023 | 1,078.35 | ALPHA green + RSI > 60 again | 13 Mar 2023 | 1,048.70 | -2.7% | 18 |
| 5 | 06 Apr 2023 | 1,098.70 | ALPHA green + RSI > 60 again | 18 Mar 2024 | 2,031.45 | **+84.9%** | 233 |
| 6 | 14 May 2024 | 2,134.80 | ALPHA green + RSI > 60 again | 07 Oct 2024 | 2,637.85 | **+23.6%** | 99 |
| 7 | 29 Jan 2025 | 2,464.75 | ALPHA green + RSI > 60 again | 14 Feb 2025 | 2,401.40 | -2.6% | 13 |
| 8 | 02 Apr 2025 | 2,496.10 | ALPHA green + RSI > 60 again | 07 Apr 2025 | 2,368.15 | -5.1% | 3 |
| 9 | 11 Apr 2025 | 2,513.30 | ALPHA green + RSI > 60 again | 14 Nov 2025 | 3,386.50 | **+34.7%** | 147 |
| 10 | 01 Dec 2025 | 3,661.80 | ALPHA green + RSI > 60 again | 21 Jan 2026 | 3,602.00 | -1.6% | 36 |
| 11 | 11 Feb 2026 | 3,865.10 | ALPHA green + RSI > 60 again | 09 Mar 2026 | 3,627.80 | -6.1% | 17 |
| 12 | 10 Apr 2026 | 3,839.90 | ALPHA green + RSI > 60 again | 23 Apr 2026 | 3,513.00 | -8.5% | 8 |
| 13 | 06 Jul 2026 | 3,705.00 | ALPHA green + RSI > 60 again | 15 Sep 2026 | 4,050.00 | +9.3% | 50 |
| 14 | 28 Oct 2026 | 4,239.90 | ALPHA green + RSI > 60 again | **open** (04 Dec 2026) | 4,375.00 | +3.2% | 25 |

</details>

<details><summary>Trades: B: re-enter only when ALPHA is green again</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 06 Apr 2022 | 647.90 | ALPHA green | 04 May 2022 | 627.50 | -3.1% | 17 |
| 2 | 17 May 2022 | 676.15 | ALPHA green again | 21 Nov 2022 | 1,048.45 | **+55.1%** | 128 |
| 3 | 29 Dec 2022 | 1,101.00 | ALPHA green again | 03 Jan 2023 | 1,041.55 | -5.4% | 3 |
| 4 | 14 Feb 2023 | 1,078.35 | ALPHA green again | 13 Mar 2023 | 1,048.70 | -2.7% | 18 |
| 5 | 03 Apr 2023 | 1,084.75 | ALPHA green again | 15 Mar 2024 | 2,066.45 | **+90.5%** | 234 |
| 6 | 09 May 2024 | 2,063.60 | ALPHA green again | 04 Oct 2024 | 2,687.50 | **+30.2%** | 101 |
| 7 | 29 Jan 2025 | 2,464.75 | ALPHA green again | 14 Feb 2025 | 2,401.40 | -2.6% | 13 |
| 8 | 21 Mar 2025 | 2,413.85 | ALPHA green again | 07 Apr 2025 | 2,368.15 | -1.9% | 10 |
| 9 | 11 Apr 2025 | 2,513.30 | ALPHA green again | 11 Jul 2025 | 2,754.50 | +9.6% | 62 |
| 10 | 04 Aug 2025 | 2,942.50 | ALPHA green again | 14 Nov 2025 | 3,386.50 | **+15.1%** | 69 |
| 11 | 01 Dec 2025 | 3,661.80 | ALPHA green again | 20 Jan 2026 | 3,615.70 | -1.3% | 35 |
| 12 | 11 Feb 2026 | 3,865.10 | ALPHA green again | 04 Mar 2026 | 3,746.70 | -3.1% | 14 |
| 13 | 08 Apr 2026 | 3,701.40 | ALPHA green again | 23 Apr 2026 | 3,513.00 | -5.1% | 10 |
| 14 | 07 May 2026 | 3,706.70 | ALPHA green again | 11 May 2026 | 3,613.70 | -2.5% | 2 |
| 15 | 06 Jul 2026 | 3,705.00 | ALPHA green again | 15 Sep 2026 | 4,050.00 | +9.3% | 50 |
| 16 | 28 Oct 2026 | 4,239.90 | ALPHA green again | **open** (04 Dec 2026) | 4,375.00 | +3.2% | 25 |

</details>

<details><summary>Trades: C: your 8-condition checklist for entry and re-entry</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 03 Jun 2022 | 730.30 | 8 conditions met | 21 Nov 2022 | 1,048.45 | **+43.6%** | 115 |
| 2 | 23 Feb 2023 | 1,117.30 | 8 conditions met | 13 Mar 2023 | 1,048.70 | -6.1% | 11 |
| 3 | 10 May 2023 | 1,241.05 | 8 conditions met | 15 Mar 2024 | 2,066.45 | **+66.5%** | 211 |
| 4 | 14 Aug 2024 | 2,605.50 | 8 conditions met | 04 Oct 2024 | 2,687.50 | +3.1% | 35 |
| 5 | 01 Feb 2025 | 2,555.10 | 8 conditions met | 14 Feb 2025 | 2,401.40 | -6.0% | 10 |
| 6 | 05 May 2025 | 2,782.60 | 8 conditions met | 11 Jul 2025 | 2,754.50 | -1.0% | 49 |
| 7 | 19 Aug 2025 | 3,251.90 | 8 conditions met | 14 Nov 2025 | 3,386.50 | +4.1% | 59 |
| 8 | 28 Jul 2026 | 3,993.50 | 8 conditions met | 15 Sep 2026 | 4,050.00 | +1.4% | 34 |
| 9 | 29 Oct 2026 | 4,280.00 | 8 conditions met | **open** (04 Dec 2026) | 4,375.00 | +2.2% | 24 |

</details>

<details><summary>Trades: E: re-enter after 2 closes above EMA50</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 06 Apr 2022 | 647.90 | ALPHA green | 04 May 2022 | 627.50 | -3.1% | 17 |
| 2 | 16 May 2022 | 653.50 | 2 closes above EMA50 | 21 Nov 2022 | 1,048.45 | **+60.4%** | 129 |
| 3 | 20 Dec 2022 | 1,056.00 | 2 closes above EMA50 | 21 Dec 2022 | 1,033.35 | -2.1% | 1 |
| 4 | 29 Dec 2022 | 1,101.00 | 2 closes above EMA50 | 03 Jan 2023 | 1,041.55 | -5.4% | 3 |
| 5 | 27 Jan 2023 | 1,050.80 | 2 closes above EMA50 | 01 Feb 2023 | 1,018.35 | -3.1% | 3 |
| 6 | 06 Feb 2023 | 1,057.15 | 2 closes above EMA50 | 13 Mar 2023 | 1,048.70 | -0.8% | 24 |
| 7 | 31 Mar 2023 | 1,077.20 | 2 closes above EMA50 | 15 Mar 2024 | 2,066.45 | **+91.8%** | 235 |
| 8 | 27 Mar 2024 | 2,123.15 | 2 closes above EMA50 | 05 Apr 2024 | 2,069.40 | -2.5% | 6 |
| 9 | 09 Apr 2024 | 2,099.05 | 2 closes above EMA50 | 12 Apr 2024 | 2,046.85 | -2.5% | 2 |
| 10 | 02 May 2024 | 2,072.95 | 2 closes above EMA50 | 07 May 2024 | 1,979.60 | -4.5% | 3 |
| 11 | 10 May 2024 | 2,063.55 | 2 closes above EMA50 | 04 Oct 2024 | 2,687.50 | **+30.2%** | 100 |
| 12 | 09 Oct 2024 | 2,782.55 | 2 closes above EMA50 | 17 Oct 2024 | 2,679.25 | -3.7% | 6 |
| 13 | 30 Jan 2025 | 2,455.25 | 2 closes above EMA50 | 14 Feb 2025 | 2,401.40 | -2.2% | 12 |
| 14 | 24 Mar 2025 | 2,444.70 | 2 closes above EMA50 | 07 Apr 2025 | 2,368.15 | -3.1% | 9 |
| 15 | 09 Apr 2025 | 2,475.25 | 2 closes above EMA50 | 11 Jul 2025 | 2,754.50 | **+11.3%** | 63 |
| 16 | 15 Jul 2025 | 2,885.00 | 2 closes above EMA50 | 22 Jul 2025 | 2,795.40 | -3.1% | 5 |
| 17 | 24 Jul 2025 | 2,797.70 | 2 closes above EMA50 | 25 Jul 2025 | 2,774.40 | -0.8% | 1 |
| 18 | 29 Jul 2025 | 2,801.80 | 2 closes above EMA50 | 30 Jul 2025 | 2,793.60 | -0.3% | 1 |
| 19 | 01 Aug 2025 | 2,858.20 | 2 closes above EMA50 | 14 Nov 2025 | 3,386.50 | **+18.5%** | 70 |
| 20 | 18 Nov 2025 | 3,479.90 | 2 closes above EMA50 | 21 Nov 2025 | 3,441.90 | -1.1% | 3 |
| 21 | 26 Nov 2025 | 3,538.60 | 2 closes above EMA50 | 20 Jan 2026 | 3,615.70 | +2.2% | 38 |
| 22 | 29 Jan 2026 | 3,655.00 | 2 closes above EMA50 | 04 Mar 2026 | 3,746.70 | +2.5% | 23 |
| 23 | 06 Mar 2026 | 3,784.00 | 2 closes above EMA50 | 09 Mar 2026 | 3,627.80 | -4.1% | 1 |
| 24 | 09 Apr 2026 | 3,727.10 | 2 closes above EMA50 | 23 Apr 2026 | 3,513.00 | -5.7% | 9 |
| 25 | 07 May 2026 | 3,706.70 | 2 closes above EMA50 | 11 May 2026 | 3,613.70 | -2.5% | 2 |
| 26 | 02 Jul 2026 | 3,626.80 | 2 closes above EMA50 | 15 Sep 2026 | 4,050.00 | **+11.7%** | 52 |
| 27 | 18 Sep 2026 | 4,171.30 | 2 closes above EMA50 | 24 Sep 2026 | 4,091.00 | -1.9% | 4 |
| 28 | 19 Oct 2026 | 4,074.00 | 2 closes above EMA50 | 21 Oct 2026 | 3,992.60 | -2.0% | 1 |
| 29 | 28 Oct 2026 | 4,239.90 | 2 closes above EMA50 | **open** (04 Dec 2026) | 4,375.00 | +3.2% | 25 |

</details>

<details><summary>Trades: F: exit only on a close more than 1% below EMA50</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 06 Apr 2022 | 647.90 | ALPHA green | 04 May 2022 | 627.50 | -3.1% | 17 |
| 2 | 13 May 2022 | 634.65 | close back above EMA50 | 21 Nov 2022 | 1,048.45 | **+65.2%** | 130 |
| 3 | 19 Dec 2022 | 1,056.10 | close back above EMA50 | 21 Dec 2022 | 1,033.35 | -2.2% | 2 |
| 4 | 28 Dec 2022 | 1,082.70 | close back above EMA50 | 03 Jan 2023 | 1,041.55 | -3.8% | 4 |
| 5 | 25 Jan 2023 | 1,037.90 | close back above EMA50 | 01 Feb 2023 | 1,018.35 | -1.9% | 4 |
| 6 | 03 Feb 2023 | 1,035.60 | close back above EMA50 | 13 Mar 2023 | 1,048.70 | +1.3% | 25 |
| 7 | 29 Mar 2023 | 1,079.20 | close back above EMA50 | 18 Mar 2024 | 2,031.45 | **+88.2%** | 237 |
| 8 | 26 Mar 2024 | 2,082.95 | close back above EMA50 | 12 Apr 2024 | 2,046.85 | -1.7% | 11 |
| 9 | 30 Apr 2024 | 2,060.00 | close back above EMA50 | 07 May 2024 | 1,979.60 | -3.9% | 4 |
| 10 | 09 May 2024 | 2,063.60 | close back above EMA50 | 07 Oct 2024 | 2,637.85 | **+27.8%** | 102 |
| 11 | 08 Oct 2024 | 2,740.55 | close back above EMA50 | 17 Oct 2024 | 2,679.25 | -2.2% | 7 |
| 12 | 21 Oct 2024 | 2,737.70 | close back above EMA50 | 22 Oct 2024 | 2,662.50 | -2.7% | 1 |
| 13 | 03 Dec 2024 | 2,556.20 | close back above EMA50 | 09 Dec 2024 | 2,488.85 | -2.6% | 4 |
| 14 | 02 Jan 2025 | 2,501.45 | close back above EMA50 | 06 Jan 2025 | 2,413.85 | -3.5% | 2 |
| 15 | 29 Jan 2025 | 2,464.75 | close back above EMA50 | 14 Feb 2025 | 2,401.40 | -2.6% | 13 |
| 16 | 21 Mar 2025 | 2,413.85 | close back above EMA50 | 07 Apr 2025 | 2,368.15 | -1.9% | 10 |
| 17 | 08 Apr 2025 | 2,437.65 | close back above EMA50 | 14 Nov 2025 | 3,386.50 | **+38.9%** | 149 |
| 18 | 17 Nov 2025 | 3,475.40 | close back above EMA50 | 21 Jan 2026 | 3,602.00 | +3.6% | 46 |
| 19 | 28 Jan 2026 | 3,728.40 | close back above EMA50 | 09 Mar 2026 | 3,627.80 | -2.7% | 27 |
| 20 | 10 Mar 2026 | 3,785.10 | close back above EMA50 | 11 Mar 2026 | 3,600.80 | -4.9% | 1 |
| 21 | 08 Apr 2026 | 3,701.40 | close back above EMA50 | 23 Apr 2026 | 3,513.00 | -5.1% | 10 |
| 22 | 06 May 2026 | 3,617.90 | close back above EMA50 | 12 May 2026 | 3,561.00 | -1.6% | 4 |
| 23 | 22 Jun 2026 | 3,488.70 | close back above EMA50 | 15 Sep 2026 | 4,050.00 | **+16.1%** | 59 |
| 24 | 17 Sep 2026 | 4,101.70 | close back above EMA50 | 01 Oct 2026 | 4,021.00 | -2.0% | 10 |
| 25 | 16 Oct 2026 | 4,095.10 | close back above EMA50 | 21 Oct 2026 | 3,992.60 | -2.5% | 2 |
| 26 | 27 Oct 2026 | 4,087.00 | close back above EMA50 | **open** (04 Dec 2026) | 4,375.00 | +7.0% | 26 |

</details>

<details><summary>Trades: G: E + F (2 closes to re-enter, 1% exit buffer)</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 06 Apr 2022 | 647.90 | ALPHA green | 04 May 2022 | 627.50 | -3.1% | 17 |
| 2 | 16 May 2022 | 653.50 | 2 closes above EMA50 | 21 Nov 2022 | 1,048.45 | **+60.4%** | 129 |
| 3 | 20 Dec 2022 | 1,056.00 | 2 closes above EMA50 | 21 Dec 2022 | 1,033.35 | -2.1% | 1 |
| 4 | 29 Dec 2022 | 1,101.00 | 2 closes above EMA50 | 03 Jan 2023 | 1,041.55 | -5.4% | 3 |
| 5 | 27 Jan 2023 | 1,050.80 | 2 closes above EMA50 | 01 Feb 2023 | 1,018.35 | -3.1% | 3 |
| 6 | 06 Feb 2023 | 1,057.15 | 2 closes above EMA50 | 13 Mar 2023 | 1,048.70 | -0.8% | 24 |
| 7 | 31 Mar 2023 | 1,077.20 | 2 closes above EMA50 | 18 Mar 2024 | 2,031.45 | **+88.6%** | 236 |
| 8 | 27 Mar 2024 | 2,123.15 | 2 closes above EMA50 | 12 Apr 2024 | 2,046.85 | -3.6% | 10 |
| 9 | 02 May 2024 | 2,072.95 | 2 closes above EMA50 | 07 May 2024 | 1,979.60 | -4.5% | 3 |
| 10 | 10 May 2024 | 2,063.55 | 2 closes above EMA50 | 07 Oct 2024 | 2,637.85 | **+27.8%** | 101 |
| 11 | 09 Oct 2024 | 2,782.55 | 2 closes above EMA50 | 17 Oct 2024 | 2,679.25 | -3.7% | 6 |
| 12 | 30 Jan 2025 | 2,455.25 | 2 closes above EMA50 | 14 Feb 2025 | 2,401.40 | -2.2% | 12 |
| 13 | 24 Mar 2025 | 2,444.70 | 2 closes above EMA50 | 07 Apr 2025 | 2,368.15 | -3.1% | 9 |
| 14 | 09 Apr 2025 | 2,475.25 | 2 closes above EMA50 | 14 Nov 2025 | 3,386.50 | **+36.8%** | 148 |
| 15 | 18 Nov 2025 | 3,479.90 | 2 closes above EMA50 | 21 Jan 2026 | 3,602.00 | +3.5% | 45 |
| 16 | 29 Jan 2026 | 3,655.00 | 2 closes above EMA50 | 09 Mar 2026 | 3,627.80 | -0.7% | 26 |
| 17 | 09 Apr 2026 | 3,727.10 | 2 closes above EMA50 | 23 Apr 2026 | 3,513.00 | -5.7% | 9 |
| 18 | 07 May 2026 | 3,706.70 | 2 closes above EMA50 | 12 May 2026 | 3,561.00 | -3.9% | 3 |
| 19 | 02 Jul 2026 | 3,626.80 | 2 closes above EMA50 | 15 Sep 2026 | 4,050.00 | **+11.7%** | 52 |
| 20 | 18 Sep 2026 | 4,171.30 | 2 closes above EMA50 | 01 Oct 2026 | 4,021.00 | -3.6% | 9 |
| 21 | 19 Oct 2026 | 4,074.00 | 2 closes above EMA50 | 21 Oct 2026 | 3,992.60 | -2.0% | 1 |
| 22 | 28 Oct 2026 | 4,239.90 | 2 closes above EMA50 | **open** (04 Dec 2026) | 4,375.00 | +3.2% | 25 |

</details>

