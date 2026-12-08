# ETERNAL: ALPHA + EMA50 swing backtest

Generated 08 Dec 2026 06:58 by `backtest.py`. Daily candles from Yahoo Finance (ETERNAL.NS, benchmark NIFTY 50). Test period **03 Jan 2022 – 04 Dec 2026**. Fills at the close; no brokerage or taxes.

## Current status

- **Holding** since 26 Oct 2026 at 325.55: +14.1% at 371.45.
- EMA50 (exit level): 348.41; the close is +6.61% from it.
- ALPHA (RS 123 ignored): red: MACD Hist, RS 21, VWAP. Checklist: 6/8.

| Condition | 04 Dec 2026 (close 371.45) |
|---|---|
| **ALPHA boxes** | |
| MACD Hist | ❌ -0.73 |
| RSI (14) > 50 | ✅ 58.1 |
| ADX: DI+ > DI- | ✅ DI+ 25.9 / DI- 12.8 (ADX 31) |
| RS 123 | ➖ +34.60% (ignored) |
| RS 65 | ✅ +6.53% |
| RS 21 | ❌ -1.51% |
| EMA9 | ✅ 371.44 (+0.00%) |
| EMA21 | ✅ 364.10 (+2.02%) |
| EMA50 | ✅ 348.41 (+6.61%) |
| EMA100 | ✅ 329.51 (+12.73%) |
| EMA200 | ✅ 309.01 (+20.21%) |
| VWAP | ❌ -0.67% |
| **ALPHA without RS 123** | red: MACD Hist, RS 21, VWAP |
| **8-condition checklist** | |
| RS 21 > 0 | ❌ -1.51% |
| RS 51 > 0 | ✅ +3.24% |
| Close > EMA10 | ✅ 370.95 |
| Close > EMA20 | ✅ 364.75 |
| Close > EMA50 | ✅ 348.41 |
| MACD > 0 | ✅ 8.92 |
| ADX > 25 | ✅ 30.5 |
| RSI > 60 | ❌ 58.1 |
| **Checklist** | 6/8 |

## Results

| Version | Trades | Winners | Total | Best | Worst | Days in market |
|---|---|---|---|---|---|---|
| ALPHA green (official): buy on ALPHA green + RSI > 60 every time, exit 1% below EMA50 | 7 | 5 | **+421.5%** | +176.0% | -3.2% | 594 of 1216 |
| Your system: ALPHA entry, exit below EMA50, re-enter 1 close above | 25 | 7 | **+413.9%** | +179.8% | -4.0% | 663 of 1216 |
| B: re-enter only when ALPHA is green again | 7 | 6 | **+503.6%** | +179.8% | -1.2% | 582 of 1216 |
| C: your 8-condition checklist for entry and re-entry | 5 | 5 | **+321.2%** | +212.0% | +0.1% | 476 of 1216 |
| E: re-enter after 2 closes above EMA50 | 20 | 6 | **+378.0%** | +179.8% | -6.1% | 639 of 1216 |
| F: exit only on a close more than 1% below EMA50 | 18 | 7 | **+476.3%** | +176.0% | -4.0% | 675 of 1216 |
| G: E + F (2 closes to re-enter, 1% exit buffer) | 15 | 6 | **+441.7%** | +176.0% | -6.1% | 658 of 1216 |
| Buy and hold | — | — | **+162.8%** | — | — | 1216 of 1216 |

## Trades: your system

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 28 Apr 2023 | 64.90 | ALPHA green | 28 May 2024 | 181.60 | **+179.8%** | 264 |
| 2 | 29 May 2024 | 183.35 | close back above EMA50 | 30 May 2024 | 180.60 | -1.5% | 1 |
| 3 | 05 Jun 2024 | 183.80 | close back above EMA50 | 12 Jun 2024 | 179.65 | -2.3% | 5 |
| 4 | 13 Jun 2024 | 184.94 | close back above EMA50 | 18 Oct 2024 | 257.45 | **+39.2%** | 87 |
| 5 | 21 Oct 2024 | 265.70 | close back above EMA50 | 22 Oct 2024 | 256.35 | -3.5% | 1 |
| 6 | 23 Oct 2024 | 264.05 | close back above EMA50 | 24 Oct 2024 | 254.30 | -3.7% | 1 |
| 7 | 11 Nov 2024 | 258.62 | close back above EMA50 | 13 Nov 2024 | 258.40 | -0.1% | 2 |
| 8 | 14 Nov 2024 | 269.66 | close back above EMA50 | 23 Dec 2024 | 273.95 | +1.6% | 25 |
| 9 | 30 Dec 2024 | 282.10 | close back above EMA50 | 03 Jan 2025 | 272.85 | -3.3% | 4 |
| 10 | 16 Apr 2025 | 222.08 | close back above EMA50 | 20 May 2025 | 228.28 | +2.8% | 22 |
| 11 | 21 May 2025 | 229.97 | close back above EMA50 | 26 May 2025 | 226.80 | -1.4% | 3 |
| 12 | 30 May 2025 | 238.31 | close back above EMA50 | 31 Oct 2025 | 317.75 | **+33.3%** | 106 |
| 13 | 13 Jan 2026 | 294.55 | close back above EMA50 | 16 Jan 2026 | 287.70 | -2.3% | 3 |
| 14 | 04 Feb 2026 | 294.15 | close back above EMA50 | 06 Feb 2026 | 283.55 | -3.6% | 2 |
| 15 | 09 Feb 2026 | 288.85 | close back above EMA50 | 13 Feb 2026 | 285.20 | -1.3% | 4 |
| 16 | 16 Apr 2026 | 252.70 | close back above EMA50 | 30 Apr 2026 | 247.03 | -2.2% | 10 |
| 17 | 04 May 2026 | 251.90 | close back above EMA50 | 05 May 2026 | 248.47 | -1.4% | 1 |
| 18 | 06 May 2026 | 256.05 | close back above EMA50 | 11 May 2026 | 245.87 | -4.0% | 3 |
| 19 | 26 May 2026 | 250.17 | close back above EMA50 | 01 Jun 2026 | 248.10 | -0.8% | 3 |
| 20 | 02 Jun 2026 | 250.75 | close back above EMA50 | 03 Jun 2026 | 247.00 | -1.5% | 1 |
| 21 | 04 Jun 2026 | 254.35 | close back above EMA50 | 08 Jun 2026 | 248.30 | -2.4% | 2 |
| 22 | 15 Jun 2026 | 252.00 | close back above EMA50 | 01 Oct 2026 | 313.90 | **+24.6%** | 76 |
| 23 | 05 Oct 2026 | 320.80 | close back above EMA50 | 14 Oct 2026 | 316.00 | -1.5% | 7 |
| 24 | 15 Oct 2026 | 323.00 | close back above EMA50 | 21 Oct 2026 | 312.35 | -3.3% | 3 |
| 25 | 26 Oct 2026 | 325.55 | close back above EMA50 | **open** (04 Dec 2026) | 371.45 | **+14.1%** | 27 |

## EMA50 crossovers and when each signal confirmed

| Crossed above EMA50 | Close | ALPHA red that day (RS 123 ignored) | ALPHA all green | 8-condition checklist | High in next 40 days | Low in next 40 days |
|---|---|---|---|---|---|---|
| 03 Jan 2022 | 141.35 | ADX: DI+ > DI-, RS 21 | — | — | 142.45 (+0.8%, 03 Jan 2022) | -46.4% |
| 31 May 2022 | 74.65 | RS 65, EMA100, EMA200 | — | — | 79.80 (+6.9%, 01 Jun 2022) | -38.4% |
| 24 Jun 2022 | 70.50 | RS 65, EMA100, EMA200 | — | — | 72.70 (+3.1%, 27 Jun 2022) | -42.4% |
| 11 Aug 2022 | 57.90 | RS 65, RS 21, EMA100, EMA200 | — | — | 70.20 (+21.2%, 07 Oct 2022) | -2.7% |
| 01 Sep 2022 | 62.45 | MACD Hist, RS 65, EMA100, EMA200 | — | — | 70.20 (+12.4%, 07 Oct 2022) | -8.8% |
| 06 Sep 2022 | 59.70 | MACD Hist, RS 65, EMA9, EMA100, EMA200 | — | — | 70.20 (+17.6%, 07 Oct 2022) | -4.6% |
| 08 Sep 2022 | 61.35 | MACD Hist, RS 65, EMA100, EMA200 | — | — | 70.20 (+14.4%, 07 Oct 2022) | -7.2% |
| 29 Sep 2022 | 61.20 | MACD Hist, ADX: DI+ > DI-, RS 65, EMA100, EMA200 | — | — | 75.45 (+23.3%, 14 Nov 2022) | -3.8% |
| 17 Oct 2022 | 62.65 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 65, EMA9, EMA21, EMA100, EMA200, VWAP | — | — | 75.45 (+20.4%, 14 Nov 2022) | -2.9% |
| 24 Oct 2022 | 62.35 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA9, EMA21, EMA100, EMA200 | — | — | 75.45 (+21.0%, 14 Nov 2022) | -1.5% |
| 04 Nov 2022 | 63.00 | MACD Hist, RS 21, EMA100, EMA200 | — | — | 75.45 (+19.8%, 14 Nov 2022) | -15.6% |
| 25 Nov 2022 | 64.00 | MACD Hist, RSI (14) > 50, RS 65, RS 21, EMA9, EMA21, EMA100, EMA200 | — | — | 69.00 (+7.8%, 05 Dec 2022) | -23.7% |
| 30 Nov 2022 | 65.25 | MACD Hist, RS 65, RS 21, EMA200 | — | — | 69.00 (+5.7%, 05 Dec 2022) | -25.1% |
| 12 Dec 2022 | 64.40 | MACD Hist, RSI (14) > 50, RS 21, EMA9, EMA21, EMA100, EMA200, VWAP | — | — | 65.45 (+1.6%, 14 Dec 2022) | -31.1% |
| 20 Feb 2023 | 54.60 | RS 65, EMA100, EMA200 | — | — | 56.75 (+3.9%, 24 Feb 2023) | -10.3% |
| 23 Feb 2023 | 54.95 | RS 65, EMA100, EMA200 | — | 26 Apr 2023 at 58.20 | 60.60 (+10.3%, 25 Apr 2023) | -10.8% |
| 01 Mar 2023 | 54.95 | RS 65, EMA100, EMA200 | 28 Apr 2023 at 64.90 | 26 Apr 2023 at 58.20 | 66.00 (+20.1%, 28 Apr 2023) | -10.8% |
| 08 Mar 2023 | 54.80 | ADX: DI+ > DI-, RS 65, EMA100, EMA200 | 28 Apr 2023 at 64.90 | 26 Apr 2023 at 58.20 | 66.70 (+21.7%, 05 May 2023) | -10.6% |
| 17 Mar 2023 | 54.90 | MACD Hist, RS 65, EMA100, EMA200 | 28 Apr 2023 at 64.90 | 26 Apr 2023 at 58.20 | 66.70 (+21.5%, 05 May 2023) | -10.7% |
| 10 Apr 2023 | 53.95 | RS 65, EMA100, EMA200 | 28 Apr 2023 at 64.90 | 26 Apr 2023 at 58.20 | 73.20 (+35.7%, 02 Jun 2023) | -4.0% |
| 29 May 2024 | 183.35 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA9, EMA21 | 25 Jun 2024 at 202.27 | — | 232.00 (+26.5%, 15 Jul 2024) | -20.2% |
| 05 Jun 2024 | 183.80 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA21 | 25 Jun 2024 at 202.27 | — | 238.00 (+29.5%, 01 Aug 2024) | -9.3% |
| 13 Jun 2024 | 184.94 | ADX: DI+ > DI-, RS 21 | 25 Jun 2024 at 202.27 | 06 Aug 2024 at 249.08 | 278.70 (+50.7%, 02 Aug 2024) | -2.6% |
| 21 Oct 2024 | 265.70 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA9, EMA21 | 14 Nov 2024 at 269.66 | — | 304.70 (+14.7%, 09 Dec 2024) | -9.9% |
| 23 Oct 2024 | 264.05 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA9, EMA21, VWAP | 14 Nov 2024 at 269.66 | — | 304.70 (+15.4%, 09 Dec 2024) | -9.3% |
| 11 Nov 2024 | 258.62 | ADX: DI+ > DI-, RS 65, RS 21 | 14 Nov 2024 at 269.66 | — | 304.70 (+17.8%, 09 Dec 2024) | -5.7% |
| 14 Nov 2024 | 269.66 | none (all green) | 14 Nov 2024 at 269.66 | — | 304.70 (+13.0%, 09 Dec 2024) | -16.1% |
| 30 Dec 2024 | 282.10 | MACD Hist, RS 21 | — | — | 291.60 (+3.4%, 30 Dec 2024) | -27.7% |
| 16 Apr 2025 | 222.08 | RS 65, EMA100, EMA200 | 29 Apr 2025 at 231.11 | — | 264.00 (+18.9%, 06 Jun 2025) | -1.7% |
| 21 May 2025 | 229.97 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 65, RS 21, EMA9, EMA21, EMA100, VWAP | 04 Jun 2025 at 245.68 | 30 Jun 2025 at 264.15 | 277.75 (+20.8%, 14 Jul 2025) | -3.9% |
| 30 May 2025 | 238.31 | MACD Hist, RS 65 | 04 Jun 2025 at 245.68 | 30 Jun 2025 at 264.15 | 314.45 (+31.9%, 24 Jul 2025) | -4.9% |
| 13 Jan 2026 | 294.55 | RS 65, EMA100 | — | — | 308.55 (+4.8%, 10 Feb 2026) | -25.4% |
| 04 Feb 2026 | 294.15 | RS 65 | — | — | 308.55 (+4.9%, 10 Feb 2026) | -27.7% |
| 09 Feb 2026 | 288.85 | RS 65, EMA100 | — | — | 308.55 (+6.8%, 10 Feb 2026) | -26.4% |
| 16 Apr 2026 | 252.70 | RS 65, EMA100, EMA200 | — | — | 265.40 (+5.0%, 29 Apr 2026) | -7.6% |
| 04 May 2026 | 251.90 | ADX: DI+ > DI-, RS 65, EMA9, EMA100, EMA200 | 19 Jun 2026 at 264.30 | — | 267.50 (+6.2%, 22 Jun 2026) | -7.3% |
| 06 May 2026 | 256.05 | MACD Hist, ADX: DI+ > DI-, EMA100, EMA200 | 19 Jun 2026 at 264.30 | — | 285.95 (+11.7%, 02 Jul 2026) | -8.8% |
| 26 May 2026 | 250.17 | MACD Hist, RS 65, RS 21, EMA100, EMA200 | 19 Jun 2026 at 264.30 | 07 Jul 2026 at 289.40 | 300.35 (+20.1%, 09 Jul 2026) | -6.4% |
| 02 Jun 2026 | 250.75 | ADX: DI+ > DI-, EMA100, EMA200, VWAP | 19 Jun 2026 at 264.30 | 07 Jul 2026 at 289.40 | 310.00 (+23.6%, 28 Jul 2026) | -6.6% |
| 04 Jun 2026 | 254.35 | EMA100, EMA200 | 19 Jun 2026 at 264.30 | 07 Jul 2026 at 289.40 | 316.35 (+24.4%, 29 Jul 2026) | -7.9% |
| 15 Jun 2026 | 252.00 | MACD Hist, EMA100, EMA200 | 19 Jun 2026 at 264.30 | 07 Jul 2026 at 289.40 | 319.70 (+26.9%, 06 Aug 2026) | -1.6% |
| 05 Oct 2026 | 320.80 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, EMA9, EMA21 | 29 Oct 2026 at 337.85 | 16 Nov 2026 at 371.10 | 382.00 (+19.1%, 01 Dec 2026) | -5.9% |
| 15 Oct 2026 | 323.00 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, EMA21 | 29 Oct 2026 at 337.85 | 16 Nov 2026 at 371.10 | 382.00 (+18.3%, 01 Dec 2026) | -6.6% |
| 26 Oct 2026 | 325.55 | MACD Hist, ADX: DI+ > DI-, RS 21 | 29 Oct 2026 at 337.85 | 16 Nov 2026 at 371.10 | 382.00 (+17.3%, 01 Dec 2026) | -3.7% |

<details><summary>Trades: ALPHA green (official): buy on ALPHA green + RSI > 60 every time, exit 1% below EMA50</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 28 Apr 2023 | 64.90 | ALPHA green + RSI > 60 | 31 May 2024 | 179.15 | **+176.0%** | 267 |
| 2 | 25 Jun 2024 | 202.27 | ALPHA green + RSI > 60 again | 18 Oct 2024 | 257.45 | **+27.3%** | 80 |
| 3 | 26 Nov 2024 | 280.11 | ALPHA green + RSI > 60 again | 27 Dec 2024 | 271.25 | -3.2% | 22 |
| 4 | 02 May 2025 | 234.10 | ALPHA green + RSI > 60 again | 26 May 2025 | 226.80 | -3.1% | 16 |
| 5 | 05 Jun 2025 | 256.56 | ALPHA green + RSI > 60 again | 31 Oct 2025 | 317.75 | **+23.9%** | 102 |
| 6 | 19 Jun 2026 | 264.30 | ALPHA green + RSI > 60 again | 21 Oct 2026 | 312.35 | **+18.2%** | 84 |
| 7 | 30 Oct 2026 | 343.65 | ALPHA green + RSI > 60 again | **open** (04 Dec 2026) | 371.45 | +8.1% | 23 |

</details>

<details><summary>Trades: B: re-enter only when ALPHA is green again</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 28 Apr 2023 | 64.90 | ALPHA green | 28 May 2024 | 181.60 | **+179.8%** | 264 |
| 2 | 25 Jun 2024 | 202.27 | ALPHA green again | 18 Oct 2024 | 257.45 | **+27.3%** | 80 |
| 3 | 14 Nov 2024 | 269.66 | ALPHA green again | 23 Dec 2024 | 273.95 | +1.6% | 25 |
| 4 | 29 Apr 2025 | 231.11 | ALPHA green again | 20 May 2025 | 228.28 | -1.2% | 14 |
| 5 | 04 Jun 2025 | 245.68 | ALPHA green again | 31 Oct 2025 | 317.75 | **+29.3%** | 103 |
| 6 | 19 Jun 2026 | 264.30 | ALPHA green again | 01 Oct 2026 | 313.90 | **+18.8%** | 72 |
| 7 | 29 Oct 2026 | 337.85 | ALPHA green again | **open** (04 Dec 2026) | 371.45 | +9.9% | 24 |

</details>

<details><summary>Trades: C: your 8-condition checklist for entry and re-entry</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 26 Apr 2023 | 58.20 | 8 conditions met | 28 May 2024 | 181.60 | **+212.0%** | 266 |
| 2 | 06 Aug 2024 | 249.08 | 8 conditions met | 18 Oct 2024 | 257.45 | +3.4% | 51 |
| 3 | 30 Jun 2025 | 264.15 | 8 conditions met | 31 Oct 2025 | 317.75 | **+20.3%** | 85 |
| 4 | 07 Jul 2026 | 289.40 | 8 conditions met | 01 Oct 2026 | 313.90 | +8.5% | 61 |
| 5 | 16 Nov 2026 | 371.10 | 8 conditions met | **open** (04 Dec 2026) | 371.45 | +0.1% | 13 |

</details>

<details><summary>Trades: E: re-enter after 2 closes above EMA50</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 28 Apr 2023 | 64.90 | ALPHA green | 28 May 2024 | 181.60 | **+179.8%** | 264 |
| 2 | 06 Jun 2024 | 183.65 | 2 closes above EMA50 | 12 Jun 2024 | 179.65 | -2.2% | 4 |
| 3 | 14 Jun 2024 | 186.24 | 2 closes above EMA50 | 18 Oct 2024 | 257.45 | **+38.2%** | 86 |
| 4 | 12 Nov 2024 | 260.99 | 2 closes above EMA50 | 13 Nov 2024 | 258.40 | -1.0% | 1 |
| 5 | 18 Nov 2024 | 270.79 | 2 closes above EMA50 | 23 Dec 2024 | 273.95 | +1.2% | 24 |
| 6 | 31 Dec 2024 | 278.05 | 2 closes above EMA50 | 03 Jan 2025 | 272.85 | -1.9% | 3 |
| 7 | 17 Apr 2025 | 231.60 | 2 closes above EMA50 | 20 May 2025 | 228.28 | -1.4% | 21 |
| 8 | 22 May 2025 | 229.02 | 2 closes above EMA50 | 26 May 2025 | 226.80 | -1.0% | 2 |
| 9 | 02 Jun 2025 | 241.20 | 2 closes above EMA50 | 31 Oct 2025 | 317.75 | **+31.7%** | 105 |
| 10 | 14 Jan 2026 | 299.25 | 2 closes above EMA50 | 16 Jan 2026 | 287.70 | -3.9% | 2 |
| 11 | 05 Feb 2026 | 286.85 | 2 closes above EMA50 | 06 Feb 2026 | 283.55 | -1.2% | 1 |
| 12 | 10 Feb 2026 | 303.80 | 2 closes above EMA50 | 13 Feb 2026 | 285.20 | -6.1% | 3 |
| 13 | 17 Apr 2026 | 252.61 | 2 closes above EMA50 | 30 Apr 2026 | 247.03 | -2.2% | 9 |
| 14 | 07 May 2026 | 257.42 | 2 closes above EMA50 | 11 May 2026 | 245.87 | -4.5% | 2 |
| 15 | 27 May 2026 | 256.51 | 2 closes above EMA50 | 01 Jun 2026 | 248.10 | -3.3% | 2 |
| 16 | 05 Jun 2026 | 256.50 | 2 closes above EMA50 | 08 Jun 2026 | 248.30 | -3.2% | 1 |
| 17 | 16 Jun 2026 | 253.60 | 2 closes above EMA50 | 01 Oct 2026 | 313.90 | **+23.8%** | 75 |
| 18 | 06 Oct 2026 | 329.00 | 2 closes above EMA50 | 14 Oct 2026 | 316.00 | -4.0% | 6 |
| 19 | 16 Oct 2026 | 325.30 | 2 closes above EMA50 | 21 Oct 2026 | 312.35 | -4.0% | 2 |
| 20 | 27 Oct 2026 | 331.00 | 2 closes above EMA50 | **open** (04 Dec 2026) | 371.45 | **+12.2%** | 26 |

</details>

<details><summary>Trades: F: exit only on a close more than 1% below EMA50</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 28 Apr 2023 | 64.90 | ALPHA green | 31 May 2024 | 179.15 | **+176.0%** | 267 |
| 2 | 05 Jun 2024 | 183.80 | close back above EMA50 | 12 Jun 2024 | 179.65 | -2.3% | 5 |
| 3 | 13 Jun 2024 | 184.94 | close back above EMA50 | 18 Oct 2024 | 257.45 | **+39.2%** | 87 |
| 4 | 21 Oct 2024 | 265.70 | close back above EMA50 | 22 Oct 2024 | 256.35 | -3.5% | 1 |
| 5 | 23 Oct 2024 | 264.05 | close back above EMA50 | 24 Oct 2024 | 254.30 | -3.7% | 1 |
| 6 | 11 Nov 2024 | 258.62 | close back above EMA50 | 27 Dec 2024 | 271.25 | +4.9% | 31 |
| 7 | 30 Dec 2024 | 282.10 | close back above EMA50 | 03 Jan 2025 | 272.85 | -3.3% | 4 |
| 8 | 16 Apr 2025 | 222.08 | close back above EMA50 | 26 May 2025 | 226.80 | +2.1% | 26 |
| 9 | 30 May 2025 | 238.31 | close back above EMA50 | 31 Oct 2025 | 317.75 | **+33.3%** | 106 |
| 10 | 13 Jan 2026 | 294.55 | close back above EMA50 | 16 Jan 2026 | 287.70 | -2.3% | 3 |
| 11 | 04 Feb 2026 | 294.15 | close back above EMA50 | 06 Feb 2026 | 283.55 | -3.6% | 2 |
| 12 | 09 Feb 2026 | 288.85 | close back above EMA50 | 13 Feb 2026 | 285.20 | -1.3% | 4 |
| 13 | 16 Apr 2026 | 252.70 | close back above EMA50 | 30 Apr 2026 | 247.03 | -2.2% | 10 |
| 14 | 04 May 2026 | 251.90 | close back above EMA50 | 05 May 2026 | 248.47 | -1.4% | 1 |
| 15 | 06 May 2026 | 256.05 | close back above EMA50 | 11 May 2026 | 245.87 | -4.0% | 3 |
| 16 | 26 May 2026 | 250.17 | close back above EMA50 | 09 Jun 2026 | 245.65 | -1.8% | 9 |
| 17 | 15 Jun 2026 | 252.00 | close back above EMA50 | 21 Oct 2026 | 312.35 | **+23.9%** | 88 |
| 18 | 26 Oct 2026 | 325.55 | close back above EMA50 | **open** (04 Dec 2026) | 371.45 | **+14.1%** | 27 |

</details>

<details><summary>Trades: G: E + F (2 closes to re-enter, 1% exit buffer)</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 28 Apr 2023 | 64.90 | ALPHA green | 31 May 2024 | 179.15 | **+176.0%** | 267 |
| 2 | 06 Jun 2024 | 183.65 | 2 closes above EMA50 | 12 Jun 2024 | 179.65 | -2.2% | 4 |
| 3 | 14 Jun 2024 | 186.24 | 2 closes above EMA50 | 18 Oct 2024 | 257.45 | **+38.2%** | 86 |
| 4 | 12 Nov 2024 | 260.99 | 2 closes above EMA50 | 27 Dec 2024 | 271.25 | +3.9% | 30 |
| 5 | 31 Dec 2024 | 278.05 | 2 closes above EMA50 | 03 Jan 2025 | 272.85 | -1.9% | 3 |
| 6 | 17 Apr 2025 | 231.60 | 2 closes above EMA50 | 26 May 2025 | 226.80 | -2.1% | 25 |
| 7 | 02 Jun 2025 | 241.20 | 2 closes above EMA50 | 31 Oct 2025 | 317.75 | **+31.7%** | 105 |
| 8 | 14 Jan 2026 | 299.25 | 2 closes above EMA50 | 16 Jan 2026 | 287.70 | -3.9% | 2 |
| 9 | 05 Feb 2026 | 286.85 | 2 closes above EMA50 | 06 Feb 2026 | 283.55 | -1.2% | 1 |
| 10 | 10 Feb 2026 | 303.80 | 2 closes above EMA50 | 13 Feb 2026 | 285.20 | -6.1% | 3 |
| 11 | 17 Apr 2026 | 252.61 | 2 closes above EMA50 | 30 Apr 2026 | 247.03 | -2.2% | 9 |
| 12 | 07 May 2026 | 257.42 | 2 closes above EMA50 | 11 May 2026 | 245.87 | -4.5% | 2 |
| 13 | 27 May 2026 | 256.51 | 2 closes above EMA50 | 09 Jun 2026 | 245.65 | -4.2% | 8 |
| 14 | 16 Jun 2026 | 253.60 | 2 closes above EMA50 | 21 Oct 2026 | 312.35 | **+23.2%** | 87 |
| 15 | 27 Oct 2026 | 331.00 | 2 closes above EMA50 | **open** (04 Dec 2026) | 371.45 | **+12.2%** | 26 |

</details>

