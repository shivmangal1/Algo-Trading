import type { BookRow, Books, Mode } from "./types";

export type BookTab = "positions" | "orders" | "trades" | "pnl";
export interface Column { key: string; label: string; numeric?: boolean }

export const BOOK_COLUMNS: Record<BookTab, Column[]> = {
  positions: [
    { key: "opened_at", label: "Date / Time" }, { key: "product", label: "Product" },
    { key: "tradingsymbol", label: "Instrument" }, { key: "quantity", label: "Qty.", numeric: true },
    { key: "average_price", label: "Avg.", numeric: true }, { key: "last_price", label: "LTP", numeric: true },
    { key: "stoploss", label: "SL", numeric: true }, { key: "pnl", label: "P&L", numeric: true },
    { key: "position_actions", label: "Actions" },
  ],
  pnl: [
    { key: "tradingsymbol", label: "Instrument" }, { key: "product", label: "Product" },
    { key: "realized", label: "Realized P&L", numeric: true }, { key: "unrealized", label: "Unrealized P&L", numeric: true },
    { key: "total", label: "Total P&L", numeric: true },
  ],
  orders: [
    { key: "order_timestamp", label: "Date / Time" }, { key: "tradingsymbol", label: "Symbol" },
    { key: "transaction_type", label: "Side" }, { key: "quantity", label: "Qty", numeric: true },
    { key: "order_type", label: "Type" }, { key: "price", label: "Limit price", numeric: true },
    { key: "average_price", label: "Avg price", numeric: true }, { key: "stoploss", label: "SL", numeric: true },
    { key: "status", label: "Status" }, { key: "source", label: "Source" }, { key: "actions", label: "Actions" },
  ],
  trades: [
    { key: "fill_timestamp", label: "Date / Time" }, { key: "tradingsymbol", label: "Symbol" },
    { key: "transaction_type", label: "Side" }, { key: "quantity", label: "Qty", numeric: true },
    { key: "average_price", label: "Price", numeric: true }, { key: "stoploss", label: "SL", numeric: true },
    { key: "trade_id", label: "Trade ID" }, { key: "source", label: "Source" },
  ],
};

export const TIME_COLUMNS = new Set(["opened_at", "order_timestamp", "fill_timestamp"]);

export const EMPTY_BOOKS: Books = { positions: [], orders: [], trades: [] };

/** Sort rows deterministically so the five-second refresh never reshuffles the table. */
export function stabilizeBooks(data: Books): Books {
  const stableSort = (rows: BookRow[] | undefined, timeKey: string, idKey: string) => [...(rows || [])].sort((left, right) => {
    const leftKey = `${left[timeKey] || ""}|${left.source || ""}|${left[idKey] || ""}|${left.tradingsymbol || ""}`;
    const rightKey = `${right[timeKey] || ""}|${right.source || ""}|${right[idKey] || ""}|${right.tradingsymbol || ""}`;
    return rightKey.localeCompare(leftKey);
  });
  return {
    ...data,
    orders: stableSort(data.orders, "order_timestamp", "order_id"),
    trades: stableSort(data.trades, "fill_timestamp", "trade_id"),
    positions: [...(data.positions || [])].sort((left, right) =>
      `${left.source || ""}|${left.exchange || ""}|${left.tradingsymbol || ""}`.localeCompare(
        `${right.source || ""}|${right.exchange || ""}|${right.tradingsymbol || ""}`)),
  };
}

export const isPaperRow = (row: BookRow) => row.source === "Paper";
/** Kotak Neo rows live on the Kotak page; Trading books shows Zerodha, paper and tracked strategy rows. */
export type BookVenue = "main" | "kotak";
export const isKotakRow = (row: BookRow) => row.source === "Kotak Live";
export const venueRows = (rows: BookRow[] | undefined, venue: BookVenue) =>
  (rows || []).filter(row => (venue === "kotak" ? isKotakRow(row) : !isKotakRow(row)));
export const rowMode = (row: BookRow): Mode => (isPaperRow(row) ? "paper" : "live");
export const bookModeRows = (rows: BookRow[] | undefined, mode: Mode) =>
  (rows || []).filter(row => (mode === "paper" ? isPaperRow(row) : !isPaperRow(row)));

export const orderRowKey = (row: BookRow) => `${rowMode(row)}|${row.broker_id}|${row.order_id}`;
export const positionRowKey = (row: BookRow) =>
  `${row.source || ""}|${row.broker_id || ""}|${row.exchange || ""}|${row.tradingsymbol || ""}|${row.product || ""}|${row.trade_id || ""}`;

const realizedOf = (row: BookRow) => Number(row.realised ?? row.realized ?? 0);
const pnlRowKey = (row: BookRow) => JSON.stringify([row.source || "Zerodha Live", String(row.broker_id || ""), row.exchange || "", row.tradingsymbol || "", row.product || ""]);

/** Realized P&L per instrument plus unrealized P&L from the open positions. */
export function currentPnlRows(books: Books): BookRow[] {
  const groups = new Map((books.pnlRows || []).map(row => [pnlRowKey(row), { ...row, unrealized: 0 }]));
  (books.positions || []).forEach(position => {
    const key = pnlRowKey(position);
    if (!groups.has(key)) groups.set(key, { ...position, realized: realizedOf(position), unrealized: 0 });
    const group = groups.get(key)!;
    group.unrealized = Number(group.unrealized || 0) + Number(position.pnl || 0) - realizedOf(position);
  });
  return [...groups.values()].map(row => ({ ...row, total: Number(row.realized || 0) + Number(row.unrealized || 0) }));
}

const MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"];

/** Parse broker timestamps ("2026-10-13 09:15:00", "13-Oct-2026 09:15:00", ISO). Naive times are IST. */
export function parseBookTimestamp(value: unknown): Date | null {
  if (!value) return null;
  let text = String(value).trim();
  const local = text.match(/^(\d{2})[-/ ]([A-Za-z]{3}|\d{2})[-/ ](\d{4})[ T](\d{2}:\d{2}:\d{2})$/);
  if (local) {
    const month = /^\d+$/.test(local[2]) ? local[2] : String(MONTHS.indexOf(local[2].toLowerCase()) + 1).padStart(2, "0");
    text = `${local[3]}-${month}-${local[1]}T${local[4]}`;
  }
  const match = text.match(/^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2}):(\d{2})(\.\d+)?(Z|[+-]\d{2}:?\d{2})?$/i);
  if (!match) return null;
  const parts = match.slice(1, 7).map(Number);
  const calendar = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2], parts[3], parts[4], parts[5]));
  const actual = [calendar.getUTCFullYear(), calendar.getUTCMonth() + 1, calendar.getUTCDate(), calendar.getUTCHours(), calendar.getUTCMinutes(), calendar.getUTCSeconds()];
  if (actual.some((part, index) => part !== parts[index])) return null;
  const zone = (match[8] || "+05:30").replace(/^([+-]\d{2})(\d{2})$/, "$1:$2");
  const date = new Date(`${match[1]}-${match[2]}-${match[3]}T${match[4]}:${match[5]}:${match[6]}${match[7] || ""}${zone}`);
  return Number.isNaN(date.getTime()) ? null : date;
}

export function bookDateParts(value: unknown): { iso: string; date: string; time: string } | null {
  const date = parseBookTimestamp(value);
  if (!date) return null;
  return {
    iso: date.toISOString(),
    date: date.toLocaleDateString("en-GB", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short", year: "numeric" }),
    time: `${date.toLocaleTimeString("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" })} IST`,
  };
}

export const bookDateText = (value: unknown) => {
  const parts = bookDateParts(value);
  return parts ? `${parts.date}, ${parts.time}` : "—";
};

export const stopOf = (row: BookRow) => row.stoploss || row.trigger_price;

export interface BookSort { key: string; direction: "asc" | "desc" }

export function filterAndSort(rows: BookRow[], query: string, sort: BookSort | null, tab: BookTab): BookRow[] {
  const needle = query.trim().toLowerCase();
  const filtered = rows.filter(row => !needle || `${row.tradingsymbol || ""} ${row.exchange || ""}`.toLowerCase().includes(needle));
  const columns = BOOK_COLUMNS[tab];
  if (!sort || !columns.some(column => column.key === sort.key)) return filtered;
  const numeric = columns.find(column => column.key === sort.key)?.numeric;
  const value = (row: BookRow) => (sort.key === "stoploss" ? stopOf(row) : row[sort.key]);
  return [...filtered].sort((a, b) => {
    const result = TIME_COLUMNS.has(sort.key)
      ? (parseBookTimestamp(value(a))?.getTime() || 0) - (parseBookTimestamp(value(b))?.getTime() || 0)
      : numeric ? Number(value(a) || 0) - Number(value(b) || 0)
      : String(value(a) || "").localeCompare(String(value(b) || ""));
    return result * (sort.direction === "asc" ? 1 : -1);
  });
}

const DERIVATIVE_SYMBOL = /^(.+?)(\d{2}(?:[A-Z]{3}|[1-9OND]\d{2}))(\d*(?:\.\d+)?)(CE|PE|FUT)$/;

/** The underlying of a contract: NIFTY24DEC24500PE → NIFTY, BANKNIFTY24DECFUT → BANKNIFTY. Equities stay as they are. */
export function positionUnderlying(row: BookRow): string {
  const symbol = String(row.tradingsymbol || "").toUpperCase();
  return symbol.match(DERIVATIVE_SYMBOL)?.[1] || symbol || "—";
}

export interface PositionGroup { key: string; name: string; exchange: string; rows: BookRow[]; quantity: number; pnl: number; open: number }

/** Group positions by underlying and exchange, like a broker's position screen. Row order inside a group is kept. */
export function groupPositions(rows: BookRow[]): PositionGroup[] {
  const groups = new Map<string, PositionGroup>();
  for (const row of rows) {
    const name = positionUnderlying(row);
    const exchange = String(row.exchange || "");
    const key = `${name}|${exchange}`;
    if (!groups.has(key)) groups.set(key, { key, name, exchange, rows: [], quantity: 0, pnl: 0, open: 0 });
    const group = groups.get(key)!;
    group.rows.push(row);
    group.quantity += Number(row.quantity || 0);
    group.pnl += Number(row.pnl || 0);
    if (Number(row.quantity) !== 0) group.open += 1;
  }
  return [...groups.values()].sort((a, b) => a.name.localeCompare(b.name) || a.exchange.localeCompare(b.exchange));
}

/** Groups the position analyzer can draw: futures and options on NFO or BFO. */
export function analyzableGroups(groups: PositionGroup[]): PositionGroup[] {
  return groups.filter(group => (group.exchange === "NFO" || group.exchange === "BFO")
    && group.rows.some(row => /(FUT|CE|PE)$/.test(String(row.tradingsymbol || "").toUpperCase())));
}

/** Apply 1-second WebSocket prices to open positions and adjust the P&L totals by the change. */
export function applyPositionLtps(books: Books, prices: Record<string, { last_price?: number | null }>): Books {
  let totalDelta = 0;
  let liveDelta = 0;
  let paperDelta = 0;
  const positions = books.positions.map(position => {
    const tick = prices[String(position.instrument_token || "")];
    if (!tick || tick.last_price == null) return position;
    const oldPnl = Number(position.pnl || 0);
    const newPnl = realizedOf(position) + (Number(tick.last_price) - Number(position.average_price || 0)) * Number(position.quantity || 0);
    const delta = newPnl - oldPnl;
    totalDelta += delta;
    if (isPaperRow(position)) paperDelta += delta;
    else liveDelta += delta;
    return { ...position, last_price: Number(tick.last_price), pnl: newPnl, ltp_source: "WebSocket" };
  });
  return {
    ...books,
    positions,
    totalPnl: Number(books.totalPnl || 0) + totalDelta,
    liveUnrealizedPnl: Number(books.liveUnrealizedPnl || 0) + liveDelta,
    paperUnrealizedPnl: Number(books.paperUnrealizedPnl || 0) + paperDelta,
  };
}
