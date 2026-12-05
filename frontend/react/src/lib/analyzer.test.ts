import { describe, expect, it } from "vitest";
import {
  DAY_MS, RATE, YEAR_MS, analyze, buildLegs, compactInr, expiryMs, impliedVol, legLabel, niceStep, normCdf, optionPrice, pnlAt,
  type AnalyzerData, type Leg,
} from "./analyzer";

const NOW = Date.parse("2026-12-04T15:30:00+05:30");
const EXPIRY = "2026-12-29";

const leg = (kind: Leg["kind"], strike: number, quantity: number, average: number, extra: Partial<Leg> = {}): Leg => ({
  key: `${kind}${strike}${quantity}`, symbol: `X${strike}${kind}`, kind, strike, expiry: expiryMs(EXPIRY), lotSize: 75,
  quantity, average, ltp: average, booked: 0, pnl: 0, iv: 0.15, ...extra,
});

const pricing = { carry: RATE, booked: true };

describe("Black-Scholes", () => {
  it("normal CDF is accurate", () => {
    expect(normCdf(0)).toBeCloseTo(0.5, 7);
    expect(normCdf(1.96)).toBeCloseTo(0.975, 3);
    expect(normCdf(-1)).toBeCloseTo(0.158655, 5);
  });

  it("call and put satisfy put-call parity, and IV round-trips", () => {
    const years = 25 / 365;
    const call = optionPrice(25700, 25500, years, 0.12, "CE");
    const put = optionPrice(25700, 25500, years, 0.12, "PE");
    expect(call - put).toBeCloseTo(25700 - 25500 * Math.exp(-RATE * years), 6);
    expect(impliedVol(call, 25700, 25500, years, "CE")).toBeCloseTo(0.12, 4);
    expect(impliedVol(0.01, 25700, 20000, years, "PE")).not.toBeNull();
    expect(impliedVol(100, 25700, 25500, years, "CE")).toBeNull();      // below intrinsic: no IV
  });

  it("at expiry an option is worth its intrinsic value", () => {
    expect(optionPrice(26000, 25500, 0, 0.2, "CE")).toBe(500);
    expect(optionPrice(26000, 25500, 0, 0.2, "PE")).toBe(0);
  });
});

describe("analyze", () => {
  it("short straddle: limited profit, unlimited loss, two breakevens", () => {
    const legs = [leg("CE", 25000, -75, 300), leg("PE", 25000, -75, 280)];
    const result = analyze(legs, 25000, NOW, pricing);
    expect(result.maxProfit).toBeCloseTo((300 + 280) * 75, 0);
    expect(result.maxLoss).toBeNull();
    expect(result.breakevens).toHaveLength(2);
    expect(result.breakevens[0]).toBeCloseTo(25000 - 580, 0);
    expect(result.breakevens[1]).toBeCloseTo(25000 + 580, 0);
    expect(result.pop!).toBeGreaterThan(0.3);
    expect(result.pop!).toBeLessThan(0.9);
    expect(result.greeks.theta).toBeGreaterThan(0);             // short options earn time decay
    expect(result.greeks.vega).toBeLessThan(0);
  });

  it("bull call spread: both sides limited", () => {
    const legs = [leg("CE", 25000, 75, 300), leg("CE", 25500, -75, 120)];
    const result = analyze(legs, 25200, NOW, pricing);
    expect(result.maxLoss).toBeCloseTo(-180 * 75, 0);
    expect(result.maxProfit).toBeCloseTo((500 - 180) * 75, 0);
    expect(result.breakevens.map(Math.round)).toEqual([25180]);
    expect(result.greeks.delta).toBeGreaterThan(0);
  });

  it("long future: unlimited profit, loss limited to the price going to zero", () => {
    const result = analyze([leg("FUT", 0, 30, 64000)], 64100, NOW, pricing);
    expect(result.maxProfit).toBeNull();
    expect(result.maxLoss).toBeCloseTo(-64000 * 30, 0);
    expect(result.greeks.delta).toBeCloseTo(30 * Math.exp(RATE * ((expiryMs(EXPIRY) - NOW) / YEAR_MS)), 1);
  });

  it("booked profit of closed legs shifts the whole curve only when asked", () => {
    const legs = [leg("FUT", 0, 30, 64000), leg("CE", 65000, 0, 0, { booked: 5000 })];
    expect(pnlAt(legs, 64000, expiryMs(EXPIRY), pricing)).toBeCloseTo(5000, 6);
    expect(pnlAt(legs, 64000, expiryMs(EXPIRY), { ...pricing, booked: false })).toBeCloseTo(0, 6);
  });

  it("theta is one day of decay", () => {
    const legs = [leg("CE", 25000, -75, 300)];
    const tomorrow = pnlAt(legs, 25000, NOW + DAY_MS, { carry: RATE, booked: false });
    expect(analyze(legs, 25000, NOW, pricing).greeks.theta).toBeCloseTo(tomorrow - pnlAt(legs, 25000, NOW, { carry: RATE, booked: false }), 6);
  });
});

describe("buildLegs", () => {
  const data: AnalyzerData = {
    underlying: "NIFTY", exchange: "NFO", spot: 25700, oi: [],
    instruments: {
      NIFTY26DECFUT: { type: "FUT", strike: null, expiry: EXPIRY, lotSize: 75, ltp: 25850 },
      NIFTY26DEC25000CE: { type: "CE", strike: 25000, expiry: EXPIRY, lotSize: 75, ltp: 850 },
      NIFTY26DEC26200CE: { type: "CE", strike: 26200, expiry: EXPIRY, lotSize: 75, ltp: 140 },
    },
  };

  it("reads the live price, backs out IV and the carry, and keeps booked profit", () => {
    const { legs, carry } = buildLegs([
      { tradingsymbol: "NIFTY26DECFUT", quantity: 75, average_price: 25600, last_price: 25840, pnl: 18000 },
      { tradingsymbol: "NIFTY26DEC25000CE", quantity: -75, average_price: 720, last_price: 850, pnl: -9750 },
      { tradingsymbol: "NIFTY26DEC26200CE", quantity: 0, average_price: 0, last_price: 140, pnl: 1200 },
      { tradingsymbol: "UNKNOWN", quantity: 10, pnl: 5 },
    ], data, NOW);
    expect(legs.map(item => item.symbol)).toEqual(["NIFTY26DECFUT", "NIFTY26DEC25000CE", "NIFTY26DEC26200CE"]);
    expect(legs[0].booked).toBeCloseTo(18000 - 240 * 75, 6);
    expect(legs[1].booked).toBeCloseTo(0, 6);
    expect(legs[2].booked).toBe(1200);
    expect(carry).toBeCloseTo(Math.log(25850 / 25700) / ((expiryMs(EXPIRY) - NOW) / YEAR_MS), 6);
    expect(optionPrice(25700, 25000, (expiryMs(EXPIRY) - NOW) / YEAR_MS, legs[1].iv, "CE", carry)).toBeCloseTo(850, 2);
    // "Today" on the chart equals the live P&L of the open legs plus booked profit.
    // Future at its live 25,850 (+18,750), call at its live 850 (−9,750), plus 1,200 booked on the closed call.
    expect(pnlAt(legs, 25700, NOW, { carry, booked: true })).toBeCloseTo(18750 - 9750 + 1200, 0);
  });
});

describe("labels", () => {
  it("writes legs and amounts like a broker", () => {
    expect(legLabel(leg("CE", 25000, -150, 1))).toBe("2 x 29 DEC 25,000 CE");
    expect(legLabel(leg("FUT", 0, 75, 1))).toBe("1 x 29 DEC FUT");
    expect(legLabel(leg("PE", 25400, 0, 1))).toBe("Closed 29 DEC 25,400 PE");
    expect(compactInr(-150000)).toBe("-1.5L");
    expect(compactInr(20_000_000)).toBe("2Cr");
    expect(compactInr(50000)).toBe("50K");
    expect(niceStep(25700)).toBe(500);
    expect(niceStep(4321)).toBe(50);
  });
});
