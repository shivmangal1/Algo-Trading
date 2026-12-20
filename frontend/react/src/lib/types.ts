// Shapes returned by the Flask API. Fields are optional where the backend may omit them.

export type Scope = "FNO" | "EQUITY";
export type Mode = "live" | "paper";
export type BrokerKind = "zerodha" | "kotak" | "dhan" | "icici";

/** Dhan account balances (₹), from Dhan's fund-limit API. */
export interface DhanFunds {
  available: number; sodLimit: number; collateral: number; receivable: number; utilized: number; blockedPayout: number; withdrawable: number;
}

export interface DhanAccount {
  broker: Broker;
  clientId?: string;
  clientName?: string | null;
  ucc?: string | null;
  ddpi?: boolean | null;
  expiryTime?: string | null;
  expiresInSeconds?: number | null;
  autoLogin: boolean;
  badTotpSecret?: boolean;
  apiKeySaved?: boolean;
  loginUrl?: string;
  redirectUrl?: string;
  connected: boolean;
  funds?: DhanFunds | null;
  error?: string | null;
  checkedAt?: string | null;
  message?: string;
}

/** ICICI Direct funds (₹), from Breeze's funds + margin APIs. `free` = F&O limit minus what open trades block. */
export interface IciciFunds {
  free: number; fnoLimit: number; fnoBlocked: number; positionMargin: number; bankBalance: number; allocatedEquity: number; allocatedFno: number;
  blockedEquity: number; blockedFno: number; blockedBalance: number; unallocated: number;
}

export interface IciciHolding { symbol: string; isin: string; quantity: number; available: number; blocked: number }
export interface IciciPosition {
  symbol: string; segment: string; product: string; expiry: string; strike: number; right: string;
  action: string; quantity: number; averagePrice: number; ltp: number; pnl: number;
}

export interface IciciAccount {
  broker: Broker;
  userId?: string | null;
  userName?: string | null;
  segments: string[];
  loggedInAt?: string | null;
  connected: boolean;
  funds?: IciciFunds | null;
  error?: string | null;
  checkedAt?: string | null;
  loginUrl: string;
  redirectUrl: string;
  holdings?: IciciHolding[] | null;
  positions?: IciciPosition[] | null;
  holdingsError?: string;
  message?: string;
}

export interface IndexInfo {
  label: string;
  underlying: string;
  token: string;
  exchange: string;
  scope?: Scope;
  strategyFolder?: string;
}

export interface Broker {
  id: number;
  name: string;
  broker: BrokerKind;
  initialized: boolean;
  health?: { valid?: boolean; error?: string | null; funds?: Partial<DhanFunds & IciciFunds> | null; expiryTime?: string | null; userName?: string | null };
}

export interface StrategyInstrument {
  scriptKey?: string;
  underlying?: string;
  symbol?: string;
  quantity?: number;
  product?: string;
  expiry?: string;
  equitySymbol?: string;
  equityExchange?: string;
  equityProduct?: string;
  optionExchange?: string;
}

export interface StrategyConfig extends StrategyInstrument {
  scope?: Scope;
  mode?: Mode;
  token?: string;
  emaLength?: number;
  timeframes?: number[];
  startTime?: string;
  entryCutoffTime?: string;
  stopLossPercent?: number;
  executionBroker?: string;
  instruments?: StrategyInstrument[];
  strategyType?: string;
  sellOptionSelection?: string;
  strikeSelection?: string;
  strikeSteps?: number;
  strikePrice?: string | number;
  soldOptionType?: string;
  soldOptionAction?: string;
  hedgePremiumPercent?: number;
  stoplossHedgePremiumPercent?: number;
  stopLossAmountEnabled?: boolean;
  stopLossAmount?: number;
}

export interface StopLoss {
  symbol?: string;
  value: number | null;
  kind: string;
  direction?: string;
  active: boolean;
}

export interface StrategyRun {
  id: number;
  status: string;
  active: boolean;
  config: StrategyConfig;
  lastOrderError?: string | null;
  logs: string[];
  recoverableExit?: boolean;
  stopLosses?: StopLoss[];
}

export interface LevelSnapshot {
  trade_date?: string;
  daily_ema50?: { current_ema?: number; length?: number; timeframe?: string } | null;
}

export interface DashboardData {
  brokers: Broker[];
  strategies: Record<string, StrategyRun>;
  indexes: Record<string, IndexInfo>;
  levels: Record<string, LevelSnapshot | null>;
  tradeCsv?: { minDate?: string; maxDate?: string; message?: string };
}

export interface ProtectionInfo {
  status?: string;
  quantity?: number;
  error?: string;
}

/** One row of any book (positions, orders, trades, P&L). */
export interface BookRow {
  source?: string;
  broker_id?: number | string;
  exchange?: string;
  tradingsymbol?: string;
  product?: string;
  quantity?: number;
  average_price?: number;
  last_price?: number;
  pnl?: number;
  realised?: number;
  realized?: number;
  unrealized?: number;
  total?: number;
  instrument_token?: number | string;
  opened_at?: string;
  closed_at?: string;
  trade_id?: string;
  position_origin?: string;
  exitable?: boolean;
  stoploss?: number;
  stoploss_basis?: string;
  trigger_price?: number;
  fills?: BookRow[];
  ltp_source?: string;
  order_id?: string;
  order_timestamp?: string;
  exchange_timestamp?: string;
  exchange_update_timestamp?: string;
  updated_at?: string;
  fill_timestamp?: string;
  transaction_type?: string;
  order_type?: string;
  price?: number;
  status?: string;
  validity?: string;
  variety?: string;
  filled_quantity?: number;
  pending_quantity?: number;
  cancelled_quantity?: number;
  modifiable?: boolean;
  cancellable?: boolean;
  manual_entry?: boolean;
  protection?: ProtectionInfo | null;
  stoploss_config?: { enabled?: boolean; trigger?: number; limit?: number } | null;
  status_message?: string;
  status_message_raw?: string;
  rejection_reason?: string;
  reject_reason?: string;
  [key: string]: unknown;
}

export interface Books {
  positions: BookRow[];
  orders: BookRow[];
  trades: BookRow[];
  pnlRows?: BookRow[];
  totalPnl?: number;
  liveRealizedPnl?: number;
  liveUnrealizedPnl?: number;
  paperRealizedPnl?: number;
  paperUnrealizedPnl?: number;
  /** Kotak's share of the live totals (Kotak rows are shown on their own page). */
  kotakRealizedPnl?: number;
  kotakUnrealizedPnl?: number;
  kotakConnected?: boolean;
  error?: string;
}

export interface MarketFeed {
  connected: boolean;
  lastError?: string;
  latestTick?: { last_price?: number; received_at?: string; exchange_timestamp?: string } | null;
  liveEma?: {
    currentEma?: number;
    length?: number;
    timeframe?: string;
    position?: "ABOVE" | "BELOW" | string;
    relation?: number | null;
    updatedAt?: string;
  } | null;
}

export interface OptionLeg {
  symbol?: string;
  ltp?: number | null;
  lotSize?: number;
}

export interface ChainRow {
  strike: number;
  atm?: boolean;
  call?: OptionLeg;
  put?: OptionLeg;
}

export interface StrikeData {
  instrument?: string;
  expiry?: string;
  expiries?: string[];
  referencePrice?: number;
  rows: ChainRow[];
  choices: { value: string; label: string }[];
}

export interface PriceChange { points: number; percent: number }

export interface ChainLeg {
  symbol?: string;
  lotSize?: number;
  ltp?: number | null;
  change?: PriceChange | null;
  oi?: number | null;
  volume?: number | null;
  iv?: number | null;
  delta?: number | null;
  gamma?: number | null;
  theta?: number | null;
  vega?: number | null;
}

export interface OptionChainData {
  index: string;
  label: string;
  underlying: string;
  exchange: string;
  expiry: string;
  expiries: string[];
  spot: number;
  spotChange?: PriceChange | null;
  vix?: number | null;
  vixChange?: PriceChange | null;
  rows: { strike: number; atm?: boolean; call: ChainLeg; put: ChainLeg }[];
}

export interface ManualChain {
  instrument?: string;
  exchange: string;
  expiry?: string;
  expiries?: string[];
  referencePrice?: number;
  rows: ChainRow[];
}

export interface CatalogItem {
  symbol: string;
  name?: string;
  type?: string;
  category: string;
  exchange: string;
  expiry?: string;
  strike?: number | string;
  lotSize?: number;
  searchText: string;
}

export interface BacktestTrade {
  entry_time: string;
  exit_time: string;
  direction: string;
  entry_price: number;
  exit_price: number;
  exit_reason: string;
  points: number;
  pnl: number;
}

export interface BacktestResult {
  summary?: {
    trades?: number;
    winRate?: number;
    netPoints?: number;
    netPnl?: number;
    maxDrawdown?: number;
    candles?: number;
    [key: string]: unknown;
  };
  note?: string;
  trades?: BacktestTrade[];
}

declare global {
  interface Window {
    DASHBOARD_USER?: string;
    INDEXES?: Record<string, IndexInfo>;
    SCRIPTS?: Record<string, IndexInfo>;
    MAX_EQUITY_INSTRUMENTS?: number;
  }
}
