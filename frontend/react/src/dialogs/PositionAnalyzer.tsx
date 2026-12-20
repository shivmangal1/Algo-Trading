import { useCallback, useEffect, useMemo, useState } from "react";
import { IconRefresh } from "../components/icons";
import { PayoffChart } from "../components/PayoffChart";
import { Alert, Overlay, Segmented, Spinner, Switch } from "../components/ui";
import { api } from "../lib/api";
import {
  DAY_MS, YEAR_MS, analyze, buildLegs, istDateTime, legLabel, niceStep, pnlAt, sdPrice,
  type AnalyzerData, type Leg,
} from "../lib/analyzer";
import { analyzableGroups, bookModeRows, groupPositions, venueRows, type BookVenue } from "../lib/books";
import { pnlTone, signedMoney } from "../lib/format";
import type { BookRow } from "../lib/types";
import { useStore } from "../state/store";

const REFRESH_MS = 30_000;

const num = (value: number, digits = 0) => value.toLocaleString("en-IN", { maximumFractionDigits: digits, minimumFractionDigits: digits });
const percentOf = (value: number, base: number) => `${value >= base ? "+" : ""}${(((value - base) / base) * 100).toFixed(1)}%`;

function Metric({ label, value, tone, hint }: { label: string; value: string; tone?: string; hint?: string }) {
  return (
    <div className="pa-metric" title={hint}>
      <span>{label}</span>
      <strong className={tone}>{value}</strong>
    </div>
  );
}

function LegList({ legs, included, onToggle, onAll }: { legs: Leg[]; included: Set<string>; onToggle: (key: string) => void; onAll: (on: boolean) => void }) {
  const all = legs.length > 0 && legs.every(leg => included.has(leg.key));
  const total = legs.filter(leg => included.has(leg.key)).reduce((sum, leg) => sum + leg.pnl, 0);
  return (
    <div className="pa-legs">
      <label className="pa-leg head">
        <input type="checkbox" checked={all} ref={node => { if (node) node.indeterminate = !all && legs.some(leg => included.has(leg.key)); }}
          onChange={event => onAll(event.target.checked)} />
        <span>F&amp;O contracts</span>
        <span className="numeric">P&amp;L</span>
      </label>
      {legs.map(leg => (
        <label key={leg.key} className={`pa-leg${leg.quantity === 0 ? " closed" : ""}`} title={leg.symbol}>
          <input type="checkbox" checked={included.has(leg.key)} onChange={() => onToggle(leg.key)} />
          <span>
            {leg.quantity !== 0 ? <b className={`pa-bs ${leg.quantity > 0 ? "buy" : "sell"}`}>{leg.quantity > 0 ? "B" : "S"}</b> : <b className="pa-bs">–</b>}
            {legLabel(leg)}
          </span>
          <span className={`numeric ${pnlTone(leg.pnl)}`}>{signedMoney(Math.round(leg.pnl))}</span>
        </label>
      ))}
      <div className="pa-leg total"><span />Total<span className={`numeric ${pnlTone(total)}`}>{signedMoney(Math.round(total))}</span></div>
    </div>
  );
}

function PayoffTable({ legs, carry, booked, spot, targetAt, expiryAt, range }: {
  legs: Leg[]; carry: number; booked: boolean; spot: number; targetAt: number; expiryAt: number; range: [number, number];
}) {
  let step = niceStep(spot);
  while ((range[1] - range[0]) / step > 30) step *= 2;
  const prices: number[] = [];
  for (let value = Math.ceil(range[0] / step) * step; value <= range[1]; value += step) prices.push(value);
  const nearest = prices.reduce((best, value) => (Math.abs(value - spot) < Math.abs(best - spot) ? value : best), prices[0]);
  return (
    <div className="table-wrap pa-table">
      <table className="data" aria-label="P&L at each price">
        <thead>
          <tr><th className="numeric">Price</th><th className="numeric">Change</th><th className="numeric">On {istDateTime(targetAt)}</th><th className="numeric">At expiry</th></tr>
        </thead>
        <tbody>
          {prices.map(value => {
            const target = pnlAt(legs, value, targetAt, { carry, booked });
            const expiry = pnlAt(legs, value, expiryAt, { carry, booked });
            return (
              <tr key={value} className={value === nearest ? "selected" : undefined}>
                <td className="numeric">{num(value, value < 1000 ? 2 : 0)}</td>
                <td className="numeric muted">{percentOf(value, spot)}</td>
                <td className={`numeric ${pnlTone(target)}`}>{signedMoney(Math.round(target))}</td>
                <td className={`numeric ${pnlTone(expiry)}`}>{signedMoney(Math.round(expiry))}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function PositionAnalyzer({ groupKey, paper, venue = "main" }: { groupKey: string; paper?: { title: string; rows: BookRow[]; data?: AnalyzerData; source?: string }; venue?: BookVenue }) {
  const { books, bookMode, brokerId, closeDialog } = useStore();
  const groups = useMemo(() => analyzableGroups(groupPositions(paper ? paper.rows
    : venueRows(bookModeRows(books.positions, venue === "kotak" ? "live" : bookMode), venue))), [paper, books.positions, bookMode, venue]);
  const [selectedKey, setSelectedKey] = useState(groupKey);
  const group = groups.find(item => item.key === selectedKey) || groups[0];

  const [data, setData] = useState<AnalyzerData | null>(null);
  const [fetchedAt, setFetchedAt] = useState(Date.now());
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [excluded, setExcluded] = useState<Set<string>>(new Set());
  const [booked, setBooked] = useState(true);
  const [view, setView] = useState<"chart" | "table">("chart");
  const [zoom, setZoom] = useState(1);
  const [targetPrice, setTargetPrice] = useState<number | null>(null);
  const [targetOffset, setTargetOffset] = useState(0);   // minutes after now

  const symbols = useMemo(() => [...new Set((group?.rows || []).map(row => String(row.tradingsymbol || "").toUpperCase()))].sort().join(","), [group]);

  const load = useCallback(async (quiet = false) => {
    if (!group || !symbols) return;
    if (paper?.data) {       // prices handed in by the caller (ICICI page): nothing to fetch
      setData(paper.data);
      setFetchedAt(Date.now());
      return;
    }
    if (!quiet) setLoading(true);
    try {
      const params = new URLSearchParams({ underlying: group.name, exchange: group.exchange, symbols });
      if (brokerId) params.set("brokerId", String(brokerId));
      const result = await api<AnalyzerData>(`/api/position-analyzer?${params}`);
      setData(result);
      setFetchedAt(Date.now());
      setError("");
    } catch (failure) {
      setError((failure as Error).message);
    } finally { setLoading(false); }
  }, [group?.key, symbols, brokerId, paper?.data]);  // eslint-disable-line react-hooks/exhaustive-deps

  // New underlying: start clean.
  useEffect(() => {
    setData(null); setExcluded(new Set()); setTargetPrice(null); setTargetOffset(0); setZoom(1);
  }, [group?.key]);
  useEffect(() => {
    load();
    const timer = window.setInterval(() => load(true), REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [load]);

  const now = fetchedAt;
  const built = useMemo(() => (data && group ? buildLegs(group.rows, data, now) : null), [data, group, now]);
  const allLegs = built?.legs || [];
  const legs = useMemo(() => allLegs.filter(leg => !excluded.has(leg.key)), [allLegs, excluded]);
  const carry = built?.carry || 0;
  const spot = data?.spot || 0;
  const pricing = { carry, booked };
  const result = useMemo(() => (spot && legs.length ? analyze(legs, spot, now, pricing) : null), [legs, spot, now, carry, booked]);  // eslint-disable-line react-hooks/exhaustive-deps

  const expiryAt = result?.expiryAt || now;
  const minutesToExpiry = Math.max(Math.floor((expiryAt - now) / 60_000), 0);
  const targetAt = Math.min(now + targetOffset * 60_000, expiryAt);
  const target = targetPrice ?? spot;
  const step = spot ? niceStep(spot) / 5 : 1;

  const range = useMemo<[number, number]>(() => {
    if (!spot || !result) return [0, 1];
    const years = Math.max((expiryAt - now) / YEAR_MS, 1 / 365);
    const move = Math.max(Math.log(sdPrice(spot, result.sigma, years, 2.6) / spot), 0.04) * zoom;
    let low = spot * Math.exp(-move), high = spot * Math.exp(move);
    legs.forEach(leg => {
      if (leg.kind === "FUT" || leg.quantity === 0) return;
      if (leg.strike > spot * 0.7 && leg.strike < low) low = leg.strike * 0.985;
      if (leg.strike < spot * 1.3 && leg.strike > high) high = leg.strike * 1.015;
    });
    result.breakevens.forEach(value => {
      if (value > spot * 0.75 && value < low) low = value * 0.985;
      if (value < spot * 1.25 && value > high) high = value * 1.015;
    });
    return [low, high];
  }, [spot, result, legs, expiryAt, now, zoom]);

  const projected = spot && legs.length ? pnlAt(legs, target, targetAt, pricing) : 0;
  const toggle = (key: string) => setExcluded(current => { const next = new Set(current); if (next.has(key)) next.delete(key); else next.add(key); return next; });
  const limit = (value: number | null) => (value == null ? "Unlimited" : signedMoney(Math.round(value)));
  const left = (value: number | null) => (value == null || !result ? "Unlimited" : signedMoney(Math.round(value - result.currentPnl)));
  const rewardRisk = result && result.maxProfit != null && result.maxLoss != null && result.maxLoss < 0 ? result.maxProfit / -result.maxLoss : null;

  const headExtra = (
    <button type="button" className="btn sm ghost" onClick={() => load()} disabled={loading} title="Refresh prices">
      {loading ? <Spinner /> : <IconRefresh size={15} />}Refresh
    </button>
  );

  return (
    <Overlay size="full" title={paper ? `Analyze positions · ${paper.title}` : "Analyze positions"}
      subtitle={data && paper?.data ? `Prices from ${paper.source || "the page"} at ${new Date(fetchedAt).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "numeric", minute: "2-digit", second: "2-digit" })} IST · close and reopen for newer prices`
        : data ? `Live prices from Zerodha at ${new Date(fetchedAt).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "numeric", minute: "2-digit", second: "2-digit" })} IST · refreshes every 30 s` : "Payoff, breakevens and Greeks for your open F&O positions"}
      onClose={closeDialog} headExtra={headExtra}>
      {!groups.length ? (
        <div className="empty"><strong>No F&amp;O positions to analyze.</strong><span>Futures and options positions appear here once you hold them.</span></div>
      ) : (
        <div className="pa-layout">
          <aside className="pa-groups" aria-label="Underlyings">
            {groups.map(item => {
              const open = item.key === group?.key;
              return (
                <section key={item.key} className={`pa-group${open ? " open" : ""}`}>
                  <button type="button" className="pa-group-head" aria-expanded={open} onClick={() => setSelectedKey(item.key)}>
                    <span>
                      <strong>{item.name}</strong>
                      {open && data ? <small> {num(data.spot, 2)} <em className={pnlTone(data.spotChange?.percent)}>{data.spotChange ? `${data.spotChange.percent > 0 ? "+" : ""}${data.spotChange.percent.toFixed(2)}%` : ""}</em></small> : <small> {item.rows.length} contracts</small>}
                    </span>
                    <b className={pnlTone(item.pnl)}>{signedMoney(Math.round(item.pnl))}</b>
                  </button>
                  {open && allLegs.length ? <LegList legs={allLegs} included={new Set(legs.map(leg => leg.key))} onToggle={toggle}
                    onAll={on => setExcluded(on ? new Set() : new Set(allLegs.map(leg => leg.key)))} /> : null}
                  {open && !allLegs.length && loading ? <div className="pa-loading"><Spinner /> Loading prices…</div> : null}
                </section>
              );
            })}
          </aside>

          <div className="pa-main">
            {error ? <Alert>{error}</Alert> : null}
            {!result ? (
              <div className="empty">
                {loading || !data ? <><Spinner /><strong>Loading live prices…</strong></>
                  : <><strong>Select at least one contract.</strong><span>Tick the contracts on the left to see their combined payoff.</span></>}
              </div>
            ) : (
              <>
                <div className="pa-metrics">
                  <Metric label="Max profit" value={limit(result.maxProfit)} tone={result.maxProfit == null || result.maxProfit > 0 ? "positive" : "negative"}
                    hint="The most this position can make at expiry" />
                  <Metric label="Profit left" value={left(result.maxProfit)} hint="Max profit minus the P&L you have now" />
                  <Metric label="Max loss" value={limit(result.maxLoss)} tone="negative" hint="The most this position can lose at expiry" />
                  <Metric label="Loss left" value={left(result.maxLoss)} hint="Max loss minus the P&L you have now" />
                </div>
                <div className="pa-breakeven">
                  <span className="muted">Breakeven at expiry</span>
                  {result.breakevens.length
                    ? result.breakevens.map(value => <span key={value} className="badge">{num(value)} <small>({percentOf(value, spot)})</small></span>)
                    : <span className="muted">{(result.maxLoss ?? -1) >= 0 ? "None: profitable at every price" : "None: not profitable at any price"}</span>}
                </div>

                <div className="pa-viewbar">
                  <Segmented<"chart" | "table"> label="View" value={view} onChange={setView}
                    options={[{ value: "chart", label: "Payoff chart" }, { value: "table", label: "Payoff table" }]} />
                  <div className="pa-viewbar-right">
                    {view === "chart" ? (
                      <div className="segmented" role="group" aria-label="Zoom">
                        <button type="button" onClick={() => setZoom(value => Math.min(value * 1.5, 6))} title="Zoom out">−</button>
                        <button type="button" onClick={() => setZoom(value => Math.max(value / 1.5, 0.3))} title="Zoom in">+</button>
                      </div>
                    ) : null}
                    <label className="pa-switch"><Switch checked={booked} onChange={setBooked} label="Add booked P&L" />Add booked P&amp;L</label>
                  </div>
                </div>

                {view === "chart" ? (
                  <PayoffChart legs={legs} carry={carry} booked={booked} spot={spot} now={now} targetAt={targetAt} expiryAt={expiryAt}
                    targetPrice={target} range={range} sigma={result.sigma} oi={data?.oi || []} onPick={setTargetPrice} />
                ) : (
                  <PayoffTable legs={legs} carry={carry} booked={booked} spot={spot} targetAt={targetAt} expiryAt={expiryAt} range={range} />
                )}

                <div className="pa-controls">
                  <div className="pa-control">
                    <div className="pa-control-head">
                      <span>{data?.underlying} target <button type="button" className="link" onClick={() => setTargetPrice(null)}>Reset</button></span>
                      <span className="pa-stepper">
                        <small className="muted">{percentOf(target, spot)}</small>
                        <button type="button" className="btn sm ghost icon" onClick={() => setTargetPrice(Math.round((target - step) * 100) / 100)} aria-label="Lower target">−</button>
                        <input className="input" type="number" value={Math.round(target * 100) / 100} step={step} aria-label="Target price"
                          onChange={event => { const value = Number(event.target.value); if (value > 0) setTargetPrice(value); }} />
                        <button type="button" className="btn sm ghost icon" onClick={() => setTargetPrice(Math.round((target + step) * 100) / 100)} aria-label="Raise target">+</button>
                      </span>
                    </div>
                    <input type="range" min={range[0]} max={range[1]} step={step} value={target} aria-label="Target price slider"
                      onChange={event => setTargetPrice(Number(event.target.value))} />
                  </div>
                  <div className="pa-control">
                    <div className="pa-control-head">
                      <span>Date: {Math.max(Math.ceil((expiryAt - targetAt) / DAY_MS), 0)}D to expiry <button type="button" className="link" onClick={() => setTargetOffset(0)}>Reset</button></span>
                      <strong>{istDateTime(targetAt)}</strong>
                    </div>
                    <input type="range" min={0} max={minutesToExpiry} step={15} value={Math.min(targetOffset, minutesToExpiry)} aria-label="Target date slider"
                      onChange={event => setTargetOffset(Number(event.target.value))} disabled={!minutesToExpiry} />
                    <div className="pa-range-ends"><span>Now</span><span>Expiry · {istDateTime(expiryAt)}</span></div>
                  </div>
                  <div className={`pa-projected ${pnlTone(projected)}`}>
                    Projected {projected >= 0 ? "profit" : "loss"} at {num(target, target < 1000 ? 2 : 0)} on {istDateTime(targetAt)}: <strong>{signedMoney(Math.round(projected))}</strong>
                  </div>
                </div>
              </>
            )}
          </div>

          <aside className="pa-side" aria-label="Summary">
            {result ? (
              <>
                <section>
                  <h3>Summary</h3>
                  <dl>
                    <dt title="Chance the position is in profit at expiry, from the option prices">Chance of profit</dt>
                    <dd>{result.pop == null ? "—" : `${Math.round(result.pop * 100)}%`}</dd>
                    <dt>Reward / risk</dt><dd>{rewardRisk == null ? "—" : `${rewardRisk.toFixed(2)}x`}</dd>
                    <dt>P&amp;L now</dt><dd className={pnlTone(result.currentPnl)}>{signedMoney(Math.round(result.currentPnl))}</dd>
                    <dt title="Option premium above intrinsic value: what time decay works on">Time value</dt><dd>{signedMoney(Math.round(result.timeValue))}</dd>
                    <dt>Intrinsic value</dt><dd>{signedMoney(Math.round(result.intrinsicValue))}</dd>
                  </dl>
                </section>
                <section>
                  <h3>Greeks <small className="muted">for the whole position</small></h3>
                  <dl>
                    <dt title="P&L change for a 1-point move in the underlying">Delta</dt><dd>{num(result.greeks.delta, 1)}</dd>
                    <dt title="How fast delta changes per point">Gamma</dt><dd>{num(result.greeks.gamma, 3)}</dd>
                    <dt title="P&L from one day passing, price unchanged">Theta / day</dt><dd className={pnlTone(result.greeks.theta)}>{signedMoney(Math.round(result.greeks.theta))}</dd>
                    <dt title="P&L if every IV rises by 1 point">Vega / 1% IV</dt><dd className={pnlTone(result.greeks.vega)}>{signedMoney(Math.round(result.greeks.vega))}</dd>
                  </dl>
                </section>
                <section>
                  <h3>Market</h3>
                  <dl>
                    <dt>{data?.underlying} spot</dt><dd>{num(spot, 2)}</dd>
                    <dt title="Volatility of the option nearest the money: used for the SD lines and chance of profit">IV used</dt><dd>{(result.sigma * 100).toFixed(1)}%</dd>
                    <dt>±1 SD by expiry</dt>
                    <dd>{num(sdPrice(spot, result.sigma, (expiryAt - now) / YEAR_MS, -1))} – {num(sdPrice(spot, result.sigma, (expiryAt - now) / YEAR_MS, 1))}</dd>
                    <dt>Days to expiry</dt><dd>{((expiryAt - now) / DAY_MS).toFixed(1)}</dd>
                  </dl>
                </section>
                <p className="foot-note">
                  Estimates with Black-Scholes; each option keeps its current IV. Before brokerage and taxes.
                  {result.maxProfit == null || result.maxLoss == null ? " Unlimited = keeps growing as the price moves further." : ""}
                  {" Chart axis: K = thousand, L = lakh, Cr = crore."}
                </p>
              </>
            ) : null}
          </aside>
        </div>
      )}
    </Overlay>
  );
}
