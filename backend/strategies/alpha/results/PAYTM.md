# PAYTM: ALPHA + EMA50 swing backtest

Generated 08 Dec 2026 06:58 by `backtest.py`. Daily candles from Yahoo Finance (PAYTM.NS, benchmark NIFTY 50). Test period **01 Jan 2025 – 04 Dec 2026**. Fills at the close; no brokerage or taxes.

## Current status

- **Holding** since 02 Nov 2026 at 1,650.00: +5.8% at 1,745.00.
- EMA50 (exit level): 1,727.56; the close is +1.01% from it.
- ALPHA (RS 123 ignored): red: MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 65, RS 21, EMA9, EMA21, VWAP. Checklist: 2/8.

| Condition | 04 Dec 2026 (close 1,745.00) |
|---|---|
| **ALPHA boxes** | |
| MACD Hist | ❌ -9.73 |
| RSI (14) > 50 | ❌ 48.1 |
| ADX: DI+ > DI- | ❌ DI+ 19.3 / DI- 26.2 (ADX 18) |
| RS 123 | ➖ +52.18% (ignored) |
| RS 65 | ❌ -0.57% |
| RS 21 | ❌ -6.00% |
| EMA9 | ❌ 1,771.10 (-1.47%) |
| EMA21 | ❌ 1,770.14 (-1.42%) |
| EMA50 | ✅ 1,727.56 (+1.01%) |
| EMA100 | ✅ 1,625.46 (+7.35%) |
| EMA200 | ✅ 1,472.25 (+18.53%) |
| VWAP | ❌ -1.22% |
| **ALPHA without RS 123** | red: MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 65, RS 21, EMA9, EMA21, VWAP |
| **8-condition checklist** | |
| RS 21 > 0 | ❌ -6.00% |
| RS 51 > 0 | ❌ -14.31% |
| Close > EMA10 | ❌ 1,772.25 |
| Close > EMA20 | ❌ 1,771.00 |
| Close > EMA50 | ✅ 1,727.56 |
| MACD > 0 | ✅ 8.70 |
| ADX > 25 | ❌ 18.3 |
| RSI > 60 | ❌ 48.1 |
| **Checklist** | 2/8 |

## Results

| Version | Trades | Winners | Total | Best | Worst | Days in market |
|---|---|---|---|---|---|---|
| ALPHA green (official): buy on ALPHA green + RSI > 60 every time, exit 1% below EMA50 | 6 | 2 | **+32.8%** | +34.3% | -9.4% | 272 of 477 |
| Your system: ALPHA entry, exit below EMA50, re-enter 1 close above | 21 | 6 | **+39.4%** | +43.7% | -7.2% | 309 of 477 |
| B: re-enter only when ALPHA is green again | 10 | 2 | **+15.7%** | +42.6% | -9.4% | 235 of 477 |
| C: your 8-condition checklist for entry and re-entry | 6 | 2 | **+6.0%** | +16.6% | -10.0% | 185 of 477 |
| E: re-enter after 2 closes above EMA50 | 17 | 5 | **+44.5%** | +42.6% | -7.2% | 289 of 477 |
| F: exit only on a close more than 1% below EMA50 | 13 | 4 | **+49.6%** | +43.7% | -7.7% | 322 of 477 |
| G: E + F (2 closes to re-enter, 1% exit buffer) | 11 | 5 | **+56.4%** | +42.6% | -6.9% | 308 of 477 |
| Buy and hold | — | — | **+76.7%** | — | — | 477 of 477 |

## Trades: your system

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 21 Apr 2025 | 878.15 | ALPHA green | 06 May 2025 | 814.85 | -7.2% | 10 |
| 2 | 07 May 2025 | 873.50 | close back above EMA50 | 22 May 2025 | 828.45 | -5.2% | 11 |
| 3 | 23 May 2025 | 843.95 | close back above EMA50 | 17 Jun 2025 | 865.15 | +2.5% | 17 |
| 4 | 18 Jun 2025 | 891.50 | close back above EMA50 | 19 Jun 2025 | 868.20 | -2.6% | 1 |
| 5 | 20 Jun 2025 | 871.20 | close back above EMA50 | 25 Sep 2025 | 1,141.40 | **+31.0%** | 67 |
| 6 | 01 Oct 2025 | 1,148.60 | close back above EMA50 | 25 Nov 2025 | 1,241.40 | +8.1% | 36 |
| 7 | 26 Nov 2025 | 1,286.50 | close back above EMA50 | 10 Dec 2025 | 1,268.30 | -1.4% | 10 |
| 8 | 11 Dec 2025 | 1,280.50 | close back above EMA50 | 17 Dec 2025 | 1,268.60 | -0.9% | 4 |
| 9 | 18 Dec 2025 | 1,286.10 | close back above EMA50 | 09 Jan 2026 | 1,288.60 | +0.2% | 15 |
| 10 | 14 Jan 2026 | 1,313.30 | close back above EMA50 | 20 Jan 2026 | 1,296.80 | -1.3% | 4 |
| 11 | 08 Apr 2026 | 1,112.95 | close back above EMA50 | 29 Apr 2026 | 1,104.20 | -0.8% | 14 |
| 12 | 04 May 2026 | 1,115.80 | close back above EMA50 | 05 May 2026 | 1,088.00 | -2.5% | 1 |
| 13 | 07 May 2026 | 1,197.40 | close back above EMA50 | 13 May 2026 | 1,121.80 | -6.3% | 4 |
| 14 | 14 May 2026 | 1,144.60 | close back above EMA50 | 18 May 2026 | 1,105.10 | -3.5% | 2 |
| 15 | 20 May 2026 | 1,153.50 | close back above EMA50 | 22 May 2026 | 1,112.40 | -3.6% | 2 |
| 16 | 26 May 2026 | 1,131.60 | close back above EMA50 | 29 May 2026 | 1,118.80 | -1.1% | 2 |
| 17 | 15 Jun 2026 | 1,121.40 | close back above EMA50 | 18 Jun 2026 | 1,093.90 | -2.5% | 3 |
| 18 | 25 Jun 2026 | 1,124.80 | close back above EMA50 | 23 Oct 2026 | 1,616.10 | **+43.7%** | 82 |
| 19 | 26 Oct 2026 | 1,654.70 | close back above EMA50 | 27 Oct 2026 | 1,601.60 | -3.2% | 1 |
| 20 | 29 Oct 2026 | 1,686.50 | close back above EMA50 | 30 Oct 2026 | 1,634.30 | -3.1% | 1 |
| 21 | 02 Nov 2026 | 1,650.00 | close back above EMA50 | **open** (04 Dec 2026) | 1,745.00 | +5.8% | 22 |

## EMA50 crossovers and when each signal confirmed

| Crossed above EMA50 | Close | ALPHA red that day (RS 123 ignored) | ALPHA all green | 8-condition checklist | High in next 40 days | Low in next 40 days |
|---|---|---|---|---|---|---|
| 16 Jan 2025 | 895.00 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA21 | — | — | 926.70 (+3.5%, 16 Jan 2025) | -27.2% |
| 24 Mar 2025 | 765.40 | RS 65, RS 21, EMA100 | 21 Apr 2025 at 878.15 | 11 Apr 2025 at 840.70 | 912.75 (+19.3%, 25 Apr 2025) | -2.9% |
| 07 May 2025 | 873.50 | MACD Hist | 30 May 2025 at 890.45 | 05 Jun 2025 at 941.30 | 978.00 (+12.0%, 11 Jun 2025) | -7.5% |
| 23 May 2025 | 843.95 | MACD Hist, RS 21, EMA9, EMA21 | 30 May 2025 at 890.45 | 05 Jun 2025 at 941.30 | 1,014.30 (+20.2%, 16 Jul 2025) | -2.1% |
| 18 Jun 2025 | 891.50 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, EMA9, EMA21 | 30 Jun 2025 at 924.00 | 18 Jul 2025 at 1,001.60 | 1,136.00 (+27.4%, 12 Aug 2025) | -3.6% |
| 20 Jun 2025 | 871.20 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, EMA9, EMA21, VWAP | 30 Jun 2025 at 924.00 | 18 Jul 2025 at 1,001.60 | 1,187.00 (+36.2%, 13 Aug 2025) | -1.4% |
| 01 Oct 2025 | 1,148.60 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA9, EMA21 | 09 Oct 2025 at 1,246.30 | 09 Oct 2025 at 1,246.30 | 1,353.80 (+17.9%, 10 Nov 2025) | -2.7% |
| 26 Nov 2025 | 1,286.50 | MACD Hist, ADX: DI+ > DI-, RS 65, RS 21 | 01 Dec 2025 at 1,367.80 | — | 1,381.80 (+7.4%, 02 Dec 2025) | -5.0% |
| 11 Dec 2025 | 1,280.50 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 65, RS 21, EMA9, EMA21, VWAP | 23 Dec 2025 at 1,340.30 | — | 1,357.20 (+6.0%, 05 Jan 2026) | -13.1% |
| 18 Dec 2025 | 1,286.10 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, EMA9, EMA21 | 23 Dec 2025 at 1,340.30 | — | 1,357.20 (+5.5%, 05 Jan 2026) | -14.5% |
| 14 Jan 2026 | 1,313.30 | MACD Hist, ADX: DI+ > DI- | 16 Jan 2026 at 1,342.50 | — | 1,353.80 (+3.1%, 16 Jan 2026) | -24.7% |
| 08 Apr 2026 | 1,112.95 | ADX: DI+ > DI-, RS 65, EMA100, EMA200 | 07 May 2026 at 1,197.40 | — | 1,223.00 (+9.9%, 08 May 2026) | -6.9% |
| 04 May 2026 | 1,115.80 | MACD Hist, ADX: DI+ > DI-, RS 65, EMA9, EMA100, EMA200 | 07 May 2026 at 1,197.40 | — | 1,223.00 (+9.6%, 08 May 2026) | -9.1% |
| 07 May 2026 | 1,197.40 | none (all green) | 07 May 2026 at 1,197.40 | — | 1,231.90 (+2.9%, 03 Jul 2026) | -15.3% |
| 14 May 2026 | 1,144.60 | MACD Hist, ADX: DI+ > DI-, EMA9, VWAP | 29 Jun 2026 at 1,133.10 | — | 1,359.00 (+18.7%, 10 Jul 2026) | -11.4% |
| 20 May 2026 | 1,153.50 | MACD Hist, ADX: DI+ > DI- | 29 Jun 2026 at 1,133.10 | 13 Jul 2026 at 1,386.50 | 1,407.00 (+22.0%, 15 Jul 2026) | -12.1% |
| 26 May 2026 | 1,131.60 | MACD Hist, ADX: DI+ > DI-, RS 21, EMA100 | 29 Jun 2026 at 1,133.10 | 13 Jul 2026 at 1,386.50 | 1,407.00 (+24.3%, 15 Jul 2026) | -10.4% |
| 15 Jun 2026 | 1,121.40 | RS 21, EMA100 | 29 Jun 2026 at 1,133.10 | 13 Jul 2026 at 1,386.50 | 1,598.50 (+42.5%, 10 Aug 2026) | -5.1% |
| 25 Jun 2026 | 1,124.80 | RS 21 | 29 Jun 2026 at 1,133.10 | 13 Jul 2026 at 1,386.50 | 1,657.60 (+47.4%, 14 Aug 2026) | -3.1% |
| 26 Oct 2026 | 1,654.70 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA9, EMA21 | 12 Nov 2026 at 1,925.00 | 13 Nov 2026 at 1,939.90 | 1,960.00 (+18.5%, 13 Nov 2026) | -4.4% |
| 29 Oct 2026 | 1,686.50 | MACD Hist, ADX: DI+ > DI- | 12 Nov 2026 at 1,925.00 | 13 Nov 2026 at 1,939.90 | 1,960.00 (+16.2%, 13 Nov 2026) | -3.6% |
| 02 Nov 2026 | 1,650.00 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA9, EMA21, VWAP | 12 Nov 2026 at 1,925.00 | 13 Nov 2026 at 1,939.90 | 1,960.00 (+18.8%, 13 Nov 2026) | -1.3% |

<details><summary>Trades: ALPHA green (official): buy on ALPHA green + RSI > 60 every time, exit 1% below EMA50</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 21 Apr 2025 | 878.15 | ALPHA green + RSI > 60 | 26 Sep 2025 | 1,125.20 | **+28.1%** | 111 |
| 2 | 09 Oct 2025 | 1,246.30 | ALPHA green + RSI > 60 again | 25 Nov 2025 | 1,241.40 | -0.4% | 31 |
| 3 | 01 Dec 2025 | 1,367.80 | ALPHA green + RSI > 60 again | 12 Jan 2026 | 1,267.50 | -7.3% | 29 |
| 4 | 07 May 2026 | 1,197.40 | ALPHA green + RSI > 60 again | 18 May 2026 | 1,105.10 | -7.7% | 7 |
| 5 | 01 Jul 2026 | 1,203.70 | ALPHA green + RSI > 60 again | 23 Oct 2026 | 1,616.10 | **+34.3%** | 79 |
| 6 | 12 Nov 2026 | 1,925.00 | ALPHA green + RSI > 60 again | **open** (04 Dec 2026) | 1,745.00 | -9.4% | 15 |

</details>

<details><summary>Trades: B: re-enter only when ALPHA is green again</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 21 Apr 2025 | 878.15 | ALPHA green | 06 May 2025 | 814.85 | -7.2% | 10 |
| 2 | 30 May 2025 | 890.45 | ALPHA green again | 17 Jun 2025 | 865.15 | -2.8% | 12 |
| 3 | 30 Jun 2025 | 924.00 | ALPHA green again | 25 Sep 2025 | 1,141.40 | **+23.5%** | 61 |
| 4 | 09 Oct 2025 | 1,246.30 | ALPHA green again | 25 Nov 2025 | 1,241.40 | -0.4% | 31 |
| 5 | 01 Dec 2025 | 1,367.80 | ALPHA green again | 10 Dec 2025 | 1,268.30 | -7.3% | 7 |
| 6 | 23 Dec 2025 | 1,340.30 | ALPHA green again | 09 Jan 2026 | 1,288.60 | -3.9% | 12 |
| 7 | 16 Jan 2026 | 1,342.50 | ALPHA green again | 20 Jan 2026 | 1,296.80 | -3.4% | 2 |
| 8 | 07 May 2026 | 1,197.40 | ALPHA green again | 13 May 2026 | 1,121.80 | -6.3% | 4 |
| 9 | 29 Jun 2026 | 1,133.10 | ALPHA green again | 23 Oct 2026 | 1,616.10 | **+42.6%** | 81 |
| 10 | 12 Nov 2026 | 1,925.00 | ALPHA green again | **open** (04 Dec 2026) | 1,745.00 | -9.4% | 15 |

</details>

<details><summary>Trades: C: your 8-condition checklist for entry and re-entry</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 11 Apr 2025 | 840.70 | 8 conditions met | 06 May 2025 | 814.85 | -3.1% | 14 |
| 2 | 05 Jun 2025 | 941.30 | 8 conditions met | 17 Jun 2025 | 865.15 | -8.1% | 8 |
| 3 | 18 Jul 2025 | 1,001.60 | 8 conditions met | 25 Sep 2025 | 1,141.40 | **+14.0%** | 47 |
| 4 | 09 Oct 2025 | 1,246.30 | 8 conditions met | 25 Nov 2025 | 1,241.40 | -0.4% | 31 |
| 5 | 13 Jul 2026 | 1,386.50 | 8 conditions met | 23 Oct 2026 | 1,616.10 | **+16.6%** | 71 |
| 6 | 13 Nov 2026 | 1,939.90 | 8 conditions met | **open** (04 Dec 2026) | 1,745.00 | **-10.0%** | 14 |

</details>

<details><summary>Trades: E: re-enter after 2 closes above EMA50</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 21 Apr 2025 | 878.15 | ALPHA green | 06 May 2025 | 814.85 | -7.2% | 10 |
| 2 | 08 May 2025 | 835.15 | 2 closes above EMA50 | 22 May 2025 | 828.45 | -0.8% | 10 |
| 3 | 26 May 2025 | 870.00 | 2 closes above EMA50 | 17 Jun 2025 | 865.15 | -0.6% | 16 |
| 4 | 23 Jun 2025 | 883.45 | 2 closes above EMA50 | 25 Sep 2025 | 1,141.40 | **+29.2%** | 66 |
| 5 | 03 Oct 2025 | 1,168.00 | 2 closes above EMA50 | 25 Nov 2025 | 1,241.40 | +6.3% | 35 |
| 6 | 27 Nov 2025 | 1,293.10 | 2 closes above EMA50 | 10 Dec 2025 | 1,268.30 | -1.9% | 9 |
| 7 | 12 Dec 2025 | 1,304.70 | 2 closes above EMA50 | 17 Dec 2025 | 1,268.60 | -2.8% | 3 |
| 8 | 19 Dec 2025 | 1,336.00 | 2 closes above EMA50 | 09 Jan 2026 | 1,288.60 | -3.5% | 14 |
| 9 | 15 Jan 2026 | 1,313.30 | 2 closes above EMA50 | 20 Jan 2026 | 1,296.80 | -1.3% | 3 |
| 10 | 09 Apr 2026 | 1,097.95 | 2 closes above EMA50 | 29 Apr 2026 | 1,104.20 | +0.6% | 13 |
| 11 | 08 May 2026 | 1,187.10 | 2 closes above EMA50 | 13 May 2026 | 1,121.80 | -5.5% | 3 |
| 12 | 15 May 2026 | 1,131.20 | 2 closes above EMA50 | 18 May 2026 | 1,105.10 | -2.3% | 1 |
| 13 | 21 May 2026 | 1,155.60 | 2 closes above EMA50 | 22 May 2026 | 1,112.40 | -3.7% | 1 |
| 14 | 27 May 2026 | 1,128.20 | 2 closes above EMA50 | 29 May 2026 | 1,118.80 | -0.8% | 1 |
| 15 | 16 Jun 2026 | 1,108.50 | 2 closes above EMA50 | 18 Jun 2026 | 1,093.90 | -1.3% | 2 |
| 16 | 29 Jun 2026 | 1,133.10 | 2 closes above EMA50 | 23 Oct 2026 | 1,616.10 | **+42.6%** | 81 |
| 17 | 03 Nov 2026 | 1,720.00 | 2 closes above EMA50 | **open** (04 Dec 2026) | 1,745.00 | +1.5% | 21 |

</details>

<details><summary>Trades: F: exit only on a close more than 1% below EMA50</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 21 Apr 2025 | 878.15 | ALPHA green | 26 Sep 2025 | 1,125.20 | **+28.1%** | 111 |
| 2 | 01 Oct 2025 | 1,148.60 | close back above EMA50 | 25 Nov 2025 | 1,241.40 | +8.1% | 36 |
| 3 | 26 Nov 2025 | 1,286.50 | close back above EMA50 | 12 Jan 2026 | 1,267.50 | -1.5% | 32 |
| 4 | 14 Jan 2026 | 1,313.30 | close back above EMA50 | 21 Jan 2026 | 1,235.90 | -5.9% | 5 |
| 5 | 08 Apr 2026 | 1,112.95 | close back above EMA50 | 29 Apr 2026 | 1,104.20 | -0.8% | 14 |
| 6 | 04 May 2026 | 1,115.80 | close back above EMA50 | 05 May 2026 | 1,088.00 | -2.5% | 1 |
| 7 | 07 May 2026 | 1,197.40 | close back above EMA50 | 18 May 2026 | 1,105.10 | -7.7% | 7 |
| 8 | 20 May 2026 | 1,153.50 | close back above EMA50 | 22 May 2026 | 1,112.40 | -3.6% | 2 |
| 9 | 26 May 2026 | 1,131.60 | close back above EMA50 | 01 Jun 2026 | 1,095.00 | -3.2% | 3 |
| 10 | 15 Jun 2026 | 1,121.40 | close back above EMA50 | 19 Jun 2026 | 1,090.10 | -2.8% | 4 |
| 11 | 25 Jun 2026 | 1,124.80 | close back above EMA50 | 23 Oct 2026 | 1,616.10 | **+43.7%** | 82 |
| 12 | 26 Oct 2026 | 1,654.70 | close back above EMA50 | 27 Oct 2026 | 1,601.60 | -3.2% | 1 |
| 13 | 29 Oct 2026 | 1,686.50 | close back above EMA50 | **open** (04 Dec 2026) | 1,745.00 | +3.5% | 24 |

</details>

<details><summary>Trades: G: E + F (2 closes to re-enter, 1% exit buffer)</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 21 Apr 2025 | 878.15 | ALPHA green | 26 Sep 2025 | 1,125.20 | **+28.1%** | 111 |
| 2 | 03 Oct 2025 | 1,168.00 | 2 closes above EMA50 | 25 Nov 2025 | 1,241.40 | +6.3% | 35 |
| 3 | 27 Nov 2025 | 1,293.10 | 2 closes above EMA50 | 12 Jan 2026 | 1,267.50 | -2.0% | 31 |
| 4 | 15 Jan 2026 | 1,313.30 | 2 closes above EMA50 | 21 Jan 2026 | 1,235.90 | -5.9% | 4 |
| 5 | 09 Apr 2026 | 1,097.95 | 2 closes above EMA50 | 29 Apr 2026 | 1,104.20 | +0.6% | 13 |
| 6 | 08 May 2026 | 1,187.10 | 2 closes above EMA50 | 18 May 2026 | 1,105.10 | -6.9% | 6 |
| 7 | 21 May 2026 | 1,155.60 | 2 closes above EMA50 | 22 May 2026 | 1,112.40 | -3.7% | 1 |
| 8 | 27 May 2026 | 1,128.20 | 2 closes above EMA50 | 01 Jun 2026 | 1,095.00 | -2.9% | 2 |
| 9 | 16 Jun 2026 | 1,108.50 | 2 closes above EMA50 | 19 Jun 2026 | 1,090.10 | -1.7% | 3 |
| 10 | 29 Jun 2026 | 1,133.10 | 2 closes above EMA50 | 23 Oct 2026 | 1,616.10 | **+42.6%** | 81 |
| 11 | 03 Nov 2026 | 1,720.00 | 2 closes above EMA50 | **open** (04 Dec 2026) | 1,745.00 | +1.5% | 21 |

</details>

