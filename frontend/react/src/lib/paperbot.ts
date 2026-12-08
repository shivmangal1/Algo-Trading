// Paper-trading bots: data shapes and plain-language helpers for the Paper bots page.
import { marketSession } from "./format";

export type BotId = "trishul" | "future-rollover" | "alpha-green";

export interface Leg {
  role: string; symbol: string; kind: string; strike: number | null; expiry: string; side: number; qty: number; entry: number; opened: string; last: number;
  ema50?: number; exit_level?: number; entry_note?: string;    // equity positions (ALPHA green)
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
}
export interface Live { time: string; spot: number; unrealized: number; equity: number; near_future?: number; far_future?: number; cash?: number; positions?: number }
export interface Schedule { supported: boolean; enabled: boolean; status?: string; next_run?: string; last_run?: string; last_result?: string }
export type Row = Record<string, string>;
/** ALPHA green's last 3:20 pm decision. */
export interface Signals {
  date: string; time: string; checked: number; sold: string[]; bought: string[];
  waiting: { symbol: string; rs65: number; rsi: number; close: number }[];
  near: { symbol: string; red: string[]; rsi: number; rs65: number }[];
}
export interface BotData { state: BotState | null; live: Live | null; daily: Row[]; trades: Row[]; log: string[]; schedule?: Schedule; signals?: Signals | null }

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

export const BOTS: Record<BotId, BotProfile> = {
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
};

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
  if (schedule?.supported && !schedule.enabled) {
    return { tone: "bad", label: "Auto-start off", detail: "The 9:00 weekday task is missing or disabled, so the bot will not run." };
  }
  const session = marketSession(now);
  if (session.open) {
    if (minutes(live) <= 3) return { tone: "good", label: "Live", detail: `Watching the market · prices updated ${ago(live, now)}`, pulse: true };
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
    if (has(/^STOP/)) { title = "Stop-loss hit"; tone = "bad"; }
    else if (has(/^SOLD_STOP_/)) { title = "Sold option stop-loss (+35%): 2 lots bought back"; tone = "bad"; }
    else if (has(/^SOLD_TARGET_/)) { title = "Sold option target (−45%): 2 lots bought back"; tone = "good"; }
    else if (has(/^ROLLOVER$/)) { title = "Monthly rollover: old position closed, new one opened"; tone = "accent"; }
    else if (has(/^WEEKLY_ROLL$/)) { title = "Weekly roll: last week's options closed, new week opened"; tone = "accent"; }
    else if (has(/^MONTHLY_ROLL$/)) { title = "Futures rolled to the next month"; tone = "accent"; }
    else if (has(/^HEDGE40_|^STRADDLE_/)) { title = "Stop follow-up: straddle sold with 40% hedges"; tone = "warn"; }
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
