import { useEffect, useMemo, useRef, useState } from "react";
import { compactInr, istDateTime, pnlAt, sdPrice, YEAR_MS, type AnalyzerData, type Leg } from "../lib/analyzer";
import { signedMoney } from "../lib/format";

const PLOT_H = 300;
const OI_H = 64;
const PAD = { left: 60, right: 74, top: 26, bottom: 24 };
const SAMPLES = 260;

export interface PayoffChartProps {
  legs: Leg[];
  carry: number;
  booked: boolean;
  spot: number;
  now: number;
  targetAt: number;
  expiryAt: number;
  targetPrice: number;
  range: [number, number];
  sigma: number;
  oi: AnalyzerData["oi"];
  onPick: (price: number) => void;
}

function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(800);
  useEffect(() => {
    if (!ref.current) return;
    const observer = new ResizeObserver(entries => setWidth(Math.max(320, Math.round(entries[0].contentRect.width))));
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, []);
  return { ref, width };
}

/** Round axis steps: 1, 2, 2.5, 5 × 10^n. */
function ticks(low: number, high: number, count: number): number[] {
  const raw = (high - low) / count;
  const power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map(value => value * power).find(value => value >= raw) || raw;
  const out: number[] = [];
  for (let value = Math.ceil(low / step) * step; value <= high + 1e-9; value += step) out.push(Math.round(value * 1e6) / 1e6);
  return out;
}

const price = (value: number) => value.toLocaleString("en-IN", { maximumFractionDigits: value < 1000 ? 2 : 0 });
const pct = (value: number, base: number) => `${value >= base ? "+" : ""}${(((value - base) / base) * 100).toFixed(1)}%`;

/** Payoff of the selected legs: at expiry and on the target date, over a range of underlying prices. */
export function PayoffChart(props: PayoffChartProps) {
  const { legs, carry, booked, spot, now, targetAt, expiryAt, targetPrice, range, sigma, oi, onPick } = props;
  const { ref, width } = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const [lo, hi] = range;
  const plotW = width - PAD.left - PAD.right;

  const curves = useMemo(() => {
    const xs = Array.from({ length: SAMPLES + 1 }, (_, index) => lo + ((hi - lo) * index) / SAMPLES);
    const options = { carry, booked };
    return {
      xs,
      expiry: xs.map(x => pnlAt(legs, x, expiryAt, options)),
      target: xs.map(x => pnlAt(legs, x, targetAt, options)),
    };
  }, [legs, carry, booked, lo, hi, expiryAt, targetAt]);

  const [yMin, yMax] = useMemo(() => {
    const all = [...curves.expiry, ...curves.target, 0];
    let min = Math.min(...all), max = Math.max(...all);
    const span = Math.max(max - min, 1000);
    min -= span * 0.08; max += span * 0.08;
    return [min, max];
  }, [curves]);

  const sx = (value: number) => PAD.left + ((value - lo) / (hi - lo)) * plotW;
  const sy = (value: number) => PAD.top + (1 - (value - yMin) / (yMax - yMin)) * (PLOT_H - PAD.top - PAD.bottom);
  const line = (values: number[]) => values.map((value, index) => `${index ? "L" : "M"}${sx(curves.xs[index]).toFixed(1)},${sy(value).toFixed(1)}`).join("");
  const zeroY = sy(0);
  const area = `${line(curves.expiry)}L${sx(hi)},${zeroY}L${sx(lo)},${zeroY}Z`;

  const years = Math.max((expiryAt - now) / YEAR_MS, 0);
  const sdLines = [-2, -1, 1, 2]
    .map(n => ({ n, value: sdPrice(spot, sigma, years, n) }))
    .filter(item => item.value > lo && item.value < hi);

  const xTicks = ticks(lo, hi, Math.max(3, Math.floor(plotW / 110)));
  const yTicks = ticks(yMin, yMax, 5);

  // Direct labels at the right end, nudged apart when they would overlap.
  const endExpiry = sy(curves.expiry[SAMPLES]);
  let endTarget = sy(curves.target[SAMPLES]);
  if (Math.abs(endTarget - endExpiry) < 14) endTarget = endExpiry + (endTarget >= endExpiry ? 14 : -14);

  const onMove = (event: React.PointerEvent<SVGSVGElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    const x = event.clientX - box.left;
    if (x < PAD.left || x > PAD.left + plotW) { setHover(null); return; }
    setHover(Math.round(((x - PAD.left) / plotW) * SAMPLES));
  };

  const active = hover == null ? null : { x: curves.xs[hover], expiry: curves.expiry[hover], target: curves.target[hover] };
  const visibleOi = oi.filter(row => row.strike >= lo && row.strike <= hi);
  const oiMax = Math.max(1, ...visibleOi.flatMap(row => [row.callOi || 0, row.putOi || 0]));
  const strikeGap = visibleOi.length > 1 ? Math.abs(sx(visibleOi[1].strike) - sx(visibleOi[0].strike)) : 12;
  const barW = Math.max(2, Math.min(10, strikeGap * 0.36));
  const totals = visibleOi.reduce((sum, row) => ({ call: sum.call + (row.callOi || 0), put: sum.put + (row.putOi || 0) }), { call: 0, put: 0 });

  return (
    <div className="pa-chart" ref={ref}>
      <div className="pa-legend" aria-hidden="true">
        <span><i className="pa-key expiry" />At expiry · {istDateTime(expiryAt)}</span>
        <span><i className="pa-key target" />On target date · {istDateTime(targetAt)}</span>
      </div>
      <div className="pa-plot">
        <svg width={width} height={PLOT_H} role="img"
          aria-label={`Payoff from ${price(lo)} to ${price(hi)}. At ${price(spot)} the P&L is ${signedMoney(pnlAt(legs, spot, now, { carry, booked }))} today.`}
          onPointerMove={onMove} onPointerLeave={() => setHover(null)}
          onClick={() => { if (active) onPick(Math.round(active.x)); }}>
          <defs>
            <clipPath id="pa-above"><rect x={PAD.left} y={0} width={plotW} height={Math.max(zeroY, 0)} /></clipPath>
            <clipPath id="pa-below"><rect x={PAD.left} y={zeroY} width={plotW} height={Math.max(PLOT_H - zeroY, 0)} /></clipPath>
          </defs>
          {yTicks.map(value => (
            <g key={value}>
              <line x1={PAD.left} x2={PAD.left + plotW} y1={sy(value)} y2={sy(value)} stroke="var(--grid)" />
              <text x={PAD.left - 8} y={sy(value) + 4} textAnchor="end" className="pa-tick">{compactInr(value)}</text>
            </g>
          ))}
          {xTicks.map(value => (
            <text key={value} x={sx(value)} y={PLOT_H - 6} textAnchor="middle" className="pa-tick">{price(value)}</text>
          ))}
          <path d={area} fill="var(--good-soft)" clipPath="url(#pa-above)" />
          <path d={area} fill="var(--bad-soft)" clipPath="url(#pa-below)" />
          <line x1={PAD.left} x2={PAD.left + plotW} y1={zeroY} y2={zeroY} stroke="var(--axis)" />

          {sdLines.map(item => (
            <g key={item.n}>
              <line x1={sx(item.value)} x2={sx(item.value)} y1={PAD.top} y2={PLOT_H - PAD.bottom} stroke="var(--axis)" strokeDasharray="3 4" />
              <text x={sx(item.value)} y={PAD.top - 8} textAnchor="middle" className="pa-tick">{item.n > 0 ? "+" : ""}{item.n}SD</text>
            </g>
          ))}
          <line x1={sx(spot)} x2={sx(spot)} y1={PAD.top} y2={PLOT_H - PAD.bottom} stroke="var(--ink-3)" />
          {Math.abs(targetPrice - spot) > 1e-6 && targetPrice > lo && targetPrice < hi ? (
            <line x1={sx(targetPrice)} x2={sx(targetPrice)} y1={PAD.top} y2={PLOT_H - PAD.bottom} stroke="var(--accent)" strokeDasharray="5 3" />
          ) : null}

          <path d={line(curves.expiry)} fill="none" className="pa-line expiry" />
          <path d={line(curves.target)} fill="none" className="pa-line target" />
          <text x={PAD.left + plotW + 6} y={endExpiry + 4} className="pa-end">Expiry</text>
          <text x={PAD.left + plotW + 6} y={endTarget + 4} className="pa-end">Target</text>

          {active ? (
            <g>
              <line x1={sx(active.x)} x2={sx(active.x)} y1={PAD.top} y2={PLOT_H - PAD.bottom} stroke="var(--line-strong)" />
              <circle cx={sx(active.x)} cy={sy(active.expiry)} r={4.5} className="pa-dot expiry" />
              <circle cx={sx(active.x)} cy={sy(active.target)} r={4.5} className="pa-dot target" />
            </g>
          ) : (
            <circle cx={sx(spot)} cy={sy(pnlAt(legs, spot, targetAt, { carry, booked }))} r={4.5} className="pa-dot target" />
          )}
        </svg>
        <span className="pa-spot" style={{ left: sx(spot) }}>Now {price(spot)}</span>
        {active ? (
          <div className={`pa-tooltip${sx(active.x) > width * 0.62 ? " left" : ""}`} style={{ left: sx(active.x), top: PAD.top + 6 }}>
            <span>When the price is at</span>
            <strong>{price(active.x)} <small className={active.x >= spot ? "positive" : "negative"}>{pct(active.x, spot)}</small></strong>
            <div><i className="pa-key target" />On {istDateTime(targetAt)}<b className={active.target >= 0 ? "positive" : "negative"}>{signedMoney(Math.round(active.target))}</b></div>
            <div><i className="pa-key expiry" />At expiry<b className={active.expiry >= 0 ? "positive" : "negative"}>{signedMoney(Math.round(active.expiry))}</b></div>
            <small>Click to set this as the target price</small>
          </div>
        ) : null}
      </div>

      {visibleOi.length ? (
        <div className="pa-oi">
          <div className="pa-legend small" aria-hidden="true">
            <span><i className="pa-key call" />Call OI {compactInr(totals.call).replace(/^-/, "")}</span>
            <span><i className="pa-key put" />Put OI {compactInr(totals.put).replace(/^-/, "")}</span>
          </div>
          <svg width={width} height={OI_H} role="img" aria-label="Open interest by strike for the nearest expiry">
            {visibleOi.map(row => {
              const x = sx(row.strike);
              const call = ((row.callOi || 0) / oiMax) * (OI_H - 6);
              const put = ((row.putOi || 0) / oiMax) * (OI_H - 6);
              return (
                <g key={row.strike}>
                  <title>{`${price(row.strike)}: call OI ${(row.callOi || 0).toLocaleString("en-IN")}, put OI ${(row.putOi || 0).toLocaleString("en-IN")}`}</title>
                  <rect x={x - barW - 0.5} y={OI_H - call} width={barW} height={call} rx={1.5} fill="var(--put)" opacity="0.75" />
                  <rect x={x + 0.5} y={OI_H - put} width={barW} height={put} rx={1.5} fill="var(--good)" opacity="0.75" />
                </g>
              );
            })}
            <line x1={sx(spot)} x2={sx(spot)} y1={0} y2={OI_H} stroke="var(--ink-3)" />
          </svg>
        </div>
      ) : null}
    </div>
  );
}
