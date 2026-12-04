import { describe, expect, it } from "vitest";
import { atmIv, compactVolume, isItm, maxOi, oiLakh, putCallRatio, searchUnderlyings, spotMarkerIndex, syntheticFuture } from "./optionChain";
import type { OptionChainData } from "./types";

const row = (strike: number, call: number, put: number, extra: Partial<OptionChainData["rows"][number]> = {}) =>
  ({ strike, call: { ltp: call, oi: 100000, iv: 12 }, put: { ltp: put, oi: 150000, iv: 14 }, ...extra });

describe("option chain page", () => {
  const rows = [row(25600, 140, 40), row(25650, 105, 55, { atm: true }), row(25700, 75, 80)];

  it("shades calls below spot and puts above it", () => {
    expect(isItm(25600, 25660, "call")).toBe(true);
    expect(isItm(25700, 25660, "call")).toBe(false);
    expect(isItm(25700, 25660, "put")).toBe(true);
    expect(isItm(25600, 25660, "put")).toBe(false);
  });

  it("places the spot marker between the strikes around spot", () => {
    expect(spotMarkerIndex(rows, 25660)).toBe(2);
    expect(spotMarkerIndex(rows, 25500)).toBe(0);
    expect(spotMarkerIndex(rows, 26000)).toBe(3);
  });

  it("summarises OI, PCR, synthetic future and ATM IV", () => {
    expect(maxOi(rows, "put")).toBe(150000);
    expect(putCallRatio(rows)).toBeCloseTo(1.5);
    expect(putCallRatio([])).toBeNull();
    expect(syntheticFuture(rows)).toBe(25700);
    expect(atmIv(rows)).toBe(13);
  });

  it("ranks underlyings for the search box", () => {
    const list = [
      { symbol: "NIFTY", exchange: "NFO", label: "Nifty 50", kind: "index" as const },
      { symbol: "BANKNIFTY", exchange: "NFO", label: "Bank Nifty", kind: "index" as const },
      { symbol: "APARINDS", exchange: "NFO", label: "APARINDS", kind: "stock" as const },
      { symbol: "PAGEIND", exchange: "NFO", label: "PAGEIND", kind: "stock" as const },
      { symbol: "PAYTM", exchange: "NFO", label: "PAYTM", kind: "stock" as const },
      { symbol: "M&M", exchange: "NFO", label: "M&M", kind: "stock" as const },
    ];
    expect(searchUnderlyings(list, "").map(item => item.symbol)).toEqual(["NIFTY", "BANKNIFTY"]);
    expect(searchUnderlyings(list, "pa").map(item => item.symbol)).toEqual(["PAGEIND", "PAYTM", "APARINDS"]);
    expect(searchUnderlyings(list, "nifty").map(item => item.symbol)).toEqual(["NIFTY", "BANKNIFTY"]);
    expect(searchUnderlyings(list, "bank nifty")[0].symbol).toBe("BANKNIFTY");
    expect(searchUnderlyings(list, "m&m")[0].symbol).toBe("M&M");
    expect(searchUnderlyings(list, "zzz")).toEqual([]);
  });

  it("formats OI in lakh and volume compactly", () => {
    expect(oiLakh(2470000)).toBe("24.7");
    expect(oiLakh(null)).toBe("—");
    expect(compactVolume(1234567)).toBe("12.3L");
    expect(compactVolume(4500)).toBe("4.5K");
  });
});
