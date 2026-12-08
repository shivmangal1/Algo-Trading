# ATHERENERG: ALPHA + EMA50 swing backtest

Generated 08 Dec 2026 06:58 by `backtest.py`. Daily candles from Yahoo Finance (ATHERENERG.NS, benchmark NIFTY 50). Test period **06 May 2025 – 04 Dec 2026**. Fills at the close; no brokerage or taxes.

## Current status

- **Holding** since 26 Oct 2026 at 1,575.00: +23.6% at 1,947.00.
- EMA50 (exit level): 1,744.41; the close is +11.61% from it.
- ALPHA (RS 123 ignored): red: MACD Hist, VWAP. Checklist: 7/8.

| Condition | 04 Dec 2026 (close 1,947.00) |
|---|---|
| **ALPHA boxes** | |
| MACD Hist | ❌ -9.71 |
| RSI (14) > 50 | ✅ 59.7 |
| ADX: DI+ > DI- | ✅ DI+ 28.0 / DI- 15.8 (ADX 37) |
| RS 123 | ➖ +74.79% (ignored) |
| RS 65 | ✅ +13.32% |
| RS 21 | ✅ +0.50% |
| EMA9 | ✅ 1,942.71 (+0.22%) |
| EMA21 | ✅ 1,883.47 (+3.37%) |
| EMA50 | ✅ 1,744.41 (+11.61%) |
| EMA100 | ✅ 1,568.45 (+24.13%) |
| EMA200 | ✅ 1,307.63 (+48.90%) |
| VWAP | ❌ -0.80% |
| **ALPHA without RS 123** | red: MACD Hist, VWAP |
| **8-condition checklist** | |
| RS 21 > 0 | ✅ +0.50% |
| RS 51 > 0 | ✅ +7.85% |
| Close > EMA10 | ✅ 1,939.18 |
| Close > EMA20 | ✅ 1,889.09 |
| Close > EMA50 | ✅ 1,744.41 |
| MACD > 0 | ✅ 75.21 |
| ADX > 25 | ✅ 36.6 |
| RSI > 60 | ❌ 59.7 |
| **Checklist** | 7/8 |

## Results

| Version | Trades | Winners | Total | Best | Worst | Days in market |
|---|---|---|---|---|---|---|
| ALPHA green (official): buy on ALPHA green + RSI > 60 every time, exit 1% below EMA50 | 4 | 3 | **+129.9%** | +87.5% | -3.2% | 251 of 394 |
| Your system: ALPHA entry, exit below EMA50, re-enter 1 close above | 8 | 4 | **+162.9%** | +109.1% | -4.2% | 261 of 394 |
| B: re-enter only when ALPHA is green again | 5 | 3 | **+159.4%** | +101.0% | -4.2% | 243 of 394 |
| C: your 8-condition checklist for entry and re-entry | 4 | 3 | **+224.1%** | +83.5% | -3.1% | 251 of 394 |
| E: re-enter after 2 closes above EMA50 | 6 | 3 | **+153.0%** | +107.3% | -3.2% | 254 of 394 |
| F: exit only on a close more than 1% below EMA50 | 6 | 3 | **+147.3%** | +102.2% | -5.7% | 267 of 394 |
| G: E + F (2 closes to re-enter, 1% exit buffer) | 5 | 3 | **+134.3%** | +100.4% | -4.7% | 262 of 394 |
| Buy and hold | — | — | **+544.1%** | — | — | 394 of 394 |

## Trades: your system

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 24 Sep 2025 | 581.85 | ALPHA green | 10 Dec 2025 | 644.75 | **+10.8%** | 52 |
| 2 | 11 Dec 2025 | 646.45 | close back above EMA50 | 12 Dec 2025 | 645.10 | -0.2% | 1 |
| 3 | 15 Dec 2025 | 685.25 | close back above EMA50 | 08 Jan 2026 | 672.70 | -1.8% | 17 |
| 4 | 03 Feb 2026 | 675.90 | close back above EMA50 | 05 Mar 2026 | 684.30 | +1.2% | 21 |
| 5 | 10 Mar 2026 | 695.75 | close back above EMA50 | 28 Sep 2026 | 1,454.90 | **+109.1%** | 136 |
| 6 | 07 Oct 2026 | 1,455.00 | close back above EMA50 | 08 Oct 2026 | 1,406.00 | -3.4% | 1 |
| 7 | 12 Oct 2026 | 1,511.00 | close back above EMA50 | 21 Oct 2026 | 1,447.20 | -4.2% | 6 |
| 8 | 26 Oct 2026 | 1,575.00 | close back above EMA50 | **open** (04 Dec 2026) | 1,947.00 | **+23.6%** | 27 |

## EMA50 crossovers and when each signal confirmed

| Crossed above EMA50 | Close | ALPHA red that day (RS 123 ignored) | ALPHA all green | 8-condition checklist | High in next 40 days | Low in next 40 days |
|---|---|---|---|---|---|---|
| 14 Jul 2025 | 344.00 | RS 65, EMA100 | — | 17 Jul 2025 at 351.30 | 603.00 (+75.3%, 09 Sep 2025) | -4.3% |
| 11 Dec 2025 | 646.45 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, EMA9, EMA21 | 19 Dec 2025 at 701.95 | 06 Feb 2026 at 706.10 | 764.90 (+18.3%, 01 Jan 2026) | -8.9% |
| 15 Dec 2025 | 685.25 | MACD Hist | 19 Dec 2025 at 701.95 | 06 Feb 2026 at 706.10 | 764.90 (+11.6%, 01 Jan 2026) | -14.0% |
| 03 Feb 2026 | 675.90 | RS 65, RS 21 | 04 Feb 2026 at 696.05 | 06 Feb 2026 at 706.10 | 805.00 (+19.1%, 30 Mar 2026) | -7.4% |
| 10 Mar 2026 | 695.75 | MACD Hist, ADX: DI+ > DI- | 17 Mar 2026 at 723.75 | 16 Apr 2026 at 866.10 | 989.40 (+42.2%, 11 May 2026) | -2.6% |
| 07 Oct 2026 | 1,455.00 | MACD Hist, RSI (14) > 50, RS 21, EMA9, EMA21, VWAP | 26 Oct 2026 at 1,575.00 | 03 Nov 2026 at 1,795.00 | 2,021.50 (+38.9%, 16 Nov 2026) | -7.5% |
| 12 Oct 2026 | 1,511.00 | MACD Hist | 26 Oct 2026 at 1,575.00 | 03 Nov 2026 at 1,795.00 | 2,021.50 (+33.8%, 16 Nov 2026) | -10.9% |
| 26 Oct 2026 | 1,575.00 | none (all green) | 26 Oct 2026 at 1,575.00 | 03 Nov 2026 at 1,795.00 | 2,021.50 (+28.3%, 16 Nov 2026) | -14.6% |

<details><summary>Trades: ALPHA green (official): buy on ALPHA green + RSI > 60 every time, exit 1% below EMA50</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 24 Sep 2025 | 581.85 | ALPHA green + RSI > 60 | 09 Jan 2026 | 633.30 | +8.8% | 73 |
| 2 | 04 Feb 2026 | 696.05 | ALPHA green + RSI > 60 again | 06 Mar 2026 | 674.05 | -3.2% | 21 |
| 3 | 18 Mar 2026 | 750.20 | ALPHA green + RSI > 60 again | 29 Sep 2026 | 1,407.00 | **+87.5%** | 131 |
| 4 | 27 Oct 2026 | 1,674.00 | ALPHA green + RSI > 60 again | **open** (04 Dec 2026) | 1,947.00 | **+16.3%** | 26 |

</details>

<details><summary>Trades: B: re-enter only when ALPHA is green again</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 24 Sep 2025 | 581.85 | ALPHA green | 10 Dec 2025 | 644.75 | **+10.8%** | 52 |
| 2 | 19 Dec 2025 | 701.95 | ALPHA green again | 08 Jan 2026 | 672.70 | -4.2% | 13 |
| 3 | 04 Feb 2026 | 696.05 | ALPHA green again | 05 Mar 2026 | 684.30 | -1.7% | 20 |
| 4 | 17 Mar 2026 | 723.75 | ALPHA green again | 28 Sep 2026 | 1,454.90 | **+101.0%** | 131 |
| 5 | 26 Oct 2026 | 1,575.00 | ALPHA green again | **open** (04 Dec 2026) | 1,947.00 | **+23.6%** | 27 |

</details>

<details><summary>Trades: C: your 8-condition checklist for entry and re-entry</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 17 Jul 2025 | 351.30 | 8 conditions met | 10 Dec 2025 | 644.75 | **+83.5%** | 99 |
| 2 | 06 Feb 2026 | 706.10 | 8 conditions met | 05 Mar 2026 | 684.30 | -3.1% | 18 |
| 3 | 16 Apr 2026 | 866.10 | 8 conditions met | 28 Sep 2026 | 1,454.90 | **+68.0%** | 113 |
| 4 | 03 Nov 2026 | 1,795.00 | 8 conditions met | **open** (04 Dec 2026) | 1,947.00 | +8.5% | 21 |

</details>

<details><summary>Trades: E: re-enter after 2 closes above EMA50</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 24 Sep 2025 | 581.85 | ALPHA green | 10 Dec 2025 | 644.75 | **+10.8%** | 52 |
| 2 | 16 Dec 2025 | 676.05 | 2 closes above EMA50 | 08 Jan 2026 | 672.70 | -0.5% | 16 |
| 3 | 04 Feb 2026 | 696.05 | 2 closes above EMA50 | 05 Mar 2026 | 684.30 | -1.7% | 20 |
| 4 | 11 Mar 2026 | 702.00 | 2 closes above EMA50 | 28 Sep 2026 | 1,454.90 | **+107.3%** | 135 |
| 5 | 13 Oct 2026 | 1,494.90 | 2 closes above EMA50 | 21 Oct 2026 | 1,447.20 | -3.2% | 5 |
| 6 | 27 Oct 2026 | 1,674.00 | 2 closes above EMA50 | **open** (04 Dec 2026) | 1,947.00 | **+16.3%** | 26 |

</details>

<details><summary>Trades: F: exit only on a close more than 1% below EMA50</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 24 Sep 2025 | 581.85 | ALPHA green | 09 Jan 2026 | 633.30 | +8.8% | 73 |
| 2 | 03 Feb 2026 | 675.90 | close back above EMA50 | 06 Mar 2026 | 674.05 | -0.3% | 22 |
| 3 | 10 Mar 2026 | 695.75 | close back above EMA50 | 29 Sep 2026 | 1,407.00 | **+102.2%** | 137 |
| 4 | 07 Oct 2026 | 1,455.00 | close back above EMA50 | 08 Oct 2026 | 1,406.00 | -3.4% | 1 |
| 5 | 12 Oct 2026 | 1,511.00 | close back above EMA50 | 22 Oct 2026 | 1,425.30 | -5.7% | 7 |
| 6 | 26 Oct 2026 | 1,575.00 | close back above EMA50 | **open** (04 Dec 2026) | 1,947.00 | **+23.6%** | 27 |

</details>

<details><summary>Trades: G: E + F (2 closes to re-enter, 1% exit buffer)</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 24 Sep 2025 | 581.85 | ALPHA green | 09 Jan 2026 | 633.30 | +8.8% | 73 |
| 2 | 04 Feb 2026 | 696.05 | 2 closes above EMA50 | 06 Mar 2026 | 674.05 | -3.2% | 21 |
| 3 | 11 Mar 2026 | 702.00 | 2 closes above EMA50 | 29 Sep 2026 | 1,407.00 | **+100.4%** | 136 |
| 4 | 13 Oct 2026 | 1,494.90 | 2 closes above EMA50 | 22 Oct 2026 | 1,425.30 | -4.7% | 6 |
| 5 | 27 Oct 2026 | 1,674.00 | 2 closes above EMA50 | **open** (04 Dec 2026) | 1,947.00 | **+16.3%** | 26 |

</details>

