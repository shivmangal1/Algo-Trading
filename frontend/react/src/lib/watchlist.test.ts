import { expect, test } from "vitest";
import { filterItems, isTriggered, levelError, levelToPercent, percentToLevel, watchlistCsv, type WatchItem } from "./watchlist";

const item = (extra: Partial<WatchItem> = {}): WatchItem => ({
  id: "1", symbol: "SBIN", exchange: "NSE", name: "STATE BANK OF INDIA", added: "2026-12-14T10:00:00+05:30", above: 110, below: 90, freq: "every",
  notes: "", status: "active", hits: 0, lastHit: null, price: 100, change: 1, changePct: 1, volume: 5, ...extra,
});

test("price and percent boxes convert both ways", () => {
  expect(percentToLevel("10", 1000, "above")).toBe("1100.00");
  expect(percentToLevel("10", 1000, "below")).toBe("900.00");
  expect(levelToPercent("1100", 1000, "above")).toBe("10");
  expect(levelToPercent("900", 1000, "below")).toBe("10");
  expect(percentToLevel("", 1000, "above")).toBe("");
  expect(levelToPercent("1100", null, "above")).toBe("");
});

test("levels must sit on the right side of the price", () => {
  expect(levelError("110", "90", 100)).toBe("");
  expect(levelError("", "", 100)).toBe("");
  expect(levelError("99", "", 100)).toContain("higher than the current price");
  expect(levelError("", "101", 100)).toContain("lower than the current price");
  expect(levelError("90", "95", null)).toContain("higher than the below price");
  expect(levelError("abc", "", 100)).toContain("number");
});

test("triggered while the price is past a level, or after a one-time alert", () => {
  expect(isTriggered(item())).toBe(false);
  expect(isTriggered(item({ price: 200 }))).toBe(true);
  expect(isTriggered(item({ price: 1 }))).toBe(true);
  expect(isTriggered(item({ price: 200, above: null }))).toBe(false);
  expect(isTriggered(item({ status: "triggered" }))).toBe(true);
});

test("search and filters", () => {
  const items = [item(), item({ id: "2", symbol: "TCS", name: "", change: -2, hits: 1, status: "triggered" })];
  expect(filterItems(items, "state bank", "all").map(row => row.symbol)).toEqual(["SBIN"]);
  expect(filterItems(items, "", "down").map(row => row.symbol)).toEqual(["TCS"]);
  expect(filterItems(items, "", "alerts").map(row => row.symbol)).toEqual(["SBIN"]);
  expect(filterItems(items, "", "triggered").map(row => row.symbol)).toEqual(["TCS"]);
});

test("csv quotes text, keeps negative numbers and defuses formulas", () => {
  const line = watchlistCsv([item({ change: -2, notes: '=HYPERLINK("x"), buy' })]).split("\r\n")[1];
  expect(line).toContain(",-2,");
  expect(line).toContain(`"'=HYPERLINK(""x""), buy"`);
});
