import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from "react";
import { api } from "../lib/api";
import { marketNumber } from "../lib/format";
import { signedPercent } from "../lib/scanner";
import { Alert, Segmented, Spinner } from "./ui";

interface ChartCandle {
  date: string; open: number; high: number; low: number; close: number; volume: number;
  ema21: number | null; ema50: number | null; sma200: number | null; psar: number | null;
  ema50_up: boolean | null; strong: boolean | null; buy: boolean; sell: boolean;
}
interface TableRow { indicator: string; signal: string; signal_bull: boolean; ema_label: string; ema_value: number | null; pct_change: string; pct_bull: boolean }
interface ChartData { forming: boolean; candles: ChartCandle[]; table: TableRow[] }
type View = "simple" | "full";

const HEIGHT = 360;
const PAD = { top: 16, right: 62, bottom: 84, left: 8 };  // bottom: volume bars and dates
const VOLUME = { top: HEIGHT - 76, bottom: HEIGHT - 24 };
const AVERAGE = 5;  // candles in the volume average, as in the Weekly tab
const LINES = [["ema21", "EMA 21", "var(--ac-ema21)"], ["sma200", "SMA 200", "var(--ac-sma200)"]] as const;
const key = (color: string) => ({ "--key": color }) as CSSProperties;

/** Round price steps for about five gridlines. */
function ticks(low: number, high: number): number[] {
  const rough = (high - low) / 6;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 2.5, 5, 10].map(n => n * power).find(n => n >= rough)!;
  const out = [];
  for (let value = Math.ceil(low / step) * step; value <= high; value += step) out.push(value);
  return out;
}

const dayLabel = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" });

/** Daily or weekly candles with EMA 50, a thick green line while it rises and a thin red one while it falls, and volume; "Full ALPHA" adds the indicator's other marks. */
export function AlphaChart({ symbol, timeframe, brokerId }: { symbol: string; timeframe: "daily" | "weekly"; brokerId: number }) {
  const [data, setData] = useState<ChartData | null>(null);
  const [error, setError] = useState("");
  const [view, setView] = useState<View>("simple");
  const [width, setWidth] = useState(0);
  const [hover, setHover] = useState<number | null>(null);
  const plot = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let live = true;
    const query = new URLSearchParams({ symbol, timeframe, brokerId: String(brokerId) });
    api<ChartData>(`/api/advisory/chart?${query}`, { cache: "no-store" })
      .then(next => { if (live) setData(next); })
      .catch(failure => { if (live) setError((failure as Error).message); });
    return () => { live = false; };
  }, [symbol, timeframe, brokerId]);

  useLayoutEffect(() => {
    if (!plot.current) return;
    const measure = () => setWidth(plot.current?.clientWidth || 0);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(plot.current);
    return () => observer.disconnect();
  }, [data]);

  if (error) return <div className="ac"><Alert>{error}</Alert></div>;
  if (!data) return <div className="ac muted"><Spinner /> Loading the {timeframe} chart…</div>;

  const { candles } = data;
  const full = view === "full";
  const values = candles.flatMap(c => [c.low, c.high, c.ema50, ...(full ? [c.ema21, c.sma200, c.psar] : [])]).filter((v): v is number => v != null);
  const margin = (Math.max(...values) - Math.min(...values)) * 0.05 || 1;
  const low = Math.min(...values) - margin, high = Math.max(...values) + margin;
  const band = Math.max(width - PAD.left - PAD.right, 1) / candles.length;
  const x = (i: number) => PAD.left + (i + 0.5) * band;
  const y = (v: number) => PAD.top + (1 - (v - low) / (high - low)) * (HEIGHT - PAD.top - PAD.bottom);
  const body = Math.max(band * 0.72, 1);
  const bottom = VOLUME.bottom;
  const topVolume = Math.max(...candles.map(c => c.volume), 1);
  // consecutive candles on the same side of NIFTY share one background block
  const blocks: { from: number; to: number; strong: boolean }[] = [];
  candles.forEach((c, i) => {
    if (c.strong == null) return;
    const block = blocks[blocks.length - 1];
    if (block && block.to === i - 1 && block.strong === c.strong) block.to = i;
    else blocks.push({ from: i, to: i, strong: c.strong });
  });
  const last = candles[candles.length - 1];
  const digits = high - low < 10 ? 2 : 0;

  // date labels where the month (daily) or year (weekly) changes, at least 60px apart
  const dates: { i: number; text: string }[] = [];
  candles.forEach((c, i) => {
    const cut = timeframe === "daily" ? 7 : 4;
    if (!i || c.date.slice(0, cut) === candles[i - 1].date.slice(0, cut)) return;
    if (dates.length && x(i) - x(dates[dates.length - 1].i) < 60) return;
    dates.push({ i, text: timeframe === "weekly" ? c.date.slice(0, 4) : new Date(`${c.date}T00:00:00`).toLocaleDateString("en-GB", { month: "short", year: "2-digit" }) });
  });

  const line = (field: "ema21" | "sma200") => candles.map((c, i) => c[field] == null ? "" : `${i && candles[i - 1][field] != null ? "L" : "M"}${x(i)},${y(c[field]!)}`).join("");
  const active = hover == null ? null : candles[hover];
  const before = hover ? candles[hover - 1] : null;
  const average = hover != null && hover >= AVERAGE ? candles.slice(hover - AVERAGE, hover).reduce((sum, c) => sum + c.volume, 0) / AVERAGE : 0;

  return (
    <div className="ac">
      <div className="ac-head">
        <Segmented<View> label="Chart view" value={view} onChange={setView} options={[{ value: "simple", label: "Simple" }, { value: "full", label: "Full ALPHA" }]} />
        <span className="ac-key" style={key("var(--ac-rise)")}>EMA 50 rising (thick)</span>
        <span className="ac-key" style={key("var(--ac-down)")}>EMA 50 falling (thin)</span>
        <span className="muted">Bars below: volume</span>
        {full ? <>
          {LINES.map(([field, label, color]) => <span key={field} className="ac-key" style={key(color)}>{label}</span>)}
          <span className="ac-key" style={key("var(--ac-psar)")}>PSAR (+)</span>
          <span>▲ buy / ▼ sell signal</span>
          <span>Background: green = stronger than NIFTY, red = weaker</span>
        </> : null}
        {data.forming ? <span className="muted">Last candle still forming</span> : null}
      </div>
      <div className="ac-body">
        <div ref={plot} className="ac-plot" role="img"
          aria-label={`${symbol} ${timeframe} candles, ${dayLabel(candles[0].date)} to ${dayLabel(last.date)}, last close ${marketNumber(last.close)}`}
          onPointerMove={event => {
            const i = Math.floor((event.clientX - event.currentTarget.getBoundingClientRect().left - PAD.left) / band);
            setHover(i >= 0 && i < candles.length ? i : null);
          }} onPointerLeave={() => setHover(null)}>
          {width ? (
            <svg width={width} height={HEIGHT} aria-hidden="true">
              {full ? blocks.map(b => <rect key={b.from} x={x(b.from) - band / 2} y={0} width={(b.to - b.from + 1) * band} height={bottom} fill={b.strong ? "var(--ac-up)" : "var(--ac-down)"} opacity={0.09} />) : null}
              {ticks(low, high).map(v => (
                <g key={v}>
                  <line x1={0} x2={width - PAD.right} y1={y(v)} y2={y(v)} stroke="var(--grid)" />
                  {Math.abs(y(v) - y(last.close)) > 14 ? <text x={width - PAD.right + 6} y={y(v) + 4}>{v.toLocaleString("en-IN", { maximumFractionDigits: digits, minimumFractionDigits: digits })}</text> : null}
                </g>
              ))}
              {dates.map(d => (
                <g key={d.i}>
                  <line x1={x(d.i)} x2={x(d.i)} y1={0} y2={bottom} stroke="var(--grid)" />
                  <text x={x(d.i)} y={HEIGHT - 8} textAnchor="middle">{d.text}</text>
                </g>
              ))}
              {hover != null ? <line x1={x(hover)} x2={x(hover)} y1={0} y2={bottom} stroke="var(--line-strong)" /> : null}
              {candles.map((c, i) => {
                const color = c.close >= c.open ? "var(--ac-up)" : "var(--ac-down)";
                return (
                  <g key={c.date}>
                    <line x1={x(i)} x2={x(i)} y1={y(c.high)} y2={y(c.low)} stroke={color} />
                    <rect x={x(i) - body / 2} width={body} y={VOLUME.bottom - (c.volume / topVolume) * (VOLUME.bottom - VOLUME.top)} height={(c.volume / topVolume) * (VOLUME.bottom - VOLUME.top)} fill={color} opacity={0.45} />
                    <rect x={x(i) - body / 2} width={body} y={y(Math.max(c.open, c.close))} height={Math.max(Math.abs(y(c.open) - y(c.close)), 1)} fill={color} />
                  </g>
                );
              })}
              {full ? LINES.map(([field, , color]) => <path key={field} d={line(field)} fill="none" stroke={color} strokeWidth={2} strokeLinejoin="round" />) : null}
              {candles.map((c, i) => i && c.ema50 != null && candles[i - 1].ema50 != null
                ? <line key={c.date} x1={x(i - 1)} y1={y(candles[i - 1].ema50!)} x2={x(i)} y2={y(c.ema50)} stroke={c.ema50_up ? "var(--ac-rise)" : "var(--ac-down)"} strokeWidth={c.ema50_up ? 5 : 1.5} strokeLinecap="round" /> : null)}
              {full ? candles.map((c, i) => (
                <g key={c.date}>
                  {c.psar != null ? <path d={`M${x(i) - 3},${y(c.psar)}h6M${x(i)},${y(c.psar) - 3}v6`} stroke="var(--ac-psar)" strokeWidth={1.5} /> : null}
                  {c.buy ? <path d={`M${x(i)},${y(c.low) + 5}l6,10h-12z`} fill="var(--ac-up)" /> : null}
                  {c.sell ? <path d={`M${x(i)},${y(c.high) - 5}l6,-10h-12z`} fill="var(--ac-down)" /> : null}
                </g>
              )) : null}
              <text x={width - PAD.right + 6} y={y(last.close) + 4} style={{ fill: "var(--ink)", fontWeight: 700 }}>{last.close.toLocaleString("en-IN", { maximumFractionDigits: 2 })}</text>
            </svg>
          ) : null}
          {active ? (
            <div className="ac-tip" style={hover! > candles.length / 2 ? { left: 8 } : { right: PAD.right + 8 }}>
              <strong>{timeframe === "weekly" ? "Week of " : ""}{dayLabel(active.date)}{before ? ` · ${signedPercent((active.close / before.close - 1) * 100)}` : ""}</strong>
              <span>O {marketNumber(active.open)} · H {marketNumber(active.high)}</span>
              <span>L {marketNumber(active.low)} · C {marketNumber(active.close)}</span>
              <span>EMA 50 {marketNumber(active.ema50)}{active.ema50_up == null ? "" : active.ema50_up ? " rising" : " falling"}</span>
              <span>Volume {active.volume.toLocaleString("en-IN", { notation: "compact", maximumFractionDigits: 1 })}{average ? ` · ${(active.volume / average).toFixed(1)}x the ${AVERAGE}-candle average` : ""}</span>
              {full ? <span>EMA 21 {marketNumber(active.ema21)} · SMA 200 {marketNumber(active.sma200)}</span> : null}
              {full ? <span>PSAR {marketNumber(active.psar)}</span> : null}
            </div>
          ) : null}
        </div>
        <table className="ac-table" aria-label="ALPHA table">
          <tbody>{data.table.map(row => (
            <tr key={row.indicator}>
              <td>{row.indicator}</td><td className={row.signal_bull ? "on" : "off"}>{row.signal}</td>
              <td>{row.ema_label}</td><td>{row.ema_value == null ? "—" : marketNumber(row.ema_value)}</td><td className={row.pct_bull ? "on" : "off"}>{row.pct_change}</td>
            </tr>
          ))}</tbody>
        </table>
      </div>
    </div>
  );
}
