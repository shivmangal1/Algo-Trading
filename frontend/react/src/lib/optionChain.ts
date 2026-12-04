import type { ChainLeg, OptionChainData } from "./types";

export type ChainSide = "call" | "put";
type Row = OptionChainData["rows"][number];

/** A call is in the money below spot, a put above it. */
export const isItm = (strike: number, spot: number, side: ChainSide) => (side === "call" ? strike < spot : strike > spot);

/** Index of the first row above spot: the spot marker is drawn just before it. */
export function spotMarkerIndex(rows: Row[], spot: number): number {
  const index = rows.findIndex(row => row.strike > spot);
  return index === -1 ? rows.length : index;
}

/** Largest open interest on one side, used to scale the OI bars. */
export const maxOi = (rows: Row[], side: ChainSide) => Math.max(0, ...rows.map(row => Number(row[side].oi || 0)));

/** Put-call ratio of open interest over the visible strikes, or null without call OI. */
export function putCallRatio(rows: Row[]): number | null {
  const calls = rows.reduce((sum, row) => sum + Number(row.call.oi || 0), 0);
  const puts = rows.reduce((sum, row) => sum + Number(row.put.oi || 0), 0);
  return calls > 0 ? puts / calls : null;
}

/** Synthetic future from put-call parity at the ATM strike: strike + call − put. */
export function syntheticFuture(rows: Row[]): number | null {
  const atm = rows.find(row => row.atm);
  if (!atm || atm.call.ltp == null || atm.put.ltp == null) return null;
  return atm.strike + Number(atm.call.ltp) - Number(atm.put.ltp);
}

/** Average of the ATM call and put IV (in percent), or whichever one is known. */
export function atmIv(rows: Row[]): number | null {
  const atm = rows.find(row => row.atm);
  const values = [atm?.call.iv, atm?.put.iv].filter((value): value is number => value != null && Number.isFinite(value));
  return values.length ? values.reduce((sum, value) => sum + value, 0) / values.length : null;
}

const fixed = (digits: number) => (value: number | null | undefined) =>
  value == null || !Number.isFinite(Number(value)) ? "—" : Number(value).toLocaleString("en-IN", { minimumFractionDigits: digits, maximumFractionDigits: digits });

export const formatGreek: Record<"delta" | "gamma" | "theta" | "vega" | "iv", (value: number | null | undefined) => string> = {
  delta: fixed(2), gamma: fixed(4), theta: fixed(1), vega: fixed(1), iv: fixed(1),
};

/** Open interest in lakh, as broker screens show it. */
export const oiLakh = (value: number | null | undefined) => (value == null ? "—" : fixed(1)(Number(value) / 100000));

/** Compact volume: 12.3L, 4.5K. */
export function compactVolume(value: number | null | undefined): string {
  if (value == null) return "—";
  const number = Number(value);
  if (number >= 1e7) return `${(number / 1e7).toFixed(1)}Cr`;
  if (number >= 1e5) return `${(number / 1e5).toFixed(1)}L`;
  if (number >= 1e3) return `${(number / 1e3).toFixed(1)}K`;
  return String(Math.round(number));
}

export const legChange = (leg: ChainLeg) => leg.change?.percent ?? null;

export interface Underlying { symbol: string; exchange: string; label: string; kind: "index" | "stock" }

const compact = (text: string) => text.toUpperCase().replace(/[^A-Z0-9&]/g, "");

/**
 * Rank underlyings for the search box: exact symbol, then symbol prefix, then a match anywhere in
 * the symbol or label. Indices win ties. An empty query lists the indices.
 */
export function searchUnderlyings(list: Underlying[], query: string, limit = 12): Underlying[] {
  const needle = compact(query);
  if (!needle) return list.filter(item => item.kind === "index").slice(0, limit);
  const scored: [number, Underlying][] = [];
  for (const item of list) {
    const symbol = compact(item.symbol);
    const label = compact(item.label);
    const score = symbol === needle ? 0 : symbol.startsWith(needle) ? 1 : label.startsWith(needle) ? 2
      : symbol.includes(needle) ? 3 : label.includes(needle) ? 4 : -1;
    if (score >= 0) scored.push([score * 2 + (item.kind === "index" ? 0 : 1), item]);
  }
  return scored.sort((a, b) => a[0] - b[0] || a[1].symbol.localeCompare(b[1].symbol)).slice(0, limit).map(([, item]) => item);
}
