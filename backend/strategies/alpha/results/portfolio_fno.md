# ALPHA green portfolio backtest: every F&O stock, ₹10 lakh in 10 slots, 03 Jan 2022 – 18 Dec 2026

Generated 20 Dec 2026 11:42 by `portfolio_backtest.py`, with the paper bot's own rules and code. 218 stocks (today's F&O list: stocks that left F&O are missing, so results flatter reality). Fills at the daily close; equity delivery charges included; slot size fixed at ₹1 lakh (no compounding).

| Measure | Value |
|---|---|
| Profit after charges | **₹1,523,673 (+152.4%)** |
| Per year (compounded) | +20.5% |
| NIFTY 50 over the same period | +46.0% |
| Max drawdown | ₹-244,672 (-24.5% of capital) |
| Trades closed | 242: 97 won (40%) |
| Average win / average loss | ₹25,214 / ₹-7,375 |
| Profit factor | 2.29 |
| Average holding | 71 calendar days |
| Average slots in use | 9.9 of 10 |
| Charges paid | ₹58,017 |

## Year by year

| Year | P&L | % of capital |
|---|---|---|
| 2022 | ₹140,966 | +14.1% |
| 2023 | ₹839,560 | +84.0% |
| 2024 | ₹433,719 | +43.4% |
| 2025 | ₹22,123 | +2.2% |
| 2026 | ₹87,305 | +8.7% |

## Open positions at the end

| Stock | Since | Entry | Last | Return |
|---|---|---|---|---|
| LAURUSLABS | 2026-07-31 | 1,816.20 | 2,719.70 | +49.7% |
| KOTAKBANK | 2026-10-08 | 435.00 | 520.85 | +19.7% |
| PERSISTENT | 2026-10-09 | 5,770.00 | 6,429.00 | +11.4% |
| COFORGE | 2026-10-15 | 1,934.30 | 2,330.00 | +20.5% |
| TECHM | 2026-10-19 | 889.55 | 960.80 | +8.0% |
| HCLTECH | 2026-10-21 | 1,424.20 | 1,446.10 | +1.5% |
| PNB | 2026-10-21 | 122.50 | 148.70 | +21.4% |
| TCS | 2026-10-21 | 2,529.00 | 2,540.00 | +0.4% |
| ANANDRATHI | 2026-10-23 | 2,235.00 | 2,540.00 | +13.6% |
| DIVISLAB | 2026-11-30 | 12,158.50 | 12,655.00 | +4.1% |

## Best 10 trades

| Stock | Bought | Sold | Days | Return | P&L |
|---|---|---|---|---|---|
| APARINDS | 2023-02-02 | 2024-01-12 | 344 | +163.4% | ₹161,043 |
| ANANDRATHI | 2023-09-22 | 2024-06-04 | 256 | +145.8% | ₹145,154 |
| SUZLON | 2023-08-14 | 2024-03-05 | 204 | +103.0% | ₹102,514 |
| TMPV | 2023-04-12 | 2024-05-13 | 397 | +106.2% | ₹100,989 |
| GVT&D | 2024-02-13 | 2024-09-06 | 206 | +91.4% | ₹90,378 |
| FORCEMOT | 2025-04-04 | 2025-09-08 | 157 | +91.9% | ₹89,368 |
| ATHERENERG | 2026-03-19 | 2026-09-29 | 194 | +86.5% | ₹85,830 |
| APARINDS | 2022-06-16 | 2023-01-23 | 221 | +83.2% | ₹82,241 |
| FORCEMOT | 2023-06-02 | 2023-10-25 | 145 | +74.6% | ₹74,152 |
| IRFC | 2023-09-13 | 2024-03-12 | 181 | +73.3% | ₹72,867 |

## Worst 5 trades

| Stock | Bought | Sold | Days | Return | P&L |
|---|---|---|---|---|---|
| GODFRYPHLP | 2025-02-17 | 2025-02-28 | 11 | -26.3% | ₹-26,088 |
| NBCC | 2024-02-01 | 2024-03-12 | 40 | -17.8% | ₹-18,012 |
| RVNL | 2024-01-23 | 2024-03-06 | 43 | -17.7% | ₹-17,883 |
| BSE | 2022-03-15 | 2022-04-25 | 41 | -16.7% | ₹-15,275 |
| UNOMINDA | 2022-01-03 | 2022-01-25 | 22 | -15.0% | ₹-15,170 |

All trades: `backtest_results/alpha_green/fno_10slots/trades.csv`.

## Risk report (pyfolio)

![Equity curve vs NIFTY](portfolio_fno_equity.png)

Measured on the whole account's daily value (₹10 lakh + P&L). Max drawdown here is a % of the peak account value, so it differs from the ₹ drawdown above, which is a % of starting capital.

| Measure | ALPHA green | NIFTY 50 | Meaning |
|---|---|---|---|
| Annual return (CAGR) | +21.0% | +8.1% | Yearly growth, compounded |
| Total return | +152.7% | +46.0% | Whole period |
| Annual volatility | 16.6% | 13.8% | How much daily returns swing, per year |
| Sharpe ratio | 1.23 | 0.63 | Return per unit of risk; above 1 is good |
| Sortino ratio | 1.71 | 0.90 | Like Sharpe, but counts only falls |
| Calmar ratio | 0.97 | 0.49 | Annual return ÷ max drawdown |
| Max drawdown | -21.7% | -16.5% | Deepest fall from a peak of account value |
| Stability | 0.83 | 0.80 | How straight the equity curve is (0–1) |
| Omega ratio | 1.25 | 1.12 | Gains ÷ losses, all days |
| Tail ratio | 1.08 | 0.99 | Size of best days ÷ worst days |
| Daily value at risk | -2.0% | -1.7% | A bad day (5% worst case) |
| Alpha vs NIFTY | +16.2% | — | Yearly return not explained by NIFTY |
| Beta vs NIFTY | 0.62 | — | 1 = moves with NIFTY, 0 = unrelated |

### Top 5 drawdowns

| # | Fall | Peak | Bottom | Recovered | Days |
|---|---|---|---|---|---|
| 1 | -21.7% | 10 Jan 2022 | 24 Feb 2022 | 20 Sep 2022 | 182 |
| 2 | -19.3% | 14 Dec 2022 | 27 Mar 2023 | 30 Jun 2023 | 143 |
| 3 | -9.1% | 07 Feb 2024 | 20 Mar 2024 | 17 May 2024 | 73 |
| 4 | -8.7% | 29 Jan 2026 | 23 Mar 2026 | 18 Jun 2026 | 101 |
| 5 | -8.0% | 07 Jan 2025 | 07 Apr 2025 | 21 Aug 2025 | 163 |

### Monthly returns (%)

| Year | Jan | Feb | Mar | Apr | May | Jun | Jul | Aug | Sep | Oct | Nov | Dec | Year |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2022 | -9.4 | -9.1 | +5.9 | +13.5 | -9.5 | -5.0 | +10.9 | +5.6 | -0.4 | +11.3 | +9.0 | -5.2 | **+14.2** |
| 2023 | -5.9 | +0.2 | -1.4 | +3.8 | +1.2 | +14.7 | +6.0 | +12.9 | +7.2 | -1.7 | +17.2 | +4.8 | **+73.6** |
| 2024 | +7.8 | -0.2 | -4.6 | +5.7 | +3.9 | +3.9 | -0.1 | +1.2 | -0.5 | -1.9 | +1.1 | +4.2 | **+21.9** |
| 2025 | -4.8 | -2.6 | +3.2 | -0.8 | +2.2 | +3.3 | -2.6 | +1.8 | -1.8 | +0.1 | +1.2 | +2.1 | **+0.9** |
| 2026 | +0.1 | -0.1 | -5.9 | +6.1 | +1.8 | +1.9 | -1.9 | +3.3 | -4.2 | -1.0 | +2.8 | +1.2 | **+3.6** |

Full pyfolio tear sheet (rolling Sharpe, rolling beta, return quantiles): [portfolio_fno_tearsheet.png](portfolio_fno_tearsheet.png)
