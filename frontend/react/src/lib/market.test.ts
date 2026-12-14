import { expect, test } from "vitest";
import { marketMood } from "./market";

const quotes = (...changes: (number | null)[]) => changes.map((changePct, index) => ({ label: `I${index}`, last: 100, change: changePct, changePct }));

test("market mood follows the average change and how many indices agree", () => {
  expect(marketMood(quotes(0.5, 0.6, 0.4, -0.1))).toMatchObject({ label: "Bullish", up: 3, count: 4 });
  expect(marketMood(quotes(-0.5, -0.6, -0.4, 0.1))).toMatchObject({ label: "Bearish", up: 1 });
  expect(marketMood(quotes(0.2, 0.1, -0.2, 0))?.label).toBe("Neutral");
  expect(marketMood(quotes(3, -0.1, -0.1, -0.1))?.label).toBe("Neutral");      // one big mover is not a bullish market
});

test("market mood ignores VIX and missing prices, and keeps the marker on the gauge", () => {
  expect(marketMood([{ label: "INDIA VIX", last: 15, change: 1, changePct: 7 }])).toBeNull();
  expect(marketMood(quotes(null))).toBeNull();
  expect(marketMood(quotes(5, 5))?.position).toBe(100);
});
