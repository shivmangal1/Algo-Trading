# FORCEMOT: ALPHA + EMA50 swing backtest

Generated 08 Dec 2026 06:58 by `backtest.py`. Daily candles from Yahoo Finance (FORCEMOT.NS, benchmark NIFTY 50). Test period **03 Jan 2022 – 04 Dec 2026**. Fills at the close; no brokerage or taxes.

## Current status

- **Holding** since 02 Nov 2026 at 17,669.00: +29.9% at 22,945.00.
- EMA50 (exit level): 19,206.64; the close is +19.46% from it.
- ALPHA (RS 123 ignored): red: VWAP. Checklist: 8/8.

| Condition | 04 Dec 2026 (close 22,945.00) |
|---|---|
| **ALPHA boxes** | |
| MACD Hist | ✅ 251.36 |
| RSI (14) > 50 | ✅ 81.7 |
| ADX: DI+ > DI- | ✅ DI+ 35.4 / DI- 7.0 (ADX 43) |
| RS 123 | ➖ +19.43% (ignored) |
| RS 65 | ✅ +24.27% |
| RS 21 | ✅ +19.52% |
| EMA9 | ✅ 21,675.48 (+5.86%) |
| EMA21 | ✅ 20,477.36 (+12.05%) |
| EMA50 | ✅ 19,206.64 (+19.46%) |
| EMA100 | ✅ 18,738.43 (+22.45%) |
| EMA200 | ✅ 18,503.25 (+24.01%) |
| VWAP | ❌ -0.01% |
| **ALPHA without RS 123** | red: VWAP |
| **8-condition checklist** | |
| RS 21 > 0 | ✅ +19.52% |
| RS 51 > 0 | ✅ +19.19% |
| Close > EMA10 | ✅ 21,546.68 |
| Close > EMA20 | ✅ 20,554.60 |
| Close > EMA50 | ✅ 19,206.64 |
| MACD > 0 | ✅ 1172.82 |
| ADX > 25 | ✅ 42.9 |
| RSI > 60 | ✅ 81.7 |
| **Checklist** | 8/8 |

## Results

| Version | Trades | Winners | Total | Best | Worst | Days in market |
|---|---|---|---|---|---|---|
| ALPHA green (official): buy on ALPHA green + RSI > 60 every time, exit 1% below EMA50 | 12 | 6 | **+867.3%** | +145.1% | -9.8% | 477 of 1175 |
| Your system: ALPHA entry, exit below EMA50, re-enter 1 close above | 40 | 8 | **+715.0%** | +169.2% | -8.5% | 610 of 1175 |
| B: re-enter only when ALPHA is green again | 15 | 6 | **+803.8%** | +146.4% | -9.0% | 470 of 1175 |
| C: your 8-condition checklist for entry and re-entry | 11 | 6 | **+780.6%** | +155.7% | -13.9% | 431 of 1175 |
| E: re-enter after 2 closes above EMA50 | 28 | 8 | **+545.9%** | +164.4% | -10.9% | 571 of 1175 |
| F: exit only on a close more than 1% below EMA50 | 33 | 8 | **+689.6%** | +160.4% | -9.8% | 627 of 1175 |
| G: E + F (2 closes to re-enter, 1% exit buffer) | 24 | 8 | **+558.9%** | +151.2% | -10.9% | 587 of 1175 |
| Buy and hold | — | — | **+1715.8%** | — | — | 1175 of 1175 |

## Trades: your system

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 17 Aug 2022 | 1,268.65 | ALPHA green | 03 Oct 2022 | 1,215.45 | -4.2% | 32 |
| 2 | 04 Oct 2022 | 1,253.45 | close back above EMA50 | 21 Oct 2022 | 1,243.25 | -0.8% | 12 |
| 3 | 24 Oct 2022 | 1,270.50 | close back above EMA50 | 21 Dec 2022 | 1,425.20 | **+12.2%** | 40 |
| 4 | 02 Jan 2023 | 1,467.95 | close back above EMA50 | 25 Jan 2023 | 1,447.40 | -1.4% | 17 |
| 5 | 27 Jan 2023 | 1,469.00 | close back above EMA50 | 30 Jan 2023 | 1,438.30 | -2.1% | 1 |
| 6 | 06 Apr 2023 | 1,287.15 | close back above EMA50 | 13 Apr 2023 | 1,254.00 | -2.6% | 4 |
| 7 | 18 Apr 2023 | 1,287.25 | close back above EMA50 | 19 Apr 2023 | 1,267.80 | -1.5% | 1 |
| 8 | 20 Apr 2023 | 1,310.90 | close back above EMA50 | 23 Oct 2023 | 3,528.75 | **+169.2%** | 127 |
| 9 | 14 Feb 2024 | 4,422.65 | close back above EMA50 | 28 May 2024 | 8,123.05 | **+83.7%** | 67 |
| 10 | 29 May 2024 | 8,281.10 | close back above EMA50 | 04 Jun 2024 | 8,132.75 | -1.8% | 4 |
| 11 | 05 Jun 2024 | 8,389.70 | close back above EMA50 | 05 Jul 2024 | 8,501.20 | +1.3% | 21 |
| 12 | 29 Jul 2024 | 8,763.90 | close back above EMA50 | 05 Aug 2024 | 8,522.75 | -2.8% | 5 |
| 13 | 21 Aug 2024 | 8,542.50 | close back above EMA50 | 27 Aug 2024 | 8,380.15 | -1.9% | 4 |
| 14 | 30 Oct 2024 | 7,661.90 | close back above EMA50 | 11 Nov 2024 | 7,007.15 | -8.5% | 8 |
| 15 | 02 Jan 2025 | 7,256.85 | close back above EMA50 | 06 Jan 2025 | 6,864.00 | -5.4% | 2 |
| 16 | 05 Feb 2025 | 6,782.30 | close back above EMA50 | 06 Feb 2025 | 6,591.50 | -2.8% | 1 |
| 17 | 12 Feb 2025 | 6,687.80 | close back above EMA50 | 14 Feb 2025 | 6,493.00 | -2.9% | 2 |
| 18 | 19 Feb 2025 | 6,684.10 | close back above EMA50 | 27 Feb 2025 | 6,601.45 | -1.2% | 5 |
| 19 | 28 Feb 2025 | 6,671.15 | close back above EMA50 | 08 Sep 2025 | 17,030.00 | **+155.3%** | 128 |
| 20 | 09 Sep 2025 | 18,158.00 | close back above EMA50 | 25 Sep 2025 | 17,760.00 | -2.2% | 12 |
| 21 | 17 Oct 2025 | 17,565.00 | close back above EMA50 | 23 Oct 2025 | 16,675.00 | -5.1% | 3 |
| 22 | 31 Oct 2025 | 17,654.00 | close back above EMA50 | 13 Nov 2025 | 17,102.00 | -3.1% | 8 |
| 23 | 14 Nov 2025 | 17,650.00 | close back above EMA50 | 21 Nov 2025 | 16,901.00 | -4.2% | 5 |
| 24 | 28 Nov 2025 | 17,818.00 | close back above EMA50 | 05 Dec 2025 | 17,167.00 | -3.7% | 5 |
| 25 | 12 Dec 2025 | 17,415.00 | close back above EMA50 | 15 Dec 2025 | 17,301.00 | -0.7% | 1 |
| 26 | 19 Dec 2025 | 17,801.00 | close back above EMA50 | 27 Jan 2026 | 18,785.00 | +5.5% | 25 |
| 27 | 30 Jan 2026 | 19,195.00 | close back above EMA50 | 04 Mar 2026 | 21,450.00 | **+11.7%** | 22 |
| 28 | 05 Mar 2026 | 21,755.00 | close back above EMA50 | 06 Mar 2026 | 21,345.00 | -1.9% | 1 |
| 29 | 10 Mar 2026 | 22,260.00 | close back above EMA50 | 11 Mar 2026 | 21,665.00 | -2.7% | 1 |
| 30 | 18 Mar 2026 | 21,570.00 | close back above EMA50 | 19 Mar 2026 | 20,720.00 | -3.9% | 1 |
| 31 | 20 Mar 2026 | 21,585.00 | close back above EMA50 | 23 Mar 2026 | 20,395.00 | -5.5% | 1 |
| 32 | 08 Apr 2026 | 22,075.00 | close back above EMA50 | 23 Apr 2026 | 20,750.00 | -6.0% | 10 |
| 33 | 02 Jul 2026 | 19,367.00 | close back above EMA50 | 03 Jul 2026 | 18,804.00 | -2.9% | 1 |
| 34 | 03 Aug 2026 | 18,494.00 | close back above EMA50 | 04 Aug 2026 | 18,378.00 | -0.6% | 1 |
| 35 | 05 Aug 2026 | 18,538.00 | close back above EMA50 | 10 Aug 2026 | 18,300.00 | -1.3% | 3 |
| 36 | 12 Aug 2026 | 19,269.00 | close back above EMA50 | 14 Aug 2026 | 18,361.00 | -4.7% | 2 |
| 37 | 17 Aug 2026 | 18,605.00 | close back above EMA50 | 18 Aug 2026 | 18,200.00 | -2.2% | 1 |
| 38 | 10 Sep 2026 | 18,175.00 | close back above EMA50 | 11 Sep 2026 | 17,705.00 | -2.6% | 1 |
| 39 | 15 Oct 2026 | 17,578.00 | close back above EMA50 | 21 Oct 2026 | 16,885.00 | -3.9% | 3 |
| 40 | 02 Nov 2026 | 17,669.00 | close back above EMA50 | **open** (04 Dec 2026) | 22,945.00 | **+29.9%** | 22 |

## EMA50 crossovers and when each signal confirmed

| Crossed above EMA50 | Close | ALPHA red that day (RS 123 ignored) | ALPHA all green | 8-condition checklist | High in next 40 days | Low in next 40 days |
|---|---|---|---|---|---|---|
| 12 Jan 2022 | 1,329.55 | RS 65, RS 21, EMA100, EMA200 | — | — | 1,374.40 (+3.4%, 18 Jan 2022) | -27.0% |
| 17 Jan 2022 | 1,341.75 | RS 65, RS 21, EMA100, EMA200 | — | — | 1,374.40 (+2.4%, 18 Jan 2022) | -27.7% |
| 20 Jan 2022 | 1,335.45 | RS 65, EMA100, EMA200 | — | — | 1,360.00 (+1.8%, 21 Jan 2022) | -27.4% |
| 04 Apr 2022 | 1,132.80 | RS 65, EMA100, EMA200 | — | 27 Apr 2022 at 1,189.40 | 1,249.00 (+10.3%, 06 Apr 2022) | -12.6% |
| 21 Apr 2022 | 1,124.55 | MACD Hist, RS 65, EMA100, EMA200 | — | 27 Apr 2022 at 1,189.40 | 1,239.00 (+10.2%, 29 Apr 2022) | -12.3% |
| 27 Apr 2022 | 1,189.40 | RS 65, EMA200 | — | 27 Apr 2022 at 1,189.40 | 1,239.00 (+4.2%, 29 Apr 2022) | -23.4% |
| 28 Jun 2022 | 1,061.05 | EMA100, EMA200 | 17 Aug 2022 at 1,268.65 | 08 Aug 2022 at 1,114.40 | 1,287.60 (+21.4%, 19 Aug 2022) | -11.6% |
| 21 Jul 2022 | 1,028.90 | RS 65, EMA100, EMA200 | 17 Aug 2022 at 1,268.65 | 08 Aug 2022 at 1,114.40 | 1,418.00 (+37.8%, 16 Sep 2022) | -1.7% |
| 25 Jul 2022 | 1,049.35 | RS 65, EMA100, EMA200 | 17 Aug 2022 at 1,268.65 | 08 Aug 2022 at 1,114.40 | 1,441.00 (+37.3%, 20 Sep 2022) | -3.5% |
| 29 Jul 2022 | 1,039.20 | RS 65, RS 21, EMA100, EMA200 | 17 Aug 2022 at 1,268.65 | 08 Aug 2022 at 1,114.40 | 1,441.00 (+38.7%, 20 Sep 2022) | -1.3% |
| 04 Oct 2022 | 1,253.45 | MACD Hist, RSI (14) > 50, RS 21, EMA9, EMA21 | 14 Oct 2022 at 1,349.70 | 13 Oct 2022 at 1,331.70 | 1,603.90 (+28.0%, 01 Dec 2022) | -1.9% |
| 24 Oct 2022 | 1,270.50 | MACD Hist, RSI (14) > 50, RS 21, EMA9, EMA21, VWAP | 31 Oct 2022 at 1,360.55 | 01 Nov 2022 at 1,371.00 | 1,603.90 (+26.2%, 01 Dec 2022) | -1.4% |
| 02 Jan 2023 | 1,467.95 | MACD Hist, RS 21 | 05 Jan 2023 at 1,505.65 | 16 Jan 2023 at 1,551.60 | 1,585.00 (+8.0%, 06 Jan 2023) | -18.3% |
| 27 Jan 2023 | 1,469.00 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, EMA9, EMA21, VWAP | — | — | 1,495.45 (+1.8%, 30 Jan 2023) | -23.5% |
| 06 Apr 2023 | 1,287.15 | RS 65, EMA100, EMA200 | 29 May 2023 at 1,432.25 | 18 May 2023 at 1,380.20 | 1,975.00 (+53.4%, 05 Jun 2023) | -3.6% |
| 18 Apr 2023 | 1,287.25 | RS 65, EMA100, EMA200 | 29 May 2023 at 1,432.25 | 18 May 2023 at 1,380.20 | 2,265.00 (+76.0%, 07 Jun 2023) | -2.4% |
| 20 Apr 2023 | 1,310.90 | RS 65 | 29 May 2023 at 1,432.25 | 18 May 2023 at 1,380.20 | 2,349.00 (+79.2%, 15 Jun 2023) | -4.2% |
| 14 Feb 2024 | 4,422.65 | none (all green) | 14 Feb 2024 at 4,422.65 | 14 Feb 2024 at 4,422.65 | 9,261.80 (+109.4%, 08 Apr 2024) | -3.9% |
| 29 May 2024 | 8,281.10 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA9, EMA21, VWAP | 24 Jun 2024 at 9,344.50 | — | 9,599.00 (+15.9%, 25 Jun 2024) | -13.8% |
| 05 Jun 2024 | 8,389.70 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA9, EMA21 | 24 Jun 2024 at 9,344.50 | — | 9,760.00 (+16.3%, 30 Jul 2024) | -6.0% |
| 29 Jul 2024 | 8,763.90 | ADX: DI+ > DI-, RS 65, RS 21 | — | — | 9,760.00 (+11.4%, 30 Jul 2024) | -24.0% |
| 21 Aug 2024 | 8,542.50 | MACD Hist, RS 65 | — | — | 9,124.95 (+6.8%, 23 Aug 2024) | -22.0% |
| 30 Oct 2024 | 7,661.90 | RS 65 | — | — | 8,088.00 (+5.6%, 31 Oct 2024) | -14.9% |
| 02 Jan 2025 | 7,256.85 | none (all green) | 02 Jan 2025 at 7,256.85 | — | 7,638.00 (+5.3%, 03 Jan 2025) | -15.6% |
| 05 Feb 2025 | 6,782.30 | RS 65, RS 21, EMA100, EMA200 | 21 Feb 2025 at 6,948.30 | 10 Mar 2025 at 7,555.00 | 9,438.95 (+39.2%, 28 Mar 2025) | -8.6% |
| 12 Feb 2025 | 6,687.80 | RS 65, EMA100, EMA200 | 21 Feb 2025 at 6,948.30 | 10 Mar 2025 at 7,555.00 | 9,438.95 (+41.1%, 28 Mar 2025) | -6.5% |
| 19 Feb 2025 | 6,684.10 | EMA100, EMA200 | 21 Feb 2025 at 6,948.30 | 10 Mar 2025 at 7,555.00 | 9,438.95 (+41.2%, 28 Mar 2025) | -3.2% |
| 28 Feb 2025 | 6,671.15 | EMA9, EMA100, EMA200, VWAP | 03 Mar 2025 at 6,944.30 | 10 Mar 2025 at 7,555.00 | 10,134.00 (+51.9%, 02 May 2025) | -3.0% |
| 09 Sep 2025 | 18,158.00 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA9, EMA21 | 04 Nov 2025 at 18,279.00 | — | 20,010.00 (+10.2%, 18 Sep 2025) | -17.9% |
| 17 Oct 2025 | 17,565.00 | ADX: DI+ > DI-, RS 21 | 04 Nov 2025 at 18,279.00 | — | 19,100.00 (+8.7%, 10 Nov 2025) | -8.3% |
| 31 Oct 2025 | 17,654.00 | RS 65 | 04 Nov 2025 at 18,279.00 | — | 19,300.00 (+9.3%, 29 Dec 2025) | -7.0% |
| 14 Nov 2025 | 17,650.00 | RS 65 | 29 Dec 2025 at 18,951.00 | 02 Jan 2026 at 21,230.00 | 21,915.00 (+24.2%, 02 Jan 2026) | -7.0% |
| 28 Nov 2025 | 17,818.00 | MACD Hist, RS 65 | 29 Dec 2025 at 18,951.00 | 02 Jan 2026 at 21,230.00 | 21,915.00 (+23.0%, 02 Jan 2026) | -7.9% |
| 12 Dec 2025 | 17,415.00 | MACD Hist, RS 65 | 29 Dec 2025 at 18,951.00 | 02 Jan 2026 at 21,230.00 | 22,450.00 (+28.9%, 09 Feb 2026) | -3.7% |
| 19 Dec 2025 | 17,801.00 | RS 65 | 29 Dec 2025 at 18,951.00 | 02 Jan 2026 at 21,230.00 | 25,050.00 (+40.7%, 11 Feb 2026) | -2.9% |
| 30 Jan 2026 | 19,195.00 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA9, EMA21 | 05 Feb 2026 at 21,090.00 | 11 Feb 2026 at 24,927.00 | 26,450.00 (+37.8%, 18 Feb 2026) | -5.5% |
| 05 Mar 2026 | 21,755.00 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, EMA9, EMA21, VWAP | 08 Apr 2026 at 22,075.00 | — | 23,490.00 (+8.0%, 11 Mar 2026) | -13.4% |
| 10 Mar 2026 | 22,260.00 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, EMA9, EMA21 | 08 Apr 2026 at 22,075.00 | — | 23,490.00 (+5.5%, 11 Mar 2026) | -15.4% |
| 18 Mar 2026 | 21,570.00 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA21 | 08 Apr 2026 at 22,075.00 | — | 23,221.00 (+7.7%, 15 Apr 2026) | -12.7% |
| 20 Mar 2026 | 21,585.00 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA21 | 08 Apr 2026 at 22,075.00 | — | 23,221.00 (+7.6%, 15 Apr 2026) | -13.0% |
| 08 Apr 2026 | 22,075.00 | none (all green) | 08 Apr 2026 at 22,075.00 | — | 23,221.00 (+5.2%, 15 Apr 2026) | -21.2% |
| 02 Jul 2026 | 19,367.00 | RS 65, EMA100 | — | — | 19,604.00 (+1.2%, 03 Jul 2026) | -12.2% |
| 03 Aug 2026 | 18,494.00 | RS 65, RS 21, EMA100, EMA200 | — | — | 19,448.00 (+5.2%, 13 Aug 2026) | -7.9% |
| 05 Aug 2026 | 18,538.00 | RS 65, RS 21, EMA100, EMA200 | — | — | 19,448.00 (+4.9%, 13 Aug 2026) | -9.6% |
| 12 Aug 2026 | 19,269.00 | RS 65 | — | — | 19,448.00 (+0.9%, 13 Aug 2026) | -14.3% |
| 17 Aug 2026 | 18,605.00 | RS 65, EMA100 | — | — | 18,740.00 (+0.7%, 17 Aug 2026) | -11.2% |
| 10 Sep 2026 | 18,175.00 | RS 21, EMA100, EMA200 | 04 Nov 2026 at 18,148.00 | — | 19,138.00 (+5.3%, 09 Nov 2026) | -11.0% |
| 15 Oct 2026 | 17,578.00 | EMA100, EMA200 | 04 Nov 2026 at 18,148.00 | 13 Nov 2026 at 19,600.00 | 23,360.00 (+32.9%, 03 Dec 2026) | -7.9% |
| 02 Nov 2026 | 17,669.00 | RS 21, EMA100, EMA200 | 04 Nov 2026 at 18,148.00 | 13 Nov 2026 at 19,600.00 | 23,360.00 (+32.2%, 03 Dec 2026) | -1.6% |

<details><summary>Trades: ALPHA green (official): buy on ALPHA green + RSI > 60 every time, exit 1% below EMA50</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 17 Aug 2022 | 1,268.65 | ALPHA green + RSI > 60 | 21 Oct 2022 | 1,243.25 | -2.0% | 45 |
| 2 | 01 Nov 2022 | 1,371.00 | ALPHA green + RSI > 60 again | 22 Dec 2022 | 1,398.75 | +2.0% | 36 |
| 3 | 09 Jan 2023 | 1,544.10 | ALPHA green + RSI > 60 again | 25 Jan 2023 | 1,447.40 | -6.3% | 12 |
| 4 | 29 May 2023 | 1,432.25 | ALPHA green + RSI > 60 again | 25 Oct 2023 | 3,352.35 | **+134.1%** | 102 |
| 5 | 14 Feb 2024 | 4,422.65 | ALPHA green + RSI > 60 again | 04 Jun 2024 | 8,132.75 | **+83.9%** | 72 |
| 6 | 24 Jun 2024 | 9,344.50 | ALPHA green + RSI > 60 again | 05 Jul 2024 | 8,501.20 | -9.0% | 9 |
| 7 | 02 Jan 2025 | 7,256.85 | ALPHA green + RSI > 60 again | 09 Jan 2025 | 6,544.20 | -9.8% | 5 |
| 8 | 21 Feb 2025 | 6,948.30 | ALPHA green + RSI > 60 again | 08 Sep 2025 | 17,030.00 | **+145.1%** | 132 |
| 9 | 04 Nov 2025 | 18,279.00 | ALPHA green + RSI > 60 again | 13 Nov 2025 | 17,102.00 | -6.4% | 6 |
| 10 | 29 Dec 2025 | 18,951.00 | ALPHA green + RSI > 60 again | 27 Jan 2026 | 18,785.00 | -0.9% | 20 |
| 11 | 05 Feb 2026 | 21,090.00 | ALPHA green + RSI > 60 again | 04 Mar 2026 | 21,450.00 | +1.7% | 18 |
| 12 | 04 Nov 2026 | 18,148.00 | ALPHA green + RSI > 60 again | **open** (04 Dec 2026) | 22,945.00 | **+26.4%** | 20 |

</details>

<details><summary>Trades: B: re-enter only when ALPHA is green again</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 17 Aug 2022 | 1,268.65 | ALPHA green | 03 Oct 2022 | 1,215.45 | -4.2% | 32 |
| 2 | 14 Oct 2022 | 1,349.70 | ALPHA green again | 21 Oct 2022 | 1,243.25 | -7.9% | 5 |
| 3 | 31 Oct 2022 | 1,360.55 | ALPHA green again | 21 Dec 2022 | 1,425.20 | +4.8% | 36 |
| 4 | 05 Jan 2023 | 1,505.65 | ALPHA green again | 25 Jan 2023 | 1,447.40 | -3.9% | 14 |
| 5 | 29 May 2023 | 1,432.25 | ALPHA green again | 23 Oct 2023 | 3,528.75 | **+146.4%** | 101 |
| 6 | 14 Feb 2024 | 4,422.65 | ALPHA green again | 28 May 2024 | 8,123.05 | **+83.7%** | 67 |
| 7 | 24 Jun 2024 | 9,344.50 | ALPHA green again | 05 Jul 2024 | 8,501.20 | -9.0% | 9 |
| 8 | 02 Jan 2025 | 7,256.85 | ALPHA green again | 06 Jan 2025 | 6,864.00 | -5.4% | 2 |
| 9 | 21 Feb 2025 | 6,948.30 | ALPHA green again | 27 Feb 2025 | 6,601.45 | -5.0% | 3 |
| 10 | 03 Mar 2025 | 6,944.30 | ALPHA green again | 08 Sep 2025 | 17,030.00 | **+145.2%** | 127 |
| 11 | 04 Nov 2025 | 18,279.00 | ALPHA green again | 13 Nov 2025 | 17,102.00 | -6.4% | 6 |
| 12 | 29 Dec 2025 | 18,951.00 | ALPHA green again | 27 Jan 2026 | 18,785.00 | -0.9% | 20 |
| 13 | 05 Feb 2026 | 21,090.00 | ALPHA green again | 04 Mar 2026 | 21,450.00 | +1.7% | 18 |
| 14 | 08 Apr 2026 | 22,075.00 | ALPHA green again | 23 Apr 2026 | 20,750.00 | -6.0% | 10 |
| 15 | 04 Nov 2026 | 18,148.00 | ALPHA green again | **open** (04 Dec 2026) | 22,945.00 | **+26.4%** | 20 |

</details>

<details><summary>Trades: C: your 8-condition checklist for entry and re-entry</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 27 Apr 2022 | 1,189.40 | 8 conditions met | 05 May 2022 | 1,124.20 | -5.5% | 5 |
| 2 | 08 Aug 2022 | 1,114.40 | 8 conditions met | 03 Oct 2022 | 1,215.45 | +9.1% | 37 |
| 3 | 13 Oct 2022 | 1,331.70 | 8 conditions met | 21 Oct 2022 | 1,243.25 | -6.6% | 6 |
| 4 | 01 Nov 2022 | 1,371.00 | 8 conditions met | 21 Dec 2022 | 1,425.20 | +4.0% | 35 |
| 5 | 16 Jan 2023 | 1,551.60 | 8 conditions met | 25 Jan 2023 | 1,447.40 | -6.7% | 7 |
| 6 | 18 May 2023 | 1,380.20 | 8 conditions met | 23 Oct 2023 | 3,528.75 | **+155.7%** | 108 |
| 7 | 14 Feb 2024 | 4,422.65 | 8 conditions met | 28 May 2024 | 8,123.05 | **+83.7%** | 67 |
| 8 | 10 Mar 2025 | 7,555.00 | 8 conditions met | 08 Sep 2025 | 17,030.00 | **+125.4%** | 122 |
| 9 | 02 Jan 2026 | 21,230.00 | 8 conditions met | 27 Jan 2026 | 18,785.00 | **-11.5%** | 16 |
| 10 | 11 Feb 2026 | 24,927.00 | 8 conditions met | 04 Mar 2026 | 21,450.00 | **-13.9%** | 14 |
| 11 | 13 Nov 2026 | 19,600.00 | 8 conditions met | **open** (04 Dec 2026) | 22,945.00 | **+17.1%** | 14 |

</details>

<details><summary>Trades: E: re-enter after 2 closes above EMA50</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 17 Aug 2022 | 1,268.65 | ALPHA green | 03 Oct 2022 | 1,215.45 | -4.2% | 32 |
| 2 | 06 Oct 2022 | 1,265.05 | 2 closes above EMA50 | 21 Oct 2022 | 1,243.25 | -1.7% | 11 |
| 3 | 25 Oct 2022 | 1,310.65 | 2 closes above EMA50 | 21 Dec 2022 | 1,425.20 | +8.7% | 39 |
| 4 | 03 Jan 2023 | 1,499.35 | 2 closes above EMA50 | 25 Jan 2023 | 1,447.40 | -3.5% | 16 |
| 5 | 10 Apr 2023 | 1,306.25 | 2 closes above EMA50 | 13 Apr 2023 | 1,254.00 | -4.0% | 3 |
| 6 | 21 Apr 2023 | 1,334.75 | 2 closes above EMA50 | 23 Oct 2023 | 3,528.75 | **+164.4%** | 126 |
| 7 | 15 Feb 2024 | 4,968.75 | 2 closes above EMA50 | 28 May 2024 | 8,123.05 | **+63.5%** | 66 |
| 8 | 30 May 2024 | 8,484.80 | 2 closes above EMA50 | 04 Jun 2024 | 8,132.75 | -4.1% | 3 |
| 9 | 06 Jun 2024 | 8,435.40 | 2 closes above EMA50 | 05 Jul 2024 | 8,501.20 | +0.8% | 20 |
| 10 | 30 Jul 2024 | 9,486.85 | 2 closes above EMA50 | 05 Aug 2024 | 8,522.75 | **-10.2%** | 4 |
| 11 | 22 Aug 2024 | 8,657.90 | 2 closes above EMA50 | 27 Aug 2024 | 8,380.15 | -3.2% | 3 |
| 12 | 31 Oct 2024 | 7,863.50 | 2 closes above EMA50 | 11 Nov 2024 | 7,007.15 | **-10.9%** | 7 |
| 13 | 03 Jan 2025 | 7,331.60 | 2 closes above EMA50 | 06 Jan 2025 | 6,864.00 | -6.4% | 1 |
| 14 | 13 Feb 2025 | 6,768.70 | 2 closes above EMA50 | 14 Feb 2025 | 6,493.00 | -4.1% | 1 |
| 15 | 20 Feb 2025 | 6,816.80 | 2 closes above EMA50 | 27 Feb 2025 | 6,601.45 | -3.2% | 4 |
| 16 | 03 Mar 2025 | 6,944.30 | 2 closes above EMA50 | 08 Sep 2025 | 17,030.00 | **+145.2%** | 127 |
| 17 | 10 Sep 2025 | 18,362.00 | 2 closes above EMA50 | 25 Sep 2025 | 17,760.00 | -3.3% | 11 |
| 18 | 20 Oct 2025 | 17,533.00 | 2 closes above EMA50 | 23 Oct 2025 | 16,675.00 | -4.9% | 2 |
| 19 | 03 Nov 2025 | 18,442.00 | 2 closes above EMA50 | 13 Nov 2025 | 17,102.00 | -7.3% | 7 |
| 20 | 17 Nov 2025 | 17,574.00 | 2 closes above EMA50 | 21 Nov 2025 | 16,901.00 | -3.8% | 4 |
| 21 | 01 Dec 2025 | 18,231.00 | 2 closes above EMA50 | 05 Dec 2025 | 17,167.00 | -5.8% | 4 |
| 22 | 22 Dec 2025 | 18,364.00 | 2 closes above EMA50 | 27 Jan 2026 | 18,785.00 | +2.3% | 24 |
| 23 | 02 Feb 2026 | 19,206.00 | 2 closes above EMA50 | 04 Mar 2026 | 21,450.00 | **+11.7%** | 21 |
| 24 | 09 Apr 2026 | 22,168.00 | 2 closes above EMA50 | 23 Apr 2026 | 20,750.00 | -6.4% | 9 |
| 25 | 06 Aug 2026 | 18,690.00 | 2 closes above EMA50 | 10 Aug 2026 | 18,300.00 | -2.1% | 2 |
| 26 | 13 Aug 2026 | 18,525.00 | 2 closes above EMA50 | 14 Aug 2026 | 18,361.00 | -0.9% | 1 |
| 27 | 16 Oct 2026 | 17,700.00 | 2 closes above EMA50 | 21 Oct 2026 | 16,885.00 | -4.6% | 2 |
| 28 | 03 Nov 2026 | 17,787.00 | 2 closes above EMA50 | **open** (04 Dec 2026) | 22,945.00 | **+29.0%** | 21 |

</details>

<details><summary>Trades: F: exit only on a close more than 1% below EMA50</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 17 Aug 2022 | 1,268.65 | ALPHA green | 21 Oct 2022 | 1,243.25 | -2.0% | 45 |
| 2 | 24 Oct 2022 | 1,270.50 | close back above EMA50 | 22 Dec 2022 | 1,398.75 | **+10.1%** | 41 |
| 3 | 02 Jan 2023 | 1,467.95 | close back above EMA50 | 25 Jan 2023 | 1,447.40 | -1.4% | 17 |
| 4 | 27 Jan 2023 | 1,469.00 | close back above EMA50 | 30 Jan 2023 | 1,438.30 | -2.1% | 1 |
| 5 | 06 Apr 2023 | 1,287.15 | close back above EMA50 | 13 Apr 2023 | 1,254.00 | -2.6% | 4 |
| 6 | 18 Apr 2023 | 1,287.25 | close back above EMA50 | 25 Oct 2023 | 3,352.35 | **+160.4%** | 130 |
| 7 | 14 Feb 2024 | 4,422.65 | close back above EMA50 | 04 Jun 2024 | 8,132.75 | **+83.9%** | 72 |
| 8 | 05 Jun 2024 | 8,389.70 | close back above EMA50 | 05 Jul 2024 | 8,501.20 | +1.3% | 21 |
| 9 | 29 Jul 2024 | 8,763.90 | close back above EMA50 | 05 Aug 2024 | 8,522.75 | -2.8% | 5 |
| 10 | 21 Aug 2024 | 8,542.50 | close back above EMA50 | 27 Aug 2024 | 8,380.15 | -1.9% | 4 |
| 11 | 30 Oct 2024 | 7,661.90 | close back above EMA50 | 11 Nov 2024 | 7,007.15 | -8.5% | 8 |
| 12 | 02 Jan 2025 | 7,256.85 | close back above EMA50 | 09 Jan 2025 | 6,544.20 | -9.8% | 5 |
| 13 | 05 Feb 2025 | 6,782.30 | close back above EMA50 | 06 Feb 2025 | 6,591.50 | -2.8% | 1 |
| 14 | 12 Feb 2025 | 6,687.80 | close back above EMA50 | 14 Feb 2025 | 6,493.00 | -2.9% | 2 |
| 15 | 19 Feb 2025 | 6,684.10 | close back above EMA50 | 08 Sep 2025 | 17,030.00 | **+154.8%** | 134 |
| 16 | 09 Sep 2025 | 18,158.00 | close back above EMA50 | 25 Sep 2025 | 17,760.00 | -2.2% | 12 |
| 17 | 17 Oct 2025 | 17,565.00 | close back above EMA50 | 23 Oct 2025 | 16,675.00 | -5.1% | 3 |
| 18 | 31 Oct 2025 | 17,654.00 | close back above EMA50 | 13 Nov 2025 | 17,102.00 | -3.1% | 8 |
| 19 | 14 Nov 2025 | 17,650.00 | close back above EMA50 | 21 Nov 2025 | 16,901.00 | -4.2% | 5 |
| 20 | 28 Nov 2025 | 17,818.00 | close back above EMA50 | 05 Dec 2025 | 17,167.00 | -3.7% | 5 |
| 21 | 12 Dec 2025 | 17,415.00 | close back above EMA50 | 17 Dec 2025 | 17,067.00 | -2.0% | 3 |
| 22 | 19 Dec 2025 | 17,801.00 | close back above EMA50 | 27 Jan 2026 | 18,785.00 | +5.5% | 25 |
| 23 | 30 Jan 2026 | 19,195.00 | close back above EMA50 | 04 Mar 2026 | 21,450.00 | **+11.7%** | 22 |
| 24 | 05 Mar 2026 | 21,755.00 | close back above EMA50 | 06 Mar 2026 | 21,345.00 | -1.9% | 1 |
| 25 | 10 Mar 2026 | 22,260.00 | close back above EMA50 | 13 Mar 2026 | 20,245.00 | -9.1% | 3 |
| 26 | 18 Mar 2026 | 21,570.00 | close back above EMA50 | 19 Mar 2026 | 20,720.00 | -3.9% | 1 |
| 27 | 20 Mar 2026 | 21,585.00 | close back above EMA50 | 23 Mar 2026 | 20,395.00 | -5.5% | 1 |
| 28 | 08 Apr 2026 | 22,075.00 | close back above EMA50 | 23 Apr 2026 | 20,750.00 | -6.0% | 10 |
| 29 | 02 Jul 2026 | 19,367.00 | close back above EMA50 | 03 Jul 2026 | 18,804.00 | -2.9% | 1 |
| 30 | 03 Aug 2026 | 18,494.00 | close back above EMA50 | 18 Aug 2026 | 18,200.00 | -1.6% | 11 |
| 31 | 10 Sep 2026 | 18,175.00 | close back above EMA50 | 11 Sep 2026 | 17,705.00 | -2.6% | 1 |
| 32 | 15 Oct 2026 | 17,578.00 | close back above EMA50 | 21 Oct 2026 | 16,885.00 | -3.9% | 3 |
| 33 | 02 Nov 2026 | 17,669.00 | close back above EMA50 | **open** (04 Dec 2026) | 22,945.00 | **+29.9%** | 22 |

</details>

<details><summary>Trades: G: E + F (2 closes to re-enter, 1% exit buffer)</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 17 Aug 2022 | 1,268.65 | ALPHA green | 21 Oct 2022 | 1,243.25 | -2.0% | 45 |
| 2 | 25 Oct 2022 | 1,310.65 | 2 closes above EMA50 | 22 Dec 2022 | 1,398.75 | +6.7% | 40 |
| 3 | 03 Jan 2023 | 1,499.35 | 2 closes above EMA50 | 25 Jan 2023 | 1,447.40 | -3.5% | 16 |
| 4 | 10 Apr 2023 | 1,306.25 | 2 closes above EMA50 | 13 Apr 2023 | 1,254.00 | -4.0% | 3 |
| 5 | 21 Apr 2023 | 1,334.75 | 2 closes above EMA50 | 25 Oct 2023 | 3,352.35 | **+151.2%** | 127 |
| 6 | 15 Feb 2024 | 4,968.75 | 2 closes above EMA50 | 04 Jun 2024 | 8,132.75 | **+63.7%** | 71 |
| 7 | 06 Jun 2024 | 8,435.40 | 2 closes above EMA50 | 05 Jul 2024 | 8,501.20 | +0.8% | 20 |
| 8 | 30 Jul 2024 | 9,486.85 | 2 closes above EMA50 | 05 Aug 2024 | 8,522.75 | **-10.2%** | 4 |
| 9 | 22 Aug 2024 | 8,657.90 | 2 closes above EMA50 | 27 Aug 2024 | 8,380.15 | -3.2% | 3 |
| 10 | 31 Oct 2024 | 7,863.50 | 2 closes above EMA50 | 11 Nov 2024 | 7,007.15 | **-10.9%** | 7 |
| 11 | 03 Jan 2025 | 7,331.60 | 2 closes above EMA50 | 09 Jan 2025 | 6,544.20 | **-10.7%** | 4 |
| 12 | 13 Feb 2025 | 6,768.70 | 2 closes above EMA50 | 14 Feb 2025 | 6,493.00 | -4.1% | 1 |
| 13 | 20 Feb 2025 | 6,816.80 | 2 closes above EMA50 | 08 Sep 2025 | 17,030.00 | **+149.8%** | 133 |
| 14 | 10 Sep 2025 | 18,362.00 | 2 closes above EMA50 | 25 Sep 2025 | 17,760.00 | -3.3% | 11 |
| 15 | 20 Oct 2025 | 17,533.00 | 2 closes above EMA50 | 23 Oct 2025 | 16,675.00 | -4.9% | 2 |
| 16 | 03 Nov 2025 | 18,442.00 | 2 closes above EMA50 | 13 Nov 2025 | 17,102.00 | -7.3% | 7 |
| 17 | 17 Nov 2025 | 17,574.00 | 2 closes above EMA50 | 21 Nov 2025 | 16,901.00 | -3.8% | 4 |
| 18 | 01 Dec 2025 | 18,231.00 | 2 closes above EMA50 | 05 Dec 2025 | 17,167.00 | -5.8% | 4 |
| 19 | 22 Dec 2025 | 18,364.00 | 2 closes above EMA50 | 27 Jan 2026 | 18,785.00 | +2.3% | 24 |
| 20 | 02 Feb 2026 | 19,206.00 | 2 closes above EMA50 | 04 Mar 2026 | 21,450.00 | **+11.7%** | 21 |
| 21 | 09 Apr 2026 | 22,168.00 | 2 closes above EMA50 | 23 Apr 2026 | 20,750.00 | -6.4% | 9 |
| 22 | 06 Aug 2026 | 18,690.00 | 2 closes above EMA50 | 18 Aug 2026 | 18,200.00 | -2.6% | 8 |
| 23 | 16 Oct 2026 | 17,700.00 | 2 closes above EMA50 | 21 Oct 2026 | 16,885.00 | -4.6% | 2 |
| 24 | 03 Nov 2026 | 17,787.00 | 2 closes above EMA50 | **open** (04 Dec 2026) | 22,945.00 | **+29.0%** | 21 |

</details>

