# ICICIBANK: ALPHA + EMA50 swing backtest

Generated 08 Dec 2026 06:58 by `backtest.py`. Daily candles from Yahoo Finance (ICICIBANK.NS, benchmark NIFTY 50). Test period **03 Jan 2022 – 04 Dec 2026**. Fills at the close; no brokerage or taxes.

## Current status

- **Holding** since 15 Oct 2026 at 1,389.40: +19.7% at 1,663.00.
- EMA50 (exit level): 1,509.65; the close is +10.16% from it.
- ALPHA (RS 123 ignored): red: MACD Hist. Checklist: 8/8.

| Condition | 04 Dec 2026 (close 1,663.00) |
|---|---|
| **ALPHA boxes** | |
| MACD Hist | ❌ -1.67 |
| RSI (14) > 50 | ✅ 64.8 |
| ADX: DI+ > DI- | ✅ DI+ 31.9 / DI- 10.1 (ADX 53) |
| RS 123 | ➖ +19.69% (ignored) |
| RS 65 | ✅ +9.95% |
| RS 21 | ✅ +8.17% |
| EMA9 | ✅ 1,636.88 (+1.60%) |
| EMA21 | ✅ 1,589.13 (+4.65%) |
| EMA50 | ✅ 1,509.65 (+10.16%) |
| EMA100 | ✅ 1,453.33 (+14.43%) |
| EMA200 | ✅ 1,411.09 (+17.85%) |
| VWAP | ✅ +0.29% |
| **ALPHA without RS 123** | red: MACD Hist |
| **8-condition checklist** | |
| RS 21 > 0 | ✅ +8.17% |
| RS 51 > 0 | ✅ +12.84% |
| Close > EMA10 | ✅ 1,633.36 |
| Close > EMA20 | ✅ 1,593.10 |
| Close > EMA50 | ✅ 1,509.65 |
| MACD > 0 | ✅ 55.30 |
| ADX > 25 | ✅ 52.5 |
| RSI > 60 | ✅ 64.8 |
| **Checklist** | 8/8 |

## Results

| Version | Trades | Winners | Total | Best | Worst | Days in market |
|---|---|---|---|---|---|---|
| ALPHA green (official): buy on ALPHA green + RSI > 60 every time, exit 1% below EMA50 | 15 | 7 | **+32.3%** | +16.7% | -6.0% | 653 of 1216 |
| Your system: ALPHA entry, exit below EMA50, re-enter 1 close above | 56 | 18 | **+57.3%** | +19.7% | -3.8% | 763 of 1216 |
| B: re-enter only when ALPHA is green again | 22 | 8 | **+32.5%** | +19.7% | -3.9% | 555 of 1216 |
| C: your 8-condition checklist for entry and re-entry | 12 | 5 | **+5.2%** | +16.8% | -8.6% | 349 of 1216 |
| E: re-enter after 2 closes above EMA50 | 42 | 11 | **+32.0%** | +19.0% | -4.4% | 708 of 1216 |
| F: exit only on a close more than 1% below EMA50 | 27 | 10 | **+79.1%** | +19.7% | -2.5% | 851 of 1216 |
| G: E + F (2 closes to re-enter, 1% exit buffer) | 22 | 10 | **+55.8%** | +19.0% | -4.4% | 803 of 1216 |
| Buy and hold | — | — | **+117.5%** | — | — | 1216 of 1216 |

## Trades: your system

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 03 Jan 2022 | 764.70 | ALPHA green | 14 Feb 2022 | 753.70 | -1.4% | 29 |
| 2 | 01 Apr 2022 | 736.25 | close back above EMA50 | 27 Apr 2022 | 736.70 | +0.1% | 16 |
| 3 | 28 Apr 2022 | 747.15 | close back above EMA50 | 02 May 2022 | 741.00 | -0.8% | 2 |
| 4 | 26 May 2022 | 728.50 | close back above EMA50 | 08 Jun 2022 | 729.50 | +0.1% | 9 |
| 5 | 09 Jun 2022 | 732.75 | close back above EMA50 | 10 Jun 2022 | 720.00 | -1.7% | 1 |
| 6 | 04 Jul 2022 | 720.10 | close back above EMA50 | 27 Sep 2022 | 852.55 | **+18.4%** | 58 |
| 7 | 30 Sep 2022 | 862.00 | close back above EMA50 | 03 Oct 2022 | 848.35 | -1.6% | 1 |
| 8 | 04 Oct 2022 | 867.65 | close back above EMA50 | 13 Oct 2022 | 853.60 | -1.6% | 6 |
| 9 | 14 Oct 2022 | 870.25 | close back above EMA50 | 15 Dec 2022 | 908.80 | +4.4% | 42 |
| 10 | 29 Dec 2022 | 908.05 | close back above EMA50 | 30 Dec 2022 | 890.85 | -1.9% | 1 |
| 11 | 03 Mar 2023 | 868.55 | close back above EMA50 | 09 Mar 2023 | 855.95 | -1.5% | 3 |
| 12 | 22 Mar 2023 | 860.20 | close back above EMA50 | 23 Mar 2023 | 855.45 | -0.6% | 1 |
| 13 | 31 Mar 2023 | 877.25 | close back above EMA50 | 19 Jun 2023 | 923.15 | +5.2% | 52 |
| 14 | 20 Jun 2023 | 925.55 | close back above EMA50 | 23 Jun 2023 | 923.50 | -0.2% | 3 |
| 15 | 26 Jun 2023 | 927.45 | close back above EMA50 | 11 Aug 2023 | 952.85 | +2.7% | 33 |
| 16 | 14 Aug 2023 | 959.55 | close back above EMA50 | 16 Aug 2023 | 956.50 | -0.3% | 1 |
| 17 | 23 Aug 2023 | 966.85 | close back above EMA50 | 30 Aug 2023 | 958.90 | -0.8% | 5 |
| 18 | 01 Sep 2023 | 968.70 | close back above EMA50 | 06 Sep 2023 | 957.50 | -1.2% | 3 |
| 19 | 07 Sep 2023 | 965.65 | close back above EMA50 | 21 Sep 2023 | 959.30 | -0.7% | 9 |
| 20 | 06 Nov 2023 | 945.45 | close back above EMA50 | 08 Nov 2023 | 935.75 | -1.0% | 2 |
| 21 | 29 Nov 2023 | 939.60 | close back above EMA50 | 30 Nov 2023 | 934.95 | -0.5% | 1 |
| 22 | 01 Dec 2023 | 946.70 | close back above EMA50 | 17 Jan 2024 | 981.75 | +3.7% | 32 |
| 23 | 18 Jan 2024 | 986.35 | close back above EMA50 | 08 Feb 2024 | 989.30 | +0.3% | 13 |
| 24 | 09 Feb 2024 | 1,010.70 | close back above EMA50 | 12 Feb 2024 | 996.10 | -1.4% | 1 |
| 25 | 13 Feb 2024 | 1,019.80 | close back above EMA50 | 18 Apr 2024 | 1,055.45 | +3.5% | 42 |
| 26 | 19 Apr 2024 | 1,067.25 | close back above EMA50 | 29 May 2024 | 1,102.00 | +3.3% | 26 |
| 27 | 30 May 2024 | 1,113.70 | close back above EMA50 | 04 Jun 2024 | 1,071.45 | -3.8% | 3 |
| 28 | 05 Jun 2024 | 1,108.65 | close back above EMA50 | 13 Jun 2024 | 1,107.35 | -0.1% | 6 |
| 29 | 18 Jun 2024 | 1,122.85 | close back above EMA50 | 05 Aug 2024 | 1,172.60 | +4.4% | 33 |
| 30 | 16 Aug 2024 | 1,187.25 | close back above EMA50 | 19 Aug 2024 | 1,175.90 | -1.0% | 1 |
| 31 | 22 Aug 2024 | 1,191.10 | close back above EMA50 | 04 Oct 2024 | 1,239.75 | +4.1% | 30 |
| 32 | 09 Oct 2024 | 1,244.15 | close back above EMA50 | 11 Oct 2024 | 1,223.00 | -1.7% | 2 |
| 33 | 15 Oct 2024 | 1,255.50 | close back above EMA50 | 17 Oct 2024 | 1,231.25 | -1.9% | 2 |
| 34 | 18 Oct 2024 | 1,264.50 | close back above EMA50 | 08 Nov 2024 | 1,258.85 | -0.4% | 15 |
| 35 | 11 Nov 2024 | 1,269.30 | close back above EMA50 | 13 Nov 2024 | 1,253.70 | -1.2% | 2 |
| 36 | 22 Nov 2024 | 1,278.05 | close back above EMA50 | 19 Dec 2024 | 1,286.90 | +0.7% | 19 |
| 37 | 23 Dec 2024 | 1,296.80 | close back above EMA50 | 31 Dec 2024 | 1,281.65 | -1.2% | 5 |
| 38 | 04 Feb 2025 | 1,268.20 | close back above EMA50 | 07 Feb 2025 | 1,256.90 | -0.9% | 3 |
| 39 | 10 Feb 2025 | 1,262.60 | close back above EMA50 | 11 Feb 2025 | 1,252.75 | -0.8% | 1 |
| 40 | 19 Feb 2025 | 1,261.65 | close back above EMA50 | 20 Feb 2025 | 1,249.95 | -0.9% | 1 |
| 41 | 11 Mar 2025 | 1,245.40 | close back above EMA50 | 17 Jul 2025 | 1,418.70 | **+13.9%** | 86 |
| 42 | 18 Jul 2025 | 1,425.80 | close back above EMA50 | 07 Aug 2025 | 1,440.30 | +1.0% | 14 |
| 43 | 21 Aug 2025 | 1,446.00 | close back above EMA50 | 22 Aug 2025 | 1,436.40 | -0.7% | 1 |
| 44 | 16 Oct 2025 | 1,417.30 | close back above EMA50 | 20 Oct 2025 | 1,390.30 | -1.9% | 2 |
| 45 | 13 Nov 2025 | 1,385.90 | close back above EMA50 | 14 Nov 2025 | 1,373.00 | -0.9% | 1 |
| 46 | 19 Nov 2025 | 1,383.10 | close back above EMA50 | 21 Nov 2025 | 1,369.50 | -1.0% | 2 |
| 47 | 27 Nov 2025 | 1,392.20 | close back above EMA50 | 02 Dec 2025 | 1,373.00 | -1.4% | 3 |
| 48 | 03 Dec 2025 | 1,391.50 | close back above EMA50 | 09 Dec 2025 | 1,375.20 | -1.2% | 4 |
| 49 | 05 Jan 2026 | 1,371.50 | close back above EMA50 | 19 Jan 2026 | 1,380.60 | +0.7% | 10 |
| 50 | 29 Jan 2026 | 1,383.60 | close back above EMA50 | 30 Jan 2026 | 1,355.00 | -2.1% | 1 |
| 51 | 03 Feb 2026 | 1,389.70 | close back above EMA50 | 24 Feb 2026 | 1,384.80 | -0.4% | 15 |
| 52 | 25 Feb 2026 | 1,400.50 | close back above EMA50 | 27 Feb 2026 | 1,378.90 | -1.5% | 2 |
| 53 | 10 Apr 2026 | 1,321.90 | close back above EMA50 | 27 Apr 2026 | 1,314.10 | -0.6% | 10 |
| 54 | 25 May 2026 | 1,291.80 | close back above EMA50 | 26 May 2026 | 1,279.10 | -1.0% | 1 |
| 55 | 10 Jun 2026 | 1,293.30 | close back above EMA50 | 08 Sep 2026 | 1,399.40 | +8.2% | 63 |
| 56 | 15 Oct 2026 | 1,389.40 | close back above EMA50 | **open** (04 Dec 2026) | 1,663.00 | **+19.7%** | 33 |

## EMA50 crossovers and when each signal confirmed

| Crossed above EMA50 | Close | ALPHA red that day (RS 123 ignored) | ALPHA all green | 8-condition checklist | High in next 40 days | Low in next 40 days |
|---|---|---|---|---|---|---|
| 01 Apr 2022 | 736.25 | RS 65, RS 21, EMA100, VWAP | 19 Apr 2022 at 766.30 | — | 777.90 (+5.7%, 19 Apr 2022) | -8.3% |
| 28 Apr 2022 | 747.15 | MACD Hist, RS 65, EMA9 | 27 May 2022 at 739.80 | — | 759.95 (+1.7%, 29 Apr 2022) | -10.3% |
| 26 May 2022 | 728.50 | EMA100 | 27 May 2022 at 739.80 | 20 Jul 2022 at 783.10 | 789.55 (+8.4%, 20 Jul 2022) | -8.0% |
| 09 Jun 2022 | 732.75 | EMA9, EMA100, VWAP | 06 Jul 2022 at 725.95 | 20 Jul 2022 at 783.10 | 828.00 (+13.0%, 03 Aug 2022) | -8.6% |
| 04 Jul 2022 | 720.10 | EMA100 | 06 Jul 2022 at 725.95 | 20 Jul 2022 at 783.10 | 890.75 (+23.7%, 30 Aug 2022) | -2.1% |
| 30 Sep 2022 | 862.00 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, EMA9, EMA21 | 24 Oct 2022 at 926.30 | — | 949.90 (+10.2%, 29 Nov 2022) | -2.8% |
| 04 Oct 2022 | 867.65 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, EMA21 | 24 Oct 2022 at 926.30 | — | 958.20 (+10.4%, 30 Nov 2022) | -2.0% |
| 14 Oct 2022 | 870.25 | MACD Hist, RSI (14) > 50, RS 21, EMA21 | 24 Oct 2022 at 926.30 | — | 958.20 (+10.1%, 30 Nov 2022) | -0.2% |
| 29 Dec 2022 | 908.05 | MACD Hist, RSI (14) > 50, RS 65, RS 21, EMA21 | — | — | 923.35 (+1.7%, 29 Dec 2022) | -12.3% |
| 03 Mar 2023 | 868.55 | RS 65, EMA100 | 31 Mar 2023 at 877.25 | 24 Apr 2023 at 904.75 | 942.45 (+8.5%, 05 May 2023) | -6.7% |
| 22 Mar 2023 | 860.20 | EMA100 | 31 Mar 2023 at 877.25 | 24 Apr 2023 at 904.75 | 958.85 (+11.5%, 23 May 2023) | -1.9% |
| 31 Mar 2023 | 877.25 | none (all green) | 31 Mar 2023 at 877.25 | 24 Apr 2023 at 904.75 | 958.85 (+9.3%, 23 May 2023) | -2.1% |
| 20 Jun 2023 | 925.55 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA9, EMA21, VWAP | — | — | 1,008.70 (+9.0%, 24 Jul 2023) | -1.2% |
| 26 Jun 2023 | 927.45 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA9, EMA21 | — | — | 1,008.70 (+8.8%, 24 Jul 2023) | -0.6% |
| 14 Aug 2023 | 959.55 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 65, EMA9, EMA21 | — | — | 997.50 (+4.0%, 15 Sep 2023) | -3.6% |
| 23 Aug 2023 | 966.85 | MACD Hist, RS 65, RS 21 | — | — | 997.50 (+3.2%, 15 Sep 2023) | -4.3% |
| 01 Sep 2023 | 968.70 | RS 65, RS 21 | — | — | 997.50 (+3.0%, 15 Sep 2023) | -7.2% |
| 07 Sep 2023 | 965.65 | ADX: DI+ > DI-, RS 65, RS 21 | — | — | 997.50 (+3.3%, 15 Sep 2023) | -6.9% |
| 06 Nov 2023 | 945.45 | RS 65 | — | 12 Dec 2023 at 1,015.70 | 1,043.70 (+10.4%, 15 Dec 2023) | -3.2% |
| 29 Nov 2023 | 939.60 | RS 65, RS 21, EMA100 | 23 Jan 2024 at 1,029.05 | 12 Dec 2023 at 1,015.70 | 1,059.40 (+12.8%, 23 Jan 2024) | -1.4% |
| 01 Dec 2023 | 946.70 | RS 65, RS 21 | 23 Jan 2024 at 1,029.05 | 12 Dec 2023 at 1,015.70 | 1,059.40 (+11.9%, 23 Jan 2024) | -1.4% |
| 18 Jan 2024 | 986.35 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 65, RS 21, EMA9, EMA21, VWAP | 23 Jan 2024 at 1,029.05 | 07 Mar 2024 at 1,087.95 | 1,113.55 (+12.9%, 06 Mar 2024) | -1.6% |
| 09 Feb 2024 | 1,010.70 | MACD Hist, RS 65, EMA9 | 21 Feb 2024 at 1,051.95 | 07 Mar 2024 at 1,087.95 | 1,115.25 (+10.3%, 09 Apr 2024) | -2.5% |
| 13 Feb 2024 | 1,019.80 | MACD Hist, RS 65 | 21 Feb 2024 at 1,051.95 | 07 Mar 2024 at 1,087.95 | 1,116.55 (+9.5%, 10 Apr 2024) | -1.9% |
| 19 Apr 2024 | 1,067.25 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA9, EMA21 | 25 Apr 2024 at 1,113.75 | — | 1,173.00 (+9.9%, 03 Jun 2024) | -1.8% |
| 30 May 2024 | 1,113.70 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA9, EMA21 | 21 Jun 2024 at 1,158.65 | 10 Jul 2024 at 1,243.20 | 1,257.80 (+12.9%, 11 Jul 2024) | -5.6% |
| 05 Jun 2024 | 1,108.65 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 21, EMA9, EMA21, VWAP | 21 Jun 2024 at 1,158.65 | 10 Jul 2024 at 1,243.20 | 1,257.80 (+13.5%, 11 Jul 2024) | -5.2% |
| 18 Jun 2024 | 1,122.85 | MACD Hist, ADX: DI+ > DI-, RS 65, RS 21 | 21 Jun 2024 at 1,158.65 | 10 Jul 2024 at 1,243.20 | 1,257.80 (+12.0%, 11 Jul 2024) | -1.9% |
| 16 Aug 2024 | 1,187.25 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, RS 65, RS 21, EMA21 | 02 Sep 2024 at 1,229.95 | 19 Sep 2024 at 1,292.00 | 1,362.35 (+14.7%, 20 Sep 2024) | -1.9% |
| 22 Aug 2024 | 1,191.10 | RS 65, RS 21 | 02 Sep 2024 at 1,229.95 | 19 Sep 2024 at 1,292.00 | 1,362.35 (+14.4%, 20 Sep 2024) | -1.2% |
| 09 Oct 2024 | 1,244.15 | MACD Hist, RSI (14) > 50, RS 65, EMA9, EMA21 | 28 Oct 2024 at 1,292.85 | — | 1,342.90 (+7.9%, 05 Dec 2024) | -2.2% |
| 15 Oct 2024 | 1,255.50 | MACD Hist, RS 65 | 28 Oct 2024 at 1,292.85 | — | 1,347.10 (+7.3%, 06 Dec 2024) | -2.5% |
| 18 Oct 2024 | 1,264.50 | MACD Hist, ADX: DI+ > DI- | 28 Oct 2024 at 1,292.85 | — | 1,350.45 (+6.8%, 16 Dec 2024) | -3.1% |
| 11 Nov 2024 | 1,269.30 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, EMA9, EMA21 | 25 Nov 2024 at 1,300.95 | — | 1,350.45 (+6.4%, 16 Dec 2024) | -2.9% |
| 22 Nov 2024 | 1,278.05 | MACD Hist, ADX: DI+ > DI- | 25 Nov 2024 at 1,300.95 | — | 1,350.45 (+5.7%, 16 Dec 2024) | -4.7% |
| 23 Dec 2024 | 1,296.80 | MACD Hist, RSI (14) > 50, ADX: DI+ > DI-, EMA9, EMA21 | 05 Feb 2025 at 1,267.70 | — | 1,326.50 (+2.3%, 30 Dec 2024) | -8.5% |
| 04 Feb 2025 | 1,268.20 | RS 21 | 05 Feb 2025 at 1,267.70 | 20 Mar 2025 at 1,321.70 | 1,373.00 (+8.3%, 24 Mar 2025) | -5.4% |
| 10 Feb 2025 | 1,262.60 | VWAP | 19 Feb 2025 at 1,261.65 | 20 Mar 2025 at 1,321.70 | 1,373.00 (+8.7%, 24 Mar 2025) | -5.0% |
| 19 Feb 2025 | 1,261.65 | none (all green) | 19 Feb 2025 at 1,261.65 | 20 Mar 2025 at 1,321.70 | 1,436.00 (+13.8%, 21 Apr 2025) | -4.9% |
| 11 Mar 2025 | 1,245.40 | EMA100 | 13 Mar 2025 at 1,250.05 | 20 Mar 2025 at 1,321.70 | 1,453.00 (+16.7%, 12 May 2025) | -2.3% |
| 18 Jul 2025 | 1,425.80 | MACD Hist, RSI (14) > 50, RS 65, EMA9, EMA21 | 22 Jul 2025 at 1,473.60 | 30 Jul 2025 at 1,482.40 | 1,500.00 (+5.2%, 25 Jul 2025) | -2.9% |
| 21 Aug 2025 | 1,446.00 | MACD Hist, RS 65, RS 21 | — | — | 1,447.80 (+0.1%, 21 Aug 2025) | -7.2% |
| 16 Oct 2025 | 1,417.30 | RS 65, RS 21 | — | — | 1,445.00 (+2.0%, 20 Oct 2025) | -7.0% |
| 13 Nov 2025 | 1,385.90 | RS 65, RS 21, EMA100 | 08 Jan 2026 at 1,435.00 | — | 1,442.20 (+4.1%, 08 Jan 2026) | -3.6% |
| 19 Nov 2025 | 1,383.10 | RS 65, RS 21, EMA100 | 08 Jan 2026 at 1,435.00 | — | 1,443.90 (+4.4%, 14 Jan 2026) | -3.4% |
| 27 Nov 2025 | 1,392.20 | RS 65 | 08 Jan 2026 at 1,435.00 | — | 1,443.90 (+3.7%, 14 Jan 2026) | -4.0% |
| 03 Dec 2025 | 1,391.50 | RS 65 | 08 Jan 2026 at 1,435.00 | — | 1,443.90 (+3.8%, 14 Jan 2026) | -4.5% |
| 05 Jan 2026 | 1,371.50 | RS 65, RS 21, EMA100 | 08 Jan 2026 at 1,435.00 | — | 1,443.90 (+5.3%, 14 Jan 2026) | -3.1% |
| 29 Jan 2026 | 1,383.60 | MACD Hist, ADX: DI+ > DI- | 04 Feb 2026 at 1,408.40 | — | 1,434.40 (+3.7%, 13 Feb 2026) | -12.0% |
| 03 Feb 2026 | 1,389.70 | MACD Hist | 04 Feb 2026 at 1,408.40 | — | 1,434.40 (+3.2%, 13 Feb 2026) | -14.5% |
| 25 Feb 2026 | 1,400.50 | MACD Hist, ADX: DI+ > DI- | 20 Apr 2026 at 1,356.20 | 20 Apr 2026 at 1,356.20 | 1,410.00 (+0.7%, 26 Feb 2026) | -15.2% |
| 10 Apr 2026 | 1,321.90 | EMA100, EMA200 | 20 Apr 2026 at 1,356.20 | 20 Apr 2026 at 1,356.20 | 1,393.10 (+5.4%, 21 Apr 2026) | -8.2% |
| 25 May 2026 | 1,291.80 | RS 65, RS 21, EMA100, EMA200 | 12 Jun 2026 at 1,340.80 | 22 Jun 2026 at 1,352.40 | 1,480.00 (+14.6%, 20 Jul 2026) | -6.0% |
| 10 Jun 2026 | 1,293.30 | EMA100, EMA200 | 12 Jun 2026 at 1,340.80 | 22 Jun 2026 at 1,352.40 | 1,480.00 (+14.4%, 20 Jul 2026) | -1.7% |
| 15 Oct 2026 | 1,389.40 | none (all green) | 15 Oct 2026 at 1,389.40 | 04 Nov 2026 at 1,424.10 | 1,685.10 (+21.3%, 30 Nov 2026) | -3.4% |

<details><summary>Trades: ALPHA green (official): buy on ALPHA green + RSI > 60 every time, exit 1% below EMA50</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 03 Jan 2022 | 764.70 | ALPHA green + RSI > 60 | 14 Feb 2022 | 753.70 | -1.4% | 29 |
| 2 | 19 Apr 2022 | 766.30 | ALPHA green + RSI > 60 again | 04 May 2022 | 724.25 | -5.5% | 10 |
| 3 | 30 May 2022 | 748.50 | ALPHA green + RSI > 60 again | 10 Jun 2022 | 720.00 | -3.8% | 9 |
| 4 | 07 Jul 2022 | 742.00 | ALPHA green + RSI > 60 again | 29 Sep 2022 | 843.90 | **+13.7%** | 57 |
| 5 | 24 Oct 2022 | 926.30 | ALPHA green + RSI > 60 again | 21 Dec 2022 | 892.25 | -3.7% | 40 |
| 6 | 31 Mar 2023 | 877.25 | ALPHA green + RSI > 60 again | 22 Sep 2023 | 950.30 | +8.3% | 118 |
| 7 | 23 Jan 2024 | 1,029.05 | ALPHA green + RSI > 60 again | 04 Jun 2024 | 1,071.45 | +4.1% | 87 |
| 8 | 21 Jun 2024 | 1,158.65 | ALPHA green + RSI > 60 again | 05 Aug 2024 | 1,172.60 | +1.2% | 30 |
| 9 | 02 Sep 2024 | 1,229.95 | ALPHA green + RSI > 60 again | 11 Oct 2024 | 1,223.00 | -0.6% | 28 |
| 10 | 28 Oct 2024 | 1,292.85 | ALPHA green + RSI > 60 again | 03 Jan 2025 | 1,265.05 | -2.2% | 46 |
| 11 | 17 Mar 2025 | 1,269.00 | ALPHA green + RSI > 60 again | 12 Aug 2025 | 1,422.00 | **+12.1%** | 101 |
| 12 | 08 Jan 2026 | 1,435.00 | ALPHA green + RSI > 60 again | 21 Jan 2026 | 1,349.00 | -6.0% | 9 |
| 13 | 20 Apr 2026 | 1,356.20 | ALPHA green + RSI > 60 again | 28 Apr 2026 | 1,292.00 | -4.7% | 6 |
| 14 | 12 Jun 2026 | 1,340.80 | ALPHA green + RSI > 60 again | 09 Sep 2026 | 1,389.10 | +3.6% | 62 |
| 15 | 03 Nov 2026 | 1,424.50 | ALPHA green + RSI > 60 again | **open** (04 Dec 2026) | 1,663.00 | **+16.7%** | 21 |

</details>

<details><summary>Trades: B: re-enter only when ALPHA is green again</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 03 Jan 2022 | 764.70 | ALPHA green | 14 Feb 2022 | 753.70 | -1.4% | 29 |
| 2 | 19 Apr 2022 | 766.30 | ALPHA green again | 27 Apr 2022 | 736.70 | -3.9% | 6 |
| 3 | 27 May 2022 | 739.80 | ALPHA green again | 08 Jun 2022 | 729.50 | -1.4% | 8 |
| 4 | 06 Jul 2022 | 725.95 | ALPHA green again | 27 Sep 2022 | 852.55 | **+17.4%** | 56 |
| 5 | 24 Oct 2022 | 926.30 | ALPHA green again | 15 Dec 2022 | 908.80 | -1.9% | 36 |
| 6 | 31 Mar 2023 | 877.25 | ALPHA green again | 19 Jun 2023 | 923.15 | +5.2% | 52 |
| 7 | 23 Jan 2024 | 1,029.05 | ALPHA green again | 08 Feb 2024 | 989.30 | -3.9% | 11 |
| 8 | 21 Feb 2024 | 1,051.95 | ALPHA green again | 18 Apr 2024 | 1,055.45 | +0.3% | 36 |
| 9 | 25 Apr 2024 | 1,113.75 | ALPHA green again | 29 May 2024 | 1,102.00 | -1.1% | 22 |
| 10 | 21 Jun 2024 | 1,158.65 | ALPHA green again | 05 Aug 2024 | 1,172.60 | +1.2% | 30 |
| 11 | 02 Sep 2024 | 1,229.95 | ALPHA green again | 04 Oct 2024 | 1,239.75 | +0.8% | 23 |
| 12 | 28 Oct 2024 | 1,292.85 | ALPHA green again | 08 Nov 2024 | 1,258.85 | -2.6% | 9 |
| 13 | 25 Nov 2024 | 1,300.95 | ALPHA green again | 19 Dec 2024 | 1,286.90 | -1.1% | 18 |
| 14 | 05 Feb 2025 | 1,267.70 | ALPHA green again | 07 Feb 2025 | 1,256.90 | -0.9% | 2 |
| 15 | 19 Feb 2025 | 1,261.65 | ALPHA green again | 20 Feb 2025 | 1,249.95 | -0.9% | 1 |
| 16 | 13 Mar 2025 | 1,250.05 | ALPHA green again | 17 Jul 2025 | 1,418.70 | **+13.5%** | 84 |
| 17 | 22 Jul 2025 | 1,473.60 | ALPHA green again | 07 Aug 2025 | 1,440.30 | -2.3% | 12 |
| 18 | 08 Jan 2026 | 1,435.00 | ALPHA green again | 19 Jan 2026 | 1,380.60 | -3.8% | 7 |
| 19 | 04 Feb 2026 | 1,408.40 | ALPHA green again | 24 Feb 2026 | 1,384.80 | -1.7% | 14 |
| 20 | 20 Apr 2026 | 1,356.20 | ALPHA green again | 27 Apr 2026 | 1,314.10 | -3.1% | 5 |
| 21 | 12 Jun 2026 | 1,340.80 | ALPHA green again | 08 Sep 2026 | 1,399.40 | +4.4% | 61 |
| 22 | 15 Oct 2026 | 1,389.40 | ALPHA green again | **open** (04 Dec 2026) | 1,663.00 | **+19.7%** | 33 |

</details>

<details><summary>Trades: C: your 8-condition checklist for entry and re-entry</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 13 Jan 2022 | 824.70 | 8 conditions met | 14 Feb 2022 | 753.70 | -8.6% | 21 |
| 2 | 20 Jul 2022 | 783.10 | 8 conditions met | 27 Sep 2022 | 852.55 | +8.9% | 46 |
| 3 | 24 Apr 2023 | 904.75 | 8 conditions met | 19 Jun 2023 | 923.15 | +2.0% | 39 |
| 4 | 12 Dec 2023 | 1,015.70 | 8 conditions met | 17 Jan 2024 | 981.75 | -3.3% | 25 |
| 5 | 07 Mar 2024 | 1,087.95 | 8 conditions met | 18 Apr 2024 | 1,055.45 | -3.0% | 25 |
| 6 | 10 Jul 2024 | 1,243.20 | 8 conditions met | 05 Aug 2024 | 1,172.60 | -5.7% | 17 |
| 7 | 19 Sep 2024 | 1,292.00 | 8 conditions met | 04 Oct 2024 | 1,239.75 | -4.0% | 10 |
| 8 | 20 Mar 2025 | 1,321.70 | 8 conditions met | 17 Jul 2025 | 1,418.70 | +7.3% | 80 |
| 9 | 30 Jul 2025 | 1,482.40 | 8 conditions met | 07 Aug 2025 | 1,440.30 | -2.8% | 6 |
| 10 | 20 Apr 2026 | 1,356.20 | 8 conditions met | 27 Apr 2026 | 1,314.10 | -3.1% | 5 |
| 11 | 22 Jun 2026 | 1,352.40 | 8 conditions met | 08 Sep 2026 | 1,399.40 | +3.5% | 55 |
| 12 | 04 Nov 2026 | 1,424.10 | 8 conditions met | **open** (04 Dec 2026) | 1,663.00 | **+16.8%** | 20 |

</details>

<details><summary>Trades: E: re-enter after 2 closes above EMA50</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 03 Jan 2022 | 764.70 | ALPHA green | 14 Feb 2022 | 753.70 | -1.4% | 29 |
| 2 | 04 Apr 2022 | 746.60 | 2 closes above EMA50 | 27 Apr 2022 | 736.70 | -1.3% | 15 |
| 3 | 29 Apr 2022 | 743.30 | 2 closes above EMA50 | 02 May 2022 | 741.00 | -0.3% | 1 |
| 4 | 27 May 2022 | 739.80 | 2 closes above EMA50 | 08 Jun 2022 | 729.50 | -1.4% | 8 |
| 5 | 05 Jul 2022 | 719.45 | 2 closes above EMA50 | 27 Sep 2022 | 852.55 | **+18.5%** | 57 |
| 6 | 06 Oct 2022 | 885.45 | 2 closes above EMA50 | 13 Oct 2022 | 853.60 | -3.6% | 5 |
| 7 | 17 Oct 2022 | 885.20 | 2 closes above EMA50 | 15 Dec 2022 | 908.80 | +2.7% | 41 |
| 8 | 06 Mar 2023 | 867.75 | 2 closes above EMA50 | 09 Mar 2023 | 855.95 | -1.4% | 2 |
| 9 | 03 Apr 2023 | 883.80 | 2 closes above EMA50 | 19 Jun 2023 | 923.15 | +4.5% | 51 |
| 10 | 21 Jun 2023 | 924.70 | 2 closes above EMA50 | 23 Jun 2023 | 923.50 | -0.1% | 2 |
| 11 | 27 Jun 2023 | 936.10 | 2 closes above EMA50 | 11 Aug 2023 | 952.85 | +1.8% | 32 |
| 12 | 24 Aug 2023 | 968.95 | 2 closes above EMA50 | 30 Aug 2023 | 958.90 | -1.0% | 4 |
| 13 | 04 Sep 2023 | 967.35 | 2 closes above EMA50 | 06 Sep 2023 | 957.50 | -1.0% | 2 |
| 14 | 08 Sep 2023 | 970.55 | 2 closes above EMA50 | 21 Sep 2023 | 959.30 | -1.2% | 8 |
| 15 | 07 Nov 2023 | 948.10 | 2 closes above EMA50 | 08 Nov 2023 | 935.75 | -1.3% | 1 |
| 16 | 04 Dec 2023 | 991.20 | 2 closes above EMA50 | 17 Jan 2024 | 981.75 | -1.0% | 31 |
| 17 | 19 Jan 2024 | 999.20 | 2 closes above EMA50 | 08 Feb 2024 | 989.30 | -1.0% | 12 |
| 18 | 14 Feb 2024 | 1,022.70 | 2 closes above EMA50 | 18 Apr 2024 | 1,055.45 | +3.2% | 41 |
| 19 | 22 Apr 2024 | 1,086.65 | 2 closes above EMA50 | 29 May 2024 | 1,102.00 | +1.4% | 25 |
| 20 | 31 May 2024 | 1,121.05 | 2 closes above EMA50 | 04 Jun 2024 | 1,071.45 | -4.4% | 2 |
| 21 | 06 Jun 2024 | 1,110.40 | 2 closes above EMA50 | 13 Jun 2024 | 1,107.35 | -0.3% | 5 |
| 22 | 19 Jun 2024 | 1,144.45 | 2 closes above EMA50 | 05 Aug 2024 | 1,172.60 | +2.5% | 32 |
| 23 | 23 Aug 2024 | 1,203.50 | 2 closes above EMA50 | 04 Oct 2024 | 1,239.75 | +3.0% | 29 |
| 24 | 10 Oct 2024 | 1,243.50 | 2 closes above EMA50 | 11 Oct 2024 | 1,223.00 | -1.6% | 1 |
| 25 | 16 Oct 2024 | 1,243.15 | 2 closes above EMA50 | 17 Oct 2024 | 1,231.25 | -1.0% | 1 |
| 26 | 21 Oct 2024 | 1,259.05 | 2 closes above EMA50 | 08 Nov 2024 | 1,258.85 | -0.0% | 14 |
| 27 | 12 Nov 2024 | 1,270.60 | 2 closes above EMA50 | 13 Nov 2024 | 1,253.70 | -1.3% | 1 |
| 28 | 25 Nov 2024 | 1,300.95 | 2 closes above EMA50 | 19 Dec 2024 | 1,286.90 | -1.1% | 18 |
| 29 | 24 Dec 2024 | 1,297.25 | 2 closes above EMA50 | 31 Dec 2024 | 1,281.65 | -1.2% | 4 |
| 30 | 05 Feb 2025 | 1,267.70 | 2 closes above EMA50 | 07 Feb 2025 | 1,256.90 | -0.9% | 2 |
| 31 | 12 Mar 2025 | 1,243.95 | 2 closes above EMA50 | 17 Jul 2025 | 1,418.70 | **+14.0%** | 85 |
| 32 | 21 Jul 2025 | 1,465.80 | 2 closes above EMA50 | 07 Aug 2025 | 1,440.30 | -1.7% | 13 |
| 33 | 17 Oct 2025 | 1,436.60 | 2 closes above EMA50 | 20 Oct 2025 | 1,390.30 | -3.2% | 1 |
| 34 | 20 Nov 2025 | 1,383.00 | 2 closes above EMA50 | 21 Nov 2025 | 1,369.50 | -1.0% | 1 |
| 35 | 28 Nov 2025 | 1,388.80 | 2 closes above EMA50 | 02 Dec 2025 | 1,373.00 | -1.1% | 2 |
| 36 | 04 Dec 2025 | 1,386.70 | 2 closes above EMA50 | 09 Dec 2025 | 1,375.20 | -0.8% | 3 |
| 37 | 06 Jan 2026 | 1,411.20 | 2 closes above EMA50 | 19 Jan 2026 | 1,380.60 | -2.2% | 9 |
| 38 | 04 Feb 2026 | 1,408.40 | 2 closes above EMA50 | 24 Feb 2026 | 1,384.80 | -1.7% | 14 |
| 39 | 26 Feb 2026 | 1,404.90 | 2 closes above EMA50 | 27 Feb 2026 | 1,378.90 | -1.9% | 1 |
| 40 | 13 Apr 2026 | 1,351.10 | 2 closes above EMA50 | 27 Apr 2026 | 1,314.10 | -2.7% | 9 |
| 41 | 11 Jun 2026 | 1,317.00 | 2 closes above EMA50 | 08 Sep 2026 | 1,399.40 | +6.3% | 62 |
| 42 | 16 Oct 2026 | 1,397.00 | 2 closes above EMA50 | **open** (04 Dec 2026) | 1,663.00 | **+19.0%** | 32 |

</details>

<details><summary>Trades: F: exit only on a close more than 1% below EMA50</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 03 Jan 2022 | 764.70 | ALPHA green | 14 Feb 2022 | 753.70 | -1.4% | 29 |
| 2 | 01 Apr 2022 | 736.25 | close back above EMA50 | 04 May 2022 | 724.25 | -1.6% | 20 |
| 3 | 26 May 2022 | 728.50 | close back above EMA50 | 10 Jun 2022 | 720.00 | -1.2% | 11 |
| 4 | 04 Jul 2022 | 720.10 | close back above EMA50 | 29 Sep 2022 | 843.90 | **+17.2%** | 60 |
| 5 | 30 Sep 2022 | 862.00 | close back above EMA50 | 21 Dec 2022 | 892.25 | +3.5% | 55 |
| 6 | 29 Dec 2022 | 908.05 | close back above EMA50 | 30 Dec 2022 | 890.85 | -1.9% | 1 |
| 7 | 03 Mar 2023 | 868.55 | close back above EMA50 | 09 Mar 2023 | 855.95 | -1.5% | 3 |
| 8 | 22 Mar 2023 | 860.20 | close back above EMA50 | 22 Sep 2023 | 950.30 | **+10.5%** | 124 |
| 9 | 06 Nov 2023 | 945.45 | close back above EMA50 | 17 Nov 2023 | 921.85 | -2.5% | 8 |
| 10 | 29 Nov 2023 | 939.60 | close back above EMA50 | 04 Jun 2024 | 1,071.45 | **+14.0%** | 124 |
| 11 | 05 Jun 2024 | 1,108.65 | close back above EMA50 | 05 Aug 2024 | 1,172.60 | +5.8% | 41 |
| 12 | 16 Aug 2024 | 1,187.25 | close back above EMA50 | 11 Oct 2024 | 1,223.00 | +3.0% | 39 |
| 13 | 15 Oct 2024 | 1,255.50 | close back above EMA50 | 03 Jan 2025 | 1,265.05 | +0.8% | 55 |
| 14 | 04 Feb 2025 | 1,268.20 | close back above EMA50 | 18 Feb 2025 | 1,243.05 | -2.0% | 10 |
| 15 | 19 Feb 2025 | 1,261.65 | close back above EMA50 | 21 Feb 2025 | 1,232.95 | -2.3% | 2 |
| 16 | 11 Mar 2025 | 1,245.40 | close back above EMA50 | 12 Aug 2025 | 1,422.00 | **+14.2%** | 104 |
| 17 | 21 Aug 2025 | 1,446.00 | close back above EMA50 | 26 Aug 2025 | 1,416.60 | -2.0% | 3 |
| 18 | 16 Oct 2025 | 1,417.30 | close back above EMA50 | 21 Oct 2025 | 1,382.00 | -2.5% | 3 |
| 19 | 13 Nov 2025 | 1,385.90 | close back above EMA50 | 25 Nov 2025 | 1,357.80 | -2.0% | 8 |
| 20 | 27 Nov 2025 | 1,392.20 | close back above EMA50 | 10 Dec 2025 | 1,363.60 | -2.1% | 9 |
| 21 | 05 Jan 2026 | 1,371.50 | close back above EMA50 | 21 Jan 2026 | 1,349.00 | -1.6% | 12 |
| 22 | 29 Jan 2026 | 1,383.60 | close back above EMA50 | 30 Jan 2026 | 1,355.00 | -2.1% | 1 |
| 23 | 03 Feb 2026 | 1,389.70 | close back above EMA50 | 02 Mar 2026 | 1,374.00 | -1.1% | 19 |
| 24 | 10 Apr 2026 | 1,321.90 | close back above EMA50 | 28 Apr 2026 | 1,292.00 | -2.3% | 11 |
| 25 | 25 May 2026 | 1,291.80 | close back above EMA50 | 27 May 2026 | 1,272.70 | -1.5% | 2 |
| 26 | 10 Jun 2026 | 1,293.30 | close back above EMA50 | 09 Sep 2026 | 1,389.10 | +7.4% | 64 |
| 27 | 15 Oct 2026 | 1,389.40 | close back above EMA50 | **open** (04 Dec 2026) | 1,663.00 | **+19.7%** | 33 |

</details>

<details><summary>Trades: G: E + F (2 closes to re-enter, 1% exit buffer)</summary>

| # | Buy | Price | Why | Sell | Price | Return | Days |
|---|---|---|---|---|---|---|---|
| 1 | 03 Jan 2022 | 764.70 | ALPHA green | 14 Feb 2022 | 753.70 | -1.4% | 29 |
| 2 | 04 Apr 2022 | 746.60 | 2 closes above EMA50 | 04 May 2022 | 724.25 | -3.0% | 19 |
| 3 | 27 May 2022 | 739.80 | 2 closes above EMA50 | 10 Jun 2022 | 720.00 | -2.7% | 10 |
| 4 | 05 Jul 2022 | 719.45 | 2 closes above EMA50 | 29 Sep 2022 | 843.90 | **+17.3%** | 59 |
| 5 | 06 Oct 2022 | 885.45 | 2 closes above EMA50 | 21 Dec 2022 | 892.25 | +0.8% | 52 |
| 6 | 06 Mar 2023 | 867.75 | 2 closes above EMA50 | 09 Mar 2023 | 855.95 | -1.4% | 2 |
| 7 | 03 Apr 2023 | 883.80 | 2 closes above EMA50 | 22 Sep 2023 | 950.30 | +7.5% | 117 |
| 8 | 07 Nov 2023 | 948.10 | 2 closes above EMA50 | 17 Nov 2023 | 921.85 | -2.8% | 7 |
| 9 | 04 Dec 2023 | 991.20 | 2 closes above EMA50 | 04 Jun 2024 | 1,071.45 | +8.1% | 121 |
| 10 | 06 Jun 2024 | 1,110.40 | 2 closes above EMA50 | 05 Aug 2024 | 1,172.60 | +5.6% | 40 |
| 11 | 23 Aug 2024 | 1,203.50 | 2 closes above EMA50 | 11 Oct 2024 | 1,223.00 | +1.6% | 34 |
| 12 | 16 Oct 2024 | 1,243.15 | 2 closes above EMA50 | 03 Jan 2025 | 1,265.05 | +1.8% | 54 |
| 13 | 05 Feb 2025 | 1,267.70 | 2 closes above EMA50 | 18 Feb 2025 | 1,243.05 | -1.9% | 9 |
| 14 | 12 Mar 2025 | 1,243.95 | 2 closes above EMA50 | 12 Aug 2025 | 1,422.00 | **+14.3%** | 103 |
| 15 | 17 Oct 2025 | 1,436.60 | 2 closes above EMA50 | 21 Oct 2025 | 1,382.00 | -3.8% | 2 |
| 16 | 20 Nov 2025 | 1,383.00 | 2 closes above EMA50 | 25 Nov 2025 | 1,357.80 | -1.8% | 3 |
| 17 | 28 Nov 2025 | 1,388.80 | 2 closes above EMA50 | 10 Dec 2025 | 1,363.60 | -1.8% | 8 |
| 18 | 06 Jan 2026 | 1,411.20 | 2 closes above EMA50 | 21 Jan 2026 | 1,349.00 | -4.4% | 11 |
| 19 | 04 Feb 2026 | 1,408.40 | 2 closes above EMA50 | 02 Mar 2026 | 1,374.00 | -2.4% | 18 |
| 20 | 13 Apr 2026 | 1,351.10 | 2 closes above EMA50 | 28 Apr 2026 | 1,292.00 | -4.4% | 10 |
| 21 | 11 Jun 2026 | 1,317.00 | 2 closes above EMA50 | 09 Sep 2026 | 1,389.10 | +5.5% | 63 |
| 22 | 16 Oct 2026 | 1,397.00 | 2 closes above EMA50 | **open** (04 Dec 2026) | 1,663.00 | **+19.0%** | 32 |

</details>

