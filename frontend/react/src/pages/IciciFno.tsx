import { useCallback, useEffect, useMemo, useState } from "react";
import { IconPulse, IconRefresh } from "../components/icons";
import { PayoffChart } from "../components/PayoffChart";
import { Alert, Spinner } from "../components/ui";
import { analyze, buildLegs, expiryMs, sdPrice, YEAR_MS, type AnalyzerData, type AnalyzerInstrument } from "../lib/analyzer";
import { api, postJson } from "../lib/api";
import { pnlTone, signedMoney } from "../lib/format";
import type { BookRow, IciciFunds, IciciPosition } from "../lib/types";
import { useStore } from "../state/store";

/** ICICI Direct's F&O book, read-only: open positions with P&L and payoff, and recent orders. */

interface IciciOrder {
  orderId: string; time: string; symbol: string; product: string; expiry: string; strike: number; right: string;
  action: string; orderType: string; quantity: number; pendingQuantity: number; price: number; averagePrice: number;
  status: string; remark: string;
}

interface IciciFno {
  connected: boolean;
  error?: string | null;
  brokerId: number | null;
  name?: string;
  userId?: string | null;
  funds?: IciciFunds | null;
  checkedAt?: string;
  positions?: Position[];
  orders?: IciciOrder[];
  spot?: { ltp: number; previousClose: number; time: string; stream?: string };
  days?: number;
  oi?: AnalyzerData["oi"];
}

/** /api/icici/live: the latest Breeze WebSocket tick of each followed contract, by its `stream` key. */
interface LiveTick { ltp: number; previousClose: number; time: string; receivedAt: string }
interface IciciLive { connected: boolean; error?: string | null; ticks: Record<string, LiveTick> }

type Position = IciciPosition & { expiryDate: string; previousClose: number | null; dayPnl: number | null; stream?: string | null };

const REFRESH_MS = 60_000;      // ICICI allows 5000 calls a day; one refresh is about 6 calls
const LIVE_MS = 1000;           // the WebSocket ticks are read from the dashboard, not from ICICI: no call limit
const LOT = 65;                 // NIFTY lot size
const READ_ONLY = "Read-only: orders are not switched on for ICICI Direct";
const num = (value: number, digits = 2) => value.toLocaleString("en-IN", { maximumFractionDigits: digits, minimumFractionDigits: digits });
/** ICICI's style: "+2,265.25", "-1,709.50" (no ₹). */
const signedNum = (value: number) => `${value > 0 ? "+" : value < 0 ? "-" : ""}${num(Math.abs(value))}`;
const kind = (right: string): "CE" | "PE" | "FUT" => (right.toLowerCase().startsWith("c") ? "CE" : right.toLowerCase().startsWith("p") ? "PE" : "FUT");
const contract = (row: { symbol: string; strike: number; right: string; expiry: string }) =>
  `${row.symbol} ${row.expiry.slice(0, 6).replace("-", " ")} ${kind(row.right) === "FUT" ? "FUT" : `${row.strike} ${kind(row.right)}`}`;
/** As ICICI writes it: "NIFTY29 DEC 25700 PE". */
const iciciName = (row: { symbol: string; strike: number; right: string; expiry: string }) => {
  const [day, month] = row.expiry.split("-");
  return `${row.symbol}${day} ${(month || "").toUpperCase()} ${kind(row.right) === "FUT" ? "FUT" : `${row.strike} ${kind(row.right)}`}`;
};
const legKey = (row: Position) => `${row.symbol}|${row.expiryDate}|${row.strike}|${row.right}|${row.action}`;
const sideOf = (action: string) => (action.toLowerCase() === "sell" ? -1 : 1);

/** Zerodha-style weekly name, which the analyzer reads: NIFTY + 26 + D + 29 + 25700 + PE. */
function tradingSymbol(row: Position): string {
  const [year, month, day] = row.expiryDate.split("-");
  const code = "123456789OND"[Number(month) - 1];
  return `${row.symbol}${year.slice(2)}${code}${day}${kind(row.right) === "FUT" ? "FUT" : `${row.strike}${kind(row.right)}`}`.toUpperCase();
}

/** ICICI legs as analyzer rows + the instrument data the analyzer would normally get from Zerodha. */
function analyzerInput(positions: Position[], spot: number, extra: Partial<AnalyzerData> = {}): { rows: BookRow[]; data: AnalyzerData } {
  const instruments: Record<string, AnalyzerInstrument> = {};
  const rows = positions.filter(row => row.expiryDate).map(row => {
    const symbol = tradingSymbol(row);
    instruments[symbol] = { type: kind(row.right), strike: row.strike, expiry: row.expiryDate, lotSize: LOT, ltp: row.ltp || null };
    return { source: "icici", exchange: "NFO", tradingsymbol: symbol, quantity: sideOf(row.action) * row.quantity, average_price: row.averagePrice, last_price: row.ltp, pnl: row.pnl, product: row.product };
  });
  return { rows, data: { underlying: positions[0]?.symbol || "NIFTY", exchange: "NFO", spot, instruments, oi: [], ...extra } };
}

function sumUp(rows: Position[]) {
  return rows.reduce((acc, row) => ({
    pnl: acc.pnl + row.pnl,
    day: acc.day + (row.dayPnl ?? 0),
    dayKnown: acc.dayKnown && row.dayPnl != null,
    quantity: acc.quantity + row.quantity,
  }), { pnl: 0, day: 0, dayKnown: true, quantity: 0 });
}

function Metric({ label, value, tone, hint }: { label: string; value: string; tone?: string; hint?: string }) {
  return <div className="pa-metric" title={hint}><span>{label}</span><strong className={tone}>{value}</strong></div>;
}

export function IciciFnoPage() {
  const { openDialog, toast, loadDashboard } = useStore();
  const [book, setBook] = useState<IciciFno | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [days, setDays] = useState(7);
  const [now, setNow] = useState(Date.now());
  const [paste, setPaste] = useState("");
  const [connecting, setConnecting] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setBook(await api<IciciFno>(`/api/icici/fno?days=${days}`));
      setNow(Date.now());
      setError("");
    } catch (failure) { setError((failure as Error).message); }
    finally { setLoading(false); }
  }, [days]);
  useEffect(() => {
    load();
    const timer = window.setInterval(load, REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [load]);

  const connect = async () => {
    if (!book?.brokerId) return;
    setConnecting(true);
    try {
      await postJson(`/api/brokers/${book.brokerId}/icici/session`, { apiSession: paste.trim() });
      setPaste("");
      toast("ICICI Direct connected.", "success");
      await Promise.all([load(), loadDashboard()]);
    } catch (failure) { setError((failure as Error).message); }
    finally { setConnecting(false); }
  };

  // Live prices from ICICI's WebSocket, every second while connected.
  const [live, setLive] = useState<IciciLive | null>(null);
  const connected = Boolean(book?.connected);
  useEffect(() => {
    if (!connected) { setLive(null); return; }
    let busy = false;
    const poll = async () => {
      if (busy) return;
      busy = true;
      try { setLive(await api<IciciLive>("/api/icici/live")); } catch { /* keep the last prices */ } finally { busy = false; }
    };
    poll();
    const timer = window.setInterval(poll, LIVE_MS);
    return () => window.clearInterval(timer);
  }, [connected]);

  // Each leg at its live price: P&L moves by the change from the price ICICI's positions call gave.
  const positions = useMemo(() => (book?.positions || []).map(row => {
    const tick = row.stream ? live?.ticks[row.stream] : undefined;
    if (!tick?.ltp) return row;
    const sign = sideOf(row.action);
    const previousClose = row.previousClose || tick.previousClose || null;
    return {
      ...row,
      ltp: tick.ltp,
      pnl: row.ltp ? row.pnl + (tick.ltp - row.ltp) * row.quantity * sign : (tick.ltp - row.averagePrice) * row.quantity * sign,
      previousClose,
      dayPnl: previousClose ? (tick.ltp - previousClose) * row.quantity * sign : row.dayPnl,
    };
  }), [book, live]);
  const spotTick = book?.spot?.stream ? live?.ticks[book.spot.stream] : undefined;
  const spot = spotTick?.ltp || book?.spot?.ltp || 0;
  const liveCount = (book?.positions || []).filter(row => row.stream && live?.ticks[row.stream]).length + (spotTick ? 1 : 0);
  const lastTick = Object.values(live?.ticks || {}).reduce((latest, tick) => (tick.receivedAt > latest ? tick.receivedAt : latest), "");

  // Ticked legs (all by default): their totals and payoff. A leg that appears later starts ticked.
  const [unticked, setUnticked] = useState<Set<string>>(new Set());
  const selected = useMemo(() => new Set(positions.map(legKey).filter(key => !unticked.has(key))), [positions, unticked]);
  const setSelected = (next: Set<string> | ((current: Set<string>) => Set<string>)) => {
    const value = typeof next === "function" ? next(selected) : next;
    setUnticked(new Set(positions.map(legKey).filter(key => !value.has(key))));
  };
  const chosen = useMemo(() => positions.filter(row => selected.has(legKey(row))), [positions, selected]);
  const selectedTotals = useMemo(() => sumUp(chosen), [chosen]);
  const groups = useMemo(() => {
    const map = new Map<string, { name: string; expiry: string; rows: Position[] }>();
    positions.forEach(row => {
      const group = map.get(row.symbol) || { name: row.symbol, expiry: row.expiry, rows: [] };
      group.rows.push(row);
      map.set(row.symbol, group);
    });
    return [...map.values()];
  }, [positions]);
  const totals = useMemo(() => {
    let pnl = 0, credit = 0, value = 0;
    positions.forEach(row => {
      pnl += row.pnl;
      credit += -sideOf(row.action) * row.averagePrice * row.quantity;      // + received for sells, − paid for buys
      value += -sideOf(row.action) * row.ltp * row.quantity;
    });
    return { pnl, credit, value };
  }, [positions]);

  const analysis = useMemo(() => {
    if (!spot || !chosen.length) return null;
    const { rows, data } = analyzerInput(chosen, spot);   // (the page's own chart; OI comes from book.oi)
    const { legs, carry } = buildLegs(rows, data, now);
    if (!legs.length) return null;
    const result = analyze(legs, spot, now, { carry, booked: false });
    const years = Math.max((result.expiryAt - now) / YEAR_MS, 1 / 365);
    const move = Math.max(Math.log(sdPrice(spot, result.sigma, years, 2.6) / spot), 0.04);
    let low = spot * Math.exp(-move), high = spot * Math.exp(move);
    legs.forEach(leg => {
      if (leg.kind === "FUT") return;
      if (leg.strike > spot * 0.7 && leg.strike < low) low = leg.strike * 0.985;
      if (leg.strike < spot * 1.3 && leg.strike > high) high = leg.strike * 1.015;
    });
    result.breakevens.forEach(value => {
      if (value > spot * 0.75 && value < low) low = value * 0.985;
      if (value < spot * 1.25 && value > high) high = value * 1.015;
    });
    return { legs, carry, result, range: [low, high] as [number, number] };
  }, [chosen, spot, now]);

  /** Open the full position analyzer on a group's ticked legs (all of them if none is ticked), with ICICI's prices. */
  const analyzeGroup = (rows: Position[]) => {
    const picked = rows.filter(row => selected.has(legKey(row)));
    const previous = book?.spot?.previousClose || spotTick?.previousClose || 0;
    const { rows: analyzerRows, data } = analyzerInput(picked.length ? picked : rows, spot, {
      oi: book?.oi || [], oiExpiry: book?.positions?.[0]?.expiryDate,
      spotChange: previous ? { points: spot - previous, percent: (spot / previous - 1) * 100 } : null,
    });
    openDialog({ kind: "analyzer", groupKey: "", paper: { title: `ICICI ${rows[0]?.symbol || ""}`, rows: analyzerRows, data, source: "ICICI Direct" } });
  };

  const expiry = positions[0]?.expiryDate;
  const daysLeft = expiry ? Math.max(Math.ceil((expiryMs(expiry) - now) / 86_400_000), 0) : null;
  const limit = (value: number | null) => (value == null ? "Unlimited" : signedMoney(Math.round(value)));
  const funds = book?.funds;

  return (
    <>
      <div className="page-head">
        <div>
          <p className="eyebrow">ICICI Direct · read-only</p>
          <h1>ICICI F&amp;O positions</h1>
          <p>Your open futures and options at ICICI Direct, their P&amp;L and payoff, and recent F&amp;O orders. Nothing here places orders.</p>
        </div>
        <div className="right" style={{ gap: 8 }}>
          {live?.connected ? (
            <small className="positive" title={`ICICI WebSocket: ${liveCount} price${liveCount === 1 ? "" : "s"} streaming`}>
              ● Live{lastTick ? ` · tick ${new Date(lastTick).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "numeric", minute: "2-digit", second: "2-digit" })}` : " · waiting for ticks"}
            </small>
          ) : live?.error ? <small className="negative" title={live.error}>Live prices off</small> : null}
          {book?.checkedAt ? <small className="muted">Positions {new Date(book.checkedAt).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "numeric", minute: "2-digit", second: "2-digit" })} IST · every minute</small> : null}
          <button type="button" className="btn sm ghost" onClick={load} disabled={loading}>{loading ? <Spinner /> : <IconRefresh size={15} />}Refresh</button>
        </div>
      </div>

      <Alert>{error}</Alert>
      {!book ? <div className="empty"><Spinner /><strong>Loading ICICI Direct…</strong></div> : !book.connected ? (
        <section className="card">
          <div className="card-body">
            <Alert tone="warn">{book.error || "ICICI Direct is not connected."}</Alert>
            {book.brokerId ? (
              <div style={{ display: "flex", flexDirection: "column", gap: 10, maxWidth: 640 }}>
                <p className="muted" style={{ fontSize: 13 }}>
                  1. <a href={`/brokers/${book.brokerId}/icici/login`} target="_blank" rel="noreferrer">Log in at ICICI</a> (opens a new tab).
                  {" "}2. When it lands on a "can't be reached" page, copy that whole address (<code className="mono">https://127.0.0.1/?apisession=…</code>).
                  {" "}3. Paste it here.
                </p>
                <div className="right" style={{ gap: 8 }}>
                  <input className="input" value={paste} onChange={event => setPaste(event.target.value)} placeholder="https://127.0.0.1/?apisession=…" aria-label="ICICI address or API session" />
                  <button type="button" className="btn primary" disabled={!paste.trim() || connecting} onClick={connect}>{connecting ? <Spinner /> : null}Connect</button>
                </div>
              </div>
            ) : <button type="button" className="btn primary" onClick={() => openDialog({ kind: "broker", broker: "icici" })}>Connect ICICI Direct</button>}
          </div>
        </section>
      ) : (
        <>
          <section className="card icici-summary" aria-label="ICICI F&O summary">
            <button type="button" className="btn icici-squareoff" disabled title={READ_ONLY}>Square Off</button>
            <div><span>Profit &amp; Loss</span><strong className={pnlTone(selectedTotals.pnl)}>{signedNum(selectedTotals.pnl)}</strong></div>
            <div><span>Day's P&amp;L</span><strong className={pnlTone(selectedTotals.day)}>{selectedTotals.dayKnown ? signedNum(selectedTotals.day) : "—"}</strong></div>
            <div><span>Margin on Position</span><strong className="positive">{funds?.positionMargin ? num(funds.positionMargin) : "—"}</strong></div>
            <div>
              <span>{positions[0]?.symbol || "NIFTY"} spot</span>
              <strong>{spot ? num(spot) : "—"} {book.spot?.previousClose ? <small className={pnlTone(spot - book.spot.previousClose)}>{(((spot / book.spot.previousClose) - 1) * 100).toFixed(2)}%</small> : null}</strong>
            </div>
            <div><span>F&amp;O margin free</span><strong>{funds ? num(funds.free) : "—"}</strong></div>
          </section>

          <section className="card" aria-label="Open F&O positions">
            {positions.length ? (
              <div className="table-wrap">
                <table className="data icici-positions" aria-label="ICICI open F&O positions">
                  <thead>
                    <tr>
                      <th className="check">
                        <input type="checkbox" aria-label="Select all positions" checked={selected.size === positions.length}
                          ref={node => { if (node) node.indeterminate = selected.size > 0 && selected.size < positions.length; }}
                          onChange={event => setSelected(event.target.checked ? new Set(positions.map(legKey)) : new Set())} />
                      </th>
                      <th>Contracts</th><th className="numeric">Qty</th><th className="numeric">Avg. Price</th><th className="numeric">LTP</th>
                      <th className="numeric">P&amp;L</th><th className="numeric">Day's P&amp;L</th><th className="numeric">Actions</th>
                    </tr>
                  </thead>
                  {groups.map(group => {
                    const keys = group.rows.map(legKey);
                    const picked = keys.filter(key => selected.has(key)).length;
                    return (
                      <tbody key={group.name}>
                        <tr className="group-row">
                          <td className="check">
                            <input type="checkbox" aria-label={`Select all ${group.name} positions`} checked={picked === keys.length}
                              ref={node => { if (node) node.indeterminate = picked > 0 && picked < keys.length; }}
                              onChange={event => setSelected(current => { const next = new Set(current); keys.forEach(key => (event.target.checked ? next.add(key) : next.delete(key))); return next; })} />
                          </td>
                          <td colSpan={7}>
                            <div className="icici-group">
                              <strong>{group.name}</strong><span className="badge">NFO</span>
                              {group.expiry ? <small className="muted">Expiry {group.expiry}{daysLeft != null ? ` · ${daysLeft} day${daysLeft === 1 ? "" : "s"} left` : ""}</small> : null}
                              <button type="button" className="btn sm ghost pa-analyze" disabled={!spot}
                                title={`Payoff, breakevens and Greeks for the ticked ${group.name} legs`}
                                onClick={() => analyzeGroup(group.rows)}>
                                <IconPulse size={14} />Analyze
                              </button>
                              <span className="icici-group-margin">Margin on Position <strong>{funds?.positionMargin ? num(funds.positionMargin) : "—"}</strong></span>
                            </div>
                          </td>
                        </tr>
                        {group.rows.map(row => {
                          const key = legKey(row);
                          const sell = row.action.toLowerCase() === "sell";
                          return (
                            <tr key={key} className={selected.has(key) ? undefined : "icici-off"}>
                              <td className="check">
                                <input type="checkbox" aria-label={`Select ${contract(row)}`} checked={selected.has(key)}
                                  onChange={() => setSelected(current => { const next = new Set(current); if (next.has(key)) next.delete(key); else next.add(key); return next; })} />
                              </td>
                              <td><span className={`icici-side ${sell ? "sell" : "buy"}`}>{sell ? "SELL" : "BUY"}</span>{iciciName(row)}</td>
                              <td className="numeric">{row.quantity}</td>
                              <td className="numeric">{num(row.averagePrice)}</td>
                              <td className="numeric">{row.ltp ? num(row.ltp) : "—"}</td>
                              <td className={`numeric ${pnlTone(row.pnl)}`}>{signedNum(row.pnl)}</td>
                              <td className={`numeric ${pnlTone(row.dayPnl ?? 0)}`} title={row.previousClose ? `Previous close ${num(row.previousClose)}` : undefined}>{row.dayPnl == null ? "—" : signedNum(row.dayPnl)}</td>
                              <td className="numeric">
                                <span className="icici-actions">
                                  <button type="button" className="btn sm icici-add" disabled title={READ_ONLY}>Add</button>
                                  <button type="button" className="btn sm icici-exit" disabled title={READ_ONLY}>Exit</button>
                                </span>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    );
                  })}
                  <tfoot>
                    <tr>
                      <td /><td className="numeric"><strong>{selected.size === positions.length ? "Total" : `Selected (${selected.size} of ${positions.length})`}</strong></td>
                      <td className="numeric"><strong>{selectedTotals.quantity}</strong></td><td /><td />
                      <td className={`numeric ${pnlTone(selectedTotals.pnl)}`}><strong>{signedNum(selectedTotals.pnl)}</strong></td>
                      <td className={`numeric ${pnlTone(selectedTotals.day)}`}><strong>{selectedTotals.dayKnown ? signedNum(selectedTotals.day) : "—"}</strong></td>
                      <td />
                    </tr>
                  </tfoot>
                </table>
              </div>
            ) : <div className="card-body"><p className="muted">No open F&amp;O positions at ICICI Direct.</p></div>}
            <p className="muted icici-note">
              Read-only: Square Off, Add and Exit are not switched on for ICICI. Tick legs to see their P&amp;L and payoff on their own.
              Net premium {signedMoney(Math.round(totals.credit))} ({totals.credit >= 0 ? "credit" : "debit"}). {book.name} · {book.userId}.
            </p>
          </section>

          {analysis ? (
            <section className="card" aria-label="Payoff">
              <div className="card-head"><div><h2>Payoff{chosen.length < positions.length ? ` · ${chosen.length} of ${positions.length} legs` : ""}</h2><p>Ticked legs only. Black-Scholes with each leg's IV backed out of its ICICI price. Green line today, dashed at expiry. Click the chart to pick a price.</p></div></div>
              <div className="card-body" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                <div className="pa-metrics">
                  <Metric label="Max profit" value={limit(analysis.result.maxProfit)} tone="positive" hint="At expiry" />
                  <Metric label="Max loss" value={limit(analysis.result.maxLoss)} tone="negative" hint="At expiry" />
                  <Metric label="Chance of profit" value={analysis.result.pop == null ? "—" : `${Math.round(analysis.result.pop * 100)}%`} hint="At expiry, from the option nearest the money's IV" />
                  <Metric label="Theta / day" value={signedMoney(Math.round(analysis.result.greeks.theta))} tone={pnlTone(analysis.result.greeks.theta)} hint="P&L from one day passing, price unchanged" />
                </div>
                <div className="pa-breakeven">
                  <span className="muted">Breakeven at expiry</span>
                  {analysis.result.breakevens.length
                    ? analysis.result.breakevens.map(value => <span key={value} className="badge">{num(value, 0)} <small>({value >= spot ? "+" : ""}{(((value / spot) - 1) * 100).toFixed(1)}%)</small></span>)
                    : <span className="muted">None</span>}
                  <span className="muted" style={{ marginLeft: "auto" }}>Delta {num(analysis.result.greeks.delta, 1)} · Vega {signedMoney(Math.round(analysis.result.greeks.vega))}</span>
                </div>
                <PayoffChart legs={analysis.legs} carry={analysis.carry} booked={false} spot={spot} now={now} targetAt={now}
                  expiryAt={analysis.result.expiryAt} targetPrice={spot} range={analysis.range} sigma={analysis.result.sigma} oi={book.oi || []} onPick={() => undefined} />
              </div>
            </section>
          ) : null}

          <section className="card" aria-label="F&O orders">
            <div className="card-head">
              <div><h2>F&amp;O orders</h2><p>Orders placed at ICICI Direct in the last {book.days} day{book.days === 1 ? "" : "s"}, newest first.</p></div>
              <div className="segmented" role="group" aria-label="Order period">
                {[1, 7, 30].map(value => <button key={value} type="button" aria-pressed={days === value} onClick={() => setDays(value)}>{value === 1 ? "Today" : `${value} days`}</button>)}
              </div>
            </div>
            <div className="card-body">
              {book.orders?.length ? (
                <div className="table-wrap" style={{ maxHeight: 420 }}>
                  <table className="data" aria-label="ICICI F&O orders">
                    <thead><tr><th>Time</th><th>Contract</th><th>Side</th><th>Type</th><th className="numeric">Qty</th><th className="numeric">Price</th><th className="numeric">Avg fill</th><th>Status</th></tr></thead>
                    <tbody>
                      {book.orders.map(order => (
                        <tr key={order.orderId} title={`Order ${order.orderId}${order.remark ? ` · ${order.remark}` : ""}`}>
                          <td className="muted">{order.time}</td>
                          <td>{contract(order)}</td>
                          <td><span className={`badge ${order.action.toLowerCase() === "sell" ? "bad" : "good"}`}>{order.action.toUpperCase()}</span></td>
                          <td>{order.orderType}</td>
                          <td className="numeric">{order.quantity}{order.pendingQuantity ? <small className="muted"> ({order.pendingQuantity} open)</small> : null}</td>
                          <td className="numeric">{order.price ? num(order.price) : "Market"}</td>
                          <td className="numeric">{order.averagePrice ? num(order.averagePrice) : "—"}</td>
                          <td><span className={`badge ${/execut|complete/i.test(order.status) ? "good" : /reject|cancel/i.test(order.status) ? "bad" : ""}`}>{order.status}</span></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : <p className="muted">No F&amp;O orders in this period.</p>}
            </div>
          </section>
        </>
      )}
    </>
  );
}
