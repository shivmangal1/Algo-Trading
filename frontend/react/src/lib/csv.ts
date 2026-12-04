import { parseBookTimestamp } from "./books";
import type { BookRow, Scope, StrategyInstrument } from "./types";

export function parseCsvLine(line: string): string[] {
  const values: string[] = [];
  let value = "";
  let quoted = false;
  for (let index = 0; index < line.length; index++) {
    const char = line[index];
    if (char === '"' && quoted && line[index + 1] === '"') {
      value += '"';
      index++;
    } else if (char === '"') quoted = !quoted;
    else if (char === "," && !quoted) {
      values.push(value.trim());
      value = "";
    } else value += char;
  }
  if (quoted) throw new Error("CSV contains an unclosed quote");
  values.push(value.trim());
  return values;
}

export interface InstrumentRow { symbol: string; lots: number; product: string; exchange: string; expiry: string }

/** Parse the strategy symbols CSV exactly as the original dashboard did. */
export function parseInstrumentCsv(text: string, scope: Scope, defaultQuantity: number, defaultProduct: string, limit: number): InstrumentRow[] {
  const lines = String(text || "").split(/\r?\n/).map(line => line.trim()).filter(Boolean);
  if (!lines.length) return [];
  const headers = parseCsvLine(lines[0]).map(value => value.replace(/^﻿/, "").trim().toLowerCase());
  if (!headers.includes("symbol")) throw new Error("CSV requires a symbol column");
  const rows: InstrumentRow[] = [];
  lines.slice(1).forEach((line, index) => {
    const values = parseCsvLine(line);
    const row: Record<string, string> = Object.fromEntries(headers.map((header, offset) => [header, values[offset] || ""]));
    if (["false", "no", "0", "off"].includes(String(row.enabled).toLowerCase())) return;
    const symbol = String(row.symbol || "").trim().toUpperCase();
    const lots = Number(row.lots || row.quantity || defaultQuantity);
    const product = String(row.product || defaultProduct).trim().toUpperCase();
    const exchange = String(row.exchange || "NSE").trim().toUpperCase();
    if (!symbol) throw new Error(`CSV row ${index + 2}: symbol is required`);
    if (!Number.isInteger(lots) || lots <= 0) throw new Error(`CSV row ${index + 2}: lots must be a positive whole number`);
    const allowedProducts = scope === "EQUITY" ? ["CNC", "MIS"] : ["NRML", "MIS"];
    if (!allowedProducts.includes(product)) throw new Error(`CSV row ${index + 2}: product must be ${allowedProducts.join(" or ")}`);
    if (scope === "EQUITY" && !["NSE", "BSE"].includes(exchange)) throw new Error(`CSV row ${index + 2}: exchange must be NSE or BSE`);
    rows.push({ symbol, lots, product, exchange, expiry: String(row.expiry || "").trim().toUpperCase() });
  });
  if (!rows.length) throw new Error("CSV has no enabled instruments");
  if (rows.length > limit) throw new Error(`CSV has ${rows.length} instruments; a maximum of ${limit} is supported`);
  return rows;
}

export function csvLooksLikeEquityScreener(text: string): boolean {
  const firstLine = String(text || "").split(/\r?\n/, 1)[0];
  if (!firstLine.trim()) return false;
  const headers = parseCsvLine(firstLine).map(value => value.replace(/^﻿/, "").trim().toLowerCase());
  return headers.includes("symbol") && ["stock name", "close", "%_change", "volume"].some(header => headers.includes(header));
}

export function instrumentsToCsv(instruments: StrategyInstrument[] | undefined, scope: Scope): string {
  if (!instruments?.length) return "";
  if (scope === "EQUITY") {
    return ["symbol,exchange,quantity,product", ...instruments.map(item =>
      [item.equitySymbol || item.underlying, item.equityExchange || item.optionExchange || "NSE", item.quantity || 1, item.equityProduct || item.product || "CNC"].join(","))].join("\n");
  }
  return ["symbol,lots,product,expiry", ...instruments.map(item =>
    [item.scriptKey || item.underlying, item.quantity || 1, item.product || "NRML", item.expiry || ""].join(","))].join("\n");
}

/** Client-side trade CSV, used only when the server has no CSV file for that day. */
export function tradeBookCsv(rows: BookRow[], runDay: string): string {
  const columns: [string, string][] = [
    ["fill_timestamp", "Date / Time"], ["tradingsymbol", "Symbol"], ["transaction_type", "Side"], ["quantity", "Qty"],
    ["average_price", "Price"], ["trade_id", "Trade ID"], ["source", "Source"],
  ];
  const dayRows = (rows || []).filter(row => {
    const date = parseBookTimestamp(row.fill_timestamp);
    return date && new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit" }).format(date) === runDay;
  });
  if (!dayRows.length) return "";
  const quote = (value: unknown) => `"${String(value ?? "").replaceAll('"', '""')}"`;
  return [columns.map(([, label]) => quote(label)).join(","), ...dayRows.map(row => columns.map(([key]) => quote(row[key])).join(","))].join("\r\n");
}
