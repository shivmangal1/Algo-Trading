# ALPHA green daily and weekly against weekly EMA 50, 03 Jan 2022 to 24 Dec 2026

Every version uses the paper bot's money rules (paper_bot.py): Rs 10 lakh, 10 slots of Rs 1 lakh, no compounding, sells first,
then buys by highest daily RS 65, delivery charges, fills at the close. Weekly versions act only on a week's last trading day.
The random runs repeat each version choosing among the same signals at random, to show how much is the choice of stock.
Today's F&O list is used, so stocks that left F&O are missing: every version looks better than reality.

218 stocks. Latest prices: 24 Dec 2026.

| Version | Total | Biggest fall | Trades | Won | Profit factor | Without best 5 trades | Slots used | Random picks: middle (worst to best) |
|---|---|---|---|---|---|---|---|---|
| ALPHA green daily (the bot today) | +149.7% | -21.7% | 244 | 40% | 2.28 | +90% | 9.9 | +100% (+55% to +144%) |
| ALPHA green daily, only if weekly EMA 50 is rising | +149.5% | -21.7% | 242 | 41% | 2.32 | +91% | 9.9 | +87% (+43% to +136%) |
| ALPHA green weekly | +290.4% | -24.6% | 42 | 48% | 5.26 | +120% | 10.0 | +179% (+89% to +236%) |
| Weekly EMA 50: buy when it turns green | +148.1% | -26.8% | 149 | 23% | 2.92 | +34% | 9.8 | +133% (+37% to +333%) |
| Weekly EMA 50: buy any week it is green | +236.7% | -25.9% | 56 | 34% | 3.87 | +77% | 10.0 | +175% (+72% to +253%) |
| NIFTY 50 | +43.4% | -16.5% | | | | | | |

| P&L in % of capital | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|
| ALPHA green daily (the bot today) | +14% | +84% | +43% | +2% | +6% |
| ALPHA green daily, only if weekly EMA 50 is rising | +15% | +88% | +45% | +2% | +1% |
| ALPHA green weekly | +14% | +125% | +128% | -34% | +58% |
| Weekly EMA 50: buy when it turns green | +6% | +47% | +67% | +18% | +11% |
| Weekly EMA 50: buy any week it is green | +12% | +120% | +123% | -48% | +30% |
| NIFTY 50 | +3% | +21% | +11% | +14% | -5% |
