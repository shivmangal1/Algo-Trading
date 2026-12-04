import { describe, expect, it } from "vitest";
import {
  CatalogCache, categorySymbols, filterSymbols, nearestFuture, nextExpiries, saveSelection, selectionPayload,
  submitSelections, updateSelection, validatePayloads, type Draft, type Selection,
} from "./manualOrder";

const draft: Draft = { mode: "paper", brokerId: 1, brokerName: "Main · Zerodha", category: "OPTIONS", quantity: 1, product: "NRML", orderType: "MARKET", price: 0 };
const catalogRows = (exchange: string, count: number) => ({
  exchange,
  symbols: Array.from({ length: count }, (_, index) => ({ symbol: `SYM${String(index).padStart(3, "0")}`, name: `Company ${index}`, type: "EQ", category: "EQ" })),
});

describe("instrument catalog cache", () => {
  it("caches the whole exchange, so search finds symbols beyond the first 80", async () => {
    let calls = 0;
    const cache = new CatalogCache(async exchange => { calls++; return catalogRows(exchange, 200); });
    const symbols = await cache.load("NSE");
    expect(filterSymbols(symbols, "SYM150").map(item => item.symbol)).toEqual(["SYM150"]);
    await cache.load("NSE");
    expect(calls).toBe(1);
  });

  it("keeps lists isolated per exchange and rejects a list for the wrong exchange", async () => {
    const cache = new CatalogCache(async () => catalogRows("BSE", 3));
    await expect(cache.load("NSE")).rejects.toThrow("different exchange");
    expect(cache.cached("NSE")).toBeUndefined();
  });

  it("does not keep empty or failed lists, so the next search retries", async () => {
    let attempt = 0;
    const cache = new CatalogCache(async exchange => (++attempt === 1 ? { exchange, symbols: [] } : catalogRows(exchange, 2)));
    await expect(cache.load("NFO")).rejects.toThrow("No NFO instruments returned");
    expect(await cache.load("NFO")).toHaveLength(2);
  });

  it("shares one in-flight request", async () => {
    let calls = 0;
    const cache = new CatalogCache(async exchange => { calls++; return catalogRows(exchange, 1); });
    await Promise.all([cache.load("BSE"), cache.load("BSE")]);
    expect(calls).toBe(1);
  });
});

describe("symbol filtering", () => {
  const items = [
    { symbol: "NIFTY26OCT25000CE", name: "NIFTY", category: "CE", exchange: "NFO", expiry: "2026-10-27", searchText: "NIFTY26OCT25000CE NIFTY CE 2026-10-27 25000" },
    { symbol: "NIFTY26NOVFUT", name: "NIFTY", category: "FUT", exchange: "NFO", expiry: "2026-11-24", searchText: "NIFTY26NOVFUT NIFTY FUT 2026-11-24" },
    { symbol: "NIFTY26OCTFUT", name: "NIFTY", category: "FUT", exchange: "NFO", expiry: "2026-10-27", searchText: "NIFTY26OCTFUT NIFTY FUT 2026-10-27" },
    { symbol: "NIFTY26SEPFUT", name: "NIFTY", category: "FUT", exchange: "NFO", expiry: "2026-09-29", searchText: "NIFTY26SEPFUT NIFTY FUT 2026-09-29" },
  ];

  it("options category includes CE and PE; expiries are sorted and capped", () => {
    expect(categorySymbols(items, "NFO", "OPTIONS").map(item => item.symbol)).toEqual(["NIFTY26OCT25000CE"]);
    expect(nextExpiries(categorySymbols(items, "NFO", "FUT"))).toEqual(["2026-09-29", "2026-10-27", "2026-11-24"]);
  });

  it("picks the nearest unexpired future, or the one for a chosen expiry", () => {
    expect(nearestFuture(items, "NFO", { symbol: "NIFTY 50" }, "", "2026-10-13")?.symbol).toBe("NIFTY26OCTFUT");
    expect(nearestFuture(items, "NFO", { symbol: "NIFTY" }, "2026-11-24", "2026-10-13")?.symbol).toBe("NIFTY26NOVFUT");
    expect(nearestFuture(items, "NFO", { symbol: "BANKNIFTY" }, "", "2026-10-13")).toBeNull();
  });
});

describe("saved orders", () => {
  it("keeps each order's own details and does not duplicate an identical order", () => {
    let { list } = saveSelection([], { symbol: "A", action: "BUY", exchange: "NFO", optionType: "CE", lotSize: 65, quantity: 65 }, draft);
    ({ list } = saveSelection(list, { symbol: "A", action: "SELL", exchange: "NFO", optionType: "CE" }, { ...draft, quantity: 3 }));
    ({ list } = saveSelection(list, { symbol: "A", action: "BUY", exchange: "NFO", optionType: "CE" }, draft));
    expect(list.map(item => [item.action, item.quantity])).toEqual([["BUY", 65], ["SELL", 3]]);
  });

  it("stop-loss defaults on for futures and off for everything else", () => {
    const types = ["FUT", "CE", "EQ", ""];
    const list = types.reduce<Selection[]>((acc, type, index) =>
      saveSelection(acc, { symbol: `S${index}`, action: "BUY", exchange: "NFO", optionType: type }, { ...draft, category: "EQ" }).list, []);
    expect(list.map(item => item.stoploss_enabled)).toEqual([true, false, false, false]);
  });

  it("editing one order changes only that order and clears its request ID", () => {
    let { list } = saveSelection([], { symbol: "A", action: "BUY", exchange: "NFO" }, draft);
    ({ list } = saveSelection(list, { symbol: "B", action: "BUY", exchange: "NFO" }, draft));
    list = list.map(item => ({ ...item, requestId: "r1" }));
    const next = updateSelection(list, 0, { quantity: 130 });
    expect(next[0]).toMatchObject({ quantity: 130 });
    expect(next[0].requestId).toBeUndefined();
    expect(next[1]).toMatchObject({ quantity: 1, requestId: "r1" });
  });

  it("a disabled stop-loss sends no prices but keeps them for re-enabling", () => {
    const { list } = saveSelection([], { symbol: "F", action: "BUY", exchange: "NFO", optionType: "FUT", stoploss_price: 90, stoploss_limit_price: 89 }, draft);
    const off = updateSelection(list, 0, { stoploss_enabled: false });
    expect(selectionPayload(off[0])).toMatchObject({ stoploss_enabled: false, stoploss_price: 0, stoploss_limit_price: 0 });
    const on = updateSelection(off, 0, { stoploss_enabled: true });
    expect(selectionPayload(on[0])).toMatchObject({ stoploss_enabled: true, stoploss_price: 90, stoploss_limit_price: 89 });
  });

  it("limit orders carry their price; market orders send 0", () => {
    const { list } = saveSelection([], { symbol: "L", action: "SELL", exchange: "NSE" }, { ...draft, orderType: "LIMIT", price: 101.5 });
    expect(selectionPayload(list[0]).price).toBe(101.5);
    expect(selectionPayload({ ...list[0], order_type: "MARKET" }).price).toBe(0);
  });
});

describe("validation", () => {
  const ok = { quantity: 1, brokerId: 1, order_type: "MARKET" as const, transaction_type: "BUY" as const, stoploss_enabled: false, stoploss_price: 0, stoploss_limit_price: 0 };
  it.each([
    [{ quantity: 0 }, "positive whole number"],
    [{ quantity: 1.5 }, "positive whole number"],
    [{ brokerId: 0 }, "initialized broker"],
    [{ order_type: "LIMIT", price: 0 }, "positive price"],
    [{ stoploss_enabled: true, stoploss_price: 0 }, "stop-loss trigger"],
    [{ stoploss_limit_price: 5, stoploss_price: 0 }, "trigger before its limit"],
    [{ stoploss_price: 90, stoploss_limit_price: 95 }, "BUY entry needs an exit limit at or below"],
    [{ transaction_type: "SELL", stoploss_price: 90, stoploss_limit_price: 85 }, "SELL entry needs it at or above"],
  ])("rejects %o", (patch, message) => {
    expect(validatePayloads([{ ...ok, ...patch } as any])).toContain(message);
  });
  it("accepts a valid order", () => expect(validatePayloads([ok])).toBeNull());
});

describe("submission", () => {
  const three = ["FIRST", "SECOND", "THIRD"].reduce<Selection[]>((acc, symbol) =>
    saveSelection(acc, { symbol, action: "BUY", exchange: "NFO" }, draft).list, []);

  it("places every saved order in order, using the saved details", async () => {
    const sent: string[] = [];
    const outcome = await submitSelections(three, async payload => { sent.push(payload.tradingsymbol); return { ok: true }; }, () => "id");
    expect(sent).toEqual(["FIRST", "SECOND", "THIRD"]);
    expect(outcome).toMatchObject({ remaining: [], error: null });
  });

  it("partial failure keeps the remaining orders and retries with the same request ID", async () => {
    let ids = 0;
    const seen: Record<string, string[]> = {};
    let failSecond = true;
    const send = async (payload: any) => {
      (seen[payload.tradingsymbol] ||= []).push(payload.requestId);
      if (payload.tradingsymbol === "SECOND" && failSecond) return { ok: false, error: "Rejected by broker" };
      return { ok: true };
    };
    const first = await submitSelections(three, send, () => `id-${++ids}`);
    expect(first.error).toBe("Rejected by broker");
    expect(first.remaining.map(item => item.symbol)).toEqual(["SECOND", "THIRD"]);
    failSecond = false;
    const second = await submitSelections(first.remaining, send, () => `id-${++ids}`);
    expect(second.remaining).toEqual([]);
    expect(seen.SECOND[0]).toBe(seen.SECOND[1]);
  });
});
