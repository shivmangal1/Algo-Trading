/** One stock that passed every condition of the F&O momentum scan (backend/indicator/fno_screener.py). */
export interface ScanMatch {
  symbol: string;
  name: string;
  close: number;
  change_pct: number;
  volume: number;
  sma50: number;
  ema50?: number | null;
  sma200: number;
  turnover50: number;
  turnover100: number;
  atr1: number;
  atr20: number;
  atr100: number;
  range_position: number;
  rs: number | null;
  rs51?: number | null;
  rs21?: number | null;
  zone?: Zone | null;
}

export interface ScanResult {
  session: string | null;
  universe: number;
  conditions: string[];
  rsPeriod: number;
  matches: ScanMatch[];
  scannedAt?: string;
}

export interface ScannerStatus {
  running: boolean;
  done: number;
  total: number;
  error: string | null;
  startedAt: string | null;
  result: ScanResult | null;
}

export type Zone = "Super Bullish" | "Bullish" | "Mild Bullish";
export type ScanSortKey = "symbol" | "name" | "close" | "change_pct" | "volume" | "turnover50" | "rs" | "rs51" | "rs21" | "zone";

/** Strongest zone first when sorting largest-first. */
export const ZONE_RANK: Record<Zone, number> = { "Super Bullish": 3, Bullish: 2, "Mild Bullish": 1 };

function sortValue(row: ScanMatch, key: ScanSortKey): string | number | null | undefined {
  if (key === "zone") return row.zone ? ZONE_RANK[row.zone] : null;
  return row[key];
}
export interface ScanSort { key: ScanSortKey; direction: "asc" | "desc" }

/** The default order matches Chartink's result list: biggest % change first. */
export const DEFAULT_SORT: ScanSort = { key: "change_pct", direction: "desc" };

/** Filter by symbol or company name, then sort. Missing values (no RS yet) always go last. */
export function visibleMatches(matches: ScanMatch[], query: string, sort: ScanSort): ScanMatch[] {
  const needle = query.trim().toUpperCase();
  const rows = needle
    ? matches.filter(row => row.symbol.toUpperCase().includes(needle) || (row.name || "").toUpperCase().includes(needle))
    : [...matches];
  const sign = sort.direction === "asc" ? 1 : -1;
  return rows.sort((a, b) => {
    const left = sortValue(a, sort.key);
    const right = sortValue(b, sort.key);
    if (left == null || right == null) return left == null ? (right == null ? 0 : 1) : -1;
    if (typeof left === "string" || typeof right === "string") return sign * String(left).localeCompare(String(right));
    return sign * (left - right);
  });
}

/** Text columns start A to Z; number columns start with the largest. */
export function nextSort(current: ScanSort, key: ScanSortKey): ScanSort {
  if (current.key === key) return { key, direction: current.direction === "asc" ? "desc" : "asc" };
  return { key, direction: key === "symbol" || key === "name" ? "asc" : "desc" };
}

/** Whole number with Indian digit grouping, as Chartink shows volume: 1,23,45,678. */
export function indianInteger(value: number | null | undefined): string {
  return value == null || !Number.isFinite(value) ? "—" : Math.round(value).toLocaleString("en-IN");
}

/** Rupees in crore, one decimal: 2,000,000,000 -> "200.0". */
export function crore(value: number | null | undefined): string {
  return value == null || !Number.isFinite(value) ? "—" : (value / 1e7).toLocaleString("en-IN", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
}

export function signedPercent(value: number | null | undefined, digits = 2): string {
  if (value == null || !Number.isFinite(value)) return "—";
  return `${value > 0 ? "+" : ""}${value.toFixed(digits)}%`;
}

export function scanProgress(status: Pick<ScannerStatus, "done" | "total">): number {
  return status.total > 0 ? Math.min(100, Math.round((status.done / status.total) * 100)) : 0;
}
