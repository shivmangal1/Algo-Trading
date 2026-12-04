import { money } from "./format";
import type { CatalogItem, Mode } from "./types";

// Manual order ticket logic, ported from the original dashboard and kept free of
// UI code so it can be unit tested. Each saved "selection" is one order to place.

export type Side = "BUY" | "SELL";
export type Category = "INDEX" | "EQ" | "FUT" | "OPTIONS";
export type OrderType = "MARKET" | "LIMIT";

export const EXCHANGES = ["NSE", "BSE", "NFO", "BFO"] as const;
export const isDerivativeExchange = (exchange: string) => exchange === "NFO" || exchange === "BFO";

/** The ticket fields a new selection inherits. */
export interface Draft {
  mode: Mode;
  brokerId: number;
  brokerName: string;
  category: Category;
  quantity: number;
  product: string;
  orderType: OrderType;
  price: number;
}

export interface Selection {
  symbol: string;
  action: Side;
  exchange: string;
  optionType?: string;
  strike?: string;
  expiry?: string;
  lotSize?: number;
  quantity: number;
  product: string;
  order_type: OrderType;
  price: number;
  mode: Mode;
  brokerId: number;
  brokerName: string;
  stoploss_enabled: boolean;
  stoploss_price: number;
  stoploss_limit_price: number;
  requestId?: string;
}

export interface SelectionInput {
  symbol: string;
  action: Side;
  exchange: string;
  optionType?: string;
  strike?: string | number;
  expiry?: string;
  lotSize?: number;
  quantity?: number;
  product?: string;
  stoploss_enabled?: boolean;
  stoploss_price?: number;
  stoploss_limit_price?: number;
}

/** Add an order unless an identical one (same contract, side, mode and broker) is already saved. */
export function saveSelection(list: Selection[], input: SelectionInput, draft: Draft): { list: Selection[]; selection: Selection } {
  const existing = list.find(item => item.symbol === input.symbol && item.action === input.action
    && item.exchange === input.exchange && item.mode === draft.mode && item.brokerId === draft.brokerId);
  if (existing) return { list, selection: existing };
  const type = ["CE", "PE"].includes(input.optionType || "") ? "OPTIONS" : input.optionType || draft.category;
  const selection: Selection = {
    symbol: input.symbol,
    action: input.action,
    exchange: input.exchange,
    optionType: input.optionType,
    strike: input.strike == null || input.strike === "" ? "" : String(input.strike),
    expiry: input.expiry,
    lotSize: input.lotSize,
    quantity: input.quantity ?? draft.quantity,
    product: input.product ?? draft.product,
    order_type: draft.orderType,
    price: draft.orderType === "LIMIT" ? draft.price : 0,
    mode: draft.mode,
    brokerId: draft.brokerId,
    brokerName: draft.brokerName,
    stoploss_enabled: input.stoploss_enabled ?? type === "FUT",
    stoploss_price: input.stoploss_price ?? 0,
    stoploss_limit_price: input.stoploss_limit_price ?? 0,
  };
  return { list: [...list, selection], selection };
}

/** Change one field of one saved order. Any edit invalidates its idempotency key. */
export function updateSelection(list: Selection[], index: number, patch: Partial<Selection>): Selection[] {
  return list.map((item, position) => {
    if (position !== index) return item;
    const next = { ...item, ...patch };
    delete next.requestId;
    return next;
  });
}

export interface OrderPayload {
  tradingsymbol: string;
  exchange: string;
  transaction_type: Side;
  quantity: number;
  product: string;
  order_type: OrderType;
  price: number;
  mode: Mode;
  brokerId: number;
  stoploss_enabled: boolean;
  stoploss_price: number;
  stoploss_limit_price: number;
  requestId?: string;
}

export function selectionPayload(selection: Selection): OrderPayload {
  const enabled = selection.stoploss_enabled ?? Boolean(selection.stoploss_price);
  return {
    tradingsymbol: selection.symbol,
    exchange: selection.exchange,
    transaction_type: selection.action,
    quantity: selection.quantity,
    product: selection.product,
    order_type: selection.order_type,
    price: selection.order_type === "LIMIT" ? selection.price : 0,
    mode: selection.mode,
    brokerId: selection.brokerId,
    stoploss_enabled: enabled,
    stoploss_price: selection.stoploss_enabled === false ? 0 : selection.stoploss_price ?? 0,
    stoploss_limit_price: selection.stoploss_enabled === false ? 0 : selection.stoploss_limit_price ?? 0,
  };
}

/** Same checks and messages as the original ticket. Returns an error message or null. */
export function validatePayloads(payloads: Partial<OrderPayload>[]): string | null {
  for (const item of payloads) {
    const quantity = Number(item.quantity);
    const price = Number(item.price);
    const trigger = item.stoploss_price ?? 0;
    const limit = item.stoploss_limit_price ?? 0;
    if (!Number.isInteger(quantity) || quantity < 1) return "Each order needs a positive whole number of units.";
    if (!item.brokerId) return "Each order needs an initialized broker account. Remove and re-add orders missing an account.";
    if (item.order_type === "LIMIT" && !(Number.isFinite(price) && price > 0)) return "Each limit order needs a positive price. Remove and re-add orders missing a price.";
    if (item.stoploss_enabled && !(Number.isFinite(trigger) && trigger > 0)) return "Enter a stop-loss trigger for each enabled order, or turn its stop-loss off.";
    if (![trigger, limit].every(value => Number.isFinite(value) && value >= 0)) return "Stop-loss prices must be finite positive numbers, or left empty.";
    if (limit && !trigger) return "Set a stop-loss trigger before its limit price.";
    if (trigger && limit && (item.transaction_type === "BUY" ? limit > trigger : limit < trigger)) {
      return "A BUY entry needs an exit limit at or below its trigger; a SELL entry needs it at or above.";
    }
  }
  return null;
}

export function describePayload(item: OrderPayload, brokerName: string): string {
  return [
    `${item.transaction_type} ${item.quantity} × ${item.tradingsymbol}`,
    `${item.exchange} · ${item.product} · ${item.order_type}${item.order_type === "LIMIT" ? ` ${money(item.price)}` : ""}`,
    `${item.mode.toUpperCase()} · ${brokerName}`,
    item.stoploss_price ? `SL trigger ${money(item.stoploss_price)} / limit ${money(item.stoploss_limit_price || item.stoploss_price)}` : "",
  ].filter(Boolean).join(" · ");
}

export interface SubmitOutcome<R> { results: R[]; remaining: Selection[]; error: string | null }

/**
 * Place saved orders one at a time. A successful order leaves the list; on the
 * first failure the rest stay saved, and the failed order keeps its request ID
 * so a retry cannot be placed twice by the backend.
 */
export async function submitSelections<R extends { ok?: boolean; error?: string; message?: string }>(
  selections: Selection[],
  send: (payload: OrderPayload) => Promise<R>,
  makeRequestId: () => string,
): Promise<SubmitOutcome<R>> {
  const remaining = selections.map(item => ({ ...item }));
  const results: R[] = [];
  while (remaining.length) {
    const selection = remaining[0];
    selection.requestId ||= makeRequestId();
    try {
      const result = await send({ ...selectionPayload(selection), requestId: selection.requestId });
      if (result.ok === false) throw new Error(result.error || result.message || "Order rejected");
      results.push(result);
      remaining.shift();
    } catch (error) {
      return { results, remaining, error: error instanceof Error ? error.message : String(error) };
    }
  }
  return { results, remaining, error: null };
}

// ---------------------------------------------------------------- instruments

export function normalizeCatalog(result: { exchange?: string; symbols?: any[] }, exchange: string): CatalogItem[] {
  if (result.exchange && result.exchange !== exchange) throw new Error("Instrument list belongs to a different exchange. Please retry.");
  const symbols = (result.symbols || []).filter(item => !item.exchange || item.exchange === exchange)
    .map(item => ({
      ...item, exchange, category: item.category || item.type || "OTHER",
      searchText: `${item.symbol} ${item.name} ${item.type} ${item.expiry} ${item.strike}`.toUpperCase(),
    }));
  if (!symbols.length) throw new Error(`No ${exchange} instruments returned. Retry loading the list.`);
  return symbols;
}

/**
 * Whole-exchange instrument lists, cached for six hours and shared between
 * brokers. In-flight requests are shared; failed or empty lists are dropped so
 * the next search retries.
 */
interface CatalogEntry { loadedAt: number; promise: Promise<CatalogItem[]>; symbols?: CatalogItem[] }

export class CatalogCache {
  private entries = new Map<string, CatalogEntry>();
  constructor(private fetcher: (exchange: string) => Promise<any>, private now: () => number = Date.now, private ttlMs = 6 * 60 * 60 * 1000) {}

  cached(exchange: string): CatalogItem[] | undefined {
    const entry = this.entries.get(exchange);
    return entry && this.now() - entry.loadedAt < this.ttlMs ? entry.symbols : undefined;
  }

  load(exchange: string): Promise<CatalogItem[]> {
    let entry = this.entries.get(exchange);
    if (!entry || this.now() - entry.loadedAt >= this.ttlMs) {
      const created = { loadedAt: this.now() } as CatalogEntry;
      created.promise = this.fetcher(exchange)
        .then(result => normalizeCatalog(result, exchange))
        .then(symbols => {
          created.symbols = symbols;
          created.loadedAt = this.now();
          return symbols;
        })
        .catch(error => {
          if (this.entries.get(exchange) === created) this.entries.delete(exchange);
          throw error;
        });
      this.entries.set(exchange, created);
      entry = created;
    }
    return entry.promise;
  }
}

/** Instruments of one exchange that belong to a category ("OPTIONS" covers CE and PE). */
export function categorySymbols(catalog: CatalogItem[], exchange: string, category: string): CatalogItem[] {
  return catalog.filter(item => item.exchange === exchange &&
    (item.category === category || (category === "OPTIONS" && ["CE", "PE"].includes(item.category))));
}

export function nextExpiries(items: CatalogItem[]): string[] {
  return [...new Set(items.map(item => item.expiry).filter(Boolean) as string[])].sort().slice(0, 10);
}

/** Every search word must match; symbols starting with the query come first. */
export function filterSymbols(catalog: CatalogItem[], query: string): CatalogItem[] {
  const upper = query.trim().toUpperCase();
  const tokens = upper.split(/\s+/).filter(Boolean);
  return catalog.filter(item => tokens.every(token => item.searchText.includes(token)))
    .sort((a, b) => Number(!a.symbol.startsWith(upper)) - Number(!b.symbol.startsWith(upper)) || a.symbol.localeCompare(b.symbol));
}

export function manualUnderlyingKey(value: unknown): string {
  const key = String(value || "").toUpperCase().replace(/[^A-Z0-9]/g, "");
  const aliases: Record<string, string> = {
    NIFTY50: "NIFTY", NIFTYBANK: "BANKNIFTY", NIFTYFINANCIALSERVICES: "FINNIFTY",
    NIFTYMIDCAPSELECT: "MIDCPNIFTY", BSESENSEX: "SENSEX", BSEBANKEX: "BANKEX",
  };
  return aliases[key] || key;
}

/** The nearest unexpired future for an underlying (optionally for one expiry). */
export function nearestFuture(catalog: CatalogItem[], exchange: string, target: { symbol?: string; name?: string }, expiry: string, today: string): CatalogItem | null {
  const keys = [target.symbol, target.name].map(manualUnderlyingKey).filter(Boolean);
  const futures = catalog.filter(item => item.exchange === exchange && item.category === "FUT"
    && item.expiry && item.expiry >= today && (!expiry || item.expiry === expiry)
    && keys.some(key => manualUnderlyingKey(item.name) === key || (item.symbol.startsWith(key) && /^\d/.test(item.symbol.slice(key.length)))));
  futures.sort((a, b) => a.expiry!.localeCompare(b.expiry!) || a.symbol.localeCompare(b.symbol));
  return futures[0] || null;
}

export const cashExchangeFor = (exchange: string) => (exchange === "NFO" ? "NSE" : exchange === "BFO" ? "BSE" : exchange);
export const derivativeExchangeFor = (exchange: string) => (exchange === "NSE" ? "NFO" : exchange === "BSE" ? "BFO" : exchange);
