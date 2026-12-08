# HCLTECH: ALPHA + EMA50 swing backtest

Generated 08 Dec 2026 06:58 by `backtest.py`. Daily candles from Yahoo Finance (HCLTECH.NS, benchmark NIFTY 50). Test period **03 Jan 2022 – 04 Dec 2026**. Fills at the close; no brokerage or taxes.

## Current status

- **Holding** since 20 Nov 2026 at 1,344.40: +7.0% at 1,438.80.
- EMA50 (exit level): 1,364.46; the close is +5.45% from it.
- ALPHA (RS 123 ignored): red: RS 21. Checklist: 5/8.

| Condition | 04 Dec 2026 (close 1,438.80) |
|---|---|
| **ALPHA boxes** | |
| MACD Hist | ✅ 0.48 |
| RSI (14) > 50 | ✅ 57.9 |
| ADX: DI+ > DI- | ✅ DI+ 24.8 / DI- 18.7 (ADX 19) |
| RS 123 | ➖ +12.45% (ignored) |
| RS 65 | ✅ +2.84% |
| RS 21 | ❌ -7.37% |
| EMA9 | ✅ 1,408.48 (+2.15%) |
| EMA21 | ✅ 1,396.23 (+3.05%) |
| EMA50 | ✅ 1,364.46 (+5.45%) |
| EMA100 | ✅ 1,334.85 (+7.79%) |
| EMA200 | ✅ 1,347.54 (+6.77%) |
| VWAP | ✅ +2.67% |
| **ALPHA without RS 123** | red: RS 21 |
| **8-condition checklist** | |
| RS 21 > 0 | ❌ -7.37% |
| RS 51 > 0 | ✅ +4.63% |
| Close > EMA10 | ✅ 1,407.30 |
| Close > EMA20 | ✅ 1,397.29 |
| Close > EMA50 | ✅ 1,364.46 |
| MACD > 0 | ✅ 14.46 |
| ADX > 25 | ❌ 18.8 |
| RSI > 60 | ❌ 57.9 |
| **Checklist** | 5/8 |

## Results

| Version | Trades | Winners | Total | Best | Worst | Days in market |
|---|---|---|---|---|---|---|
| ALPHA green (official): buy on ALPHA green + RSI > 60 every time, exit 1% below EMA50 | 12 | 5 | **+9.4%** | +33.0% | -10.7% | 487 of 1216 |
| Your system: ALPHA entry, exit below EMA50, re-enter 1 close above | 37 | 12 | **+62.6%** | +28.8% | -8.0% | 669 of 1216 |
| B: re-enter only when ALPHA is green again | 16 | 6 | **-0.8%** | +24.4% | -8.0% | 457 of 1216 |
| C: your 8-condition checklist for entry and re-entry | 11 | 3 | **-3.5%** | +19.4% | -8.0% | 365 of 1216 |
| E: re-enter after 2 closes above EMA50 | 27 | 11 | **+61.7%** | +25.1% | -8.0% | 633 of 1216 |
| F: exit only on a close more than 1% below EMA50 | 22 | 9 | **+52.5%** | +36.8% | -10.8% | 704 of 1216 |
| G: E + F (2 closes to re-enter, 1% exit buffer) | 19 | 9 | **+50.3%** | +35.4% | -12.0% | 669 of 1216 |
| Buy and hold | — | — | **+8.5%** | — | — | 1216 of 1216 |

## Trades: your system

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 03 Jan 2022 | 1,326.15 | ALPHA green | 18 Jan 2022 | 1,219.75 | -8.0% | 11 |
| 2 | 08 Mar 2022 | 1,175.30 | close back above EMA50 | 21 Mar 2022 | 1,168.05 | -0.6% | 8 |
| 3 | 23 Mar 2022 | 1,180.70 | close back above EMA50 | 28 Mar 2022 | 1,163.95 | -1.4% | 3 |
| 4 | 04 Apr 2022 | 1,187.05 | close back above EMA50 | 06 Apr 2022 | 1,170.50 | -1.4% | 2 |
| 5 | 17 Aug 2022 | 980.60 | close back above EMA50 | 22 Aug 2022 | 959.45 | -2.2% | 3 |
| 6 | 04 Oct 2022 | 946.00 | close back above EMA50 | 11 Oct 2022 | 938.60 | -0.8% | 4 |
| 7 | 12 Oct 2022 | 952.00 | close back above EMA50 | 09 Dec 2022 | 1,027.50 | +7.9% | 40 |
| 8 | 14 Dec 2022 | 1,056.20 | close back above EMA50 | 15 Dec 2022 | 1,042.35 | -1.3% | 1 |
| 9 | 09 Jan 2023 | 1,067.45 | close back above EMA50 | 22 Feb 2023 | 1,092.60 | +2.4% | 31 |
| 10 | 01 Mar 2023 | 1,101.10 | close back above EMA50 | 13 Mar 2023 | 1,098.60 | -0.2% | 7 |
| 11 | 17 Mar 2023 | 1,108.45 | close back above EMA50 | 20 Mar 2023 | 1,090.85 | -1.6% | 1 |
| 12 | 03 Apr 2023 | 1,098.15 | close back above EMA50 | 11 Apr 2023 | 1,087.00 | -1.0% | 4 |
| 13 | 12 Apr 2023 | 1,094.50 | close back above EMA50 | 13 Apr 2023 | 1,071.85 | -2.1% | 1 |
| 14 | 09 May 2023 | 1,079.00 | close back above EMA50 | 17 May 2023 | 1,074.55 | -0.4% | 6 |
| 15 | 18 May 2023 | 1,079.90 | close back above EMA50 | 10 Jul 2023 | 1,124.50 | +4.1% | 36 |
| 16 | 14 Jul 2023 | 1,150.95 | close back above EMA50 | 21 Jul 2023 | 1,115.45 | -3.1% | 5 |
| 17 | 01 Aug 2023 | 1,138.50 | close back above EMA50 | 02 Aug 2023 | 1,130.90 | -0.7% | 1 |
| 18 | 04 Aug 2023 | 1,144.35 | close back above EMA50 | 28 Aug 2023 | 1,146.45 | +0.2% | 15 |
| 19 | 29 Aug 2023 | 1,157.55 | close back above EMA50 | 25 Oct 2023 | 1,229.00 | +6.2% | 38 |
| 20 | 26 Oct 2023 | 1,231.80 | close back above EMA50 | 20 Mar 2024 | 1,587.10 | **+28.8%** | 98 |
| 21 | 21 Mar 2024 | 1,595.80 | close back above EMA50 | 22 Mar 2024 | 1,557.85 | -2.4% | 1 |
| 22 | 07 Jun 2024 | 1,431.50 | close back above EMA50 | 31 Oct 2024 | 1,766.05 | **+23.4%** | 100 |
| 23 | 06 Nov 2024 | 1,838.40 | close back above EMA50 | 14 Jan 2025 | 1,813.55 | -1.4% | 46 |
| 24 | 23 Apr 2025 | 1,594.00 | close back above EMA50 | 28 Apr 2025 | 1,549.30 | -2.8% | 3 |
| 25 | 02 May 2025 | 1,572.40 | close back above EMA50 | 05 May 2025 | 1,568.60 | -0.2% | 1 |
| 26 | 06 May 2025 | 1,579.10 | close back above EMA50 | 07 May 2025 | 1,563.30 | -1.0% | 1 |
| 27 | 08 May 2025 | 1,580.70 | close back above EMA50 | 09 May 2025 | 1,569.40 | -0.7% | 1 |
| 28 | 12 May 2025 | 1,670.30 | close back above EMA50 | 10 Jul 2025 | 1,663.70 | -0.4% | 43 |
| 29 | 09 Oct 2025 | 1,486.50 | close back above EMA50 | 05 Jan 2026 | 1,607.60 | +8.1% | 59 |
| 30 | 06 Jan 2026 | 1,616.30 | close back above EMA50 | 04 Feb 2026 | 1,621.80 | +0.3% | 20 |
| 31 | 07 Apr 2026 | 1,441.60 | close back above EMA50 | 13 Apr 2026 | 1,429.40 | -0.8% | 4 |
| 32 | 15 Apr 2026 | 1,451.30 | close back above EMA50 | 17 Apr 2026 | 1,442.30 | -0.6% | 2 |
| 33 | 13 Jul 2026 | 1,221.20 | close back above EMA50 | 14 Jul 2026 | 1,166.70 | -4.5% | 1 |
| 34 | 16 Jul 2026 | 1,187.40 | close back above EMA50 | 07 Sep 2026 | 1,282.80 | +8.0% | 37 |
| 35 | 21 Sep 2026 | 1,281.00 | close back above EMA50 | 22 Sep 2026 | 1,270.40 | -0.8% | 1 |
| 36 | 13 Oct 2026 | 1,326.00 | close back above EMA50 | 19 Nov 2026 | 1,332.90 | +0.5% | 25 |
| 37 | 20 Nov 2026 | 1,344.40 | close back above EMA50 | **open** (04 Dec 2026) | 1,438.80 | +7.0% | 9 |

## EMA50 crossovers and when each signal confirmed

| Crossed above EMA50 | Close | ALPHA red that day (RS 123 ignored) | ALPHA all green | 8-condition checklist | High in next 40 days | Low in next 40 days |
|---|---|---|---|---|---|---|
| 08 Mar 2022 | 1,175.30 | ADX: DI+ > DI- | 11 Mar 2022 at 1,193.45 | — | 1,215.00 (+3.4%, 17 Mar 2022) | -12.5% |
| 23 Mar 2022 | 1,180.70 | ADX: DI+ > DI-, RS 65 | — | — | 1,203.00 (+1.9%, 05 Apr 2022) | -14.9% |
| 04 Apr 2022 | 1,187.05 | MACD Hist, RS 65, RS 21 | — | — | 1,203.00 (+1.3%, 05 Apr 2022) | -18.9% |
| 17 Aug 2022 | 980.60 | RS 65, RS 21, EMA100, EMA200 | — | — | 989.05 (+0.9%, 13 Oct 2022) | -10.1% |
| 04 Oct 2022 | 946.00 | RS 65, EMA100, EMA200 | 20 Oct 2022 at 1,017.40 | 27 Oct 2022 at 1,032.05 | 1,150.65 (+21.6%, 01 Dec 2022) | -1.1% |
| 12 Oct 2022 | 952.00 | RS 65, EMA100, EMA200 | 20 Oct 2022 at 1,017.40 | 27 Oct 2022 at 1,032.05 | 1,150.65 (+20.9%, 01 Dec 2022) | -0.9% |
| 14 Dec 2022 | 1,056.20 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA9, EMA21 | 09 Jan 2023 at 1,067.45 | — | 1,156.65 (+9.5%, 03 Feb 2023) | -4.2% |
| 09 Jan 2023 | 1,067.45 | none (all green) | 09 Jan 2023 at 1,067.45 | — | 1,156.65 (+8.4%, 03 Feb 2023) | -2.6% |
| 01 Mar 2023 | 1,101.10 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA21 | 03 Apr 2023 at 1,098.15 | — | 1,148.00 (+4.3%, 06 Mar 2023) | -7.7% |
| 17 Mar 2023 | 1,108.45 | MACD Hist | 03 Apr 2023 at 1,098.15 | — | 1,117.10 (+0.8%, 17 Mar 2023) | -8.3% |
| 03 Apr 2023 | 1,098.15 | none (all green) | 03 Apr 2023 at 1,098.15 | — | 1,155.15 (+5.2%, 01 Jun 2023) | -7.5% |
| 12 Apr 2023 | 1,094.50 | ADX: DI+ > DI-, RS 21, VWAP | — | — | 1,155.15 (+5.5%, 01 Jun 2023) | -7.1% |
| 09 May 2023 | 1,079.00 | ADX: DI+ > DI-, RS 65, RS 21 | — | — | 1,195.00 (+10.8%, 03 Jul 2023) | -1.5% |
| 18 May 2023 | 1,079.90 | ADX: DI+ > DI-, RS 65, RS 21, EMA9 | 05 Jul 2023 at 1,194.80 | 05 Jul 2023 at 1,194.80 | 1,202.60 (+11.4%, 05 Jul 2023) | -0.6% |
| 14 Jul 2023 | 1,150.95 | MACD Hist, ADX: DI+ > DI-, RS 65, RS 21 | 11 Aug 2023 at 1,171.45 | — | 1,269.55 (+10.3%, 08 Sep 2023) | -4.9% |
| 01 Aug 2023 | 1,138.50 | MACD Hist, ADX: DI+ > DI-, RS 65, RS 21 | 11 Aug 2023 at 1,171.45 | 12 Sep 2023 at 1,282.40 | 1,311.30 (+15.2%, 18 Sep 2023) | -2.3% |
| 04 Aug 2023 | 1,144.35 | ADX: DI+ > DI-, RS 21 | 11 Aug 2023 at 1,171.45 | 12 Sep 2023 at 1,282.40 | 1,311.30 (+14.6%, 18 Sep 2023) | -1.7% |
| 29 Aug 2023 | 1,157.55 | MACD Hist, ADX: DI+ > DI-, RS 65, EMA9, EMA21 | 04 Sep 2023 at 1,232.50 | 12 Sep 2023 at 1,282.40 | 1,311.30 (+13.3%, 18 Sep 2023) | -0.8% |
| 26 Oct 2023 | 1,231.80 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, EMA9, EMA21, VWAP | 31 Oct 2023 at 1,276.00 | 23 Nov 2023 at 1,329.00 | 1,509.90 (+22.6%, 18 Dec 2023) | -1.6% |
| 21 Mar 2024 | 1,595.80 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA9, EMA21 | — | — | 1,619.95 (+1.5%, 21 Mar 2024) | -18.4% |
| 07 Jun 2024 | 1,431.50 | RS 65, EMA100 | 26 Jul 2024 at 1,635.35 | 12 Jul 2024 at 1,560.20 | 1,655.50 (+15.6%, 01 Aug 2024) | -2.4% |
| 06 Nov 2024 | 1,838.40 | MACD Hist | 11 Nov 2024 at 1,867.30 | 18 Dec 2024 at 1,960.35 | 1,992.10 (+8.4%, 03 Jan 2025) | -3.0% |
| 23 Apr 2025 | 1,594.00 | RS 65, RS 21, EMA100, EMA200 | 17 Jun 2025 at 1,729.60 | 16 Jun 2025 at 1,723.00 | 1,745.00 (+9.5%, 18 Jun 2025) | -3.6% |
| 02 May 2025 | 1,572.40 | RS 65, RS 21, EMA100, EMA200 | 17 Jun 2025 at 1,729.60 | 16 Jun 2025 at 1,723.00 | 1,745.00 (+11.0%, 18 Jun 2025) | -1.7% |
| 06 May 2025 | 1,579.10 | RS 65, RS 21, EMA100, EMA200, VWAP | 17 Jun 2025 at 1,729.60 | 16 Jun 2025 at 1,723.00 | 1,752.50 (+11.0%, 27 Jun 2025) | -2.2% |
| 08 May 2025 | 1,580.70 | RS 65, EMA100, EMA200 | 17 Jun 2025 at 1,729.60 | 16 Jun 2025 at 1,723.00 | 1,752.50 (+10.9%, 27 Jun 2025) | -1.6% |
| 12 May 2025 | 1,670.30 | RS 65 | 17 Jun 2025 at 1,729.60 | 16 Jun 2025 at 1,723.00 | 1,752.50 (+4.9%, 27 Jun 2025) | -4.6% |
| 09 Oct 2025 | 1,486.50 | RS 65, EMA100, EMA200 | 11 Nov 2025 at 1,570.00 | 16 Oct 2025 at 1,515.00 | 1,691.00 (+13.8%, 05 Dec 2025) | -2.3% |
| 06 Jan 2026 | 1,616.30 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA9, EMA21 | 13 Jan 2026 at 1,665.00 | — | 1,780.10 (+10.1%, 03 Feb 2026) | -18.2% |
| 07 Apr 2026 | 1,441.60 | EMA100, EMA200 | — | — | 1,474.90 (+2.3%, 15 Apr 2026) | -23.5% |
| 15 Apr 2026 | 1,451.30 | RS 65, EMA100, EMA200 | — | — | 1,474.90 (+1.6%, 15 Apr 2026) | -24.9% |
| 13 Jul 2026 | 1,221.20 | RS 65, EMA100, EMA200 | 03 Aug 2026 at 1,377.00 | 28 Jul 2026 at 1,318.60 | 1,379.80 (+13.0%, 11 Aug 2026) | -6.3% |
| 16 Jul 2026 | 1,187.40 | RS 65, EMA100, EMA200 | 03 Aug 2026 at 1,377.00 | 28 Jul 2026 at 1,318.60 | 1,379.80 (+16.2%, 11 Aug 2026) | -1.1% |
| 21 Sep 2026 | 1,281.00 | MACD Hist, EMA100, EMA200 | 13 Oct 2026 at 1,326.00 | 22 Oct 2026 at 1,421.70 | 1,469.00 (+14.7%, 06 Nov 2026) | -8.4% |
| 13 Oct 2026 | 1,326.00 | none (all green) | 13 Oct 2026 at 1,326.00 | 22 Oct 2026 at 1,421.70 | 1,469.00 (+10.8%, 06 Nov 2026) | -6.6% |
| 20 Nov 2026 | 1,344.40 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 65, RS 21, EMA9, EMA21 | — | — | 1,468.60 (+9.2%, 26 Nov 2026) | -2.0% |

<details><summary>Trades: ALPHA green (official): buy on ALPHA green + RSI > 60 every time, exit 1% below EMA50</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 03 Jan 2022 | 1,326.15 | ALPHA green + RSI > 60 | 18 Jan 2022 | 1,219.75 | -8.0% | 11 |
| 2 | 14 Mar 2022 | 1,202.85 | ALPHA green + RSI > 60 again | 28 Mar 2022 | 1,163.95 | -3.2% | 9 |
| 3 | 20 Oct 2022 | 1,017.40 | ALPHA green + RSI > 60 again | 09 Dec 2022 | 1,027.50 | +1.0% | 34 |
| 4 | 16 Jan 2023 | 1,093.70 | ALPHA green + RSI > 60 again | 27 Feb 2023 | 1,083.95 | -0.9% | 29 |
| 5 | 05 Jul 2023 | 1,194.80 | ALPHA green + RSI > 60 again | 11 Jul 2023 | 1,114.90 | -6.7% | 4 |
| 6 | 11 Aug 2023 | 1,171.45 | ALPHA green + RSI > 60 again | 22 Mar 2024 | 1,557.85 | **+33.0%** | 150 |
| 7 | 26 Jul 2024 | 1,635.35 | ALPHA green + RSI > 60 again | 01 Nov 2024 | 1,757.40 | +7.5% | 68 |
| 8 | 11 Nov 2024 | 1,867.30 | ALPHA green + RSI > 60 again | 14 Jan 2025 | 1,813.55 | -2.9% | 43 |
| 9 | 17 Jun 2025 | 1,729.60 | ALPHA green + RSI > 60 again | 11 Jul 2025 | 1,638.30 | -5.3% | 18 |
| 10 | 11 Nov 2025 | 1,570.00 | ALPHA green + RSI > 60 again | 04 Feb 2026 | 1,621.80 | +3.3% | 59 |
| 11 | 03 Aug 2026 | 1,377.00 | ALPHA green + RSI > 60 again | 09 Sep 2026 | 1,229.80 | **-10.7%** | 27 |
| 12 | 13 Oct 2026 | 1,326.00 | ALPHA green + RSI > 60 again | **open** (04 Dec 2026) | 1,438.80 | +8.5% | 35 |

</details>

<details><summary>Trades: B: re-enter only when ALPHA is green again</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 03 Jan 2022 | 1,326.15 | ALPHA green | 18 Jan 2022 | 1,219.75 | -8.0% | 11 |
| 2 | 11 Mar 2022 | 1,193.45 | ALPHA green again | 21 Mar 2022 | 1,168.05 | -2.1% | 5 |
| 3 | 20 Oct 2022 | 1,017.40 | ALPHA green again | 09 Dec 2022 | 1,027.50 | +1.0% | 34 |
| 4 | 09 Jan 2023 | 1,067.45 | ALPHA green again | 22 Feb 2023 | 1,092.60 | +2.4% | 31 |
| 5 | 03 Apr 2023 | 1,098.15 | ALPHA green again | 11 Apr 2023 | 1,087.00 | -1.0% | 4 |
| 6 | 05 Jul 2023 | 1,194.80 | ALPHA green again | 10 Jul 2023 | 1,124.50 | -5.9% | 3 |
| 7 | 11 Aug 2023 | 1,171.45 | ALPHA green again | 28 Aug 2023 | 1,146.45 | -2.1% | 10 |
| 8 | 04 Sep 2023 | 1,232.50 | ALPHA green again | 25 Oct 2023 | 1,229.00 | -0.3% | 34 |
| 9 | 31 Oct 2023 | 1,276.00 | ALPHA green again | 20 Mar 2024 | 1,587.10 | **+24.4%** | 95 |
| 10 | 26 Jul 2024 | 1,635.35 | ALPHA green again | 31 Oct 2024 | 1,766.05 | +8.0% | 67 |
| 11 | 11 Nov 2024 | 1,867.30 | ALPHA green again | 14 Jan 2025 | 1,813.55 | -2.9% | 43 |
| 12 | 17 Jun 2025 | 1,729.60 | ALPHA green again | 10 Jul 2025 | 1,663.70 | -3.8% | 17 |
| 13 | 11 Nov 2025 | 1,570.00 | ALPHA green again | 05 Jan 2026 | 1,607.60 | +2.4% | 38 |
| 14 | 13 Jan 2026 | 1,665.00 | ALPHA green again | 04 Feb 2026 | 1,621.80 | -2.6% | 15 |
| 15 | 03 Aug 2026 | 1,377.00 | ALPHA green again | 07 Sep 2026 | 1,282.80 | -6.8% | 25 |
| 16 | 13 Oct 2026 | 1,326.00 | ALPHA green again | 19 Nov 2026 | 1,332.90 | +0.5% | 25 |

</details>

<details><summary>Trades: C: your 8-condition checklist for entry and re-entry</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 03 Jan 2022 | 1,326.15 | 8 conditions met | 18 Jan 2022 | 1,219.75 | -8.0% | 11 |
| 2 | 27 Oct 2022 | 1,032.05 | 8 conditions met | 09 Dec 2022 | 1,027.50 | -0.4% | 30 |
| 3 | 05 Jul 2023 | 1,194.80 | 8 conditions met | 10 Jul 2023 | 1,124.50 | -5.9% | 3 |
| 4 | 12 Sep 2023 | 1,282.40 | 8 conditions met | 25 Oct 2023 | 1,229.00 | -4.2% | 28 |
| 5 | 23 Nov 2023 | 1,329.00 | 8 conditions met | 20 Mar 2024 | 1,587.10 | **+19.4%** | 79 |
| 6 | 12 Jul 2024 | 1,560.20 | 8 conditions met | 31 Oct 2024 | 1,766.05 | **+13.2%** | 76 |
| 7 | 18 Dec 2024 | 1,960.35 | 8 conditions met | 14 Jan 2025 | 1,813.55 | -7.5% | 18 |
| 8 | 16 Jun 2025 | 1,723.00 | 8 conditions met | 10 Jul 2025 | 1,663.70 | -3.4% | 18 |
| 9 | 16 Oct 2025 | 1,515.00 | 8 conditions met | 05 Jan 2026 | 1,607.60 | +6.1% | 54 |
| 10 | 28 Jul 2026 | 1,318.60 | 8 conditions met | 07 Sep 2026 | 1,282.80 | -2.7% | 29 |
| 11 | 22 Oct 2026 | 1,421.70 | 8 conditions met | 19 Nov 2026 | 1,332.90 | -6.2% | 19 |

</details>

<details><summary>Trades: E: re-enter after 2 closes above EMA50</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 03 Jan 2022 | 1,326.15 | ALPHA green | 18 Jan 2022 | 1,219.75 | -8.0% | 11 |
| 2 | 09 Mar 2022 | 1,182.70 | 2 closes above EMA50 | 21 Mar 2022 | 1,168.05 | -1.2% | 7 |
| 3 | 24 Mar 2022 | 1,192.10 | 2 closes above EMA50 | 28 Mar 2022 | 1,163.95 | -2.4% | 2 |
| 4 | 05 Apr 2022 | 1,195.45 | 2 closes above EMA50 | 06 Apr 2022 | 1,170.50 | -2.1% | 1 |
| 5 | 18 Aug 2022 | 973.50 | 2 closes above EMA50 | 22 Aug 2022 | 959.45 | -1.4% | 2 |
| 6 | 06 Oct 2022 | 964.55 | 2 closes above EMA50 | 11 Oct 2022 | 938.60 | -2.7% | 3 |
| 7 | 13 Oct 2022 | 982.10 | 2 closes above EMA50 | 09 Dec 2022 | 1,027.50 | +4.6% | 39 |
| 8 | 10 Jan 2023 | 1,063.85 | 2 closes above EMA50 | 22 Feb 2023 | 1,092.60 | +2.7% | 30 |
| 9 | 02 Mar 2023 | 1,105.95 | 2 closes above EMA50 | 13 Mar 2023 | 1,098.60 | -0.7% | 6 |
| 10 | 05 Apr 2023 | 1,111.20 | 2 closes above EMA50 | 11 Apr 2023 | 1,087.00 | -2.2% | 3 |
| 11 | 10 May 2023 | 1,078.30 | 2 closes above EMA50 | 17 May 2023 | 1,074.55 | -0.3% | 5 |
| 12 | 19 May 2023 | 1,095.35 | 2 closes above EMA50 | 10 Jul 2023 | 1,124.50 | +2.7% | 35 |
| 13 | 17 Jul 2023 | 1,153.75 | 2 closes above EMA50 | 21 Jul 2023 | 1,115.45 | -3.3% | 4 |
| 14 | 07 Aug 2023 | 1,150.80 | 2 closes above EMA50 | 28 Aug 2023 | 1,146.45 | -0.4% | 14 |
| 15 | 30 Aug 2023 | 1,170.50 | 2 closes above EMA50 | 25 Oct 2023 | 1,229.00 | +5.0% | 37 |
| 16 | 27 Oct 2023 | 1,268.70 | 2 closes above EMA50 | 20 Mar 2024 | 1,587.10 | **+25.1%** | 97 |
| 17 | 10 Jun 2024 | 1,418.75 | 2 closes above EMA50 | 31 Oct 2024 | 1,766.05 | **+24.5%** | 99 |
| 18 | 07 Nov 2024 | 1,831.95 | 2 closes above EMA50 | 14 Jan 2025 | 1,813.55 | -1.0% | 45 |
| 19 | 24 Apr 2025 | 1,586.70 | 2 closes above EMA50 | 28 Apr 2025 | 1,549.30 | -2.4% | 2 |
| 20 | 13 May 2025 | 1,619.60 | 2 closes above EMA50 | 10 Jul 2025 | 1,663.70 | +2.7% | 42 |
| 21 | 10 Oct 2025 | 1,495.50 | 2 closes above EMA50 | 05 Jan 2026 | 1,607.60 | +7.5% | 58 |
| 22 | 07 Jan 2026 | 1,647.70 | 2 closes above EMA50 | 04 Feb 2026 | 1,621.80 | -1.6% | 19 |
| 23 | 08 Apr 2026 | 1,461.00 | 2 closes above EMA50 | 13 Apr 2026 | 1,429.40 | -2.2% | 3 |
| 24 | 16 Apr 2026 | 1,450.20 | 2 closes above EMA50 | 17 Apr 2026 | 1,442.30 | -0.5% | 1 |
| 25 | 17 Jul 2026 | 1,203.90 | 2 closes above EMA50 | 07 Sep 2026 | 1,282.80 | +6.6% | 36 |
| 26 | 14 Oct 2026 | 1,327.00 | 2 closes above EMA50 | 19 Nov 2026 | 1,332.90 | +0.4% | 24 |
| 27 | 23 Nov 2026 | 1,364.30 | 2 closes above EMA50 | **open** (04 Dec 2026) | 1,438.80 | +5.5% | 8 |

</details>

<details><summary>Trades: F: exit only on a close more than 1% below EMA50</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 03 Jan 2022 | 1,326.15 | ALPHA green | 18 Jan 2022 | 1,219.75 | -8.0% | 11 |
| 2 | 08 Mar 2022 | 1,175.30 | close back above EMA50 | 28 Mar 2022 | 1,163.95 | -1.0% | 13 |
| 3 | 04 Apr 2022 | 1,187.05 | close back above EMA50 | 11 Apr 2022 | 1,133.50 | -4.5% | 5 |
| 4 | 17 Aug 2022 | 980.60 | close back above EMA50 | 22 Aug 2022 | 959.45 | -2.2% | 3 |
| 5 | 04 Oct 2022 | 946.00 | close back above EMA50 | 09 Dec 2022 | 1,027.50 | +8.6% | 45 |
| 6 | 14 Dec 2022 | 1,056.20 | close back above EMA50 | 15 Dec 2022 | 1,042.35 | -1.3% | 1 |
| 7 | 09 Jan 2023 | 1,067.45 | close back above EMA50 | 27 Feb 2023 | 1,083.95 | +1.5% | 34 |
| 8 | 01 Mar 2023 | 1,101.10 | close back above EMA50 | 14 Mar 2023 | 1,084.05 | -1.5% | 8 |
| 9 | 17 Mar 2023 | 1,108.45 | close back above EMA50 | 21 Mar 2023 | 1,083.90 | -2.2% | 2 |
| 10 | 03 Apr 2023 | 1,098.15 | close back above EMA50 | 13 Apr 2023 | 1,071.85 | -2.4% | 6 |
| 11 | 09 May 2023 | 1,079.00 | close back above EMA50 | 11 Jul 2023 | 1,114.90 | +3.3% | 44 |
| 12 | 14 Jul 2023 | 1,150.95 | close back above EMA50 | 21 Jul 2023 | 1,115.45 | -3.1% | 5 |
| 13 | 01 Aug 2023 | 1,138.50 | close back above EMA50 | 22 Mar 2024 | 1,557.85 | **+36.8%** | 158 |
| 14 | 07 Jun 2024 | 1,431.50 | close back above EMA50 | 01 Nov 2024 | 1,757.40 | **+22.8%** | 101 |
| 15 | 06 Nov 2024 | 1,838.40 | close back above EMA50 | 14 Jan 2025 | 1,813.55 | -1.4% | 46 |
| 16 | 23 Apr 2025 | 1,594.00 | close back above EMA50 | 28 Apr 2025 | 1,549.30 | -2.8% | 3 |
| 17 | 02 May 2025 | 1,572.40 | close back above EMA50 | 11 Jul 2025 | 1,638.30 | +4.2% | 50 |
| 18 | 09 Oct 2025 | 1,486.50 | close back above EMA50 | 04 Feb 2026 | 1,621.80 | +9.1% | 80 |
| 19 | 07 Apr 2026 | 1,441.60 | close back above EMA50 | 22 Apr 2026 | 1,285.30 | **-10.8%** | 10 |
| 20 | 13 Jul 2026 | 1,221.20 | close back above EMA50 | 09 Sep 2026 | 1,229.80 | +0.7% | 42 |
| 21 | 21 Sep 2026 | 1,281.00 | close back above EMA50 | 23 Sep 2026 | 1,256.70 | -1.9% | 2 |
| 22 | 13 Oct 2026 | 1,326.00 | close back above EMA50 | **open** (04 Dec 2026) | 1,438.80 | +8.5% | 35 |

</details>

<details><summary>Trades: G: E + F (2 closes to re-enter, 1% exit buffer)</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 03 Jan 2022 | 1,326.15 | ALPHA green | 18 Jan 2022 | 1,219.75 | -8.0% | 11 |
| 2 | 09 Mar 2022 | 1,182.70 | 2 closes above EMA50 | 28 Mar 2022 | 1,163.95 | -1.6% | 12 |
| 3 | 05 Apr 2022 | 1,195.45 | 2 closes above EMA50 | 11 Apr 2022 | 1,133.50 | -5.2% | 4 |
| 4 | 18 Aug 2022 | 973.50 | 2 closes above EMA50 | 22 Aug 2022 | 959.45 | -1.4% | 2 |
| 5 | 06 Oct 2022 | 964.55 | 2 closes above EMA50 | 09 Dec 2022 | 1,027.50 | +6.5% | 44 |
| 6 | 10 Jan 2023 | 1,063.85 | 2 closes above EMA50 | 27 Feb 2023 | 1,083.95 | +1.9% | 33 |
| 7 | 02 Mar 2023 | 1,105.95 | 2 closes above EMA50 | 14 Mar 2023 | 1,084.05 | -2.0% | 7 |
| 8 | 05 Apr 2023 | 1,111.20 | 2 closes above EMA50 | 13 Apr 2023 | 1,071.85 | -3.5% | 5 |
| 9 | 10 May 2023 | 1,078.30 | 2 closes above EMA50 | 11 Jul 2023 | 1,114.90 | +3.4% | 43 |
| 10 | 17 Jul 2023 | 1,153.75 | 2 closes above EMA50 | 21 Jul 2023 | 1,115.45 | -3.3% | 4 |
| 11 | 07 Aug 2023 | 1,150.80 | 2 closes above EMA50 | 22 Mar 2024 | 1,557.85 | **+35.4%** | 154 |
| 12 | 10 Jun 2024 | 1,418.75 | 2 closes above EMA50 | 01 Nov 2024 | 1,757.40 | **+23.9%** | 100 |
| 13 | 07 Nov 2024 | 1,831.95 | 2 closes above EMA50 | 14 Jan 2025 | 1,813.55 | -1.0% | 45 |
| 14 | 24 Apr 2025 | 1,586.70 | 2 closes above EMA50 | 28 Apr 2025 | 1,549.30 | -2.4% | 2 |
| 15 | 13 May 2025 | 1,619.60 | 2 closes above EMA50 | 11 Jul 2025 | 1,638.30 | +1.2% | 43 |
| 16 | 10 Oct 2025 | 1,495.50 | 2 closes above EMA50 | 04 Feb 2026 | 1,621.80 | +8.4% | 79 |
| 17 | 08 Apr 2026 | 1,461.00 | 2 closes above EMA50 | 22 Apr 2026 | 1,285.30 | **-12.0%** | 9 |
| 18 | 17 Jul 2026 | 1,203.90 | 2 closes above EMA50 | 09 Sep 2026 | 1,229.80 | +2.2% | 38 |
| 19 | 14 Oct 2026 | 1,327.00 | 2 closes above EMA50 | **open** (04 Dec 2026) | 1,438.80 | +8.4% | 34 |

</details>

