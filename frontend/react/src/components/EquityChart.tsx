import { useMemo, useRef, useState } from "react";
import { money, signedMoney } from "../lib/format";

export interface EquityPoint { label: string; value: number; note?: string }

const HEIGHT = 200;
const PAD = { top: 14, bottom: 26 };

/** Account value over time: one 2px line, a dashed starting-capital line, crosshair + tooltip on hover. */
export function EquityChart({ points, capital }: { points: EquityPoint[]; capital: number }) {
  const ref = useRef<HTMLDivElement>(null);
  const [hover, setHover] = useState<number | null>(null);

  const { min, max } = useMemo(() => {
    const values = [capital, ...points.map(point => point.value)];
    let low = Math.min(...values), high = Math.max(...values);
    const span = Math.max(high - low, capital * 0.01);
    low -= span * 0.15; high += span * 0.15;
    return { min: low, max: high };
  }, [points, capital]);

  const x = (index: number) => points.length === 1 ? 50 : (index / (points.length - 1)) * 100;
  const y = (value: number) => PAD.top + (1 - (value - min) / (max - min)) * (HEIGHT - PAD.top - PAD.bottom);
  const path = points.map((point, index) => `${index ? "L" : "M"}${x(index)},${y(point.value)}`).join(" ");
  const last = points[points.length - 1];
  const active = hover == null ? null : points[hover];

  const onMove = (event: React.PointerEvent<HTMLDivElement>) => {
    const box = ref.current?.getBoundingClientRect();
    if (!box || !points.length) return;
    const fraction = Math.min(Math.max((event.clientX - box.left) / box.width, 0), 1);
    setHover(Math.round(fraction * (points.length - 1)));
  };

  return (
    <div className="pb-chart">
      <div className="pb-chart-axis" aria-hidden="true">
        {[max - (max - min) * 0.08, min + (max - min) * 0.08]
          .filter(value => Math.abs(y(value) - y(capital)) > 18)       // never collide with the Start label
          .map(value => <span key={value} style={{ top: y(value) - 7 }}>{money(Math.round(value)).replace(/\.00$/, "")}</span>)}
        <span style={{ top: y(capital) - 7 }} className="base">Start {money(capital).replace(/\.00$/, "")}</span>
      </div>
      <div ref={ref} className="pb-chart-plot" onPointerMove={onMove} onPointerLeave={() => setHover(null)}
        role="img" aria-label={`Account value from ${points[0]?.label} to ${last?.label}: ${money(points[0]?.value)} to ${money(last?.value)}`}>
        <svg viewBox={`0 0 100 ${HEIGHT}`} preserveAspectRatio="none" width="100%" height={HEIGHT}>
          {[0.25, 0.5, 0.75].map(step => (
            <line key={step} x1="0" x2="100" y1={PAD.top + step * (HEIGHT - PAD.top - PAD.bottom)} y2={PAD.top + step * (HEIGHT - PAD.top - PAD.bottom)}
              stroke="var(--grid)" strokeWidth="1" vectorEffect="non-scaling-stroke" />
          ))}
          <line x1="0" x2="100" y1={y(capital)} y2={y(capital)} stroke="var(--axis)" strokeWidth="1" strokeDasharray="4 4" vectorEffect="non-scaling-stroke" />
          <path d={path} fill="none" stroke="var(--accent)" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" />
          {hover != null ? <line x1={x(hover)} x2={x(hover)} y1={PAD.top} y2={HEIGHT - PAD.bottom} stroke="var(--line-strong)" strokeWidth="1" vectorEffect="non-scaling-stroke" /> : null}
        </svg>
        {points.length ? (
          <span className="pb-chart-dot" style={{ left: `${x(hover ?? points.length - 1)}%`, top: y((active ?? last).value) }} />
        ) : null}
        {active ? (
          <div className={`pb-tooltip${x(hover!) > 70 ? " left" : ""}`} style={{ left: `${x(hover!)}%`, top: Math.max(y(active.value) - 64, 0) }}>
            <strong>{active.label}</strong>
            <span>{money(active.value)}</span>
            <span className={active.value - capital >= 0 ? "positive" : "negative"}>{signedMoney(active.value - capital)} since start</span>
            {active.note ? <small>{active.note}</small> : null}
          </div>
        ) : null}
        <div className="pb-chart-x" aria-hidden="true">
          <span>{points[0]?.label}</span>
          {points.length > 1 ? <span>{last.label}</span> : null}
        </div>
      </div>
    </div>
  );
}
