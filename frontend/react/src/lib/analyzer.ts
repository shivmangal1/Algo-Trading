/**
 * Position analyzer maths: payoff at expiry and on any date before it, max profit/loss, breakevens,
 * probability of profit and Greeks for one underlying's futures and options.
 *
 * Options are priced with Black-Scholes. The cost of carry comes from a future on the same underlying when
 * one is held (its price over the spot), otherwise a 6.5% rate, the same as the Option chain page.
 * Each option's IV is backed out of its live price, so "today" on the chart matches the live P&L.
 */
import type { BookRow } from "./types";

export type LegKind = "FUT" | "CE" | "PE";

export interface AnalyzerInstrument { type: LegKind; strike: number | null; expiry: string | null; lotSize: number; ltp: number | null }

export interface AnalyzerData {
  underlying: string;
  exchange: string;
  spot: number;
  spotChange?: { points: number; percent: number } | null;
  asOf?: string;
  instruments: Record<string, AnalyzerInstrument>;
  oiExpiry?: string | null;
  oi: { strike: number; callOi: number | null; putOi: number | null }[];
}

export interface Leg {
  key: string;
  symbol: string;
  kind: LegKind;
  strike: number;
  /** Expiry as epoch ms, 3:30 PM IST. */
  expiry: number;
  lotSize: number;
  /** Signed units: + bought, − sold, 0 closed today. */
  quantity: number;
  average: number;
  ltp: number;
  /** Profit already booked on this contract (the part of today's P&L that no price move can change). */
  booked: number;
  /** P&L as the broker reports it now. */
  pnl: number;
  /** Implied volatility (0.14 = 14%), options only. */
  iv: number;
}

export const RATE = 0.065;
export const YEAR_MS = 365 * 24 * 3600 * 1000;
export const DAY_MS = 24 * 3600 * 1000;
const DEFAULT_IV = 0.15;

// ---------------------------------------------------------------- Black-Scholes

/** Standard normal CDF (Abramowitz & Stegun 7.1.26 erf, error < 1e-7). */
export function normCdf(x: number): number {
  const z = Math.abs(x) / Math.SQRT2;
  const t = 1 / (1 + 0.3275911 * z);
  const erf = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-z * z);
  return x >= 0 ? (1 + erf) / 2 : (1 - erf) / 2;
}

export const intrinsic = (spot: number, strike: number, kind: "CE" | "PE") => Math.max(kind === "CE" ? spot - strike : strike - spot, 0);

export function optionPrice(spot: number, strike: number, years: number, vol: number, kind: "CE" | "PE", rate = RATE): number {
  if (years <= 0 || vol <= 0 || spot <= 0) return intrinsic(spot, strike, kind);
  const root = Math.sqrt(years);
  const d1 = (Math.log(spot / strike) + (rate + vol * vol / 2) * years) / (vol * root);
  const d2 = d1 - vol * root;
  const discount = Math.exp(-rate * years);
  return kind === "CE"
    ? spot * normCdf(d1) - strike * discount * normCdf(d2)
    : strike * discount * normCdf(-d2) - spot * normCdf(-d1);
}

/** The volatility that prices the option at `premium`, or null when the price is below its no-arbitrage floor. */
export function impliedVol(premium: number, spot: number, strike: number, years: number, kind: "CE" | "PE", rate = RATE): number | null {
  if (!(premium > 0) || years <= 0) return null;
  const floor = optionPrice(spot, strike, years, 1e-6, kind, rate);
  if (premium <= floor + 1e-9) return null;
  let low = 0.001, high = 5;
  if (optionPrice(spot, strike, years, high, kind, rate) < premium) return null;
  for (let step = 0; step < 80; step += 1) {
    const mid = (low + high) / 2;
    if (optionPrice(spot, strike, years, mid, kind, rate) > premium) high = mid; else low = mid;
  }
  return (low + high) / 2;
}

// ---------------------------------------------------------------- legs

export const expiryMs = (day: string) => Date.parse(`${day}T15:30:00+05:30`);

/** Turn one underlying's book rows into priced legs. Rows whose contract the server didn't recognise are skipped. */
export function buildLegs(rows: BookRow[], data: AnalyzerData, now: number): { legs: Leg[]; carry: number } {
  const spot = data.spot;
  const raw = rows.flatMap(row => {
    const symbol = String(row.tradingsymbol || "").toUpperCase();
    const info = data.instruments[symbol];
    if (!info || !info.expiry) return [];
    const quantity = Number(row.quantity || 0);
    const average = Number(row.average_price || 0);
    const bookLtp = Number(row.last_price || 0);
    const pnl = Number(row.pnl || 0);
    const ltp = info.ltp && info.ltp > 0 ? info.ltp : bookLtp;
    return [{
      key: `${row.source || ""}|${row.broker_id || ""}|${symbol}|${row.product || ""}|${row.trade_id || ""}`,
      symbol, kind: info.type, strike: Number(info.strike || 0), expiry: expiryMs(info.expiry), lotSize: info.lotSize || 1,
      quantity, average, ltp, pnl,
      booked: quantity === 0 ? pnl : pnl - (bookLtp - average) * quantity,
      iv: 0,
    } satisfies Leg];
  });
  // Carry from the nearest future held: F = S·e^(carry·T).
  const future = raw.filter(leg => leg.kind === "FUT" && leg.ltp > 0 && leg.expiry > now).sort((a, b) => a.expiry - b.expiry)[0];
  const futureYears = future ? (future.expiry - now) / YEAR_MS : 0;
  const carry = future && futureYears > 2 / 365 ? Math.min(Math.max(Math.log(future.ltp / spot) / futureYears, -0.2), 0.3) : RATE;
  const ivs: number[] = [];
  for (const leg of raw) {
    if (leg.kind === "FUT") continue;
    const iv = impliedVol(leg.ltp, spot, leg.strike, (leg.expiry - now) / YEAR_MS, leg.kind, carry);
    if (iv) { leg.iv = iv; ivs.push(iv); }
  }
  const fallback = ivs.length ? ivs.reduce((sum, value) => sum + value, 0) / ivs.length : DEFAULT_IV;
  raw.forEach(leg => { if (leg.kind !== "FUT" && !leg.iv) leg.iv = fallback; });
  return { legs: raw, carry };
}

export interface PricingOptions { carry: number; booked: boolean; ivShift?: number }

/** Value of one contract when the underlying is at `spot` at time `at`. */
export function legValue(leg: Leg, spot: number, at: number, carry: number, ivShift = 0): number {
  const years = (leg.expiry - at) / YEAR_MS;
  if (leg.kind === "FUT") return years > 0 ? spot * Math.exp(carry * years) : spot;
  return optionPrice(spot, leg.strike, years, Math.max(leg.iv + ivShift, 0.001), leg.kind, carry);
}

/** Total P&L of the legs when the underlying is at `spot` at time `at`. */
export function pnlAt(legs: Leg[], spot: number, at: number, options: PricingOptions): number {
  let total = 0;
  for (const leg of legs) {
    if (options.booked) total += leg.booked;
    if (leg.quantity !== 0) total += (legValue(leg, spot, at, options.carry, options.ivShift) - leg.average) * leg.quantity;
  }
  return total;
}

// ---------------------------------------------------------------- analysis

export interface Greeks { delta: number; gamma: number; theta: number; vega: number }

export interface Analysis {
  /** The nearest expiry among open legs: the "at expiry" curve is drawn there. */
  expiryAt: number;
  currentPnl: number;
  /** null = unlimited. */
  maxProfit: number | null;
  maxLoss: number | null;
  breakevens: number[];
  /** Chance the position makes money at expiry, 0..1. */
  pop: number | null;
  /** Volatility used for the probability and the 1SD/2SD lines (the option nearest the money). */
  sigma: number;
  greeks: Greeks;
  timeValue: number;
  intrinsicValue: number;
}

/** Price after n standard deviations of move by `at`. */
export const sdPrice = (spot: number, sigma: number, years: number, n: number) => spot * Math.exp(n * sigma * Math.sqrt(Math.max(years, 0)));

export function analyze(legs: Leg[], spot: number, now: number, options: PricingOptions): Analysis {
  const open = legs.filter(leg => leg.quantity !== 0);
  const expiryAt = open.length ? Math.min(...open.map(leg => leg.expiry)) : now;
  const at = Math.max(expiryAt, now);
  const pnl = (price: number, time = at) => pnlAt(legs, price, time, options);

  // Max profit / loss at expiry: scan 0 .. 3×spot plus every strike; a slope at the right end means unlimited.
  const prices = new Set<number>([0, spot * 3]);
  for (let step = 0; step <= 1500; step += 1) prices.add((spot * 3 * step) / 1500);
  open.forEach(leg => { if (leg.kind !== "FUT") prices.add(leg.strike); });
  const values = [...prices].map(price => pnl(price));
  const slope = (pnl(spot * 3) - pnl(spot * 2.9)) / (spot * 0.1);
  const flat = 1e-6 * Math.max(1, ...open.map(leg => Math.abs(leg.quantity)));
  const maxProfit = slope > flat ? null : Math.max(...values);
  const maxLoss = slope < -flat ? null : Math.min(...values);

  // Breakevens: sign changes on a fine grid from 30% to 200% of spot.
  const breakevens: number[] = [];
  const lo = spot * 0.3, hi = spot * 2, n = 3000;
  let prevPrice = lo, prevValue = pnl(lo);
  for (let step = 1; step <= n; step += 1) {
    const price = lo + ((hi - lo) * step) / n;
    const value = pnl(price);
    if ((prevValue < 0 && value >= 0) || (prevValue > 0 && value <= 0)) {
      breakevens.push(prevPrice + ((price - prevPrice) * -prevValue) / (value - prevValue));
    }
    prevPrice = price; prevValue = value;
  }

  // Volatility of the option nearest the money (or an average) for POP and the SD lines.
  const options_ = open.filter(leg => leg.kind !== "FUT");
  const nearest = [...options_].sort((a, b) => Math.abs(a.strike - spot) - Math.abs(b.strike - spot))[0];
  const sigma = nearest?.iv || DEFAULT_IV;

  // POP: lognormal price at expiry with the carry as drift.
  const years = (at - now) / YEAR_MS;
  let pop: number | null = null;
  if (open.length && years > 0) {
    const sd = sigma * Math.sqrt(years);
    const mean = Math.log(spot) + (options.carry - sigma * sigma / 2) * years;
    const cdf = (price: number) => (price <= 0 ? 0 : normCdf((Math.log(price) - mean) / sd));
    const top = spot * Math.exp(6 * sd), bottom = spot * Math.exp(-6 * sd);
    const steps = 2000;
    let probability = 0;
    for (let step = 0; step < steps; step += 1) {
      const a = bottom + ((top - bottom) * step) / steps, b = bottom + ((top - bottom) * (step + 1)) / steps;
      if (pnl((a + b) / 2) > 0) probability += cdf(b) - cdf(a);
    }
    if (pnl(bottom) > 0) probability += cdf(bottom);
    if (pnl(top) > 0) probability += 1 - cdf(top);
    pop = Math.min(Math.max(probability, 0), 1);
  }

  // Greeks in rupees, by bumping the price, the clock and the IV.
  const h = spot * 0.001;
  const base = { carry: options.carry, booked: false };
  const value = (price: number, time = now, ivShift = 0) => pnlAt(legs, price, time, { ...base, ivShift });
  const greeks: Greeks = {
    delta: (value(spot + h) - value(spot - h)) / (2 * h),
    gamma: (value(spot + h) - 2 * value(spot) + value(spot - h)) / (h * h),
    theta: open.length ? value(spot, Math.min(now + DAY_MS, at)) - value(spot) : 0,
    vega: value(spot, now, 0.01) - value(spot),
  };

  let timeValue = 0, intrinsicValue = 0;
  options_.forEach(leg => {
    const inside = intrinsic(spot, leg.strike, leg.kind as "CE" | "PE");
    intrinsicValue += inside * leg.quantity;
    timeValue += (leg.ltp - inside) * leg.quantity;
  });

  return {
    expiryAt, currentPnl: pnl(spot, now), maxProfit, maxLoss, breakevens, pop, sigma, greeks, timeValue, intrinsicValue,
  };
}

// ---------------------------------------------------------------- labels

const MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"];

/** "1 x 29 DEC 25000 CE", like a broker's position list. */
export function legLabel(leg: Leg): string {
  const day = new Date(leg.expiry + 5.5 * 3600 * 1000);
  const date = `${String(day.getUTCDate()).padStart(2, "0")} ${MONTHS[day.getUTCMonth()]}`;
  const lots = Math.abs(leg.quantity) / leg.lotSize;
  const size = leg.quantity === 0 ? "Closed" : `${Number.isInteger(lots) ? lots : lots.toFixed(2)} x`;
  return `${size} ${date} ${leg.kind === "FUT" ? "FUT" : `${leg.strike.toLocaleString("en-IN", { maximumFractionDigits: 2 })} ${leg.kind}`}`;
}

/** ₹ amounts the Indian way, short: 1.2K, 3.4L, 1.1Cr. */
export function compactInr(value: number): string {
  const sign = value < 0 ? "-" : "";
  const abs = Math.abs(value);
  const trim = (number: number) => number.toFixed(number >= 10 ? 0 : 1).replace(/\.0$/, "");
  if (abs >= 1e7) return `${sign}${trim(abs / 1e7)}Cr`;
  if (abs >= 1e5) return `${sign}${trim(abs / 1e5)}L`;
  if (abs >= 1e3) return `${sign}${trim(abs / 1e3)}K`;
  return `${sign}${Math.round(abs)}`;
}

/** "29 Dec, 3:30 PM" in IST. */
export function istDateTime(ms: number): string {
  return new Date(ms).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short", weekday: "short", hour: "numeric", minute: "2-digit" });
}

/** A step between payoff-table prices that suits the underlying's price. */
export function niceStep(spot: number): number {
  const raw = spot / 100;
  const power = 10 ** Math.floor(Math.log10(raw));
  return [1, 2, 2.5, 5, 10].map(value => value * power).find(value => value >= raw) || raw;
}
