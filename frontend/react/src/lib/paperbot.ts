// Paper-trading bots: data shapes and plain-language helpers for the Paper bots page.
import { marketSession } from "./format";

export type BotId = "trishul" | "future-rollover";

export interface Leg { role: string; symbol: string; kind: string; strike: number | null; expiry: string; side: number; qty: number; entry: number; opened: string; last: number }
export interface Cycle { cycle_id: string; start: string; expiry: string; direction: string; spot: number; ema: number; future_entry: number; sold_premium: number; stop: number; stop_hit: string; notes: string[] }
export interface Week {
  key: string; start: string; sell_expiry: string; buy_expiry: string; sold_ce: number; sold_pe: number; bought_ce: number; bought_pe: number;
  credit: number; be_low: number; be_high: number; low_trigger: number; high_trigger: number; adjusted_put: boolean; adjusted_call: boolean; events: string[];
}
export interface Pair { near_symbol: string; near_expiry: string; far_symbol: string; far_expiry: string; stopped: string[] }
export interface BotState {
  capital: number; realized: number; costs: number; legs: Leg[]; started: string; saved_at?: string;
  cycle?: Cycle | null; week?: Week | null; pair?: Pair | null; last_roll_month?: string | null;
}
export interface Live { time: string; spot: number; unrealized: number; equity: number; near_future?: number; far_future?: number }
export interface Schedule { supported: boolean; enabled: boolean; status?: string; next_run?: string; last_run?: string; last_result?: string }
export type Row = Record<string, string>;
export interface BotData { state: BotState | null; live: Live | null; daily: Row[]; trades: Row[]; log: string[]; schedule?: Schedule }

export const LOT_SIZE = 65;

export const BOTS: Record<BotId, { name: string; short: string; style: string; capital: number; folder: string; steps: string[] }> = {
  trishul: {
    name: "Trishul (NIFTY)", short: "Trishul", style: "Monthly swing · trend following", capital: 300000, folder: "trishul_nifty",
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
    name: "Future Rollover (NIFTY)", short: "Future Rollover", style: "Weekly income · monthly futures calendar", capital: 500000, folder: "future_rollover",
    steps: [
      "Futures calendar: buys 1 lot of this month's NIFTY future and sells 1 lot of next month's. Rolled on expiry day at 3:00 pm.",
      "Every Monday at 9:30 it sells 2 lots of next week's call and put (priced ₹180–200) and buys 1 lot of the week after (₹150–160).",
      "Breakevens: sold put minus the credit, sold call plus the credit. If NIFTY reaches one, the matching future is closed to limit the loss.",
      "A closed future is opened again when the market comes back 30 points.",
      "When a sold option falls to ₹100, it buys one more option at ₹90–99 on that side to lock in the gain.",
      "Last week's options are closed every Monday and the new week is opened.",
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
    else if (has(/^ROLLOVER$/)) { title = "Monthly rollover: old position closed, new one opened"; tone = "accent"; }
    else if (has(/^WEEKLY_ROLL$/)) { title = "Weekly roll: last week's options closed, new week opened"; tone = "accent"; }
    else if (has(/^MONTHLY_ROLL$/)) { title = "Futures rolled to the next month"; tone = "accent"; }
    else if (has(/^ADJUST_/)) { title = "₹100 adjustment: extra option bought to lock in gains"; tone = "good"; }
    else if (has(/^HEDGE40_|^STRADDLE_/)) { title = "Stop follow-up: straddle sold with 40% hedges"; tone = "warn"; }
    else if (rows.length === 1 && has(/^(LONG_NEAR|SHORT_FAR)$/)) { title = "Future re-entered after the market came back"; tone = "good"; }
    const pnl = rows.reduce((sum, row) => sum + Number(row.realized_pnl || 0), 0);
    return { key: `${rows[0].time}-${index}`, at: parseIst(rows[0].time), title, tone, rows, pnl };
  }).reverse();
}
