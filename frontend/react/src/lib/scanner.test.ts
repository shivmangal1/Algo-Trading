import { describe, expect, it } from "vitest";
import { DEFAULT_SORT, crore, indianInteger, nextSort, scanProgress, signedPercent, visibleMatches, type ScanMatch } from "./scanner";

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
  });
});
