/** The momentum scan on stocks with futures or every NSE cash stock, and the ALPHA green strategy's signals. */
export type ScanSegment = "fno" | "cash" | "alpha";

export const SEGMENT_INFO: Record<ScanSegment, { tab: string; universe: string; subtitle: string; duration: string }> = {
  alpha: {
    tab: "Alpha", universe: "F&O and Cash scanner stocks", duration: "1 to 2 minutes",
    subtitle: "The ALPHA green strategy today: stocks it buys, sells or holds (F&O stocks and your Cash scanner list).",
  },
  fno: {
    tab: "F&O", universe: "F&O stocks", duration: "about a minute",
    subtitle: "F&O stocks in an uptrend that closed strong today, on daily candles.",
  },
  cash: {
    tab: "Cash", universe: "NSE cash stocks", duration: "5 to 8 minutes",
    subtitle: "Every NSE stock and ETF (cash segment) in an uptrend that closed strong today, on daily candles.",
  },
};

/** Your saved TradingView chart layout (https://in.tradingview.com/chart/<layout>/). */
export const TRADINGVIEW_LAYOUT = "lhZg6SHb";

/** TradingView's NSE ticker: "&" and "-" are written "_" (J&KBANK -> J_KBANK, BAJAJ-AUTO -> BAJAJ_AUTO). */
export function tradingViewSymbol(symbol: string): string {
  return `NSE:${symbol.toUpperCase().replace(/[&-]/g, "_")}`;
}

/** Open the stock in your TradingView layout: same indicators and drawings, this symbol. Without an interval the layout's own is used. */
export function tradingViewUrl(symbol: string, interval?: "15" | "D" | "W"): string {
  return `https://in.tradingview.com/chart/${TRADINGVIEW_LAYOUT}/?symbol=${encodeURIComponent(tradingViewSymbol(symbol))}${interval ? `&interval=${interval}` : ""}`;
}

/** One stock that passed every condition of the momentum scan (backend/indicator/fno_screener.py). */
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
  /** The stock also has futures and options (always true on the F&O scan). */
  fno?: boolean;
  // ALPHA tab only (backend/strategies/alpha/scanner.py)
  signal?: AlphaSignal;
  since?: string;              // the strategy's buy date of the current/last trade
  entry?: number;
  trade_pct?: number;          // return since that buy
  exit_level?: number | null;  // EMA 50 − 1%
  exit_gap_pct?: number | null;
  rsi?: number | null;
  rs65?: number | null;
  red?: string[];
  held_by_bot?: boolean;
}

export type AlphaSignal = "BUY" | "SELL" | "HOLD";
export const SIGNAL_RANK: Record<AlphaSignal, number> = { BUY: 3, SELL: 2, HOLD: 1 };

/** The ALPHA tab's rows as CSV. */
export function alphaCsv(rows: ScanMatch[]): string {
  const header = ["Symbol", "Name", "Signal", "Close", "% Change", "Bought on", "Buy price", "Trade %", "Exit level", "% above exit", "RSI", "RS-65 %", "F&O"];
  const quote = (text: string) => /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
  const lines = rows.map(row => [
    row.symbol, row.name || "", row.signal || "", row.close.toFixed(2), row.change_pct.toFixed(2), row.since || "", row.entry ?? "",
    row.trade_pct ?? "", row.exit_level ?? "", row.exit_gap_pct ?? "", row.rsi ?? "", row.rs65 ?? "", row.fno ? "Yes" : "No",
  ].map(value => quote(String(value))).join(","));
  return [header.join(","), ...lines].join("\n");
}

export interface ScanResult {
  segment?: ScanSegment;
  session: string | null;
  universe: number;
  /** Stocks whose daily history was checked (the rest failed on today's price already). */
  checked?: number;
  conditions: string[];
  rsPeriod: number;
  matches: ScanMatch[];
  scannedAt?: string;
  counts?: Partial<Record<AlphaSignal, number>>;
}

export interface SegmentSummary { running: boolean; matches?: number; scannedAt?: string | null; session?: string | null }

export interface ScannerStatus {
  segment?: ScanSegment;
  running: boolean;
  stopping?: boolean;
  /** "prices": checking today's quotes of the whole universe; "history": daily candles stock by stock. */
  phase?: "prices" | "history" | null;
  done: number;
  total: number;
  error: string | null;
  startedAt: string | null;
  result: ScanResult | null;
  segments?: Partial<Record<ScanSegment, SegmentSummary>>;
}

/** Seconds left in the history phase, from the pace so far (null until there is a pace). */
export function secondsLeft(status: Pick<ScannerStatus, "phase" | "done" | "total" | "startedAt">, now = Date.now()): number | null {
  if (status.phase !== "history" || !status.startedAt || status.done < 5 || status.total <= status.done) return null;
  const elapsed = (now - new Date(status.startedAt).getTime()) / 1000;
  return elapsed > 0 ? Math.round((elapsed / status.done) * (status.total - status.done)) : null;
}

export function durationText(seconds: number): string {
  if (seconds < 60) return "less than a minute";
  const minutes = Math.round(seconds / 60);
  return `about ${minutes} min`;
}

/** The visible rows as CSV, for a spreadsheet. */
export function matchesCsv(rows: ScanMatch[], rsPeriod: number): string {
  const header = ["Symbol", "Name", "Close", "% Change", "Volume", "Avg turnover (Cr)", "RS-21 %", "RS-51 %", `RS-${rsPeriod} %`, "Zone", "F&O"];
  const pct = (value: number | null | undefined) => value == null ? "" : (value * 100).toFixed(2);
  const quote = (text: string) => /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
  const lines = rows.map(row => [
    row.symbol, row.name || "", row.close.toFixed(2), row.change_pct.toFixed(2), Math.round(row.volume).toString(),
    (row.turnover50 / 1e7).toFixed(1), pct(row.rs21), pct(row.rs51), pct(row.rs), row.zone || "", row.fno === false ? "No" : "Yes",
  ].map(value => quote(String(value))).join(","));
  return [header.join(","), ...lines].join("\n");
}

export type Zone = "Super Bullish" | "Bullish" | "Mild Bullish";
export type ScanSortKey = "symbol" | "name" | "close" | "change_pct" | "volume" | "turnover50" | "rs" | "rs51" | "rs21" | "zone"
  | "signal" | "since" | "trade_pct" | "exit_gap_pct" | "rsi" | "rs65";

/** Strongest zone first when sorting largest-first. */
export const ZONE_RANK: Record<Zone, number> = { "Super Bullish": 3, Bullish: 2, "Mild Bullish": 1 };

function sortValue(row: ScanMatch, key: ScanSortKey): string | number | null | undefined {
  if (key === "zone") return row.zone ? ZONE_RANK[row.zone] : null;
  if (key === "signal") return row.signal ? SIGNAL_RANK[row.signal] * 1e6 + (row.rs65 ?? 0) : null;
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
  return { key, direction: key === "symbol" || key === "name" || key === "exit_gap_pct" ? "asc" : "desc" };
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

export function scanProgress(status: Pick<ScannerStatus, "done" | "total"> & { phase?: ScannerStatus["phase"] }): number {
  if (status.phase === "prices") return 2;
  return status.total > 0 ? Math.min(100, Math.round((status.done / status.total) * 100)) : 0;
}
