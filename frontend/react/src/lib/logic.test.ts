import { describe, expect, it } from "vitest";
import { applyPositionLtps, currentPnlRows, filterAndSort, groupPositions, parseBookTimestamp, positionUnderlying, stabilizeBooks, venueRows } from "./books";
import { csvLooksLikeEquityScreener, instrumentsToCsv, parseInstrumentCsv, tradeBookCsv } from "./csv";
import { marketSession, signedMoney } from "./format";
import {
  buildBacktestPayload, buildStrategyPayload, ExpiryCache, initialBacktestForm, initialStrategyForm, stopLossSummary, strategyCardView,
} from "./strategy";

describe("position groups", () => {
  it("finds the underlying of monthly, weekly and futures contracts", () => {
    const of = (tradingsymbol: string) => positionUnderlying({ tradingsymbol });
    expect(of("NIFTY24DEC24500PE")).toBe("NIFTY");
    expect(of("NIFTY2612324500CE")).toBe("NIFTY");
    expect(of("BANKNIFTY24DECFUT")).toBe("BANKNIFTY");
    expect(of("NIFTYNXT5024DEC70000CE")).toBe("NIFTYNXT50");
    expect(of("SENSEX24D1081000PE")).toBe("SENSEX");
    expect(of("M&M24DECFUT")).toBe("M&M");
    expect(of("RELIANCE")).toBe("RELIANCE");
  });

  it("keeps Kotak rows on the Kotak page and everything else in Trading books", () => {
    const rows = [
      { tradingsymbol: "NIFTY24DEC24500CE", source: "Zerodha Live" },
      { tradingsymbol: "NIFTY24DEC24500PE", source: "Kotak Live" },
      { tradingsymbol: "NIFTY24DEC24000PE", source: "Paper" },
      { tradingsymbol: "NIFTY24DEC23500PE", source: "Strategy Pending" },
    ];
    expect(venueRows(rows, "kotak").map(row => row.source)).toEqual(["Kotak Live"]);
    expect(venueRows(rows, "main").map(row => row.source)).toEqual(["Zerodha Live", "Paper", "Strategy Pending"]);
  });

  it("totals quantity and P&L per underlying and exchange, sorted by name", () => {
    const groups = groupPositions([
      { tradingsymbol: "NIFTY24DECFUT", exchange: "NFO", quantity: 65, pnl: 100 },
      { tradingsymbol: "BANKNIFTY24DEC52000CE", exchange: "NFO", quantity: -30, pnl: -50 },
      { tradingsymbol: "NIFTY24DEC24500CE", exchange: "NFO", quantity: -65, pnl: 25 },
      { tradingsymbol: "NIFTY24DEC24000PE", exchange: "NFO", quantity: 0, pnl: 10 },
    ]);
    expect(groups.map(group => [group.name, group.rows.length, group.quantity, group.pnl, group.open]))
      .toEqual([["BANKNIFTY", 1, -30, -50, 1], ["NIFTY", 3, 0, 135, 2]]);
  });
});

describe("book timestamps", () => {
  it("treats naive broker times as IST and validates the calendar", () => {
    expect(parseBookTimestamp("2026-10-13 09:15:00")?.toISOString()).toBe("2026-10-13T03:45:00.000Z");
    expect(parseBookTimestamp("13-Oct-2026 09:15:00")?.toISOString()).toBe("2026-10-13T03:45:00.000Z");
    expect(parseBookTimestamp("2026-10-13T09:15:00Z")?.toISOString()).toBe("2026-10-13T09:15:00.000Z");
    expect(parseBookTimestamp("2026-02-30 09:15:00")).toBeNull();
    expect(parseBookTimestamp("")).toBeNull();
  });
});

describe("books", () => {
  const books = stabilizeBooks({
    positions: [
      { source: "Paper", tradingsymbol: "B", exchange: "NFO", quantity: 10, average_price: 100, pnl: 0, realised: 5, instrument_token: 2 },
      { source: "Zerodha Live", tradingsymbol: "A", exchange: "NFO", quantity: -5, average_price: 50, pnl: 0, instrument_token: 1 },
    ],
    orders: [{ order_id: "1", order_timestamp: "2026-10-13 09:15:00" }, { order_id: "2", order_timestamp: "2026-10-13 10:15:00" }],
    trades: [],
    totalPnl: 0, liveUnrealizedPnl: 0, paperUnrealizedPnl: 0,
  });

  it("sorts orders newest first", () => expect(books.orders.map(row => row.order_id)).toEqual(["2", "1"]));

  it("live prices update position P&L and the live/paper totals", () => {
    const next = applyPositionLtps(books, { 1: { last_price: 48 }, 2: { last_price: 101 } });
    const paper = next.positions.find(row => row.tradingsymbol === "B")!;
    expect(paper.pnl).toBe(15);
    expect(next.liveUnrealizedPnl).toBe(10);
    expect(next.paperUnrealizedPnl).toBe(15);
    expect(next.totalPnl).toBe(25);
  });

  it("P&L rows merge realized history with open positions", () => {
    const rows = currentPnlRows({ ...books, pnlRows: [{ source: "Paper", broker_id: "", exchange: "NFO", tradingsymbol: "B", product: "", realized: 20 }] });
    const b = rows.find(row => row.tradingsymbol === "B")!;
    expect([b.realized, b.unrealized, b.total]).toEqual([20, -5, 15]);
  });

  it("search matches symbol or exchange, sort toggles direction", () => {
    expect(filterAndSort(books.positions, "nfo", null, "positions")).toHaveLength(2);
    expect(filterAndSort(books.positions, "", { key: "quantity", direction: "asc" }, "positions").map(row => row.tradingsymbol)).toEqual(["A", "B"]);
  });
});

describe("csv", () => {
  it("parses strategy symbol lists with the same rules", () => {
    expect(parseInstrumentCsv("symbol,lots\nNIFTY,2\nBANKNIFTY,", "FNO", 1, "NRML", 7)).toEqual([
      { symbol: "NIFTY", lots: 2, product: "NRML", exchange: "NSE", expiry: "" },
      { symbol: "BANKNIFTY", lots: 1, product: "NRML", exchange: "NSE", expiry: "" },
    ]);
    expect(() => parseInstrumentCsv("name\nX", "FNO", 1, "NRML", 7)).toThrow("symbol column");
    expect(() => parseInstrumentCsv("symbol,product\nX,CNC", "FNO", 1, "NRML", 7)).toThrow("NRML or MIS");
    expect(() => parseInstrumentCsv("symbol,exchange\nX,NFO", "EQUITY", 1, "CNC", 200)).toThrow("NSE or BSE");
    expect(() => parseInstrumentCsv("symbol\nA\nB", "EQUITY", 1, "CNC", 1)).toThrow("maximum of 1");
    expect(parseInstrumentCsv("symbol,enabled\nA,no\nB,yes", "EQUITY", 1, "CNC", 200).map(row => row.symbol)).toEqual(["B"]);
  });

  it("recognises screener exports and round-trips saved instruments", () => {
    expect(csvLooksLikeEquityScreener("Stock Name,Symbol,Close\nX,X,1")).toBe(true);
    expect(csvLooksLikeEquityScreener("symbol,lots\nX,1")).toBe(false);
    expect(instrumentsToCsv([{ equitySymbol: "TCS", equityExchange: "NSE", quantity: 5, equityProduct: "CNC" }], "EQUITY"))
      .toBe("symbol,exchange,quantity,product\nTCS,NSE,5,CNC");
  });

  it("builds the fallback trade CSV for one IST day only", () => {
    const csv = tradeBookCsv([{ fill_timestamp: "2026-10-13 09:15:00", tradingsymbol: "A" }, { fill_timestamp: "2026-10-12 09:15:00", tradingsymbol: "B" }], "2026-10-13");
    expect(csv.split("\r\n")).toHaveLength(2);
    expect(csv).toContain('"A"');
  });
});

describe("strategy form payloads", () => {
  it("F&O start payload matches the original form submission", () => {
    const form = initialStrategyForm("NIFTY50", "FNO", undefined, () => "");
    const payload = buildStrategyPayload({ ...form, stopLossAmountEnabled: true, stopLossAmount: "40" }, [], 3);
    expect(payload).toEqual({
      strategyKey: "NIFTY50", scope: "FNO", strategyType: "sell", timeframe: "5", emaLength: 50, quantity: "1", product: "NRML",
      startTime: "09:15", entryCutoffTime: "15:00", mode: "paper", selectedScript: "NIFTY50", sellOptionSelection: "ATM",
      strikeSelection: "ATM", strikePrice: "", expiry: "", soldOptionType: "CE", soldOptionAction: "SELL",
      hedgePremiumPercent: 10, stoplossHedgePremiumPercent: 40, activeBrokerId: 3, timeframes: [5], stopLossPercent: 0,
      stopLossAmountEnabled: true, stopLossAmount: 40, placeOrder: true, forceRefresh: false, trailingEnabled: false,
    });
  });

  it("Equity payload omits F&O-only fields and includes the instrument list", () => {
    const form = initialStrategyForm("EQUITY", "EQUITY", undefined, () => "");
    const rows = [{ symbol: "TCS", lots: 5, product: "CNC", exchange: "NSE", expiry: "" }];
    const payload = buildStrategyPayload(form, rows, 3);
    expect(payload).not.toHaveProperty("selectedScript");
    expect(payload).not.toHaveProperty("hedgePremiumPercent");
    expect(payload).toMatchObject({ product: "CNC", instruments: rows, stopLossAmountEnabled: false });
  });

  it("prefills from the saved run only when the scope matches", () => {
    const saved = { scope: "FNO" as const, emaLength: 21, timeframes: [15], strikeSelection: "OTM", strikeSteps: 2, mode: "live" as const };
    expect(initialStrategyForm("NIFTY50", "FNO", saved, () => "")).toMatchObject({ emaLength: "21", timeframe: "15", sellOptionSelection: "2OTM", mode: "live" });
    expect(initialStrategyForm("EQUITY", "EQUITY", saved, () => "")).toMatchObject({ emaLength: "50", mode: "paper" });
  });

  it("backtest payload sends numbers and only the fields for its segment", () => {
    const fno = buildBacktestPayload(initialBacktestForm("FNO", undefined, "2026-10-13"), 3);
    expect(fno).toMatchObject({ scope: "FNO", selectedScript: "NIFTY50", startDate: "2026-09-13", endDate: "2026-10-13", timeframe: 5, stopLossPercent: 2, quantity: 1 });
    expect(fno).not.toHaveProperty("symbol");
    const equity = buildBacktestPayload({ ...initialBacktestForm("EQUITY", undefined, "2026-10-13"), symbol: "TCS" }, null);
    expect(equity).toMatchObject({ scope: "EQUITY", exchange: "NSE", symbol: "TCS" });
    expect(equity).not.toHaveProperty("selectedScript");
  });
});

describe("strategy cards", () => {
  const slots = { NIFTY50: { label: "F&O", underlying: "NIFTY", token: "1", exchange: "NFO" } };
  const data = (run: any) => ({ brokers: [], indexes: {}, levels: {}, strategies: { NIFTY50: run } });

  it("an idle slot can start and cannot stop or exit", () => {
    const view = strategyCardView("NIFTY50", "FNO", data(undefined), {}, slots);
    expect(view).toMatchObject({ statusText: "Inactive", canStart: true, canStop: false, canExit: false, summary: "Ready to configure" });
  });

  it("a running slot can stop and exit, not start; order errors are surfaced", () => {
    const view = strategyCardView("NIFTY50", "FNO", data({ active: true, status: "running", config: { scope: "FNO", mode: "live", executionBroker: "kotak" }, lastOrderError: "Margin", logs: [] }), {}, slots);
    expect(view).toMatchObject({ statusText: "running", canStart: false, canStop: true, canExit: true, modeText: "Live · Kotak Neo", summary: "Order rejected", detail: "Kotak Neo: Margin" });
  });

  it("an equity run blocks the F&O slot without enabling its stop", () => {
    const view = strategyCardView("NIFTY50", "FNO", data({ active: true, status: "running", config: { scope: "EQUITY" }, logs: [] }), {}, slots);
    expect(view).toMatchObject({ statusText: "Equity active", canStart: false, canStop: false, canExit: false });
  });

  it("stop-loss tile reports hits and single stops", () => {
    const withStops = (stopLosses: any[]) => data({ active: true, config: {}, logs: [], stopLosses });
    expect(stopLossSummary(withStops([{ active: true, kind: "STOPLOSS_STRADDLE", value: 1 }])).value).toBe("HIT");
    expect(stopLossSummary(withStops([{ active: true, kind: "DIRECTIONAL", value: 24500, direction: "BULLISH" }]))).toMatchObject({ value: "24,500.00", detail: "BULLISH futures trigger" });
  });
});

describe("expiry cache", () => {
  it("shares in-flight requests, serves cached lists and retries after failure", async () => {
    let calls = 0;
    let fail = true;
    const cache = new ExpiryCache(async () => { calls++; if (fail) throw new Error("down"); return { expiries: ["27OCT2026"] }; }, Date.now, () => "2026-10-13");
    await expect(cache.load("NIFTY50", 1)).rejects.toThrow("down");
    fail = false;
    await Promise.all([cache.load("NIFTY50", 1), cache.load("NIFTY50", 1)]);
    expect(calls).toBe(2);
    expect(cache.cached("NIFTY50", 1)).toEqual(["27OCT2026"]);
    expect(cache.cached("NIFTY50", 2)).toBeUndefined();
  });
});

describe("formatting", () => {
  it("signs money and knows market hours in IST", () => {
    expect(signedMoney(-1234.5)).toBe("−₹1,234.50");
    expect(signedMoney(10)).toBe("+₹10.00");
    expect(marketSession(new Date("2026-10-13T04:00:00Z")).open).toBe(true);
    expect(marketSession(new Date("2026-10-13T10:30:00Z")).open).toBe(false);
    expect(marketSession(new Date("2026-10-11T05:00:00Z")).label).toBe("Weekend");
  });
});
