import { exchangeDay, marketNumber, timeframeLabel } from "./format";
import type { DashboardData, IndexInfo, Scope, StrategyConfig, StrategyRun } from "./types";
import type { InstrumentRow } from "./csv";

export const TIMEFRAMES = [1, 2, 3, 5, 10, 15, 30, 45, 60, 1440];
export const timeframeOptionLabel = (value: number) => (value === 1440 ? "Day" : `${value} minute${value === 1 ? "" : "s"}`);
export const BROKER_LABELS: Record<string, string> = { zerodha: "Zerodha", kotak: "Kotak Neo" };

export function genericStrikeChoices(): { value: string; label: string }[] {
  return [
    ...Array.from({ length: 10 }, (_, index) => `${10 - index}OTM`),
    "ATM",
    ...Array.from({ length: 10 }, (_, index) => `${index + 1}ITM`),
  ].map(value => ({ value, label: value }));
}

// ------------------------------------------------------------ strategy form

export interface StrategyForm {
  strategyKey: string;
  scope: Scope;
  strategyType: string;
  selectedScript: string;
  timeframe: string;
  emaLength: string;
  quantity: string;
  product: string;
  startTime: string;
  entryCutoffTime: string;
  mode: "paper" | "live";
  sellOptionSelection: string;
  strikeSelection: string;
  strikePrice: string;
  expiry: string;
  soldOptionType: string;
  soldOptionAction: string;
  hedgePremiumPercent: string;
  stoplossHedgePremiumPercent: string;
  stopLossAmountEnabled: boolean;
  stopLossAmount: string;
  instrumentCsv: string;
}

/** Prefill the start form from the slot's last saved configuration (same rules as before). */
export function initialStrategyForm(key: string, scope: Scope, saved: StrategyConfig | undefined, csvFor: (config: StrategyConfig) => string): StrategyForm {
  const previous: StrategyConfig = (saved?.scope || "FNO") === scope ? saved || {} : {};
  const strikeSelection = previous.strikeSelection || "ATM";
  return {
    strategyKey: key,
    scope,
    strategyType: previous.strategyType || "sell",
    selectedScript: scope === "FNO" ? previous.scriptKey || key : key,
    timeframe: String((previous.timeframes || [5])[0]),
    emaLength: String(previous.emaLength || 50),
    quantity: String(previous.quantity || 1),
    product: previous.equityProduct || previous.product || (scope === "EQUITY" ? "CNC" : "NRML"),
    startTime: previous.startTime || "09:15",
    entryCutoffTime: previous.entryCutoffTime || "15:00",
    mode: previous.mode || "paper",
    sellOptionSelection: previous.sellOptionSelection
      || (["ITM", "OTM"].includes(String(previous.strikeSelection)) ? `${previous.strikeSteps || 1}${previous.strikeSelection}` : "ATM"),
    strikeSelection,
    strikePrice: previous.strikePrice == null ? "" : String(previous.strikePrice),
    expiry: previous.expiry || "",
    soldOptionType: previous.soldOptionType || "CE",
    soldOptionAction: previous.soldOptionAction || "SELL",
    hedgePremiumPercent: String(previous.hedgePremiumPercent ?? 10),
    stoplossHedgePremiumPercent: String(previous.stoplossHedgePremiumPercent ?? 40),
    stopLossAmountEnabled: Boolean(previous.stopLossAmountEnabled ?? false),
    stopLossAmount: Number(previous.stopLossAmount) > 0 ? String(previous.stopLossAmount) : "",
    instrumentCsv: ((previous.instruments || []).length > 1 || scope === "EQUITY") ? csvFor(previous) : "",
  };
}

/**
 * The exact JSON the original form posted to /api/strategies/<key>/start.
 * F&O-only fields are left out for Equity, as the disabled form inputs were.
 */
export function buildStrategyPayload(form: StrategyForm, instruments: InstrumentRow[], activeBrokerId: number | null): Record<string, unknown> {
  const isFno = form.scope === "FNO";
  const data: Record<string, unknown> = {
    strategyKey: form.strategyKey,
    scope: form.scope,
    strategyType: form.strategyType,
    timeframe: form.timeframe,
    emaLength: Number(form.emaLength),
    quantity: form.quantity,
    product: form.product,
    startTime: form.startTime,
    entryCutoffTime: form.entryCutoffTime,
    mode: form.mode,
  };
  if (isFno) {
    Object.assign(data, {
      selectedScript: form.selectedScript,
      sellOptionSelection: form.sellOptionSelection,
      strikeSelection: form.strikeSelection,
      strikePrice: form.strikePrice,
      expiry: form.expiry,
      soldOptionType: form.soldOptionType,
      soldOptionAction: form.soldOptionAction,
      hedgePremiumPercent: Number(form.hedgePremiumPercent),
      stoplossHedgePremiumPercent: Number(form.stoplossHedgePremiumPercent),
    });
  }
  if (instruments.length) data.instruments = instruments;
  Object.assign(data, {
    activeBrokerId,
    timeframes: [Number(form.timeframe)],
    stopLossPercent: 0,
    stopLossAmountEnabled: isFno && form.stopLossAmountEnabled,
    stopLossAmount: Number(form.stopLossAmount || 0),
    placeOrder: true,
    forceRefresh: false,
    trailingEnabled: false,
  });
  return data;
}

// --------------------------------------------------------------- backtest

export interface BacktestForm {
  scope: Scope;
  selectedScript: string;
  exchange: string;
  symbol: string;
  startDate: string;
  endDate: string;
  timeframe: string;
  emaLength: string;
  stopLossPercent: string;
  quantity: string;
  startTime: string;
  entryCutoffTime: string;
}

export function initialBacktestForm(scope: Scope, saved: StrategyConfig | undefined, today = exchangeDay()): BacktestForm {
  const config = saved || {};
  const start = new Date(`${today}T12:00:00`);
  start.setDate(start.getDate() - 30);
  const equity = (config.instruments || [])[0] || {};
  return {
    scope,
    selectedScript: scope === "FNO" ? config.scriptKey || "NIFTY50" : "NIFTY50",
    exchange: equity.equityExchange || equity.optionExchange || "NSE",
    symbol: equity.equitySymbol || equity.underlying || "",
    startDate: start.toISOString().slice(0, 10),
    endDate: today,
    timeframe: String((config.timeframes || [5])[0]),
    emaLength: String(config.emaLength || 50),
    stopLossPercent: String(config.stopLossPercent || 2),
    quantity: String(config.quantity || 1),
    startTime: config.startTime || "09:15",
    entryCutoffTime: config.entryCutoffTime || "15:00",
  };
}

export function buildBacktestPayload(form: BacktestForm, activeBrokerId: number | null): Record<string, unknown> {
  const data: Record<string, unknown> = { scope: form.scope };
  if (form.scope === "FNO") data.selectedScript = form.selectedScript;
  else Object.assign(data, { exchange: form.exchange, symbol: form.symbol });
  Object.assign(data, {
    startDate: form.startDate,
    endDate: form.endDate,
    timeframe: Number(form.timeframe),
    emaLength: Number(form.emaLength),
    stopLossPercent: Number(form.stopLossPercent),
    quantity: Number(form.quantity),
    startTime: form.startTime,
    entryCutoffTime: form.entryCutoffTime,
    activeBrokerId,
  });
  return data;
}

// ------------------------------------------------------- strategy card view

export interface CardView {
  statusText: string;
  running: boolean;
  canStart: boolean;
  canExit: boolean;
  canStop: boolean;
  scriptText: string;
  modeText: string;
  isLive: boolean;
  riskText: string;
  summary: string;
  detail: string;
  orderError: boolean;
  emaLabel: string;
  emaValue: string;
}

export function strategyCardView(key: string, scope: Scope, data: DashboardData | null, scripts: Record<string, IndexInfo>, slots: Record<string, IndexInfo>, today = exchangeDay()): CardView {
  const run: StrategyRun | undefined = data?.strategies?.[key];
  const runScope = run?.config?.scope || "FNO";
  const matchesScope = Boolean(run?.config && runScope === scope);
  const isActive = Boolean(run?.active);
  const running = isActive && matchesScope;
  let emaLabel = "EMA 50";
  let emaValue = "--";
  if (scope === "FNO") {
    const saved = data?.levels?.[key];
    const savedEma = matchesScope && running && saved?.trade_date === today ? saved.daily_ema50 : null;
    emaLabel = `EMA ${savedEma?.length || run?.config?.emaLength || 50}${savedEma?.timeframe ? ` · ${savedEma.timeframe}` : ""}`;
    emaValue = marketNumber(savedEma?.current_ema);
  }
  const base = {
    statusText: running ? run!.status || "Running" : isActive ? `${runScope === "EQUITY" ? "Equity" : "F&O"} active` : "Inactive",
    running,
    canStart: !isActive,
    canExit: matchesScope && (isActive || Boolean(run?.recoverableExit)),
    canStop: running,
    emaLabel,
    emaValue,
  };
  if (!matchesScope || !run) {
    return {
      ...base,
      scriptText: scope === "EQUITY" ? "NSE / BSE equities" : `${slots[key]?.exchange || "--"} options`,
      modeText: "Paper",
      isLive: false,
      riskText: "Not set",
      summary: "Ready to configure",
      detail: scope === "EQUITY" ? "Upload a symbol list and choose your execution settings." : "Choose an index, strike and timeframe to start.",
      orderError: false,
    };
  }
  const config = run.config;
  const script = scripts[config.scriptKey || ""] || ({} as IndexInfo);
  const scriptLabel = config.symbol || script.label || key;
  const brokerLabel = BROKER_LABELS[config.executionBroker || "zerodha"] || config.executionBroker || "Zerodha";
  const orderError = String(run.lastOrderError || "").trim();
  const count = (config.instruments || [config]).length;
  return {
    ...base,
    scriptText: config.scope === "EQUITY" ? `${scriptLabel} · Equity` : `${scriptLabel} · ${config.optionExchange || script.exchange || "--"} options`,
    modeText: config.mode === "live" ? `Live · ${brokerLabel}` : "Paper",
    isLive: config.mode === "live",
    riskText: `EMA ${config.emaLength || 50} · ${(config.timeframes || []).map(timeframeLabel).join(", ") || "Not set"}`,
    summary: orderError ? "Order rejected" : running ? `${count} instrument${count === 1 ? "" : "s"} running` : "Last configuration saved",
    detail: orderError ? `${brokerLabel}: ${orderError}`
      : running ? `${config.scope === "EQUITY" ? "Equity long" : "F&O basket"} · Starts ${config.startTime || "09:15"}${Number(config.stopLossPercent) > 0 ? ` · SL ${config.stopLossPercent}%` : ""}`
      : "Choose an instrument and timeframe to start again.",
    orderError: Boolean(orderError),
  };
}

/** The "Stop loss" tile: active stops across strategies. */
export function stopLossSummary(data: DashboardData | null): { value: string; detail: string; alert: boolean } {
  const stops = Object.values(data?.strategies || {}).flatMap(run => run?.stopLosses || []).filter(item => item?.active);
  if (!stops.length) return { value: "--", detail: "No open position", alert: false };
  const hit = stops.filter(stop => stop.kind === "STOPLOSS_STRADDLE");
  if (hit.length) {
    return { value: hit.length === stops.length ? "HIT" : `${hit.length} HIT`, detail: `${stops.length} open · futures-stop option conversion active`, alert: true };
  }
  if (stops.length > 1) {
    return { value: `${stops.length} Active`, detail: stops.map(item => `${item.symbol}: ${item.value == null ? "--" : marketNumber(item.value)}`).join(" · "), alert: false };
  }
  const stop = stops[0];
  if (stop.value == null) return { value: "--", detail: "No stop loss configured", alert: false };
  return { value: marketNumber(stop.value), detail: `${stop.direction || "Directional"} futures trigger`, alert: true };
}

export const LIVE_ORDER_MARKER = "ORDER PLACED mode=LIVE broker=KOTAK";
export const liveOrderMessages = (data: DashboardData | null) =>
  Object.values(data?.strategies || {}).flatMap(run => run?.logs || []).filter(line => String(line).includes(LIVE_ORDER_MARKER));

// --------------------------------------------------------- expiry caching

/** Option expiries per broker, index and trading day, cached 5 minutes and shared while in flight. */
export class ExpiryCache {
  private entries = new Map<string, { loadedAt: number; promise: Promise<string[]>; values?: string[] }>();
  constructor(private fetcher: (symbol: string, brokerId: number | null) => Promise<{ expiries?: string[] }>, private now: () => number = Date.now, private day: () => string = exchangeDay) {}

  private key(symbol: string, brokerId: number | null) {
    return `${brokerId || ""}|${symbol}|${this.day()}`;
  }

  cached(symbol: string, brokerId: number | null): string[] | undefined {
    const entry = this.entries.get(this.key(symbol, brokerId));
    return entry?.values && this.now() - entry.loadedAt < 5 * 60 * 1000 ? entry.values : undefined;
  }

  load(symbol: string, brokerId: number | null): Promise<string[]> {
    const key = this.key(symbol, brokerId);
    let entry = this.entries.get(key);
    if (!entry || this.now() - entry.loadedAt >= 5 * 60 * 1000) {
      const created = { loadedAt: this.now() } as { loadedAt: number; promise: Promise<string[]>; values?: string[] };
      created.promise = this.fetcher(symbol, brokerId).then(result => {
        if (!result.expiries?.length) throw new Error("No upcoming option expiries available.");
        created.values = result.expiries;
        created.loadedAt = this.now();
        return result.expiries;
      }).catch(error => {
        if (this.entries.get(key) === created) this.entries.delete(key);
        throw error;
      });
      this.entries.set(key, created);
      entry = created;
    }
    return entry.promise;
  }
}
