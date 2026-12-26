# Weekly EMA 50: buy when it turns green, sell when it turns red

EMA 50 rises exactly when the weekly close is above it, so this is "weekly close crosses above EMA 50 / crosses below".
Fills at that week's close, long only, cached Yahoo prices, COST_PCT per round trip, dividends left out.

## PFC, Jan 2018 to Dec 2026

| Buy week | Price | Sell week | Price | Result | Weeks |
|---|---|---|---|---|---|
| 29 Oct 2018 | 74.88 | 26 Nov 2018 | 69.16 | -7.9% | 4 |
| 17 Dec 2018 | 78.48 | 29 Jul 2019 | 86.20 | +9.6% | 32 |
| 09 Sep 2019 | 89.00 | 16 Sep 2019 | 81.64 | -8.5% | 1 |
| 28 Oct 2019 | 88.88 | 24 Feb 2020 | 87.56 | -1.7% | 17 |
| 17 Aug 2020 | 80.84 | 31 Aug 2020 | 74.00 | -8.7% | 2 |
| 02 Nov 2020 | 76.56 | 19 Apr 2021 | 85.44 | +11.3% | 24 |
| 03 May 2021 | 88.72 | 22 Nov 2021 | 95.24 | +7.1% | 29 |
| 03 Jan 2022 | 99.04 | 17 Jan 2022 | 96.68 | -2.6% | 2 |
| 04 Apr 2022 | 97.48 | 11 Apr 2022 | 94.56 | -3.2% | 1 |
| 25 Jul 2022 | 92.76 | 29 Aug 2022 | 92.72 | -0.3% | 5 |
| 31 Oct 2022 | 93.56 | 06 Jan 2025 | 404.20 | +331.8% | 114 |
| 23 Jun 2025 | 421.55 | 30 Jun 2025 | 413.25 | -2.2% | 1 |
| 07 Jul 2025 | 430.95 | 14 Jul 2025 | 420.45 | -2.7% | 1 |
| 02 Feb 2026 | 419.20 | 23 Mar 2026 | 396.00 | -5.8% | 7 |
| 30 Mar 2026 | 402.25 | 06 Jul 2026 | 406.50 | +0.8% | 14 |
| 27 Jul 2026 | 424.35 | 10 Aug 2026 | 376.00 | -11.6% | 2 |

| Version | Trades | Winners | Total |
|---|---|---|---|
| Your rule: green buys, red sells | 16 | 5 | +220% |
| Sell only 3% below EMA 50 | 12 | 3 | +201% |
| Buy only on high volume (1.2x) | 8 | 2 | -21% |
| Buy only within 8% of EMA 50 | 16 | 5 | +220% |
| Buy and hold | 1 | | +217% |

## All 215 F&O stocks with 2 years of prices or more

| Version | Trades | Winners | Average trade | Median trade | Average win | Average loss | Without the best 5% | Median stock total | Stocks beating buy and hold | Time invested |
|---|---|---|---|---|---|---|---|---|---|---|
| Your rule: green buys, red sells | 3389 | 26% | +15.3% | -2.8% | +74.0% | -4.8% | +0.3% | +92% | 64 of 215 | 59% |
| Sell only 3% below EMA 50 | 2160 | 31% | +25.8% | -5.0% | +99.8% | -7.3% | +3.5% | +101% | 68 of 215 | 63% |
| Buy only on high volume (1.2x) | 1562 | 26% | +21.1% | -3.3% | +97.0% | -5.5% | +0.7% | +27% | 46 of 215 | 31% |
| Buy only within 8% of EMA 50 | 3146 | 24% | +13.5% | -2.8% | +69.4% | -4.5% | -0.0% | +78% | 60 of 215 | 52% |

Buy and hold, median stock: +190%. Today's F&O list is used, so stocks that fell out of F&O are missing: this flatters every row, buy and hold most.
Biggest fall from a peak, median stock: -39% with your rule (before costs), -54% with buy and hold.
