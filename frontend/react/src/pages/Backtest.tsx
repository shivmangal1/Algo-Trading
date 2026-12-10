import { useEffect, useMemo, useRef, useState } from "react";
import { IconHistory, IconPlay } from "../components/icons";
import { Alert, Field, Segmented, Spinner } from "../components/ui";
import { postJson } from "../lib/api";
import { indexScripts } from "../lib/env";
import { marketNumber, money, pnlTone, signedMoney } from "../lib/format";
import { TIMEFRAMES, buildBacktestPayload, initialBacktestForm, timeframeOptionLabel, type BacktestForm } from "../lib/strategy";
import type { BacktestResult, BacktestTrade, Scope } from "../lib/types";
import { useStore } from "../state/store";
import { BlazeButterflyBacktest } from "./BlazeButterflyBacktest";
import { EquityLab } from "./EquityLab";

/** F&O strategies the page can backtest. */
type FnoStrategy = "EMA" | "BLAZE";
const FNO_STRATEGIES: { value: FnoStrategy; label: string; title: string; text: string }[] = [
  { value: "EMA", label: "EMA crossover", title: "Backtest F&O EMA strategy", text: "Replay the EMA crossover rules over past candles before risking capital." },
  { value: "BLAZE", label: "Blaze Butterfly", title: "Backtest Blaze Butterfly",
    text: "Weekly NIFTY put butterflies on real NSE option prices: choose the dates, capital, margin and slippage." },
];

const dateText = (value: string) => {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString("en-IN", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
};

/** Round axis bounds and about five evenly spaced ticks (1, 2 or 5 × 10ⁿ). */
function niceScale(low: number, high: number) {
  if (low === high) { low -= 1; high += 1; }
  const rough = (high - low) / 4;
  const magnitude = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 5, 10].map(factor => factor * magnitude).find(value => value >= rough) || rough;
  const min = Math.floor(low / step) * step;
  const max = Math.ceil(high / step) * step;
  const ticks: number[] = [];
  for (let value = min; value <= max + step / 2; value += step) ticks.push(Math.round(value * 100) / 100);
  return { min, max, ticks };
}

/** Cumulative P&L after each closed trade: one series, crosshair and tooltip on hover. */
function EquityCurve({ trades }: { trades: BacktestTrade[] }) {
  const wrap = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(720);
  const [hover, setHover] = useState<number | null>(null);
  useEffect(() => {
    const node = wrap.current;
    if (!node) return;
    const observer = new ResizeObserver(entries => setWidth(Math.max(280, entries[0].contentRect.width)));
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  const points = useMemo(() => {
    let total = 0;
    return [{ label: "Start", value: 0, trade: null as BacktestTrade | null }, ...trades.map(trade => {
      total += Number(trade.pnl || 0);
      return { label: dateText(trade.exit_time), value: total, trade };
    })];
  }, [trades]);

  const height = 240;
  const pad = { top: 16, right: 16, bottom: 28, left: 72 };
  const values = points.map(point => point.value);
  const { min, max, ticks } = niceScale(Math.min(0, ...values), Math.max(0, ...values));
  const x = (index: number) => pad.left + (index / Math.max(1, points.length - 1)) * (width - pad.left - pad.right);
  const y = (value: number) => pad.top + (1 - (value - min) / (max - min)) * (height - pad.top - pad.bottom);
  const path = points.map((point, index) => `${index ? "L" : "M"}${x(index).toFixed(1)},${y(point.value).toFixed(1)}`).join(" ");
  const last = points[points.length - 1];

  const onMove = (event: React.PointerEvent<SVGSVGElement>) => {
    const rect = event.currentTarget.getBoundingClientRect();
    const ratio = (event.clientX - rect.left - pad.left) / (rect.width - pad.left - pad.right);
    setHover(Math.max(0, Math.min(points.length - 1, Math.round(ratio * (points.length - 1)))));
  };
  const active = hover == null ? null : points[hover];

  return (
    <div className="chart" ref={wrap}>
      <svg viewBox={`0 0 ${width} ${height}`} style={{ height }} role="img"
        aria-label={`Equity curve: cumulative P&L ends at ${signedMoney(last.value)} after ${trades.length} trades`}
        onPointerMove={onMove} onPointerLeave={() => setHover(null)}>
        {ticks.map((tick, index) => (
          <g key={index}>
            <line x1={pad.left} x2={width - pad.right} y1={y(tick)} y2={y(tick)} stroke="var(--grid)" strokeWidth={1} />
            <text x={pad.left - 8} y={y(tick)} dy="0.32em" textAnchor="end" fontSize={11} fill="var(--ink-3)">{money(tick).replace(/\.\d+$/, "")}</text>
          </g>
        ))}
        <line x1={pad.left} x2={width - pad.right} y1={y(0)} y2={y(0)} stroke="var(--axis)" strokeWidth={1} />
        <text x={pad.left} y={height - 8} fontSize={11} fill="var(--ink-3)">{points[1]?.label || ""}</text>
        <text x={width - pad.right} y={height - 8} fontSize={11} fill="var(--ink-3)" textAnchor="end">{last.label}</text>
        <path d={path} fill="none" stroke="var(--accent)" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
        <circle cx={x(points.length - 1)} cy={y(last.value)} r={4} fill="var(--accent)" stroke="var(--surface)" strokeWidth={2} />
        {active && hover != null && (
          <g pointerEvents="none">
            <line x1={x(hover)} x2={x(hover)} y1={pad.top} y2={height - pad.bottom} stroke="var(--ink-3)" strokeWidth={1} strokeDasharray="3 3" />
            <circle cx={x(hover)} cy={y(active.value)} r={5} fill="var(--accent)" stroke="var(--surface)" strokeWidth={2} />
          </g>
        )}
        <rect x={pad.left} y={pad.top} width={Math.max(0, width - pad.left - pad.right)} height={height - pad.top - pad.bottom} fill="transparent" />
      </svg>
      {active && hover != null && (
        <div className="tip" style={{ left: `${(x(hover) / width) * 100}%`, top: y(active.value) }}>
          <strong className="num">{signedMoney(active.value)}</strong>
          <span className="muted">{active.trade ? `${active.label} · trade ${hover} ${signedMoney(active.trade.pnl)}` : "Start of period"}</span>
        </div>
      )}
    </div>
  );
}

function Results({ result }: { result: BacktestResult }) {
  const summary = result.summary || {};
  const trades = result.trades || [];
  const metrics: [string, string, string?][] = [
    ["Trades", Number(summary.trades || 0).toLocaleString("en-IN")],
    ["Win rate", `${Number(summary.winRate || 0).toFixed(2)}%`],
    ["Net points", marketNumber(summary.netPoints || 0), pnlTone(summary.netPoints)],
    ["Net P&L", signedMoney(summary.netPnl), pnlTone(summary.netPnl)],
    ["Max drawdown", money(summary.maxDrawdown)],
  ];
  return (
    <section className="card" aria-live="polite" aria-label="Backtest results">
      <div className="card-head">
        <div><h2>Results</h2><p>{`${result.note || ""} ${summary.candles || 0} candles evaluated.`.trim()}</p></div>
      </div>
      <div className="card-body" style={{ display: "flex", flexDirection: "column", gap: 16 }}>
        <div className="kpis">
          {metrics.map(([label, value, tone]) => (
            <div key={label} className="card kpi" style={{ background: "var(--surface-2)" }}>
              <span className="label">{label}</span>
              <span className={`value num ${tone || ""}`}>{value}</span>
            </div>
          ))}
        </div>
        {trades.length ? <><h3 className="section-title">Equity curve</h3><EquityCurve trades={trades} /></> : null}
        <h3 className="section-title">Trades</h3>
        <div className="table-wrap" style={{ maxHeight: 420 }}>
          <table className="data" aria-label="Backtest trades">
            <thead>
              <tr><th>Entry</th><th>Exit</th><th>Direction</th><th className="numeric">Entry price</th><th className="numeric">Exit price</th><th>Exit reason</th><th className="numeric">Points</th><th className="numeric">P&amp;L</th></tr>
            </thead>
            <tbody>
              {trades.length ? trades.map((trade, index) => (
                <tr key={index}>
                  <td>{new Date(trade.entry_time).toLocaleString("en-IN")}</td>
                  <td>{new Date(trade.exit_time).toLocaleString("en-IN")}</td>
                  <td><span className={`badge ${/long|buy/i.test(trade.direction) ? "buy" : /short|sell/i.test(trade.direction) ? "sell" : ""}`}>{trade.direction}</span></td>
                  <td className="numeric">{marketNumber(trade.entry_price)}</td>
                  <td className="numeric">{marketNumber(trade.exit_price)}</td>
                  <td>{trade.exit_reason}</td>
                  <td className={`numeric ${Number(trade.pnl) >= 0 ? "positive" : "negative"}`}>{marketNumber(trade.points)}</td>
                  <td className={`numeric ${Number(trade.pnl) >= 0 ? "positive" : "negative"}`}>{signedMoney(trade.pnl)}</td>
                </tr>
              )) : <tr><td colSpan={8}><div className="empty"><strong>No completed EMA crossover trades in this period.</strong></div></td></tr>}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}

export function BacktestPage() {
  const { data, brokerId, backtestPrefill, setBacktestPrefill } = useStore();
  const [form, setForm] = useState<BacktestForm>(() => initialBacktestForm("FNO", data?.strategies?.NIFTY50?.config));
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<BacktestResult | null>(null);
  const [strategy, setStrategy] = useState<FnoStrategy>("EMA");
  const scripts = indexScripts();

  // "Backtest" on a strategy card opens this page prefilled from that card's saved settings.
  useEffect(() => {
    if (!backtestPrefill) return;
    setForm(initialBacktestForm(backtestPrefill.scope, data?.strategies?.[backtestPrefill.key]?.config));
    setStrategy("EMA");
    setResult(null);
    setError("");
    setBacktestPrefill(null);
  }, [backtestPrefill, data, setBacktestPrefill]);

  const set = <K extends keyof BacktestForm>(key: K, value: BacktestForm[K]) => setForm(current => ({ ...current, [key]: value }));
  const setScope = (scope: Scope) => { setForm(current => ({ ...current, scope })); setError(""); setResult(null); };
  const isFno = form.scope === "FNO";

  const submit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!event.currentTarget.reportValidity()) return;
    setError("");
    setResult(null);
    setRunning(true);
    try {
      setResult(await postJson<BacktestResult>("/api/backtest", buildBacktestPayload(form, brokerId)));
    } catch (failure) {
      setError((failure as Error).message);
    } finally { setRunning(false); }
  };

  const segment = (
    <Segmented<Scope> label="Backtest trading segment" value={form.scope} onChange={setScope}
      options={[{ value: "FNO", label: "F&O" }, { value: "EQUITY", label: "Equity · strategy lab" }]} />
  );
  const tabs = isFno ? (
    <div style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "center" }}>
      {segment}
      <Segmented<FnoStrategy> label="F&O strategy" value={strategy} onChange={value => { setStrategy(value); setError(""); setResult(null); }}
        options={FNO_STRATEGIES.map(item => ({ value: item.value, label: item.label }))} />
    </div>
  ) : segment;
  const heading = FNO_STRATEGIES.find(item => item.value === strategy)!;

  if (isFno && strategy === "BLAZE") {
    return (
      <>
        <div className="page-head">
          <div>
            <p className="eyebrow">Historical simulation</p>
            <h1>{heading.title}</h1>
            <p>{heading.text}</p>
          </div>
        </div>
        <BlazeButterflyBacktest tabs={tabs} curve={trades => <EquityCurve trades={trades} />} />
      </>
    );
  }

  if (!isFno) {
    return (
      <>
        <div className="page-head">
          <div>
            <p className="eyebrow">Historical simulation</p>
            <h1>Equity strategy lab</h1>
            <p>Build a strategy from ALPHA, EMAs, RSI, relative strength and more, then test it on one stock or a whole list.</p>
          </div>
          <div>{tabs}</div>
        </div>
        <EquityLab />
      </>
    );
  }

  return (
    <>
      <div className="page-head">
        <div>
          <p className="eyebrow">Historical simulation</p>
          <h1>{heading.title}</h1>
          <p>{heading.text}</p>
        </div>
      </div>
      <form className="card" onSubmit={submit} aria-label="Backtest settings">
        <div className="card-head">{tabs}</div>
        <div className="card-body" style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <div className="grid three">
            {isFno ? (
              <Field label="Index instrument">
                <select className="select" value={form.selectedScript} onChange={event => set("selectedScript", event.target.value)}>
                  {Object.entries(scripts).map(([key, item]) => <option key={key} value={key}>{item.label} — {item.exchange}</option>)}
                </select>
              </Field>
            ) : (
              <>
                <Field label="Exchange">
                  <select className="select" value={form.exchange} onChange={event => set("exchange", event.target.value)}>
                    <option value="NSE">NSE</option><option value="BSE">BSE</option>
                  </select>
                </Field>
                <Field label="Trading symbol">
                  <input className="input" required placeholder="RELIANCE" autoCapitalize="characters" value={form.symbol} onChange={event => set("symbol", event.target.value)} />
                </Field>
              </>
            )}
            <Field label="From"><input className="input" type="date" required value={form.startDate} onChange={event => set("startDate", event.target.value)} /></Field>
            <Field label="To"><input className="input" type="date" required value={form.endDate} onChange={event => set("endDate", event.target.value)} /></Field>
            <Field label="Timeframe">
              <select className="select" value={form.timeframe} onChange={event => set("timeframe", event.target.value)}>
                {TIMEFRAMES.map(value => <option key={value} value={value}>{timeframeOptionLabel(value)}</option>)}
              </select>
            </Field>
            <Field label="EMA length"><input className="input" type="number" min={2} max={500} required value={form.emaLength} onChange={event => set("emaLength", event.target.value)} /></Field>
            <Field label="Stop-loss (%)"><input className="input" type="number" min={0.01} max={100} step={0.01} required value={form.stopLossPercent} onChange={event => set("stopLossPercent", event.target.value)} /></Field>
            <Field label={isFno ? "Lots (proxy multiplier)" : "Share quantity"}><input className="input" type="number" min={1} step={1} required value={form.quantity} onChange={event => set("quantity", event.target.value)} /></Field>
            <Field label="Strategy start time"><input className="input" type="time" required value={form.startTime} onChange={event => set("startTime", event.target.value)} /></Field>
            <Field label="Entry cut-off time"><input className="input" type="time" required value={form.entryCutoffTime} onChange={event => set("entryCutoffTime", event.target.value)} /></Field>
          </div>
          <Alert tone="info">
            {isFno
              ? "F&O is simulated as a directional underlying-price proxy. Historical option premium, futures basis, brokerage, taxes, spread and slippage are excluded."
              : "Equity uses the strategy's long-only EMA cross and percentage stop rules. Brokerage, taxes, spread and slippage are excluded."}
          </Alert>
          <Alert>{error}</Alert>
          <div className="actions" style={{ justifyContent: "flex-end" }}>
            <button type="submit" className="btn primary" disabled={running}>{running ? <><Spinner />Running…</> : <><IconPlay size={16} />Run backtest</>}</button>
          </div>
        </div>
      </form>
      {result ? <Results result={result} /> : !running && (
        <div className="card empty"><IconHistory size={22} /><strong>No results yet</strong><span>Choose a period and run the backtest to see trades and an equity curve.</span></div>
      )}
    </>
  );
}
