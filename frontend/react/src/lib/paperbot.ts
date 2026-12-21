// Paper-trading bots: data shapes and plain-language helpers for the Paper bots page.
import { marketSession } from "./format";

export type BotId = "trishul" | "future-rollover" | "alpha-green" | "nifty-intraday" | "blaze-butterfly" | "om" | "gann-buying" | "delta-calendar" | "straddle-trend" | "straddle-trend-live" | "weekly-earning" | "weekly-earning-live" | "advisory-trader";
/** Bots started by hand: no 9:00 auto-start task. */
export const MANUAL_BOTS: BotId[] = ["nifty-intraday", "blaze-butterfly", "om", "delta-calendar", "straddle-trend-live", "weekly-earning-live"];
/** Accounts that trade REAL money (real broker orders), not virtual money. */
export const LIVE_BOTS: BotId[] = ["straddle-trend-live", "weekly-earning-live"];
export const isLiveBot = (id: BotId) => LIVE_BOTS.includes(id);
/** The Straddle Trend rules, on paper or live. */
export const isStraddleTrend = (id: BotId) => id === "straddle-trend" || id === "straddle-trend-live";
/** The Weekly Earning rules (credit spread + broken wing + calendar), on paper or live. */
export const isWeeklyEarning = (id: BotId) => id === "weekly-earning" || id === "weekly-earning-live";
/** The paper and live pages of one strategy, for the Mode switch. */
export const MODE_PAIRS: Partial<Record<BotId, { paper: BotId; live: BotId }>> = {
  "straddle-trend": { paper: "straddle-trend", live: "straddle-trend-live" },
  "straddle-trend-live": { paper: "straddle-trend", live: "straddle-trend-live" },
  "weekly-earning": { paper: "weekly-earning", live: "weekly-earning-live" },
  "weekly-earning-live": { paper: "weekly-earning", live: "weekly-earning-live" },
};
/** One open structure of the Weekly Earning bot (its legs are in state.legs, role "<code>:<role>"). */
export interface WeeklyPosition {
  code: "CS" | "BWB" | "CAL"; name: string; opened: string; expiry: string; far_expiry: string; credit: number;
  max_loss: number; take: number; lot: number; spot: number; note: string; margin: number; booked: number;
}
/** The ALPHA green stock bot. */
export const isAlphaBot = (id: BotId) => id === "alpha-green";

export interface Leg {
  role: string; symbol: string; kind: string; strike: number | null; expiry: string; side: number; qty: number; entry: number; opened: string; last: number;
  kept?: boolean; cycle?: string; stop?: number; exit_day?: string;                       // Delta Calendar: left alone after its set was stopped
  stock?: string; target?: number; signal_at?: string; stock_entry?: number; stock_last?: number;   // Advisory Trader: stop and target are prices of the stock
  ema50?: number; exit_level?: number; entry_note?: string; prev_close?: number;    // equity positions (ALPHA green)
}
export interface Cycle { cycle_id: string; start: string; expiry: string; direction: string; spot: number; ema: number; future_entry: number; sold_premium: number; stop: number; stop_hit: string; notes: string[] }
export interface Week {
  key: string; start: string; sell_expiry: string; buy_expiry: string; sold_ce: number; sold_pe: number; bought_ce: number; bought_pe: number;
  credit: number; ce_stop: number; ce_target: number; pe_stop: number; pe_target: number; ce_exit: "" | "STOP" | "TARGET"; pe_exit: "" | "STOP" | "TARGET"; events: string[];
}
export interface Pair { near_symbol: string; near_expiry: string; far_symbol: string; far_expiry: string }
export interface BotState {
  capital: number; realized: number; costs: number; legs: Leg[]; started: string; saved_at?: string;
  cycle?: Cycle | null; week?: Week | null; pair?: Pair | null; last_roll_month?: string | null;
  cash?: number; invested?: number; slots?: number; slot_size?: number; last_decision?: string;
  // NIFTY intraday option selling
  side?: "" | "BULL" | "BEAR" | "LONG" | "SHORT"; stop?: number; target?: number; trades_today?: number;
  last_signal?: { time: string; close: number; signal: string; checks: Record<string, [string, boolean][]>; ema50?: number | null; level?: number | null; distance?: number | null };
  // Advisory Trader: what was done with each of today's Advisory signals
  signals?: Record<string, { at: string; symbol: string; side: "CALL" | "PUT"; status: string; note: string; pnl?: number }>;
  // Gann Buying: the GANN level of the open trade (its stop-loss) and NIFTY at entry
  level?: number; entry_spot?: number;
  // Blaze Butterfly (stop/target here are rupees of open P&L)
  expiry?: string; shift?: number; deployed?: number; net_points?: number; trades?: number; last_entry_day?: string;
  last_plan?: { time: string; spot: number; vix: number; ok: boolean; expiry: string; atm: number | null; shift: number | null; deployed: number | null; tried: string[]; checks: [string, boolean][] };
  // Delta Calendar (shares the butterfly's fields; expiry and far_expiry are empty when only kept options are open)
  far_expiry?: string; entry_delta?: number;
  // OM (stop/target here are spread values in points; side and last_signal are shared with NIFTY intraday)
  credit?: number; last_close_check?: string;
  // Straddle Trend (expiry, deployed, net_points and trades are shared with the butterfly)
  future_symbol?: string; entry_future?: number; ref_price?: number; rolls?: number; hedges_used?: number;
  hedge_entry?: number; hedge_dir?: number; position_pnl?: number; last_exit_day?: string;
  last_check?: { time: string; future: number; action: string; move?: number; delta?: number; mtm?: number; checks: [string, boolean][] };
  // Weekly Earning
  positions?: WeeklyPosition[]; entered?: Record<string, string>;
  weekly_plan?: { time: string; spot: number; plans: Record<string, { name: string; ok: boolean; note: string; checks: [string, boolean][] }> };
}
export interface Live { time: string; spot: number; unrealized: number; equity: number; near_future?: number; far_future?: number; cash?: number; positions?: number }
export interface Schedule { supported: boolean; enabled: boolean; exists?: boolean; status?: string; next_run?: string; last_run?: string; last_result?: string }
export type Row = Record<string, string>;
/** ALPHA green's last 3:20 pm decision. */
export interface Signals {
  date: string; time: string; checked: number; sold: string[]; bought: string[];
  waiting: { symbol: string; rs65: number; rsi: number; close: number }[];
  near: { symbol: string; red: string[]; rsi: number; rs65: number }[];
}
/** The bot's session process, for bots that can be started and stopped from the dashboard. */
export interface BotProcess {
  supported: boolean; running: boolean; pids: number[]; started: string | null; mode: "paper" | "live";
  halt: { time: string; reason: string } | null;      // a live bot that stopped after a failed order
}
export interface BotData { state: BotState | null; live: Live | null; daily: Row[]; trades: Row[]; log: string[]; schedule?: Schedule; signals?: Signals | null; process?: BotProcess | null }

export const LOT_SIZE = 65;

export interface BotProfile {
  name: string; short: string; style: string; capital: number; folder: string; steps: string[];
  mark: string;                       // one or two letters for the card icon
  instruments: string[]; direction: "Neutral" | "Directional"; kind: string; cadence: string;
  summary: string;                    // one line, for the card
  description: string;                // a short paragraph, for the detail page
  builtFor: { title: string; points: string[] };
  struggles: { title: string; points: string[] };
  risks: string[];
  market: string;                     // what it trades, for "virtual money on live … prices"
  backtestNote: string;               // where the pre-paper numbers come from
}

const PROFILES: Record<Exclude<BotId, "straddle-trend-live" | "weekly-earning-live">, BotProfile> = {
  trishul: {
    name: "Trishul (NIFTY)", short: "Trishul", style: "Monthly swing · trend following", capital: 300000, folder: "trishul_nifty",
    mark: "T", instruments: ["NIFTY"], market: "NIFTY", backtestNote: "a backtest on end-of-day option prices with estimated charges and slippage", direction: "Directional", kind: "Futures + option selling", cadence: "Monthly, on the 15th",
    summary: "Rides NIFTY's monthly trend with a future, a sold at-the-money option and cheap hedges.",
    description: "Once a month it reads NIFTY against its daily 50 EMA and takes a side: long above, short below. The future carries the trend, the sold option collects time decay, and two cheap options cap the tail. If the trend fails, one stop-loss turns the position into a hedged short straddle until the next rollover.",
    builtFor: { title: "Months that keep one direction", points: ["NIFTY stays on one side of its 50 EMA for the month", "Moves are steady rather than sudden", "Volatility stays calm after entry"] },
    struggles: { title: "Reversals and choppy months", points: ["The trend turns soon after the 15th", "NIFTY keeps crossing its 50 EMA", "A gap open jumps straight past the stop"] },
    risks: [
      "After the stop-loss, the short straddle has no second stop until the next rollover.",
      "A gap open can fill far beyond the stop-loss price.",
      "Positions are held for a month, through overnight news and events.",
    ],
    steps: [
      "Every month on the 15th at 9:30, it checks NIFTY against its daily 50 EMA.",
      "Above the EMA it goes LONG: buys the NIFTY future and sells an at-the-money call. Below, it goes SHORT: sells the future and sells an at-the-money put.",
      "It buys cheap call and put hedges (about 10% of the sold premium) as insurance.",
      "One stop-loss on the future: entry price minus (or plus) the premium it sold.",
      "If the stop is hit, it closes the future and sells a straddle at that level with 40% hedges.",
      "Everything is closed and a new position opened on the next 15th.",
    ],
  },
  "future-rollover": {
    name: "Future Rollover (NIFTY)", short: "Future Rollover", style: "Weekly income · monthly futures calendar", capital: 1500000, folder: "future_rollover",
    mark: "FR", instruments: ["NIFTY"], market: "NIFTY", backtestNote: "a backtest on end-of-day option prices with estimated charges and slippage", direction: "Neutral", kind: "Option selling + futures calendar", cadence: "Weekly, every Monday",
    summary: "Sells next week's NIFTY options for decay and earns the shrinking gap between two futures.",
    description: "Every Monday it sells 4 lots of next week's call and put and buys 1 lot of the week after as a hedge. Half of each sold side exits at a 35% stop-loss or a 45% target. Underneath, a long near-month and short next-month future earn the premium gap as it narrows into expiry.",
    builtFor: { title: "Quiet, range-bound weeks", points: ["NIFTY stays inside a range through the week", "Volatility is steady or falling", "The next-month futures premium shrinks into expiry"] },
    struggles: { title: "Big one-way weeks", points: ["A strong trend runs through one sold side", "Volatility spikes without much movement", "Gap opens beyond the 35% stop-loss"] },
    risks: [
      "2 of the 4 sold lots on each side have no stop-loss until the Monday roll.",
      "The futures calendar does not protect the options in a big move.",
      "4 sold lots per side need a lot of margin, and a volatility spike can hit both sides.",
    ],
    steps: [
      "Futures calendar: buys 1 lot of this month's NIFTY future and sells 1 lot of next month's. No stop-loss. Rolled on expiry day at 3:00 pm.",
      "Every Monday at 9:30 it sells 4 lots of next week's call and put (priced ₹180–190) and buys 1 lot of the week after (₹160–170).",
      "On each sold side, 2 of the 4 lots are bought back if the option rises 35% (stop-loss) or falls 45% (target), once a week.",
      "The other 2 sold lots, the bought options and the futures have no stop-loss.",
      "Last week's options are closed every Monday and the new week is opened.",
    ],
  },
  "alpha-green": {
    name: "ALPHA green (Equity)", short: "ALPHA green", style: "Daily swing · trend following", capital: 1000000, folder: "alpha_green",
    mark: "α", instruments: ["Cash scanner stocks"], market: "stock", direction: "Directional", kind: "Equity delivery, long only", cadence: "Daily at 3:20 pm",
    backtestNote: "a backtest of the same rules on daily closing prices of today's F&O stocks (the Cash scanner list changes daily, so it cannot be backtested fairly; stocks that left F&O are missing, which flatters it), with delivery charges",
    summary: "Buys stocks from the Cash scanner when every ALPHA box turns green with RSI above 60, and sells on a close 1% below the 50 EMA.",
    description: "Every trading day at 3:20 pm it checks the stocks in the latest Cash scanner result on daily candles. It buys when the ALPHA indicator is green (RS 123 and VWAP ignored) and RSI is above 60, up to 10 stocks of ₹1 lakh each, strongest RS 65 first. It holds until the stock closes more than 1% below its 50 EMA, and buys again only when the same rule is met again.",
    builtFor: { title: "Stocks in strong, lasting trends", points: ["Leaders that keep beating NIFTY for months", "Pullbacks that hold above the 50 EMA", "Broad bull markets with many green stocks"] },
    struggles: { title: "Choppy, sideways stocks", points: ["Prices that keep crossing the 50 EMA", "Sharp gap-downs on news", "Bear markets: most slots sit in cash, others stop out"] },
    risks: [
      "Most trades lose small: in the backtest only about 4 in 10 trades made money; the winners pay for the rest.",
      "A gap-down can open far below the exit level; there is no intraday stop-loss.",
      "When many stocks fall together, several slots exit at once.",
    ],
    steps: [
      "Stocks checked: the latest Cash scanner result (run it from the Scanner page), plus the stocks already held.",
      "Every trading day at 3:20 pm it reads each stock's daily ALPHA indicator, using the 3:20 price as today's close.",
      "SELL: a stock it holds that closes more than 1% below its 50 EMA.",
      "BUY: every ALPHA box green (RS 123 and VWAP ignored), RSI above 60, price above the 50 EMA. The same rule for re-entries.",
      "₹10 lakh in 10 slots of ₹1 lakh. With more buys than free slots, the strongest RS 65 (against NIFTY) goes first.",
      "Delivery trades held for days to months; no intraday stop-loss.",
    ],
  },
  "nifty-intraday": {
    name: "NIFTY Intraday (option selling)", short: "NIFTY Intraday", style: "Intraday · directional option selling", capital: 200000, folder: "nifty_intraday",
    mark: "NI", instruments: ["NIFTY"], market: "NIFTY", direction: "Directional", kind: "Sells ATM put or call, 5-minute candles", cadence: "Intraday, 9:30 am – 3:15 pm",
    backtestNote: "no backtest: there is no intraday option price history to test on, so only paper-trading days are shown",
    summary: "Sells the ATM put on a strong bullish 5-minute setup, or the ATM call on a strong bearish one. Stop-loss 30 points, target 60 points on the premium (2:1).",
    description: "Every 5 minutes it checks NIFTY's RSI, MACD, Supertrend, 20 EMA and ADX. Bullish (RSI above 70, MACD above 0, Supertrend up, above the 20 EMA, ADX above 25, NIFTY up on the day): it sells one lot of the at-the-money put. Bearish (RSI below 30, MACD below 0, Supertrend down, below the 20 EMA, ADX above 25, NIFTY down on the day): it sells the at-the-money call. It buys the option back when the premium rises 30 points (stop-loss) or falls 60 points (target), and closes everything at 3:15 pm.",
    builtFor: { title: "Strong one-way intraday moves", points: ["Trend days with rising ADX", "Momentum that keeps going after the signal", "Moves that also crush the sold option's time value"] },
    struggles: { title: "Spikes and reversals", points: ["Sharp reversals right after RSI peaks", "Range days: the setup is rare", "News spikes that jump past the stop-loss"] },
    risks: [
      "Selling options: a fast move against the position can fill well beyond the 30-point stop-loss, especially on expiry day.",
      "RSI above 70 or below 30 is often near the end of a move, so reversals hit the stop.",
      "Needs about ₹1.2-1.5 lakh margin per lot when trading for real.",
    ],
    steps: [
      "Indicators on 5-minute NIFTY candles: RSI 14, MACD (12, 26, 9), Supertrend (10, 3), EMA 20, ADX 14.",
      "BULLISH: RSI > 70, MACD > 0, Supertrend up, close > EMA 20, ADX > 25, NIFTY above yesterday's close → sell 1 lot ATM PUT.",
      "BEARISH: RSI < 30, MACD < 0, Supertrend down, close < EMA 20, ADX > 25, NIFTY below yesterday's close → sell 1 lot ATM CALL.",
      "Nearest weekly expiry (the next one on expiry day); strike nearest to NIFTY.",
      "Exit on the premium: stop-loss +30 points, target −60 points (sold 190 → stop 220, target 130). Square-off at 3:15 pm.",
      "Entries 9:30 am – 2:45 pm, one position at a time, at most 3 trades a day.",
    ],
  },
  "blaze-butterfly": {
    name: "Blaze Butterfly (NIFTY puts)", short: "Blaze Butterfly", style: "Weekly · broken-wing put butterfly", capital: 1000000, folder: "blaze_butterfly",
    mark: "BB", instruments: ["NIFTY"], market: "NIFTY", direction: "Neutral", kind: "12 put butterflies 1-2-1 (200 / 400 / 800 OTM), 8 DTE", cadence: "Weekly, Monday 3:16 pm",
    backtestNote: "a backtest on NSE end-of-day option prices (Dec 2025 – Dec 2026, ₹10 lakh, 12 butterflies at ₹80,000 margin) with ₹40 an order, STT and 0.25 point slippage per option; exits only checked at each day's close",
    summary: "Every Monday at 3:16 pm it opens a NIFTY put butterfly (200 / 400×2 / 800 points OTM) on the expiry 8 days out, and exits at +1% or −1% of the capital deployed.",
    description: "At 3:16 pm on Monday it builds a broken-wing put butterfly on next week's NIFTY expiry (8 days to expiry): it buys 1 put 200 points below the at-the-money strike, sells 2 puts 400 points below and buys 1 put 800 points below. The net premium must be a credit of at most 0.6% or a debit of at most 0.7% of the deployed capital (Zerodha's margin for the 4 lots); otherwise the strikes move 100 points further away. It never adjusts: it exits at +1% (target) or −1% (stop-loss) of the deployed capital, or at 3:16 pm on the day before expiry (5 trading days).",
    builtFor: { title: "Quiet weeks that drift slightly lower", points: ["NIFTY settles near the sold strike, 400 below", "Falling or steady volatility", "Time decay over the 5-day hold"] },
    struggles: { title: "Sharp falls", points: ["A fall through the sold strike towards the lower wing", "Volatility spikes right after entry", "A sharp rally gives little: every put loses value"] },
    risks: [
      "Broken wing: below the far bought put the loss is 200 points × 65 (about ₹13,000) plus the debit. The 1% stop normally exits first, but a gap down can jump past it.",
      "The 1% target is small next to 8 orders of charges (about ₹320) and the bid-ask spread on 4 option legs.",
      "The slide does not say how strikes are moved when the premium is outside the limits; this bot moves all three 100 points further OTM.",
    ],
    steps: [
      "Monday 3:16 pm (the slide's backtest time; its 3:30–3:35 pm is after NSE's close). A Monday holiday skips the week.",
      "Expiry: bi-weekly, the one after the current week's (Monday → Tuesday 8 days later, 8 DTE).",
      "ATM = strike nearest NIFTY. BUY 1 lot put ATM−200, SELL 2 lots put ATM−400, BUY 1 lot put ATM−800 (spot 23,000 → 22,800 / 22,600 ×2 / 22,200).",
      "Net credit ≤ 0.6%, net debit ≤ 0.7% of deployed capital (Zerodha margin for the basket). Outside: strikes move 100 points further OTM (up to 400); no fit, no trade.",
      "Exit on the open P&L: target +1%, stop-loss −1% of deployed capital. No adjustments.",
      "Still open at 3:16 pm the day before expiry (5 trading days): closed, then the new Monday butterfly is opened.",
    ],
  },
  om: {
    name: "OM (NIFTY trend spread)", short: "OM", style: "Weekly · trend-filtered credit spread", capital: 1000000, folder: "om",
    mark: "ॐ", instruments: ["NIFTY"], market: "NIFTY", direction: "Directional", kind: "Bull put or bear call spread, 200 wide, 8 DTE", cadence: "Weekly, Monday 3:15 pm",
    backtestNote: "a backtest on NSE end-of-day option prices (Dec 2025 – Dec 2026, ₹10 lakh) with ₹40 an order, STT and 0.25 point slippage per option; target and stop only checked at each day's close",
    summary: "Each Monday it follows NIFTY's daily 20 / 50 EMA trend: up → sells a put spread 1.5% below, down → sells a call spread 1.5% above. Keeps half the credit or stops at twice it.",
    description: "At 3:15 pm on Monday it reads NIFTY against its daily 20 and 50 EMA. With NIFTY and the 20 EMA both above the 50 EMA it sells a put about 1.5% out of the money and buys one 200 points lower; with both below, the mirror call spread. The credit must be 35–80 points, and the size risks 2% of capital at the stop. It exits at 50% of the credit kept, at 2× the credit lost, when NIFTY closes the day on the wrong side of its 20 EMA, or the day before expiry.",
    builtFor: { title: "Steady trends", points: ["NIFTY keeps moving away from the sold strike", "Pullbacks that hold the 20 EMA", "Falling volatility after entry"] },
    struggles: { title: "Reversals and calm markets", points: ["Sharp short-covering rallies against a call spread", "Calm uptrends: put credit too small, the week is skipped", "Gap opens through the sold strike"] },
    risks: [
      "Backtest Dec 2025 – Dec 2026: −4.2% on ₹10 lakh, 20 trades (17 of them call spreads), 65% winners but losses about 2.5× the wins.",
      "In calm uptrends the put credit is usually under 35 points, so most bullish weeks are skipped.",
      "A gap through both strikes loses up to 200 points less the credit per unit (about ₹10,000 a lot).",
    ],
    steps: [
      "Monday 3:15 pm: NIFTY and its daily 20 / 50 EMA, the live price as today's close. A Monday holiday skips the week.",
      "UP: NIFTY > 50 EMA and 20 EMA > 50 EMA → SELL put ~1.5% OTM, BUY put 200 lower. DOWN: the mirror with calls. Mixed: no trade.",
      "Expiry 8 days out (the one after the current week's). Credit 35–80 points, else no trade.",
      "Lots so the stop-loss costs at most 2% of capital (₹10 lakh, credit 50 → 6 lots), at most 10.",
      "Exits: spread worth 50% of the credit (target) or 2× the credit (stop-loss), checked every few seconds.",
      "3:15 pm daily: NIFTY on the wrong side of its 20 EMA → trend exit; the day before expiry → time exit.",
    ],
  },
  "delta-calendar": {
    name: "Delta Calendar (NIFTY)", short: "Delta Calendar", style: "Weekly · calendar picked by delta", capital: 300000, folder: "delta_calendar",
    mark: "Δ", instruments: ["NIFTY"], market: "NIFTY", direction: "Neutral", kind: "6 options over two expiries, strikes by delta", cadence: "Any day, held to expiry",
    backtestNote: "a backtest on NSE end-of-day option prices (Jul 2024 – Dec 2026, one lot of each leg) with ₹40 an order, STT and 0.5 point slippage per option; exits only checked at each day's close",
    summary: "Opens your six-leg NIFTY calendar with strikes picked by delta. A stop on the bought call (200) or put (180) leaves that side's far sold option, with a 35% stop-loss, and next week's set opens beside it.",
    description: "It rebuilds the same position from deltas instead of fixed strikes. On next week's expiry it buys a 0.77 call and a 0.70 put and sells a 0.44 call and a 0.56 put; on the expiry after that it sells a 0.37 call and a 0.53 put. The stops of the set are on the two bought options: the call at 200, the put at 180. When one is hit, everything closes except the far sold option of the same side, which gets a stop-loss 35% above its sold price and is otherwise closed at 1:00 pm on the Monday before its expiry. With no stop, all six legs are held to the near expiry. A new set is opened for each weekly expiry, also while kept options are still open.",
    builtFor: { title: "Weeks that stay near the entry level", points: ["NIFTY holds close to the sold strikes", "Falling or steady volatility", "Time decay on the four sold options"] },
    struggles: { title: "Any strong move", points: ["A fall of 2% or more in the first days", "A fast rally past the sold calls", "A jump in volatility"] },
    risks: [
      "Backtest Jul 2024 – Dec 2026: −₹1,57,041 on ₹3 lakh over 124 trades, with a worst drop of ₹3,27,239, more than the whole account. 50% of trades won; the average loss was 1.2× the average win.",
      "The option kept after a stop is a naked short. A gap can fill far beyond its 35% stop-loss: the worst one lost ₹29,264.",
      "Up to three kept options were open beside a new set in the backtest. That needs more margin than the ₹3 lakh account has; the paper bot does not block it.",
      "The stops sit on the bought options, but the far sold option on the other side loses at the same time. The worst trade lost ₹84,509.",
    ],
    steps: [
      "Any trading day from 9:20 am, when no six-leg set is open and next week's expiry has not had one yet. Kept options do not block it. Near expiry: next week's. Far expiry: the one after it.",
      "Near expiry: BUY call 0.77 delta, SELL call 0.44, BUY put −0.70, SELL put −0.56. Far expiry: SELL call 0.37, SELL put −0.53. One lot each.",
      "No trade if any strike is more than 0.06 away from its delta, or a bought option already costs no more than its stop.",
      "Call stop: the bought call trades at 200 or less → close everything except the far sold call.",
      "Put stop: the bought put trades at 180 or less → close everything except the far sold put.",
      "The kept option is bought back 35% above the price it was sold at, else closed at 1:00 pm on the Monday before its expiry.",
      "No stop hit: all six legs close at 3:16 pm on the near expiry day. After either ending, the set for the next weekly expiry opens by the same rules.",
    ],
  },
  "straddle-trend": {
    name: "Straddle Trend (NIFTY)", short: "Straddle Trend", style: "Monthly · iron fly, trend adjusted", capital: 500000, folder: "straddle_trend",
    mark: "ST", instruments: ["NIFTY"], market: "NIFTY", direction: "Neutral", kind: "Iron fly (1000-pt wings), rolls then a futures hedge", cadence: "Positional, 4 checks a day",
    backtestNote: "a backtest on NSE end-of-day prices (Jul 2024 – Dec 2026, 1000-point wings, one lot of 65) with full NSE charges (brokerage, STT, exchange, stamp duty, GST) and 0.5 point slippage; one decision a day at the close, so the hard stop is only checked then",
    summary: "Sells the monthly NIFTY ATM straddle with wings 1000 points away. On a 500-point move or 0.30 delta it rolls the untested leg to ATM twice, then adds a futures hedge. Time exit 7 days before expiry; hard stop ₹40,000.",
    description: "It buys a call and a put 1000 points away, then sells the at-the-money call and put of the first monthly expiry at least 30 days away. The wings stay put; only the sold options roll. At 9:20, 10:00, 12:30 and 3:00 pm it checks whether the NIFTY future has moved 500 points from its reference, or the net delta has reached 0.30. The first two times, it closes the untested leg and sells it again at the new at-the-money strike. After that, or when a roll would invert the strikes by more than 1,000 points, it adds one lot of the future in the trend's direction. A hedge is closed if the future comes back 300 points against it. A trigger after two hedges closes everything.",
    builtFor: { title: "Quiet months and slow trends", points: ["NIFTY stays within a few hundred points", "A steady trend that the rolls and the hedge can follow", "Falling volatility after entry"] },
    struggles: { title: "Gaps and whipsaws", points: ["A gap open past the hard stop", "A trend that reverses right after the hedge goes on", "A jump in volatility"] },
    risks: [
      "Backtest Jul 2024 – Dec 2026 with wings: +₹3,51,762 on ₹5 lakh over 28 positions, worst drop ₹37,128. Three trend months made ₹2.6 lakh of it; normal months earn less than without wings.",
      "The delta trigger matters: without wings and with the 500-point trigger alone, the backtest made only +₹39,142 and hit the hard stop 6 times.",
      "A gap open can still pass the ₹40,000 hard stop; the wings cap how far (7 Apr 2025: −₹18,963 with wings, −₹44,142 without).",
      "One lot of the future hedges more delta than the straddle has. While a hedge is open, no other rule acts except the hedge stop, the time exit and the hard stop.",
    ],
    steps: [
      "Entry at a decision time when nothing is open, but not on a day a position was closed: BUY a call and a put 1000 points away, then SELL the ATM call and put of the first monthly expiry 30+ days away, 1 lot each.",
      "Decision times 9:20, 10:00, 12:30 and 3:00 pm. Trigger: the future moved 500 points from the reference, or the net delta is 0.30 or more.",
      "The first 2 triggers roll the untested leg to the new ATM (rally: the put up; fall: the call down).",
      "No roll when the rolls are used up or the strikes would invert by more than 1,000 points. A long (rally) or short (fall) future is added instead.",
      "The hedge is closed if the future moves 300 points against it. At most 2 hedges; a trigger after that closes everything.",
      "Everything is closed 7 days before expiry, or when the position's P&L reaches −₹40,000 (checked every few seconds).",
    ],
  },
  "gann-buying": {
    name: "Gann Buying (NIFTY)", short: "Gann Buying", style: "Intraday · option buying on GANN levels", capital: 100000, folder: "gann_buying",
    mark: "GB", instruments: ["NIFTY"], market: "NIFTY", direction: "Directional", kind: "Buys ATM call or put, 5-minute candles", cadence: "Intraday, 9:20 am – 3:15 pm",
    backtestNote: "no option backtest: there is no intraday option price history, so only paper-trading days are shown (on NIFTY points, Dec 2025 – Dec 2026: 417 trades, 31% winners, +1,664 points)",
    summary: "Buys the ATM call when a 5-minute candle breaks out above a Linear GANN level with all four ALPHA boxes green, or the ATM put on a breakdown with all four red. Max loss ₹2,000 a trade, 2 trades a day.",
    description: "Every 5 minutes it checks NIFTY against the Linear GANN levels (25281, 25601, 25921 …), used as breakout lines, and the ALPHA boxes: RSI, ADX, EMA21 and EMA50. LONG: the previous candle of the day closed below a level and this one closes above it, with all four boxes green → it buys one lot of the ATM call. SHORT: the mirror, a breakdown with all four boxes red → the ATM put. A gap over a level is not a breakout: it waits for price to come back and break the level during the session. The option is sold if it is down ₹2,000, or on a 5-minute close back across the level; the target is the next GANN level, and everything is closed at 3:15 pm.",
    builtFor: { title: "Trend days that start at a GANN level", points: ["NIFTY reclaims a level and runs to the next one", "RSI, ADX and the EMAs all agree", "Moves big enough to beat the option's time decay"] },
    struggles: { title: "Choppy days around a level", points: ["NIFTY keeps crossing the same level", "Small moves eaten by spread and time decay", "Late-day setups with little time left"] },
    risks: [
      "Replay of the breakout rule, 18 Sep – 16 Dec 2026: 68 trades, 19% winners, about +₹19,000 on estimated option prices before charges and spread (roughly +₹10,000 after). Only 1 trade reached the next GANN level; a few trend days made all the profit.",
      "Most days are small losses: up to ₹2,000 a trade, ₹4,000 a day with 2 trades.",
      "It only trades while it runs: use Start on this page, or create the 9:00 auto-start under Technical details.",
    ],
    steps: [
      "Indicators on 5-minute NIFTY candles: Linear GANN levels, RSI 14, ADX 14 (DI+ / DI−), EMA 21, EMA 50.",
      "LONG (breakout): the previous candle of today closed below the GANN level, this one closes above it, RSI > 50, DI+ > DI−, close above EMA 21 and EMA 50 → BUY 1 lot ATM CALL.",
      "SHORT (breakdown): the previous candle of today closed above the level, this one closes below it, RSI < 50, DI− > DI+, close below EMA 21 and EMA 50 → BUY 1 lot ATM PUT.",
      "A gap over a level is not a breakout: no trade at the open; it waits for price to come back and break the level during the session.",
      "Max loss: the option down ₹2,000 on the lot → sold at once. Stop-loss: a 5-minute close back across the GANN level. Target: NIFTY reaches the next GANN level.",
      "Entries 9:20 am – 2:45 pm, one position at a time, at most 2 trades a day. Square-off at 3:15 pm.",
      "Start it from this page (Run this bot), with the 9:00 auto-start, or: python backend/strategies/gann_buying/paper_bot.py (from the project root).",
    ],
  },
  "advisory-trader": {
    name: "Advisory Trader", short: "Advisory Trader", style: "Intraday · option buying on Advisory signals", capital: 500000, folder: "advisory_trader",
    mark: "AT", instruments: ["F&O stocks", "NIFTY"], market: "stock option", direction: "Directional", kind: "Buys the call or put each Advisory signal names", cadence: "Intraday, 9:30 am – 3:15 pm",
    backtestNote: "no backtest: there is no intraday option price history to test on, so only paper-trading days are shown",
    summary: "Buys 1 lot of the option in every new Advisory signal and sells it when the stock touches the signal's stop or target, or at 3:15 pm.",
    description: "The Advisory page decides what to trade; this bot trades it on paper. After each 15-minute scan it buys one lot of the ATM call or put the new signal names, at the live ask. It then watches the stock every few seconds and sells the option at the live bid when the stock touches the signal's stop or target. Whatever is left is sold at 3:15 pm.",
    builtFor: { title: "Clear trend days", points: ["Stocks break their opening range and keep going", "The stock moves fast enough to beat time decay", "Many signals point the same way as NIFTY"] },
    struggles: { title: "Choppy days", points: ["Breakouts that turn straight back to the stop", "Slow moves where the option loses value anyway", "Wide bid-ask spreads in less traded stock options"] },
    risks: [
      "The Advisory rules are not backtested. On 17 and 21 December 2026 most of the signals that closed hit their stop.",
      "Many signals can come together in the same direction, so losses can come together too. There is no daily loss limit.",
      "The stop is on the stock's price, not in rupees: the option can lose more or less than planned.",
      "It needs the Advisory auto-scan on and this bot running. Signals that come while it is stopped are not bought later.",
    ],
    steps: [
      "Signals: the Advisory page's scan after every 15-minute candle, 9:30 am – 2:30 pm. Keep “Auto every 15 min” on there.",
      "Buy: 1 lot of the option in each new signal, at the best ask, within 5 minutes of the scan. Each stock and side once a day.",
      "Skipped: the stock already touched the signal's stop or target, there is no live price, or the cash left does not cover the lot.",
      "Target: the stock touches the signal's target (2× the risk) → the option is sold at the best bid.",
      "Stop-loss: the stock touches the signal's stop → the option is sold at the best bid. Both are checked every few seconds.",
      "Square-off: everything still open is sold at 3:15 pm.",
      "Start it from this page (Run this bot), with the 9:00 auto-start, or: python backend/strategies/advisory_trader/paper_bot.py (from the project root).",
    ],
  },
  "weekly-earning": {
    name: "Weekly Earning (NIFTY)", short: "Weekly Earning", style: "Weekly · 3 option-selling structures", capital: 500000, folder: "weekly_earning",
    mark: "WE", instruments: ["NIFTY"], market: "NIFTY", direction: "Neutral", kind: "Credit spread + broken-wing butterfly + double calendar", cadence: "Weekly, 3:15 pm",
    backtestNote: "a backtest on NSE end-of-day prices (Jul 2024 – Dec 2026, one lot of each structure) with full NSE charges and 0.5 point slippage; targets checked once a day at the close",
    summary: "Each week at 3:15 pm it opens up to three NIFTY structures, 7–14 days to expiry: a credit spread with the trend, a broken-wing put butterfly for a credit, and a double calendar when VIX is low. Targets 50% / 50% / 25%; closed the day before expiry.",
    description: "An all-weather mix from the course transcript you shared. The credit spread earns when NIFTY goes up or stays (a bull put above the 20-day EMA, a bear call below it). The broken-wing put butterfly earns when NIFTY is flat or drifts down to its centre, and is only opened for a net credit. The double calendar earns when NIFTY is sideways and volatility holds or rises, and is only opened when India VIX is in the lower 40% of its year. Each structure has a known maximum loss before entry and no stop-loss: positions are kept small instead.",
    builtFor: { title: "Calm and slowly trending weeks", points: ["NIFTY stays inside about 2–3% for the week", "A slow drift that the credit spread is on the right side of", "Volatility steady or rising for the calendar"] },
    struggles: { title: "Fast moves", points: ["A crash through the put spread and below the butterfly's lower wing: both put trades lose together", "A sharp rally through a bear call spread", "Volatility falling hard (the calendar)"] },
    risks: [
      "Backtest Jul 2024 – Dec 2026, one lot of each: −₹70,749 over 207 trades (71% winners), worst drawdown −₹78,836. Credit spread (breakeven 3%) −₹48,037; broken-wing butterfly +₹20,421; double calendar −₹43,132. The data has no crash like March 2020.",
      "A credit spread risks about ₹29,000 a lot, more than 1% of ₹5 lakh (₹5,000). The page shows each structure's maximum loss before entry; it is not a block.",
      "No stop-loss: a fast move can take the full maximum loss of a structure before the time exit.",
    ],
    steps: [
      "Once a week, at 3:15 pm on the first weekday the bot runs, for each structure that is flat. Short options are the first weekly expiry 7–14 days away.",
      "Credit spread: NIFTY at or above its 20-day EMA → bull put spread, below → bear call spread. Sell 1 OTM, buy 1 a width of 2% of NIFTY further out; short strike chosen so the breakeven is about 3% away. Target 50% of the credit.",
      "Broken-wing put butterfly: centre 0.5% below NIFTY. Buy 1 put a wing (1% of NIFTY) above, sell 2 at the centre, buy 1 two wings below. Only for a net credit. Target 50% of the credit.",
      "Double calendar: only when India VIX's 1-year percentile is below 40. Sell the near put 1% below and call 1% above NIFTY, buy the same strikes one weekly expiry later. Target 25% of the debit.",
      "Bought legs are opened first; on an exit the sold legs are bought back first. Targets are checked every few seconds at exit prices.",
      "Time exit: 3:15 pm on the last weekday before the short expiry (at once if that day was missed).",
      "Start it from this page (Run this bot), with the 9:00 auto-start, or: python backend/strategies/weekly_earning/paper_bot.py (from the project root).",
    ],
  },
};

const paperStraddle = PROFILES["straddle-trend"];
export const BOTS: Record<BotId, BotProfile> = { ...PROFILES, "straddle-trend-live": {
  ...paperStraddle,
  name: "Straddle Trend · LIVE", short: "Straddle Trend LIVE", style: "Monthly · iron fly, trend adjusted · real orders",
  folder: "straddle_trend_live", mark: "ST", cadence: "Positional, 4 checks a day · started by hand",
  backtestNote: `${paperStraddle.backtestNote}. After that come the days of this live account: real Zerodha orders, P&L from the actual fill prices with estimated charges`,
  summary: "The Straddle Trend rules with REAL Zerodha orders: 1 lot, 1000-point wings, limit at the touch then market. Halts itself if an order fails.",
  risks: [
    "REAL MONEY: every roll, hedge and exit is a real order on your Zerodha account (NFO, NRML, tag STRADDLETREND).",
    "It is started by hand and has no 9:00 auto-start. While it is stopped, nothing watches the ₹40,000 hard stop.",
    "A failed or partly filled order halts the bot. The position may then be half-adjusted: check Kite before clearing the halt.",
    ...paperStraddle.risks,
  ],
  steps: [
    ...paperStraddle.steps,
    "Orders: a LIMIT at the touch (ask to buy, bid to sell); not filled in 10 s → cancelled and the rest sent at MARKET with Zerodha's market protection. Wings are bought first; on an exit the sold legs are bought back first.",
    "At start, the open legs are checked against your Zerodha positions; a missing leg halts the bot.",
    "Start it with: python backend/strategies/straddle_trend/live_bot.py (from the project root), or Start live on this page.",
  ],
}, "weekly-earning-live": {
  ...PROFILES["weekly-earning"],
  name: "Weekly Earning · LIVE", short: "Weekly Earning LIVE", style: "Weekly · 3 option-selling structures · real orders",
  folder: "weekly_earning_live", cadence: "Weekly, 3:15 pm · started by hand",
  backtestNote: `${PROFILES["weekly-earning"].backtestNote}. After that come the days of this live account: real Zerodha orders, P&L from the actual fill prices with estimated charges`,
  summary: "The Weekly Earning rules with REAL Zerodha orders: 1 lot of each structure, limit at the touch then market. Skips a structure if margin is short; halts itself if an order fails.",
  risks: [
    "REAL MONEY: every entry and exit is a real order on your Zerodha account (NFO, NRML, tag WEEKLYEARN).",
    "It is started by hand and has no 9:00 auto-start. It only enters and exits while it runs: run it on entry days and on the day before expiry.",
    "A failed or partly filled order halts the bot. A structure may then be half-open: check Kite before clearing the halt.",
    ...PROFILES["weekly-earning"].risks,
  ],
  steps: [
    ...PROFILES["weekly-earning"].steps.slice(0, -1),
    "Orders: a LIMIT at the touch (ask to buy, bid to sell); not filled in 10 s → cancelled and the rest sent at MARKET with Zerodha's market protection.",
    "Before each entry, Zerodha's margin for the structure is compared with your free margin; too little → that structure is skipped for the week, no order sent.",
    "At start, the open legs are checked against your Zerodha positions; a missing leg halts the bot.",
    "Start it with Start live on this page, or: python backend/strategies/weekly_earning/live_bot.py (from the project root).",
  ],
} };

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const WEEKLY_MONTH: Record<string, string> = { O: "Oct", N: "Nov", D: "Dec" };

/** "NIFTY26D1525900CE" -> "15 Dec 25900 Call", "NIFTY26DECFUT" -> "Dec future". */
export function prettySymbol(symbol: string): string {
  let match = /^NIFTY(\d{2})([A-Z]{3})FUT$/.exec(symbol);
  if (match) return `NIFTY ${title(match[2])} future`;
  match = /^NIFTY(\d{2})([A-Z]{3})(\d+)(CE|PE)$/.exec(symbol);
  if (match) return `${title(match[2])} ${match[3]} ${match[4] === "CE" ? "Call" : "Put"}`;
  match = /^NIFTY(\d{2})([1-9OND])(\d{2})(\d+)(CE|PE)$/.exec(symbol);
  if (match) {
    const month = WEEKLY_MONTH[match[2]] || MONTHS[Number(match[2]) - 1];
    return `${Number(match[3])} ${month} ${match[4]} ${match[5] === "CE" ? "Call" : "Put"}`;
  }
  return symbol;
}

const title = (text: string) => text.charAt(0) + text.slice(1).toLowerCase();

export const lots = (qty: number | string) => {
  const count = Number(qty) / LOT_SIZE;
  return `${count % 1 ? count.toFixed(1) : count} lot${count === 1 ? "" : "s"}`;
};

export const legPnl = (leg: Leg) => (leg.last - leg.entry) * leg.side * leg.qty;

/** A bot's paper account: capital, booked and open P&L, current value. */
export function account(id: BotId, data: BotData | undefined) {
  const state = data?.state;
  const capital = state?.capital || BOTS[id].capital;
  const legs = state?.legs || [];
  const open = legs.reduce((sum, leg) => sum + legPnl(leg), 0);
  const booked = state?.realized || 0;
  const equity = capital + booked + open;
  return { capital, legs, open, booked, equity, change: equity - capital, returnPct: (equity / capital - 1) * 100, costs: state?.costs || 0 };
}

/** Bot timestamps are India time: "2026-12-07 09:30:00", or ISO with or without an offset. */
export function parseIst(value?: string | null): Date | null {
  if (!value) return null;
  let text = value.trim().replace(" ", "T");
  if (/^\d{4}-\d{2}-\d{2}$/.test(text)) text += "T00:00:00";
  if (!/[zZ]|[+-]\d{2}:?\d{2}$/.test(text)) text += "+05:30";
  const date = new Date(text);
  return Number.isNaN(date.getTime()) ? null : date;
}

export function dayLabel(date: Date | null, withWeekday = false): string {
  if (!date) return "—";
  return date.toLocaleDateString("en-GB", { timeZone: "Asia/Kolkata", day: "numeric", month: "short", ...(withWeekday ? { weekday: "short" } : {}) });
}

export function timeLabel(date: Date | null): string {
  if (!date) return "—";
  return date.toLocaleString("en-GB", { timeZone: "Asia/Kolkata", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
}

/** The most recent weekday 3:20 pm IST at or before `now`: by then a running bot has marked that day's prices. */
export function lastSessionClose(now = new Date()): Date {
  const day = now.toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
  let close = new Date(`${day}T15:20:00+05:30`);
  const weekday = (date: Date) => new Date(date.getTime() + 5.5 * 3600_000).getUTCDay();
  while (close > now || weekday(close) === 0 || weekday(close) === 6) close = new Date(close.getTime() - 86_400_000);
  return close;
}

export interface PriceAge { stale: boolean; text: string }

/** How fresh a bot's position prices are. Stale = the bot stopped marking them: during market hours more than
 *  5 minutes old, outside them older than the last session's 3:20 pm. Holidays are not known here, so a stale note
 *  after one says the bot may simply have had no session. */
export function priceAge(live: Live | null | undefined, now = new Date()): PriceAge {
  const at = parseIst(live?.time);
  if (!at) return { stale: true, text: "No prices yet: the bot has not run" };
  if (marketSession(now).open) {
    return now.getTime() - at.getTime() <= 5 * 60_000
      ? { stale: false, text: `live prices every minute · updated ${ago(at, now)}` }
      : { stale: true, text: `Prices from ${timeLabel(at)}: the bot is not running` };
  }
  return at >= lastSessionClose(now)
    ? { stale: false, text: `closing prices of ${dayLabel(at)}` }
    : { stale: true, text: `Prices from ${timeLabel(at)}: the bot has not run since (unless that was a market holiday)` };
}

export function ago(date: Date | null, now = new Date()): string {
  if (!date) return "never";
  const minutes = Math.round((now.getTime() - date.getTime()) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  return hours < 24 ? `${hours} h ago` : `${Math.round(hours / 24)} days ago`;
}

const startOfDay = (date: Date) => new Date(date.getFullYear(), date.getMonth(), date.getDate());

/** Trishul rollover: the 15th, moved to Friday/Monday on a weekend. Strictly after the given month when `after` is set. */
export function nextRollover(now = new Date(), afterThisMonth = false): Date {
  for (let offset = afterThisMonth ? 1 : 0; ; offset++) {
    const day = new Date(now.getFullYear(), now.getMonth() + offset, 15);
    if (day.getDay() === 6) day.setDate(14);
    if (day.getDay() === 0) day.setDate(16);
    if (day >= startOfDay(now)) return day;
  }
}

/** Today if it is a weekday, else the coming Monday. */
export function nextSession(now = new Date()): Date {
  const day = startOfDay(now);
  while (day.getDay() === 0 || day.getDay() === 6) day.setDate(day.getDate() + 1);
  return day;
}

/** The next Monday after today. */
export function nextMonday(now = new Date()): Date {
  const day = startOfDay(now);
  do day.setDate(day.getDate() + 1); while (day.getDay() !== 1);
  return day;
}

export interface Status { tone: "good" | "warn" | "bad" | "idle"; label: string; detail: string; pulse?: boolean }

function lastLog(data: BotData): { text: string; at: Date | null } {
  const line = data.log[data.log.length - 1] || "";
  const match = /^\[([^\]]+)\]\s*(.*)$/.exec(line);
  return match ? { text: match[2], at: parseIst(match[1]) } : { text: line, at: null };
}

/** Is the bot working right now? Read from its files, the market clock and the Windows schedule. */
export function botStatus(data: BotData, now = new Date()): Status {
  const schedule = data.schedule;
  const live = parseIst(data.live?.time);
  const log = lastLog(data);
  const minutes = (date: Date | null) => date ? (now.getTime() - date.getTime()) / 60000 : Infinity;
  const session = marketSession(now);
  const manual = schedule?.supported && !schedule.enabled;
  // A bot started by hand still reports live prices: show it as live, and only then warn about auto-start.
  if (session.open && minutes(live) <= 3) {
    return { tone: "good", label: "Live", pulse: true,
      detail: `Watching the market · prices updated ${ago(live, now)}${manual ? " · started by hand today (auto-start is off)" : ""}` };
  }
  if (manual) {
    return schedule?.exists === false
      ? { tone: "bad", label: "Auto-start missing", detail: "There is no 9:00 weekday task for this bot, so it will not run. Create it under Technical details." }
      : { tone: "bad", label: "Auto-start off", detail: "The 9:00 weekday task is disabled in Task Scheduler, so the bot will not run." };
  }
  if (session.open) {
    if (/Waiting for Zerodha login/.test(log.text) && minutes(log.at) <= 5) {
      return { tone: "warn", label: "Needs Zerodha login", detail: "Log in to Zerodha from the dashboard. The bot checks again every 2 minutes." };
    }
    if (/No trading today/.test(log.text) && minutes(log.at) < 12 * 60) {
      return { tone: "idle", label: "Market holiday", detail: "No trading session today. The bot runs again next weekday at 9:00." };
    }
    if (minutes(log.at) <= 5) return { tone: "good", label: "Running", detail: `Last activity ${ago(log.at, now)}` };
    return {
      tone: "warn", label: "Not reporting",
      detail: `No update ${live || log.at ? `since ${timeLabel(live || log.at)}` : "today"}. Check the PC was on at 9:00 and Zerodha is logged in.`,
    };
  }
  if (session.label === "Pre-open") return { tone: "idle", label: "Getting ready", detail: "The bot started at 9:00 and trades from 9:30." };
  return { tone: "idle", label: "Sleeping", detail: `${session.label}. Next run ${schedule?.next_run ? schedule.next_run.replace(/:00$/, "") : "next weekday at 9:00"}.` };
}

export interface TradeEvent { key: string; at: Date | null; title: string; tone: "good" | "bad" | "warn" | "accent" | "idle"; rows: Row[]; pnl: number }

/** A row of the ALPHA green ledger: a stock bought or sold (no option "role"). */
export const isStockRow = (row: Row) => !row.role && (row.action === "BUY" || row.action === "SELL");

/** Group the ledger into events (orders placed in the same minute), newest first, with a plain title. */
export function tradeEvents(trades: Row[]): TradeEvent[] {
  const groups: Row[][] = [];
  for (const row of trades) {
    const last = groups[groups.length - 1];
    if (last && last[0].time.slice(0, 16) === row.time.slice(0, 16)) last.push(row);
    else groups.push([row]);
  }
  return groups.map((rows, index) => {
    const roles = rows.map(row => row.role);
    const has = (pattern: RegExp) => roles.some(role => pattern.test(role));
    let title = "Position opened";
    let tone: TradeEvent["tone"] = "accent";
    if (has(/^ADVISORY_|^SIGNAL_/)) {      // Advisory Trader: several stocks can trade in the same minute
      const names = (pattern: RegExp) => rows.filter(row => pattern.test(row.role)).map(row => /^[A-Z&-]+/.exec(row.symbol)?.[0] || row.symbol).join(", ");
      const [bought, targets, stops] = [names(/^ADVISORY_/), names(/^SIGNAL_TARGET$/), names(/^SIGNAL_STOP$/)];
      title = [targets && `Target hit: ${targets}`, stops && `Stop-loss hit: ${stops}`, bought && `Advisory signal bought: ${bought}`].filter(Boolean).join(" · ");
      tone = stops ? "bad" : targets ? "good" : "accent";
    }
    else if (has(/^STOP/)) { title = "Stop-loss hit"; tone = "bad"; }
    else if (has(/^SOLD_STOP_/)) { title = "Sold option stop-loss (+35%): 2 lots bought back"; tone = "bad"; }
    else if (has(/^SOLD_TARGET_/)) { title = "Sold option target (−45%): 2 lots bought back"; tone = "good"; }
    else if (has(/^ROLLOVER$/)) { title = "Monthly rollover: old position closed, new one opened"; tone = "accent"; }
    else if (has(/^WEEKLY_ROLL$/)) { title = "Weekly roll: last week's options closed, new week opened"; tone = "accent"; }
    else if (has(/^MONTHLY_ROLL$/)) { title = "Futures rolled to the next month"; tone = "accent"; }
    else if (has(/^HEDGE40_|^STRADDLE_/)) { title = "Stop follow-up: straddle sold with 40% hedges"; tone = "warn"; }
    else if (rows.some(row => row.role === "TARGET" && row.side === "SELL")) { title = "Target hit: NIFTY reached the next GANN level"; tone = "good"; }
    else if (has(/^TARGET$/)) { title = "Target hit: option bought back 60 points lower"; tone = "good"; }
    else if (has(/^SQUARE_OFF$/)) { title = "3:15 pm square-off"; tone = "idle"; }
    else if (has(/^SELL_PE$/)) { title = "Bullish setup: sold the ATM put"; tone = "accent"; }
    else if (has(/^SELL_CE$/)) { title = "Bearish setup: sold the ATM call"; tone = "accent"; }
    else if (has(/^STOP_LOSS$/)) { title = "Stop-loss: closed back across the GANN level"; tone = "bad"; }
    else if (has(/^BUY_CE$/)) { title = "LONG at a GANN level: bought the ATM call"; tone = "accent"; }
    else if (has(/^BUY_PE$/)) { title = "SHORT at a GANN level: bought the ATM put"; tone = "accent"; }
    if (rows.every(isStockRow)) {          // ALPHA green: stock delivery orders at the 3:20 decision
      const sold = rows.filter(row => row.action === "SELL").map(row => row.symbol);
      const bought = rows.filter(row => row.action === "BUY").map(row => row.symbol);
      title = [sold.length ? `Sold ${sold.join(", ")}` : "", bought.length ? `Bought ${bought.join(", ")}` : ""].filter(Boolean).join(" · ");
      tone = sold.length && !bought.length ? "warn" : "accent";
    }
    const pnl = rows.reduce((sum, row) => sum + Number(row.realized_pnl || row.pnl || 0), 0);
    return { key: `${rows[0].time}-${index}`, at: parseIst(rows[0].time), title, tone, rows, pnl };
  }).reverse();
}

// ---------------------------------------------------------------- track record (backtest + paper)

export interface RecordPoint { date: string; pnl: number; phase: "backtest" | "paper" }
export interface RecordMonth { month: string; pnl: number; pct: number; paper: boolean }
export interface BotRecord {
  capital: number; available: boolean; run: string; curve: RecordPoint[]; paper_start: string | null;
  backtest: { start: string | null; end: string | null; pnl: number; pct: number; costs: number | null };
  paper: { start: string | null; end: string | null; days: number; pnl: number; pct: number };
  total: { pnl: number; pct: number };
  trailing: { "6m": number | null; "1y": number | null; "2y": number | null };
  periods: { name: string; count: number; wins: number; win_rate: number | null; profit_factor: number | null; avg_win: number | null; avg_loss: number | null; best: number | null; worst: number | null };
  max_drawdown: { pnl: number; pct: number; peak: string | null; trough: string | null };
  months: RecordMonth[];
  month_stats: { count: number; positive: number; best: RecordMonth | null; worst: RecordMonth | null };
}

export interface RiskLevel { label: "Low risk" | "Medium risk" | "High risk"; tone: "good" | "warn" | "bad" }

/** Risk from the deepest fall as a share of capital: under 15% low, under 30% medium, else high. */
export function riskLevel(drawdownPct: number | null | undefined): RiskLevel | null {
  if (drawdownPct == null) return null;
  const depth = Math.abs(drawdownPct);
  if (depth < 15) return { label: "Low risk", tone: "good" };
  if (depth < 30) return { label: "Medium risk", tone: "warn" };
  return { label: "High risk", tone: "bad" };
}

export const MONTH_NAMES = MONTHS;

/** "2026-03" -> "Mar 2026"; "2026-03-02" -> "2 Mar 2026". */
export function monthLabel(value: string | null | undefined): string {
  if (!value) return "—";
  const [year, month, day] = value.split("-");
  const name = MONTHS[Number(month) - 1] || month;
  return day ? `${Number(day)} ${name} ${year}` : `${name} ${year}`;
}

/** Signed percent with a real minus sign: +16.0%, −47.7%. */
export function signedPercent(value: number | null | undefined, digits = 1): string {
  if (value == null) return "—";
  return `${value > 0 ? "+" : value < 0 ? "−" : ""}${Math.abs(value).toFixed(digits)}%`;
}

/** Rupees without paise: ₹2,38,618. */
export const rupees = (value: number | null | undefined) =>
  value == null ? "—" : `₹${Math.round(Math.abs(value)).toLocaleString("en-IN")}`;

export const signedRupees = (value: number | null | undefined) =>
  value == null ? "—" : `${value > 0 ? "+" : value < 0 ? "−" : ""}${rupees(value)}`;
