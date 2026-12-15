import { expect, test } from "vitest";
import { lastSessionClose, priceAge } from "./paperbot";

const ist = (text: string) => new Date(`${text}+05:30`);
const live = (time: string) => ({ time, spot: 0, unrealized: 0, equity: 0 });

test("the last session close skips weekends and waits for 3:20 pm", () => {
  expect(lastSessionClose(ist("2026-12-16T01:24:00"))).toEqual(ist("2026-12-15T15:20:00"));   // Wed night -> Tue
  expect(lastSessionClose(ist("2026-12-16T16:00:00"))).toEqual(ist("2026-12-16T15:20:00"));
  expect(lastSessionClose(ist("2026-12-14T08:00:00"))).toEqual(ist("2026-12-11T15:20:00"));   // Mon morning -> Fri
});

test("a week-old mark is stale, last session's close is not", () => {
  const night = ist("2026-12-16T01:24:00");
  expect(priceAge(live("2026-12-08T15:28:42"), night)).toMatchObject({ stale: true });
  expect(priceAge(live("2026-12-08T15:28:42"), night).text).toContain("8 Dec");
  expect(priceAge(live("2026-12-15T15:29:00"), night)).toMatchObject({ stale: false, text: "closing prices of 15 Dec" });
  expect(priceAge(null, night).stale).toBe(true);
});

test("during market hours prices must be under 5 minutes old", () => {
  const noon = ist("2026-12-16T12:00:00");
  expect(priceAge(live("2026-12-16T11:58:00"), noon).stale).toBe(false);
  expect(priceAge(live("2026-12-16T11:50:00"), noon).stale).toBe(true);
});
