import { describe, expect, it } from "vitest";
import {
  DEFAULT_SORT, crore, durationText, indianInteger, matchesCsv, nextSort, scanProgress, secondsLeft, signedPercent, tradingViewSymbol,
  tradingViewUrl, visibleMatches,
  type ScanMatch,
} from "./scanner";

const row = (symbol: string, name: string, change_pct: number, rs: number | null): ScanMatch => ({
  symbol, name, change_pct, rs, close: 100, volume: 1, sma50: 0, sma200: 0, turnover50: 0, turnover100: 0,
  atr1: 0, atr20: 0, atr100: 0, range_position: 0,
});

const rows = [row("SBIN", "State Bank of India", 1.2, 0.1), row("RBLBANK", "RBL Bank", 4.5, null), row("TCS", "Tata Consultancy", 2.0, 0.3)];

describe("visibleMatches", () => {
  it("sorts by % change, largest first, by default", () => {
    expect(visibleMatches(rows, "", DEFAULT_SORT).map(r => r.symbol)).toEqual(["RBLBANK", "TCS", "SBIN"]);
  });

  it("filters by symbol or company name, ignoring case", () => {
    expect(visibleMatches(rows, "bank", DEFAULT_SORT).map(r => r.symbol)).toEqual(["RBLBANK", "SBIN"]);
    expect(visibleMatches(rows, "tc", DEFAULT_SORT).map(r => r.symbol)).toEqual(["TCS"]);
  });

  it("keeps missing RS last in both directions", () => {
    expect(visibleMatches(rows, "", { key: "rs", direction: "desc" }).map(r => r.symbol)).toEqual(["TCS", "SBIN", "RBLBANK"]);
    expect(visibleMatches(rows, "", { key: "rs", direction: "asc" }).map(r => r.symbol)).toEqual(["SBIN", "TCS", "RBLBANK"]);
  });

  it("sorts zones strongest first, unlabelled last", () => {
    const zoned = [
      { ...rows[0], zone: "Mild Bullish" as const }, { ...rows[1], zone: null }, { ...rows[2], zone: "Super Bullish" as const },
      { ...row("ITC", "ITC", 1, 0), zone: "Bullish" as const },
    ];
    expect(visibleMatches(zoned, "", { key: "zone", direction: "desc" }).map(r => r.symbol)).toEqual(["TCS", "ITC", "SBIN", "RBLBANK"]);
  });

  it("sorts text A to Z and does not change the input", () => {
    const copy = [...rows];
    expect(visibleMatches(rows, "", { key: "symbol", direction: "asc" }).map(r => r.symbol)).toEqual(["RBLBANK", "SBIN", "TCS"]);
    expect(rows).toEqual(copy);
  });
});

describe("nextSort", () => {
  it("flips the same column and starts new ones sensibly", () => {
    expect(nextSort(DEFAULT_SORT, "change_pct")).toEqual({ key: "change_pct", direction: "asc" });
    expect(nextSort(DEFAULT_SORT, "symbol")).toEqual({ key: "symbol", direction: "asc" });
    expect(nextSort(DEFAULT_SORT, "rs")).toEqual({ key: "rs", direction: "desc" });
  });
});

describe("formatting", () => {
  it("formats numbers the Indian way", () => {
    expect(indianInteger(12345678)).toBe("1,23,45,678");
    expect(indianInteger(null)).toBe("—");
    expect(crore(2_000_000_000)).toBe("200.0");
    expect(signedPercent(2.345)).toBe("+2.35%");
    expect(signedPercent(-0.5)).toBe("-0.50%");
  });

  it("reports progress as a whole percent", () => {
    expect(scanProgress({ done: 0, total: 0 })).toBe(0);
    expect(scanProgress({ done: 109, total: 218 })).toBe(50);
    expect(scanProgress({ done: 0, total: 3161, phase: "prices" })).toBe(2);   // quick price check: just started
  });
});

describe("time left", () => {
  const start = "2026-12-07T15:45:00+05:30";
  const at = (seconds: number) => new Date(start).getTime() + seconds * 1000;

  it("estimates from the pace of the history phase", () => {
    expect(secondsLeft({ phase: "history", done: 100, total: 1200, startedAt: start }, at(40))).toBe(440);
    expect(durationText(440)).toBe("about 7 min");
    expect(durationText(30)).toBe("less than a minute");
  });

  it("gives no estimate before there is a pace", () => {
    expect(secondsLeft({ phase: "prices", done: 0, total: 3161, startedAt: start }, at(2))).toBeNull();
    expect(secondsLeft({ phase: "history", done: 2, total: 1200, startedAt: start }, at(2))).toBeNull();
  });
});

describe("TradingView links", () => {
  it("opens the saved layout on the NSE symbol", () => {
    expect(tradingViewUrl("TATACHEM")).toBe("https://in.tradingview.com/chart/lhZg6SHb/?symbol=NSE%3ATATACHEM");
    expect(tradingViewUrl("M&M", "W")).toBe("https://in.tradingview.com/chart/lhZg6SHb/?symbol=NSE%3AM_M&interval=W");
    expect(tradingViewSymbol("J&KBANK")).toBe("NSE:J_KBANK");
    expect(tradingViewSymbol("BAJAJ-AUTO")).toBe("NSE:BAJAJ_AUTO");
    expect(tradingViewSymbol("360ONE")).toBe("NSE:360ONE");
  });
});

describe("matchesCsv", () => {
  it("writes one line per stock, quoting names with commas", () => {
    const csv = matchesCsv([{ ...row("TATACHEM", "Tata Chemicals, Ltd", 7.99, 0.12), fno: true },
      { ...row("SYNCOMF", "Syncom Formulations", 11.88, null), fno: false }], 123);
    const lines = csv.split("\n");
    expect(lines[0]).toContain("RS-123 %");
    expect(lines[1]).toBe('TATACHEM,"Tata Chemicals, Ltd",100.00,7.99,1,0.0,,,12.00,,Yes');
    expect(lines[2].endsWith(",No")).toBe(true);
  });
});
