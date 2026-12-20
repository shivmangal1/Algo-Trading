import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { IconChevronLeft, IconHistory, IconPlay } from "../components/icons";
import { Alert, Field, Segmented, Spinner } from "../components/ui";
import { api, postJson } from "../lib/api";
import { marketNumber, pnlTone, signedMoney } from "../lib/format";
import { rupees, signedPercent } from "../lib/paperbot";

// Strategy lab (Backtest page, Equity tab): build entry conditions and exits, run them on one stock or a whole
// list on NSE daily candles (backend: strategies/alpha/lab.py, Yahoo prices), and read the results.

// ---------------------------------------------------------------- strategy model

type CondType = "alpha_green" | "close_above_ema" | "ema_above_ema" | "rsi_above" | "adx_above" | "macd_positive"
  | "rs_positive" | "near_high" | "volume_surge" | "checklist8";
interface Cond { type: CondType; length?: number; fast?: number; slow?: number; value?: number; period?: number; pct?: number; mult?: number }
interface Param { key: keyof Cond; label: string; def: number; min: number; max: number; step?: number }
interface CondInfo { type: CondType; label: (c: Cond) => string; params: Param[]; hint: string }

const CONDITIONS: CondInfo[] = [
  { type: "alpha_green", label: () => "ALPHA green", params: [], hint: "Every ALPHA box green; RS 123 and VWAP ignored" },
  { type: "close_above_ema", label: c => `Close above EMA ${c.length}`, params: [{ key: "length", label: "EMA", def: 50, min: 2, max: 400 }], hint: "Price closes above the EMA" },
  { type: "ema_above_ema", label: c => `EMA ${c.fast} above EMA ${c.slow}`, params: [{ key: "fast", label: "Fast", def: 20, min: 2, max: 400 }, { key: "slow", label: "Slow", def: 50, min: 3, max: 400 }], hint: "Fast EMA above the slow one (a crossover)" },
  { type: "rsi_above", label: c => `RSI above ${c.value}`, params: [{ key: "value", label: "RSI", def: 60, min: 1, max: 99 }], hint: "RSI (14) momentum" },
  { type: "adx_above", label: c => `ADX above ${c.value}`, params: [{ key: "value", label: "ADX", def: 25, min: 1, max: 99 }], hint: "Trend strength" },
  { type: "macd_positive", label: () => "MACD above 0", params: [], hint: "MACD line above zero" },
  { type: "rs_positive", label: c => `RS ${c.period} beats NIFTY`, params: [{ key: "period", label: "Days (21/51/65/123)", def: 65, min: 21, max: 123 }], hint: "Stronger than NIFTY over the period" },
  { type: "near_high", label: c => `Within ${c.pct}% of 52-week high`, params: [{ key: "pct", label: "%", def: 5, min: 0.5, max: 50, step: 0.5 }], hint: "Breakout zone" },
  { type: "volume_surge", label: c => `Volume ${c.mult}× its average`, params: [{ key: "mult", label: "×", def: 1.5, min: 1, max: 10, step: 0.1 }], hint: "Today's volume vs the 20-day average" },
  { type: "checklist8", label: () => "Your 8-rule checklist", params: [], hint: "RS21, RS51, EMA10/20/50, MACD, ADX>25, RSI>60" },
];
const INFO = Object.fromEntries(CONDITIONS.map(info => [info.type, info])) as Record<CondType, CondInfo>;
const newCond = (type: CondType): Cond => ({ type, ...Object.fromEntries(INFO[type].params.map(p => [p.key, p.def])) });

type StopKind = "percent" | "psar";
interface Exits {
  emaOn: boolean; emaLength: string; emaBuffer: string;
  slOn: boolean; slKind: StopKind; stopLoss: string; psarStep: string; psarMax: string;     // stop-loss: a % below the buy price, or Parabolic SAR
  target: string; trailing: string; maxDays: string; onEntryFail: boolean;
}
const noExits: Exits = { emaOn: false, emaLength: "50", emaBuffer: "0", slOn: false, slKind: "percent", stopLoss: "", psarStep: "0.02", psarMax: "0.2",
  target: "", trailing: "", maxDays: "", onEntryFail: false };

interface Preset { id: string; name: string; tag: string; text: string; entry: Cond[]; exits: Exits; fresh?: boolean }
const PRESETS: Preset[] = [
  { id: "alpha", name: "ALPHA green", tag: "Your system", text: "ALPHA green + RSI > 60. Sell 1% below EMA 50.",
    entry: [newCond("alpha_green"), { type: "rsi_above", value: 60 }], exits: { ...noExits, emaOn: true, emaLength: "50", emaBuffer: "1" } },
  { id: "ema50", name: "50 EMA", tag: "Trend", text: "Buy a close above EMA 50, sell a close below it.",
    entry: [{ type: "close_above_ema", length: 50 }], exits: { ...noExits, emaOn: true, emaLength: "50" }, fresh: true },
  { id: "ema20", name: "20 EMA", tag: "Fast trend", text: "Buy a close above EMA 20, sell a close below it.",
    entry: [{ type: "close_above_ema", length: 20 }], exits: { ...noExits, emaOn: true, emaLength: "20" }, fresh: true },
  { id: "cross", name: "20/50 crossover", tag: "Classic", text: "Buy when EMA 20 is above EMA 50; sell when it drops below.",
    entry: [{ type: "ema_above_ema", fast: 20, slow: 50 }], exits: { ...noExits, onEntryFail: true }, fresh: true },
  { id: "rule8", name: "8-rule checklist", tag: "Your checklist", text: "All 8 of your rules met. Sell below EMA 50.",
    entry: [newCond("checklist8")], exits: { ...noExits, emaOn: true, emaLength: "50" } },
  { id: "breakout", name: "52-week breakout", tag: "Momentum", text: "Near the 52-week high on 1.5× volume, above EMA 50. 15% trailing stop, 8% stop-loss.",
    entry: [{ type: "near_high", pct: 3 }, { type: "volume_surge", mult: 1.5 }, { type: "close_above_ema", length: 50 }],
    exits: { ...noExits, slOn: true, stopLoss: "8", trailing: "15" }, fresh: true },
];

// ---------------------------------------------------------------- API shapes

interface Summary {
  symbol: string; from: string; to: string; candles: number; trades: number; closed: number; wins: number; winRate: number | null;
  pnl: number; returnPct: number; cagr: number; buyHoldPct: number; buyHoldPnl: number; beatBuyHold: boolean;
  profitFactor: number | null; avgWin: number | null; avgLoss: number | null; best: number | null; worst: number | null;
  maxDrawdown: number; maxDrawdownPct: number; exposurePct: number; avgDays: number | null; losingStreak: number; costs: number;
  holding: { since: string; entry: number; pnl: number; pct: number } | null; signalToday: boolean; lastClose: number;
}
type Point = { date: string; open: number; high: number; low: number; close: number; pnl: number; hold: number } & Record<string, number | string | null>;
interface LabTrade { entry: string; entryPrice: number; exit: string | null; exitPrice: number; qty: number; reason: string; days: number; returnPct: number; pnl: number }
interface Detail { series: Point[]; emas: number[]; trades: LabTrade[]; checklist: { label: string; pass: boolean; value: string; exit?: boolean }[]; date: string }
interface LabResult {
  results: Summary[]; errors: { symbol: string; error: string }[]; detail?: Detail;
  rules: { entry: string[]; capital: number; costs: boolean; compound: boolean };
  aggregate: { stocks: number; trades: number; winRate: number | null; pnl: number; avgReturnPct: number; medianReturnPct: number; avgBuyHoldPct: number;
    beatBuyHold: number; profitable: number; signalsToday: string[]; holdingNow: string[] };
}
interface Universes { scanner: { symbols: string[]; superBullish: string[]; session: string }; nifty50: string[] }

// ---------------------------------------------------------------- helpers

const iso = (date: Date) => date.toISOString().slice(0, 10);
const yearsAgo = (years: number) => { const d = new Date(); d.setFullYear(d.getFullYear() - years); return iso(d); };
const parseSymbols = (text: string) => [...new Set(text.toUpperCase().split(/[\s,;]+/).map(s => s.trim()).filter(Boolean))];
const optional = (text: string) => (Number(text) > 0 ? Number(text) : null);
const dayText = (value: string | null) => value ? new Date(`${value}T00:00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "2-digit" }) : "—";
const EMA_COLORS = ["#e8a33d", "#8b6cf6", "#14a3b8", "#e0569b"];

function describeExits(exits: Exits): string {
  const parts: string[] = [];
  if (exits.emaOn) parts.push(`close ${Number(exits.emaBuffer) > 0 ? `${exits.emaBuffer}% ` : ""}below EMA ${exits.emaLength}`);
  if (exits.slOn && exits.slKind === "psar") parts.push(`the Parabolic SAR stop (${exits.psarStep} / ${exits.psarMax})`);
  else if (exits.slOn && optional(exits.stopLoss)) parts.push(`${exits.stopLoss}% stop-loss`);
  if (optional(exits.target)) parts.push(`${exits.target}% target`);
  if (optional(exits.trailing)) parts.push(`${exits.trailing}% trailing stop`);
  if (optional(exits.maxDays)) parts.push(`after ${exits.maxDays} days`);
  if (exits.onEntryFail) parts.push("when the entry conditions turn off");
  return parts.length ? `Sell on ${parts.join(", or ")}.` : "No exit chosen.";
}

// ---------------------------------------------------------------- chart

interface Line { values: (number | null)[]; color: string; width?: number; dash?: string; label: string }

/** A line chart over dates: several lines, shaded holding periods, buy/sell markers, hover read-out. */
function LabChart({ dates, lines, bands = [], marks = [], log = false, height = 300, format, zero = false }: {
  dates: string[]; lines: Line[]; bands?: { from: number; to: number; good: boolean }[];
  marks?: { at: number; price: number; buy: boolean }[]; log?: boolean; height?: number; format: (value: number) => string; zero?: boolean;
}) {
  const wrap = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(900);
  const [hover, setHover] = useState<number | null>(null);
  useEffect(() => {
    const node = wrap.current;
    if (!node) return;
    const observer = new ResizeObserver(entries => setWidth(Math.max(300, entries[0].contentRect.width)));
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  const pad = { top: 14, right: 14, bottom: 26, left: 70 };
  const all = lines.flatMap(line => line.values).filter((v): v is number => v != null && (!log || v > 0));
  if (zero) all.push(0);
  let low = Math.min(...all), high = Math.max(...all);
  if (low === high) { low -= 1; high += 1; }
  const f = (v: number) => (log ? Math.log(v) : v);
  const span = f(high) - f(low);
  const lo = f(low) - span * 0.04, hi = f(high) + span * 0.04;
  const n = dates.length;
  const x = (i: number) => pad.left + (i / Math.max(1, n - 1)) * (width - pad.left - pad.right);
  const y = (v: number) => pad.top + (1 - (f(Math.max(v, log ? 1e-9 : v)) - lo) / (hi - lo)) * (height - pad.top - pad.bottom);
  const ticks = Array.from({ length: 5 }, (_, i) => { const t = lo + ((hi - lo) * i) / 4; return log ? Math.exp(t) : t; });
  const path = (values: (number | null)[]) => {
    let out = "", open = false;
    values.forEach((v, i) => {
      if (v == null || (log && v <= 0)) { open = false; return; }
      out += `${open ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
      open = true;
    });
    return out;
  };
  const years = useMemo(() => {
    const seen: { i: number; label: string }[] = [];
    dates.forEach((d, i) => { if (i && d.slice(0, 4) !== dates[i - 1].slice(0, 4)) seen.push({ i, label: d.slice(0, 4) }); });
    return seen.length > 12 ? seen.filter((_, k) => k % 2 === 0) : seen;
  }, [dates]);
  const onMove = (event: React.PointerEvent<SVGSVGElement>) => {
    const rect = event.currentTarget.getBoundingClientRect();
    const ratio = ((event.clientX - rect.left) / rect.width * width - pad.left) / (width - pad.left - pad.right);
    setHover(Math.max(0, Math.min(n - 1, Math.round(ratio * (n - 1)))));
  };
  return (
    <div className="chart lab-chart" ref={wrap}>
      <svg viewBox={`0 0 ${width} ${height}`} style={{ height }} role="img" aria-label={lines.map(line => line.label).join(", ")}
        onPointerMove={onMove} onPointerLeave={() => setHover(null)}>
        {bands.map((band, i) => (
          <rect key={i} x={x(band.from)} width={Math.max(1, x(band.to) - x(band.from))} y={pad.top} height={height - pad.top - pad.bottom}
            fill={band.good ? "var(--good)" : "var(--bad)"} opacity={0.09} />
        ))}
        {ticks.map((tick, i) => (
          <g key={i}>
            <line x1={pad.left} x2={width - pad.right} y1={y(tick)} y2={y(tick)} stroke="var(--grid)" />
            <text x={pad.left - 8} y={y(tick)} dy="0.32em" textAnchor="end" fontSize={11} fill="var(--ink-3)">{format(tick)}</text>
          </g>
        ))}
        {zero && low < 0 ? <line x1={pad.left} x2={width - pad.right} y1={y(0)} y2={y(0)} stroke="var(--axis)" /> : null}
        {years.map(year => <text key={year.i} x={x(year.i)} y={height - 8} fontSize={11} fill="var(--ink-3)" textAnchor="middle">{year.label}</text>)}
        {lines.map(line => <path key={line.label} d={path(line.values)} fill="none" stroke={line.color} strokeWidth={line.width || 1.5} strokeDasharray={line.dash} strokeLinejoin="round" />)}
        {marks.map((mark, i) => (
          <path key={i} transform={`translate(${x(mark.at)},${y(mark.price) + (mark.buy ? 12 : -12)})`}
            d={mark.buy ? "M0,-6 L5,3 L-5,3 Z" : "M0,6 L5,-3 L-5,-3 Z"} fill={mark.buy ? "var(--good)" : "var(--bad)"} />
        ))}
        {hover != null ? <line x1={x(hover)} x2={x(hover)} y1={pad.top} y2={height - pad.bottom} stroke="var(--ink-3)" strokeDasharray="3 3" /> : null}
        <rect x={pad.left} y={pad.top} width={Math.max(0, width - pad.left - pad.right)} height={height - pad.top - pad.bottom} fill="transparent" />
      </svg>
      {hover != null ? (
        <div className="tip" style={{ left: `${(x(hover) / width) * 100}%`, top: pad.top + 40 }}>
          <strong>{dayText(dates[hover])}</strong>
          {lines.map(line => line.values[hover] != null ? (
            <span key={line.label} className="lab-tip-row"><i style={{ background: line.color }} />{line.label} <b className="num">{format(line.values[hover]!)}</b></span>
          ) : null)}
        </div>
      ) : null}
      <div className="lab-legend">
        {lines.map(line => <span key={line.label}><i style={{ background: line.color }} />{line.label}</span>)}
        {marks.length ? <><span><i className="tri buy" />Buy</span><span><i className="tri sell" />Sell</span></> : null}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- results

function Tile({ label, value, sub, tone }: { label: string; value: ReactNode; sub?: ReactNode; tone?: string }) {
  return (
    <div className="card kpi" style={{ background: "var(--surface-2)" }}>
      <span className="label">{label}</span>
      <span className={`value num ${tone || ""}`}>{value}</span>
      {sub ? <span className="sub">{sub}</span> : null}
    </div>
  );
}

function SingleResult({ summary: s, detail, capital }: { summary: Summary; detail: Detail; capital: number }) {
  const [log, setLog] = useState(true);
  const [showAll, setShowAll] = useState(false);
  const dates = detail.series.map(p => p.date);
  const index = useMemo(() => new Map(dates.map((d, i) => [d, i])), [dates]);
  const bands = detail.trades.map(t => ({ from: index.get(t.entry) ?? 0, to: t.exit ? index.get(t.exit) ?? dates.length - 1 : dates.length - 1, good: t.pnl > 0 }));
  const marks = detail.trades.flatMap(t => [
    { at: index.get(t.entry) ?? 0, price: t.entryPrice, buy: true },
    ...(t.exit ? [{ at: index.get(t.exit) ?? 0, price: t.exitPrice, buy: false }] : []),
  ]);
  const entryOk = detail.checklist.filter(c => !c.exit).every(c => c.pass);
  const verdict = s.holding
    ? { tone: "good", text: `Holding since ${dayText(s.holding.since)}: ${signedPercent(s.holding.pct)} (${signedMoney(s.holding.pnl)})` }
    : entryOk ? { tone: "accent", text: "BUY signal on the last candle" } : { tone: "idle", text: "No signal: waiting" };
  const trades = showAll ? [...detail.trades].reverse() : [...detail.trades].reverse().slice(0, 12);
  return (
    <>
      <div className="kpis">
        <Tile label="Strategy return" value={signedPercent(s.returnPct)} tone={pnlTone(s.returnPct)} sub={`${signedMoney(s.pnl)} on ${rupees(capital)} · ${signedPercent(s.cagr)} a year`} />
        <Tile label="Buy and hold" value={signedPercent(s.buyHoldPct)} tone={pnlTone(s.buyHoldPct)} sub={s.beatBuyHold ? "Strategy beat it" : "Strategy trailed it"} />
        <Tile label="Win rate" value={s.winRate == null ? "—" : `${s.winRate}%`} sub={`${s.wins} of ${s.closed} closed trades`} />
        <Tile label="Profit factor" value={s.profitFactor?.toFixed(2) ?? "—"} sub={`avg win ${rupees(s.avgWin)} · loss ${rupees(s.avgLoss)}`} />
        <Tile label="Max drawdown" value={signedPercent(s.maxDrawdownPct)} tone="negative" sub={`${signedMoney(s.maxDrawdown)} from the peak`} />
        <Tile label="Time in market" value={`${s.exposurePct}%`} sub={`${s.trades} trades · ${s.avgDays ?? "—"} days avg · ${s.losingStreak} losses in a row max`} />
      </div>

      <div className="lab-split">
        <section className="lab-today" aria-label="Conditions on the last candle">
          <div className="lab-today-head">
            <h3 className="section-title">Today · {dayText(detail.date)}</h3>
            <span className={`badge ${verdict.tone}`}>{verdict.text}</span>
          </div>
          <ul className="lab-checks">
            {detail.checklist.map(c => (
              <li key={c.label} className={c.pass ? "pass" : "fail"}>
                <span aria-hidden="true">{c.pass ? "✅" : "❌"}</span>
                <span>{c.label}</span>
                <small className="muted num">{c.value}</small>
              </li>
            ))}
          </ul>
          <p className="muted lab-note">Last close {marketNumber(s.lastClose)}. Daily candles from Yahoo Finance; the latest session may appear a day late.</p>
        </section>
        <section aria-label="Equity curve" className="lab-equity">
          <h3 className="section-title">Account P&amp;L vs buy and hold</h3>
          <LabChart dates={dates} height={240} zero format={value => signedMoney(value).replace(/\.\d+$/, "")}
            lines={[
              { label: "Strategy", values: detail.series.map(p => p.pnl), color: "var(--accent)", width: 2 },
              { label: "Buy and hold", values: detail.series.map(p => p.hold), color: "var(--ink-3)", dash: "4 4" },
            ]} />
        </section>
      </div>

      <section aria-label="Price chart">
        <div className="lab-row">
          <h3 className="section-title">{s.symbol} price, trades shaded green (profit) or red (loss)</h3>
          <label className="lab-toggle"><input type="checkbox" checked={log} onChange={e => setLog(e.target.checked)} /> Log scale</label>
        </div>
        <LabChart dates={dates} log={log} bands={bands} marks={marks} format={value => marketNumber(value).replace(/\.\d+$/, "")}
          lines={[
            { label: "Close", values: detail.series.map(p => p.close), color: "var(--ink)", width: 1.4 },
            ...detail.emas.map((n, i) => ({ label: `EMA ${n}`, values: detail.series.map(p => p[`ema${n}`] as number | null), color: EMA_COLORS[i % EMA_COLORS.length] })),
          ]} />
      </section>

      <section aria-label="Trades">
        <div className="lab-row"><h3 className="section-title">Trades ({detail.trades.length}), newest first</h3><small className="muted">Charges paid {rupees(s.costs)}</small></div>
        <div className="table-wrap" style={{ maxHeight: showAll ? 520 : undefined }}>
          <table className="data">
            <thead><tr><th>Bought</th><th className="numeric">Price</th><th>Sold</th><th className="numeric">Price</th><th className="numeric">Days</th><th>Why it sold</th><th className="numeric">Return</th><th className="numeric">P&amp;L</th></tr></thead>
            <tbody>
              {trades.length ? trades.map((t, i) => (
                <tr key={i}>
                  <td>{dayText(t.entry)}</td><td className="numeric">{marketNumber(t.entryPrice)}</td>
                  <td>{t.exit ? dayText(t.exit) : <span className="badge good">Open</span>}</td><td className="numeric">{marketNumber(t.exitPrice)}</td>
                  <td className="numeric">{t.days}</td><td>{t.reason}</td>
                  <td className={`numeric ${pnlTone(t.returnPct)}`}>{signedPercent(t.returnPct)}</td>
                  <td className={`numeric ${pnlTone(t.pnl)}`}>{signedMoney(t.pnl)}</td>
                </tr>
              )) : <tr><td colSpan={8}><div className="empty"><strong>No trades: the entry conditions were never all true together.</strong></div></td></tr>}
            </tbody>
          </table>
        </div>
        {detail.trades.length > 12 ? <button type="button" className="btn ghost sm" onClick={() => setShowAll(v => !v)}>{showAll ? "Show fewer" : `Show all ${detail.trades.length}`}</button> : null}
      </section>
    </>
  );
}

type SortKey = "returnPct" | "buyHoldPct" | "winRate" | "maxDrawdownPct" | "trades" | "cagr";

function Leaderboard({ result, onOpen }: { result: LabResult; onOpen: (symbol: string) => void }) {
  const [sort, setSort] = useState<SortKey>("returnPct");
  const a = result.aggregate;
  const rows = [...result.results].sort((x, y) => Number(y[sort] ?? -1e9) - Number(x[sort] ?? -1e9));
  const head = (key: SortKey, label: string) => (
    <th className="numeric"><button type="button" className={`lab-sort${sort === key ? " on" : ""}`} onClick={() => setSort(key)}>{label}{sort === key ? " ↓" : ""}</button></th>
  );
  return (
    <>
      <div className="kpis">
        <Tile label="Average return" value={signedPercent(a.avgReturnPct)} tone={pnlTone(a.avgReturnPct)} sub={`median ${signedPercent(a.medianReturnPct)} · buy and hold ${signedPercent(a.avgBuyHoldPct)}`} />
        <Tile label="Stocks in profit" value={`${a.profitable} / ${a.stocks}`} sub={`${a.beatBuyHold} beat buy and hold`} />
        <Tile label="Win rate" value={a.winRate == null ? "—" : `${a.winRate}%`} sub={`${a.trades} trades in all`} />
        <Tile label="Total P&L" value={signedMoney(a.pnl)} tone={pnlTone(a.pnl)} sub={`${rupees(result.rules.capital)} in each stock`} />
      </div>
      <div className="lab-signals">
        <div><small>BUY signal on the last candle ({a.signalsToday.length})</small>
          <div className="lab-chips">{a.signalsToday.length ? a.signalsToday.map(s => <button key={s} type="button" className="badge accent" onClick={() => onOpen(s)}>{s}</button>) : <span className="muted">none</span>}</div></div>
        <div><small>Strategy holding now ({a.holdingNow.length})</small>
          <div className="lab-chips">{a.holdingNow.length ? a.holdingNow.map(s => <button key={s} type="button" className="badge good" onClick={() => onOpen(s)}>{s}</button>) : <span className="muted">none</span>}</div></div>
      </div>
      <div className="table-wrap" style={{ maxHeight: 560 }}>
        <table className="data">
          <thead><tr><th>#</th><th>Stock</th>{head("returnPct", "Return")}{head("cagr", "Per year")}{head("buyHoldPct", "Buy & hold")}{head("winRate", "Win rate")}{head("trades", "Trades")}{head("maxDrawdownPct", "Max DD")}<th>Now</th></tr></thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={r.symbol} className="lab-click" onClick={() => onOpen(r.symbol)} title="Open this stock">
                <td className="muted">{i + 1}</td>
                <td><b>{r.symbol}</b></td>
                <td className={`numeric ${pnlTone(r.returnPct)}`}>{signedPercent(r.returnPct)}</td>
                <td className={`numeric ${pnlTone(r.cagr)}`}>{signedPercent(r.cagr)}</td>
                <td className={`numeric ${pnlTone(r.buyHoldPct)}`}>{signedPercent(r.buyHoldPct)}{r.beatBuyHold ? " ★" : ""}</td>
                <td className="numeric">{r.winRate == null ? "—" : `${r.winRate}%`}</td>
                <td className="numeric">{r.trades}</td>
                <td className="numeric negative">{signedPercent(r.maxDrawdownPct)}</td>
                <td>{r.holding ? <span className="badge good">Holding {signedPercent(r.holding.pct)}</span> : r.signalToday ? <span className="badge accent">Buy signal</span> : <span className="muted">—</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="muted lab-note">★ beat buy and hold. Click a stock for its chart, trades and today's checklist.</p>
      {result.errors.length ? <Alert tone="warn">No data for {result.errors.map(e => e.symbol).join(", ")}.</Alert> : null}
    </>
  );
}

function Comparison({ rows, onPick }: { rows: { preset: Preset; summary?: Summary; error?: string }[]; onPick: (preset: Preset) => void }) {
  const ok = rows.filter(r => r.summary);
  const best = ok.length ? Math.max(...ok.map(r => r.summary!.returnPct)) : null;
  const hold = ok[0]?.summary?.buyHoldPct;
  return (
    <div className="table-wrap">
      <table className="data">
        <thead><tr><th>Strategy</th><th className="numeric">Return</th><th className="numeric">Per year</th><th className="numeric">Win rate</th><th className="numeric">Trades</th><th className="numeric">Max DD</th><th className="numeric">In market</th><th>Now</th></tr></thead>
        <tbody>
          {rows.map(({ preset, summary: s, error }) => (
            <tr key={preset.id} className="lab-click" onClick={() => onPick(preset)} title="Load this strategy">
              <td><b>{preset.name}</b>{s && s.returnPct === best ? <span className="badge good" style={{ marginLeft: 8 }}>Best</span> : null}<br /><small className="muted">{preset.text}</small></td>
              {s ? (
                <>
                  <td className={`numeric ${pnlTone(s.returnPct)}`}>{signedPercent(s.returnPct)}</td>
                  <td className={`numeric ${pnlTone(s.cagr)}`}>{signedPercent(s.cagr)}</td>
                  <td className="numeric">{s.winRate == null ? "—" : `${s.winRate}%`}</td>
                  <td className="numeric">{s.trades}</td>
                  <td className="numeric negative">{signedPercent(s.maxDrawdownPct)}</td>
                  <td className="numeric">{s.exposurePct}%</td>
                  <td>{s.holding ? <span className="badge good">Holding</span> : s.signalToday ? <span className="badge accent">Buy signal</span> : "—"}</td>
                </>
              ) : <td colSpan={7} className="muted">{error}</td>}
            </tr>
          ))}
          {hold != null ? <tr className="lab-hold"><td><b>Buy and hold</b></td><td className={`numeric ${pnlTone(hold)}`}>{signedPercent(hold)}</td><td colSpan={6} /></tr> : null}
        </tbody>
      </table>
    </div>
  );
}

// ---------------------------------------------------------------- page

export function EquityLab() {
  const [presetId, setPresetId] = useState("alpha");
  const [conds, setConds] = useState<Cond[]>(PRESETS[0].entry);
  const [exits, setExits] = useState<Exits>(PRESETS[0].exits);
  const [fresh, setFresh] = useState(false);
  const [symbolsText, setSymbolsText] = useState("FORCEMOT");
  const [start, setStart] = useState("2022-01-01");
  const [end, setEnd] = useState(iso(new Date()));
  const [capital, setCapital] = useState("100000");
  const [compound, setCompound] = useState(true);
  const [costs, setCosts] = useState(true);
  const [universes, setUniverses] = useState<Universes | null>(null);
  const [running, setRunning] = useState("");
  const [error, setError] = useState("");
  const [result, setResult] = useState<LabResult | null>(null);
  const [drill, setDrill] = useState<LabResult | null>(null);
  const [compare, setCompare] = useState<{ preset: Preset; summary?: Summary; error?: string }[] | null>(null);
  const symbols = parseSymbols(symbolsText);

  useEffect(() => { void api<Universes>("/api/equity-lab/universes").then(setUniverses).catch(() => null); }, []);

  const loadPreset = (preset: Preset) => {
    setPresetId(preset.id); setConds(preset.entry.map(c => ({ ...c }))); setExits({ ...preset.exits }); setFresh(Boolean(preset.fresh));
  };
  const edited = () => setPresetId("custom");
  const setCond = (i: number, patch: Partial<Cond>) => { setConds(list => list.map((c, k) => (k === i ? { ...c, ...patch } : c))); edited(); };
  const setExit = <K extends keyof Exits>(key: K, value: Exits[K]) => { setExits(e => ({ ...e, [key]: value })); edited(); };

  const payload = (list: string[], entry: Cond[] = conds, ex: Exits = exits, freshSignal = fresh) => ({
    symbols: list, start, end, entry, freshSignal, capital: Number(capital) || 100000, costs, compound,
    exit: { emaLength: ex.emaOn ? Number(ex.emaLength) : 0, emaBuffer: Number(ex.emaBuffer) || 0,
      stopLoss: ex.slOn && ex.slKind === "percent" ? optional(ex.stopLoss) : null,
      psar: ex.slOn && ex.slKind === "psar", psarStep: Number(ex.psarStep) || 0.02, psarMax: Number(ex.psarMax) || 0.2,
      target: optional(ex.target), trailing: optional(ex.trailing), maxDays: optional(ex.maxDays), onEntryFail: ex.onEntryFail },
  });

  const run = async () => {
    if (!symbols.length) { setError("Enter at least one NSE symbol."); return; }
    setError(""); setDrill(null); setCompare(null); setResult(null);
    setRunning(symbols.length > 1 ? `Testing ${symbols.length} stocks… a big list takes a minute the first time` : "Running…");
    try { setResult(await postJson<LabResult>("/api/equity-lab", payload(symbols))); }
    catch (failure) { setError((failure as Error).message); }
    finally { setRunning(""); }
  };

  const open = async (symbol: string) => {
    setRunning(`Opening ${symbol}…`); setError("");
    try { setDrill(await postJson<LabResult>("/api/equity-lab", payload([symbol]))); window.scrollTo({ top: 0, behavior: "smooth" }); }
    catch (failure) { setError((failure as Error).message); }
    finally { setRunning(""); }
  };

  const compareAll = async () => {
    const symbol = symbols[0];
    if (!symbol) { setError("Enter a stock to compare strategies on."); return; }
    setError(""); setResult(null); setDrill(null); setRunning(`Comparing ${PRESETS.length} strategies on ${symbol}…`);
    const rows = await Promise.all(PRESETS.map(preset =>
      postJson<LabResult>("/api/equity-lab", payload([symbol], preset.entry, preset.exits, Boolean(preset.fresh)))
        .then(r => ({ preset, summary: r.results[0] })).catch((failure: Error) => ({ preset, error: failure.message }))));
    setCompare(rows); setRunning("");
  };

  const shown = drill || result;
  const single = shown && shown.results.length === 1 && shown.detail ? shown : null;
  const missing = CONDITIONS.filter(info => !conds.some(c => c.type === info.type) || ["close_above_ema", "ema_above_ema"].includes(info.type));

  return (
    <>
      <section className="card" aria-label="Strategy">
        <div className="card-head"><div><h2>1 · Strategy</h2><p>Start from a preset, then change anything. Every change is tested exactly as shown.</p></div></div>
        <div className="card-body lab-stack">
          <div className="lab-presets" role="group" aria-label="Presets">
            {PRESETS.map(p => (
              <button key={p.id} type="button" className="lab-preset" aria-pressed={presetId === p.id} onClick={() => loadPreset(p)}>
                <small>{p.tag}</small><b>{p.name}</b><span>{p.text}</span>
              </button>
            ))}
            <div className={`lab-preset static${presetId === "custom" ? " on" : ""}`}><small>Yours</small><b>Custom</b><span>Edit any rule below and it becomes yours.</span></div>
          </div>

          <div className="lab-rules">
            <div>
              <h3 className="section-title">Buy when ALL of these are true</h3>
              <ul className="lab-conds">
                {conds.map((c, i) => (
                  <li key={i}>
                    <b>{INFO[c.type].label(c)}</b>
                    <small className="muted">{INFO[c.type].hint}</small>
                    <span className="lab-params">
                      {INFO[c.type].params.map(p => (
                        <label key={p.key}>{p.label}
                          <input className="input" type="number" min={p.min} max={p.max} step={p.step || 1} value={Number(c[p.key] ?? p.def)}
                            onChange={e => setCond(i, { [p.key]: Number(e.target.value) } as Partial<Cond>)} />
                        </label>
                      ))}
                      <button type="button" className="btn ghost sm" aria-label={`Remove ${INFO[c.type].label(c)}`} disabled={conds.length === 1}
                        onClick={() => { setConds(list => list.filter((_, k) => k !== i)); edited(); }}>✕</button>
                    </span>
                  </li>
                ))}
              </ul>
              <select className="select lab-add" value="" aria-label="Add a condition"
                onChange={e => { if (e.target.value) { setConds(list => [...list, newCond(e.target.value as CondType)]); edited(); } }}>
                <option value="">+ Add a condition…</option>
                {missing.map(info => <option key={info.type} value={info.type}>{info.label(newCond(info.type))} — {info.hint}</option>)}
              </select>
              <label className="lab-toggle"><input type="checkbox" checked={fresh} onChange={e => { setFresh(e.target.checked); edited(); }} />
                After a sale, wait for the signal to switch off and on again (a fresh crossover)</label>
            </div>
            <div>
              <h3 className="section-title">Sell on the FIRST of these</h3>
              <div className="lab-exits">
                <label className="lab-toggle"><input type="checkbox" checked={exits.emaOn} onChange={e => setExit("emaOn", e.target.checked)} />Close below EMA</label>
                <span className="lab-params">
                  <label>EMA<input className="input" type="number" min={2} max={400} disabled={!exits.emaOn} value={exits.emaLength} onChange={e => setExit("emaLength", e.target.value)} /></label>
                  <label>by more than %<input className="input" type="number" min={0} max={20} step={0.5} disabled={!exits.emaOn} value={exits.emaBuffer} onChange={e => setExit("emaBuffer", e.target.value)} /></label>
                </span>
                <label className="lab-toggle"><input type="checkbox" checked={exits.slOn} onChange={e => setExit("slOn", e.target.checked)} />Stop-loss</label>
                {exits.slOn ? (
                  <div className="lab-sl">
                    <Segmented<StopKind> label="Stop-loss type" value={exits.slKind} onChange={value => setExit("slKind", value)}
                      options={[{ value: "percent", label: "Percent" }, { value: "psar", label: "Parabolic SAR" }]} />
                    {exits.slKind === "percent" ? (
                      <label className="lab-exit-row">Stop-loss %<small className="muted">below the buy price</small>
                        <input className="input" type="number" min={0} step={0.5} placeholder="e.g. 8" value={exits.stopLoss} onChange={e => setExit("stopLoss", e.target.value)} />
                      </label>
                    ) : (
                      <>
                        <span className="lab-params">
                          <label>Step<input className="input" type="number" min={0.005} max={1} step={0.005} value={exits.psarStep} onChange={e => setExit("psarStep", e.target.value)} /></label>
                          <label>Max<input className="input" type="number" min={0.01} max={1} step={0.01} value={exits.psarMax} onChange={e => setExit("psarMax", e.target.value)} /></label>
                        </span>
                        <small className="muted">Sells when the price falls through the SAR dots (TradingView default 0.02 / 0.2), at the dot or the open if it gaps below.</small>
                      </>
                    )}
                  </div>
                ) : null}
                {([["target", "Target %", "above the buy price"], ["trailing", "Trailing stop %", "below the highest price since buying"], ["maxDays", "Max days held", "trading days"]] as const).map(([key, label, hint]) => (
                  <label key={key} className="lab-exit-row">{label}<small className="muted">{hint}</small>
                    <input className="input" type="number" min={0} step={key === "maxDays" ? 1 : 0.5} placeholder="off" value={exits[key]} onChange={e => setExit(key, e.target.value)} />
                  </label>
                ))}
                <label className="lab-toggle"><input type="checkbox" checked={exits.onEntryFail} onChange={e => setExit("onEntryFail", e.target.checked)} />When the buy conditions stop being true</label>
              </div>
            </div>
          </div>
          <p className="lab-sentence"><b>Buy</b> when {conds.map(c => INFO[c.type].label(c)).join(" AND ")}. <b>{describeExits(exits)}</b></p>
        </div>
      </section>

      <section className="card" aria-label="Stocks and period">
        <div className="card-head"><div><h2>2 · Stocks and period</h2><p>One stock shows the full picture; a list ranks every stock.</p></div></div>
        <div className="card-body lab-stack">
          <Field label={`Stocks (${symbols.length}): NSE symbols, separated by spaces or commas`}>
            <textarea className="input lab-symbols" rows={symbols.length > 6 ? 3 : 1} value={symbolsText} onChange={e => setSymbolsText(e.target.value)} placeholder="FORCEMOT  HCLTECH  RELIANCE" />
          </Field>
          <div className="lab-chips">
            {universes?.scanner.symbols.length ? <button type="button" className="btn sm" onClick={() => setSymbolsText(universes.scanner.symbols.join(" "))}>Cash scanner ({universes.scanner.symbols.length})</button> : null}
            {universes?.scanner.superBullish.length ? <button type="button" className="btn sm" onClick={() => setSymbolsText(universes.scanner.superBullish.join(" "))}>Super Bullish ({universes.scanner.superBullish.length})</button> : null}
            {universes ? <button type="button" className="btn sm" onClick={() => setSymbolsText(universes.nifty50.join(" "))}>NIFTY 50</button> : null}
            {universes?.scanner.session ? <small className="muted">Scanner session {universes.scanner.session}</small> : null}
          </div>
          <div className="grid three">
            <Field label="From"><input className="input" type="date" value={start} max={end} onChange={e => setStart(e.target.value)} /></Field>
            <Field label="To"><input className="input" type="date" value={end} min={start} max={iso(new Date())} onChange={e => setEnd(e.target.value)} /></Field>
            <Field label="Capital per stock (₹)"><input className="input" type="number" min={1000} step={1000} value={capital} onChange={e => setCapital(e.target.value)} /></Field>
          </div>
          <div className="lab-chips">
            {([["1 year", 1], ["3 years", 3], ["5 years", 5], ["Max (10 y)", 10]] as const).map(([label, years]) => (
              <button key={label} type="button" className="btn ghost sm" onClick={() => { setStart(yearsAgo(years)); setEnd(iso(new Date())); }}>{label}</button>
            ))}
            <button type="button" className="btn ghost sm" onClick={() => { setStart("2022-01-01"); setEnd(iso(new Date())); }}>Since 2022</button>
            <label className="lab-toggle"><input type="checkbox" checked={compound} onChange={e => setCompound(e.target.checked)} />Reinvest profits</label>
            <label className="lab-toggle"><input type="checkbox" checked={costs} onChange={e => setCosts(e.target.checked)} />Include delivery charges</label>
          </div>
          <Alert>{error}</Alert>
          <div className="actions" style={{ justifyContent: "flex-end", gap: 8 }}>
            <button type="button" className="btn" disabled={Boolean(running) || !symbols.length} onClick={() => void compareAll()}
              title="Run every preset on the first stock">Compare all presets on {symbols[0] || "a stock"}</button>
            <button type="button" className="btn primary" disabled={Boolean(running)} onClick={() => void run()}>
              {running ? <><Spinner />Running…</> : <><IconPlay size={16} />Run backtest{symbols.length > 1 ? ` on ${symbols.length} stocks` : ""}</>}
            </button>
          </div>
        </div>
      </section>

      {running ? <div className="card empty"><Spinner /><strong>{running}</strong></div> : null}

      {!running && compare ? (
        <section className="card" aria-label="Strategy comparison">
          <div className="card-head"><div><h2>Every preset on {symbols[0]}</h2><p>{dayText(start)} – {dayText(end)}. Click a row to load that strategy.</p></div></div>
          <div className="card-body"><Comparison rows={compare} onPick={p => { loadPreset(p); setSymbolsText(symbols[0]); }} /></div>
        </section>
      ) : null}

      {!running && shown ? (
        <section className="card" aria-live="polite" aria-label="Results">
          <div className="card-head">
            <div>
              {drill && result ? <button type="button" className="bd-back" onClick={() => setDrill(null)}><IconChevronLeft size={16} />Back to all {result.results.length} stocks</button> : null}
              <h2>{single ? `${single.results[0].symbol} · ${dayText(single.results[0].from)} – ${dayText(single.results[0].to)}` : `${shown.results.length} stocks ranked`}</h2>
              <p>{shown.rules.entry.join(" + ")} · {shown.rules.compound ? "profits reinvested" : "fixed capital"} · {shown.rules.costs ? "after delivery charges" : "no charges"} · fills at the daily close</p>
            </div>
          </div>
          <div className="card-body lab-stack">
            {single ? <SingleResult summary={single.results[0]} detail={single.detail!} capital={single.rules.capital} /> : <Leaderboard result={shown} onOpen={symbol => void open(symbol)} />}
          </div>
        </section>
      ) : null}

      {!running && !shown && !compare ? (
        <div className="card empty"><IconHistory size={22} /><strong>Pick a strategy and a stock, then run it</strong>
          <span>Try "Compare all presets" to see which rule suits a stock, or load the Cash scanner list to rank every stock.</span></div>
      ) : null}
    </>
  );
}
