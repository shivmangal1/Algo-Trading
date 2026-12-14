/** One index of the dashboard strip (/api/market-overview). */
export interface IndexQuote { label: string; last: number | null; change: number | null; changePct: number | null }
export interface Mood { label: "Bullish" | "Bearish" | "Neutral"; up: number; count: number; position: number }

/**
 * A simple reading of today: the average % change of the indices, VIX left out.
 * Bullish above +0.3% with most indices up, Bearish below -0.3% with most down, else Neutral.
 * `position` places the gauge marker: 0 = -1% or lower, 100 = +1% or higher.
 */
export function marketMood(quotes: IndexQuote[]): Mood | null {
  const changes = quotes.filter(item => item.label !== "INDIA VIX" && item.changePct != null).map(item => item.changePct!);
  if (!changes.length) return null;
  const average = changes.reduce((sum, value) => sum + value, 0) / changes.length;
  const up = changes.filter(value => value > 0).length;
  const down = changes.filter(value => value < 0).length;
  const label = average > 0.3 && up > changes.length / 2 ? "Bullish" : average < -0.3 && down > changes.length / 2 ? "Bearish" : "Neutral";
  return { label, up, count: changes.length, position: Math.round((Math.max(-1, Math.min(1, average)) + 1) * 50) };
}
