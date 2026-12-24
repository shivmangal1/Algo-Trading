# Algo-Trading: Shiv Trading Dashboard

A self-hosted algorithmic trading platform for Indian markets (NSE/BSE: NIFTY, BANKNIFTY, SENSEX, and individual equities). It is a Flask dashboard for Zerodha and Kotak Neo broker accounts that runs automated strategies in paper or live mode, supports manual trading with protective orders, and includes a backtester.

The frontend is a React app. Its production build is committed and served by Flask, so running the dashboard needs no Node.js. You only need Node.js to change the UI.

> **Live mode places real orders with real money.** Start in Paper mode, and read the strategy rules below before switching to Live.

## Quick start: run the app manually

For an installation that is already set up. For a first-time install, see section 3.

**Windows (PowerShell)**, from the project folder:

```powershell
cd "C:\Shiv\new 2026\Algo-Trading"
.\venv\Scripts\Activate.ps1
python run.py
```

**Linux / WSL:**

```bash
cd ~/projects/algo-trading
source .venv/bin/activate
python run.py
```

Then open **http://127.0.0.1:5094/login** in your browser and sign in as `admin` with the password from `.env`. Keep the terminal open while you use the dashboard, and press **Ctrl+C** in it to stop the app.

To check that it is running, open http://127.0.0.1:5094/api/health. If port 5094 is already in use, the app is probably running in another terminal already.

**Optional, while changing the UI:** keep `python run.py` running, sign in at http://127.0.0.1:5094/login once, then in a second terminal:

```powershell
cd "C:\Shiv\new 2026\Algo-Trading\frontend\react"
npm run dev
```

and open http://localhost:5173/static/app/ for a live-reloading UI. See "Changing the UI" below.

---

## 1. What the project does

### The default strategy: EMA-50 crossover (`backend/strategies/shiva_ema50/logic.py`)

- **Signal.** On startup the strategy loads about 500 completed candles so its EMA-50 matches the broker's chart. After that, every live tick replaces the close of the candle still forming, and the EMA is recalculated. A move from below the EMA to above it is `CROSS_ABOVE`; the opposite move is `CROSS_BELOW`. Signals fire within the candle, not only at the close. Supported timeframes: 1, 2, 3, 5, 10, 15, 30, 45, 60 minutes, or daily.
- **Entry limits.** At most one entry per trading day, and only before the configured entry cutoff time.
- **FNO mode (default, NIFTY).** Each signal opens a hedged basket:
  - Bullish: buy the future and sell a call. Bearish: sell the future and sell a put.
  - Buy one OTM call and one OTM put as protection, each costing about 10% of the sold option's premium (configurable).
  - The stop-loss is measured on the futures price, as a percentage, a fixed amount, or by default the sold premium. When the stop is hit, the position is **converted, not closed**: it sells an ATM straddle and buys new OTM hedges, and keeps the original legs.
- **EQUITY mode.** Long only. It buys on `CROSS_ABOVE`, and exits on `CROSS_BELOW`, on a percentage stop, or when the previous candle closed below the EMA.
- **State and logs.** Every trade event goes to a dated CSV in `trades/`. Strategy state is saved every second, so a restart resumes open positions.

`backend/strategy_runner.py` loads `backend/strategies/<TRADING_STRATEGY_FOLDER>/logic.py` (default `shiva_ema50`) and calls its `main()`. To add a strategy, add a new folder with a `logic.py` that defines `main()`.

### The dashboard (`backend/dashboard_backend/app.py`)

- Login for two separate accounts, `admin` and `admin2`. Each has its own database, keys, and trade files.
- Add Zerodha or Kotak broker profiles. Credentials are stored encrypted. You can check session health and re-initialize.
- Start and stop strategies. Each strategy runs as its own subprocess and shares the dashboard's single Zerodha WebSocket feed.
- Paper and live order books, positions, P&L, and reconciliation against broker positions.
- Manual trading with an option-chain view and automatic protective orders.
- Exit a single position, exit all positions for a strategy, or use the emergency exit.
- Run backtests from the UI and download trade CSVs.

### Project structure

```
Algo-Trading/
├── run.py                  ← start the dashboard:  python run.py
├── backend/                ← all Python code
│   ├── dashboard_backend/  Flask app: routes, brokers, strategy processes, P&L, manual trading, accounts
│   ├── strategies/         one folder per strategy (shiva_ema50/logic.py is the default)
│   ├── broker/             Kotak authentication and instrument masters
│   ├── orderengine/        Kotak Neo order engine
│   ├── indicator/          EMA and daily traditional pivots
│   ├── livedatafeed.py     Zerodha WebSocket parser + shared feed client for strategy processes
│   ├── historicaldata.py   Kite historical candles (builds 2m/45m candles aligned to 09:15)
│   ├── option_chain.py     instruments, quotes, expiries (+ unified_option_chain.py: Black-Scholes Greeks)
│   ├── order.py            Zerodha OrderManger: validation, duplicate protection, paper/live
│   ├── backtest.py         historical simulator for the EMA crossover
│   ├── networking.py       optional per-user outbound IP for broker traffic
│   ├── indian_time.py      IST helpers
│   ├── strategy_runner.py  loads and runs the selected strategy folder
│   ├── scripts/            gen.py (Zerodha token helper), download_broker_masters.py
│   └── tests/              Python unit tests (unittest)
├── frontend/               ← everything the browser loads
│   ├── react/              React + TypeScript source (Vite): pages, dialogs, styles, unit tests
│   ├── static/app/         the built UI that Flask serves (generated by npm run build)
│   └── templates/          login.html, and dashboard.html (generated by npm run build)
├── data/                   reference CSVs (not read by the code)
├── instance/  cache/  trades/   runtime data: database, keys, caches, trade CSVs (git-ignored)
├── .env                    your settings and secrets (git-ignored)
└── requirements.txt
```

Flask serves the built UI from `frontend/static/app` and `frontend/templates`, so there is still one process. The UI has four pages (Overview, Strategies, Trading books, Backtest) plus a manual-order ticket, and a light and dark theme.

### Changing the UI

You need [Node.js](https://nodejs.org/) 20 or newer. Run these from `frontend/react`:

```bash
npm install          # once
npm run dev          # live-reloading UI at http://127.0.0.1:5173 (keep python run.py running for data)
npm run build        # type-check, then write frontend/static/app and frontend/templates/dashboard.html
npm test             # unit tests for order, book and strategy logic
```

For `npm run dev`, sign in once at http://127.0.0.1:5094/login first. After `npm run build`, restart `python run.py` and commit the rebuilt `frontend/static/app` and `frontend/templates/dashboard.html` together with your source changes. Don't edit `dashboard.html` by hand; the build overwrites it.

---

## 2. Requirements

- **Linux, or Windows with WSL.** The strategy imports Linux's `fcntl` module, so it cannot run under native Windows Python.
- **Python 3.10 or newer** (developed on 3.12).
- Internet access to install packages and to reach broker and market APIs.
- Zerodha and/or Kotak API credentials for market data and trading. You can open the dashboard before adding a broker. Market data and the strategy feed come from Zerodha.

All commands below use Bash on Linux or WSL and are run from the project directory.

---

## 3. Local setup on your PC or laptop

For local use you do not need Nginx, a domain name, or a systemd service.

### Windows: install WSL first

Open **PowerShell as Administrator** and run:

```powershell
wsl --install -d Ubuntu
```

Restart Windows if asked, then open **Ubuntu** from the Start menu and create your Linux username and password. Run every remaining command in the **Ubuntu terminal**. In VS Code, use a WSL terminal, not PowerShell.

### Install Python (Ubuntu/WSL)

```bash
sudo apt update
sudo apt install python3 python3-venv python3-pip tzdata
python3 --version   # must be 3.10 or newer
```

### Copy the project into your Linux home directory

Running from your Linux home directory is faster and avoids file-permission problems you can hit under `/mnt/c`. For example, if the project is at `C:\Shiv\new 2026\Algo-Trading`:

```bash
mkdir -p ~/projects/algo-trading
cp -r "/mnt/c/Shiv/new 2026/Algo-Trading/." ~/projects/algo-trading/
cd ~/projects/algo-trading
```

Alternatively, clone the git repository into `~/projects/algo-trading`.

Do **not** reuse a `venv/` or `.venv/` folder copied from Windows or from another machine, because it will not work in Linux. Also leave out `instance/`, `trades/`, `cache/`, and `.env` from another installation unless you mean to move that installation's accounts and data (see section 8).

### First run

```bash
cd ~/projects/algo-trading
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Next, create `.env` as described in section 4, then start the app from the project root:

```bash
python run.py
```

Open **http://127.0.0.1:5094/login** in your browser (your normal Windows browser works with WSL). Sign in as `admin` with the password from `.env`. Keep the terminal open while you use the dashboard.

### Starting it again later

```bash
cd ~/projects/algo-trading
source .venv/bin/activate
python run.py
```

Press **Ctrl+C** to stop it, and run `deactivate` to leave the virtual environment. Your database and settings persist in `instance/`. Reinstall dependencies only when `requirements.txt` changes.

`python run.py` from the project root is the simplest way to start it. These also work: `python -m dashboard_backend.app` from inside `backend/`, and `python app.py` from inside `backend/dashboard_backend/`.

**On native Windows (PowerShell)**, the same steps apply. Use the existing `venv` folder and activate it with `.\venv\Scripts\Activate.ps1` instead of `source .venv/bin/activate`:

```powershell
cd "C:\Shiv\new 2026\Algo-Trading"
.\venv\Scripts\Activate.ps1
python run.py
```

The dashboard, manual trading and backtests work on Windows. **Automated strategies need Linux or WSL**, because the strategy code uses Linux's `fcntl` module.

---

## 4. Configuration (`.env`)

Create `.env` in the project root. It is git-ignored, so never commit it. If it already exists, keep its current values and add any of these that are missing:

```dotenv
PORT=5094
DASHBOARD_COOKIE_SECURE=0
DASHBOARD_ADMIN_USER=admin
DASHBOARD_ADMIN_PASSWORD=replace-with-your-own-password
DASHBOARD_ADMIN2_PASSWORD=replace-with-another-password
SHIV_EXCHANGE_TIMEZONE=Asia/Kolkata
```

| Setting                     | Meaning                                                                                                                                           |
| --------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| `PORT`                      | Dashboard port, also used by strategy subprocesses to reach the shared market feed. Default `5094`.                                               |
| `DASHBOARD_COOKIE_SECURE`   | **Defaults to `1` (HTTPS-only cookies).** Set it to `0` for local HTTP, or login will keep returning you to the login page. Use `1` behind HTTPS. |
| `DASHBOARD_ADMIN_USER`      | Primary username. Default `admin`. It must not be `admin2`.                                                                                       |
| `DASHBOARD_ADMIN_PASSWORD`  | Primary account password. **Defaults to `1234` if unset.**                                                                                        |
| `DASHBOARD_ADMIN2_PASSWORD` | Password for the separate `admin2` account. **Defaults to `1234` if unset.**                                                                      |
| `SHIV_EXCHANGE_TIMEZONE`    | Exchange timezone. Default `Asia/Kolkata`.                                                                                                        |

Optional settings:

| Setting                                                                  | Meaning                                                                                                      |
| ------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------ |
| `SHIV_INSTANCE_DIR`, `SHIV_TRADES_DIR`                                   | Absolute paths that move the database, keys, and state, and the trade CSVs, out of the project folder.       |
| `SHIV_DISABLE_BACKGROUND_TASKS=1`                                        | Inspection mode: skips automatic strategy resume, the instrument refresh, and the manual-protection workers. |
| `BROKER_OUTBOUND_IP` / `SHIV_OUTBOUND_IP` / `KOTAK_REQUIRED_OUTBOUND_IP` | Source IP for broker traffic, for brokers that whitelist IPs.                                                |
| `BROKER_MASTER_REFRESH_TIME`                                             | Time of day for the daily Kotak instrument-master refresh.                                                   |
| `KOTAK_MARKET_PROTECTION_PERCENT`                                        | Market-protection percentage applied to Kotak market orders.                                                 |

Strategy parameters (`SHIV_UNDERLYING`, `SHIV_TIMEFRAMES`, `SHIV_ORDER_QTY`, `SHIV_STOP_LOSS_PERCENT`, `SHIV_ENTRY_CUTOFF_TIME`, and others) are set by the dashboard when it launches a strategy. Configure them in the UI, not in `.env`.

Variables already set in your shell override `.env`. Restart the app after changing configuration.

To create `.env` from PowerShell, run `notepad .env` in the project folder, paste the block above, and save. Check that Notepad didn't save it as `.env.txt`.

---

## 5. Using the dashboard

1. **Add a broker.** Open broker settings, choose Zerodha or Kotak, and enter the requested credentials.
2. **Initialize** the profile to authenticate:
   - **Zerodha:** in your Kite Connect app, set the redirect URL to your dashboard address plus `/broker/callback`. Locally that is `http://127.0.0.1:5094/broker/callback`. Complete the login in the same browser. Zerodha access tokens expire daily, so initialize again each trading day.
   - **Kotak:** sessions are created from your credentials and TOTP secret.
3. **Configure a strategy.** Pick the underlying or equity, the timeframe, the strike or hedge selection, quantity, stop-loss, and the execution broker.
4. **Choose Paper or Live.** Paper mode uses real market data and simulates fills. **Live mode sends real orders.**
5. **Start** the strategy and watch its log, books, and P&L. Use **Exit** or **Emergency Exit** to flatten positions.

The dashboard launches strategy subprocesses itself, so you do not need to run `strategy_runner.py` separately. When the app restarts, it automatically resumes strategies that were running. For a session without that, run:

```powershell
# PowerShell
$env:SHIV_DISABLE_BACKGROUND_TASKS = "1"; python run.py
```

```bash
# WSL / Linux
SHIV_DISABLE_BACKGROUND_TASKS=1 python run.py
```

In PowerShell, `$env:` values last until you close that terminal. Run `Remove-Item Env:SHIV_DISABLE_BACKGROUND_TASKS` to clear it.

### Health check

Open http://127.0.0.1:5094/api/health in a browser, or:

```powershell
# PowerShell
Invoke-RestMethod http://127.0.0.1:5094/api/health
```

```bash
# WSL / Linux
curl http://127.0.0.1:5094/api/health
```

The response contains `ok: true` and the server time.

### Using a different port

```powershell
# PowerShell
$env:PORT = "5095"; python run.py
```

```bash
# WSL / Linux
PORT=5095 python run.py
```

Then open `http://127.0.0.1:5095/login`. Remember to update the Zerodha redirect URL to match.

---

## 6. Tests and backtesting

Run the unit tests from the project root with the virtual environment active. The commands are the same in PowerShell and WSL. On native Windows, tests that load the strategy module fail with the `fcntl` error, so run the full suite in WSL.

```bash
python -m unittest discover -s backend/tests -t backend
```

On Windows you can also run them from `backend/` without activating the environment:

```powershell
cd "C:\Shiv\new 2026\Algo-Trading\backend"
..\venv\Scripts\python.exe -m unittest discover -s tests -t .
```

Run a single file, for example the strategy tests:

```bash
cd backend
python -m unittest tests.test_shiva_ema50_strategy
```

Frontend tests (requires [Node.js](https://nodejs.org/) 20 or newer):

```bash
cd frontend/react
npm install
npm test
```

**Backtests** run from the dashboard. They are approximate:

- For FNO, the backtest uses the underlying's price as a stand-in for the futures and options basket.
- Option-premium P&L, brokerage, taxes, spread, and slippage are **not** included.

Treat backtest results as a directional sanity check, not as expected returns.

---

## 7. Running on a Linux server with Gunicorn

Gunicorn does not run on Windows. For a long-running Windows setup, use the commands in section 3, or run this inside WSL.

```bash
source .venv/bin/activate
PORT=5094 gunicorn --chdir backend --workers 1 --threads 8 --bind 127.0.0.1:5094 --timeout 180 \
  --access-logfile - --error-logfile - dashboard_backend.app:app
```

| Argument                | Why                                                                                                                                                                   |
| ----------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `PORT=5094`             | Keeps strategy subprocesses pointed at the same port Gunicorn listens on.                                                                                             |
| `--chdir backend`       | The Python package lives in `backend/`. Data paths are resolved from the code's location, so `instance/`, `cache/` and `trades/` stay at the project root.            |
| `--workers 1`           | **Required.** Strategy processes, the market feed, and background workers live in memory. More than one worker would duplicate them and could place duplicate orders. |
| `--threads 8`           | Handles concurrent requests within the single worker.                                                                                                                 |
| `--bind 127.0.0.1:5094` | Listens locally only. Put a reverse proxy such as Nginx with TLS in front. If you change the port, change `PORT` too.                                                 |
| `--timeout 180`         | Leaves time for slow broker calls.                                                                                                                                    |

Behind HTTPS, set `DASHBOARD_COOKIE_SECURE=1` and use strong passwords. To keep the app running after you log out and across reboots, run it under systemd or a similar supervisor. This repository does not include service or Nginx files.

---

## 8. Data files

The app creates its SQLite tables, encryption key, and session secret automatically on first start. No database server or migration step is needed.

| Location                                  | Contents                                                     |
| ----------------------------------------- | ------------------------------------------------------------ |
| `instance/deepak.db`                      | Primary account database: broker profiles and strategy runs. |
| `instance/credentials.key`                | Key that encrypts the stored broker credentials.             |
| `instance/flask.secret`                   | Session-signing secret.                                      |
| `instance/levels_*.json`, state files     | Strategy levels and saved positions.                         |
| `instance/accounts/admin2/`               | Separate database, keys, and state for `admin2`.             |
| `trades/` (and `trades/accounts/admin2/`) | Dated trade CSVs. Old files are cleaned up automatically.    |
| `cache/`                                  | Instrument masters and other cached market data.             |

`instance/`, `trades/`, `cache/`, and `.env` are git-ignored. **Back up or move `deepak.db` together with `credentials.key`**, because the stored broker credentials cannot be decrypted without that key. The user running the app needs write access to `instance/`, `trades/`, and `cache/`.

---

## 9. Refreshing the instrument master

```bash
python backend/scripts/download_broker_masters.py kotak
```

This downloads the Kotak instrument-master CSV into `cache/broker_masters/` and prints the saved path. A normal dashboard start also schedules a daily refresh.

---

## 10. Troubleshooting

| Problem                                                       | What to check                                                                                                                                                       |
| ------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ModuleNotFoundError: fcntl` when starting a strategy         | Strategies need Linux. Run the app in WSL (section 3).                                                                                                              |
| `ModuleNotFoundError` (any other module)                      | Activate the environment (`venv` on Windows, `.venv` in WSL), run `pip install -r requirements.txt`, and launch from the project root with `python run.py`.         |
| `Activate.ps1 cannot be loaded … running scripts is disabled` | Run `Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned` once.                                                                                    |
| `python` opens the Microsoft Store or is not found            | Install Python from python.org with "Add python.exe to PATH" ticked, or turn off the `python.exe` App execution alias in Windows Settings.                          |
| Market hours or entry cutoff look wrong on Windows            | Set the Windows time zone to **(UTC+05:30) Chennai, Kolkata, Mumbai, New Delhi**.                                                                                   |
| Login keeps returning to the login page                       | Set `DASHBOARD_COOKIE_SECURE=0` for HTTP, restart, and clear the site's cookies. Check the username and password.                                                   |
| Port already in use                                           | Another instance is running. Stop it, or use a different `PORT`.                                                                                                    |
| SQLite permission denied                                      | The user running the app needs write access to `instance/`, `trades/`, and `cache/`, or set `SHIV_INSTANCE_DIR` and `SHIV_TRADES_DIR`.                              |
| Broker login, quotes, or orders fail                          | Check the credentials, whether the session has expired (Zerodha expires daily), the redirect URL, internet access, and IP whitelisting or `*_OUTBOUND_IP` settings. |
| Strategy never enters a trade                                 | Check that the market is open, the time is before the entry cutoff, the strategy has not already traded today, and the Zerodha feed is connected.                   |
| `ZoneInfoNotFoundError`                                       | Windows: `python -m pip install tzdata`. WSL/Linux: `sudo apt install tzdata`.                                                                                      |
