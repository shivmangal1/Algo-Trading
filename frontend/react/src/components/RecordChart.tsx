import { useMemo, useRef, useState } from "react";
import { monthLabel, signedPercent, signedRupees, type RecordPoint } from "../lib/paperbot";

const HEIGHT = 260;
const PAD = { top: 12, bottom: 28 };

/** Round tick values for a percent axis: steps of 5, 10, 20, 25 or 50. */
function ticks(min: number, max: number): number[] {
  const span = max - min || 1;
  const step = [5, 10, 20, 25, 50, 100].find(candidate => span / candidate <= 5) || 100;
  const values: number[] = [];
  for (let value = Math.ceil(min / step) * step; value <= max; value += step) values.push(value);
  return values;
}

/**
 * Cumulative return on capital: backtest days, then paper-trading days.
 * One series, so no legend box: the phases are named on the chart and in the key.
 */
export function RecordChart({ points, capital, paperStart }: { points: RecordPoint[]; capital: number; paperStart: string | null }) {
  const ref = useRef<HTMLDivElement>(null);
  const [hover, setHover] = useState<number | null>(null);
  const pct = (point: RecordPoint) => (point.pnl / capital) * 100;

  const { min, max, axis } = useMemo(() => {
    const values = [0, ...points.map(point => (point.pnl / capital) * 100)];
    let low = Math.min(...values), high = Math.max(...values);
    const pad = Math.max((high - low) * 0.12, 2);
    low -= pad; high += pad;
    return { min: low, max: high, axis: ticks(low, high) };
  }, [points, capital]);

  const x = (index: number) => points.length <= 1 ? 50 : (index / (points.length - 1)) * 100;
  const y = (value: number) => PAD.top + (1 - (value - min) / (max - min)) * (HEIGHT - PAD.top - PAD.bottom);
  const split = points.findIndex(point => point.phase === "paper");
  const line = (from: number, to: number) =>
    points.slice(from, to).map((point, offset) => `${offset ? "L" : "M"}${x(from + offset)},${y(pct(point))}`).join(" ");
  const backtestPath = line(0, split < 0 ? points.length : split + 1);        // shares the first paper point
  const paperPath = split < 0 ? "" : line(split, points.length);
  const paperArea = split < 0 ? "" : `${paperPath} L${x(points.length - 1)},${y(min)} L${x(split)},${y(min)} Z`;

  const monthTicks = useMemo(() => {
    const seen: { index: number; label: string }[] = [];
    points.forEach((point, index) => {
      const month = point.date.slice(0, 7);
      if (index && month !== points[index - 1].date.slice(0, 7) && /-(01|04|07|10)$/.test(month)) {
        seen.push({ index, label: monthLabel(month).replace(/^(\w{3}) \d{2}(\d{2})$/, "$1 ’$2") });
      }
    });
    return seen;
  }, [points]);

  const active = hover == null ? null : points[hover];
  const last = points[points.length - 1];

  const onMove = (event: React.PointerEvent<HTMLDivElement>) => {
    const box = ref.current?.getBoundingClientRect();
    if (!box || !points.length) return;
    const fraction = Math.min(Math.max((event.clientX - box.left) / box.width, 0), 1);
    setHover(Math.round(fraction * (points.length - 1)));
  };

  if (points.length < 2) {
    return <div className="empty pb-chart-empty"><strong>No backtest yet</strong><span>Run the bot's backtest to see its record here.</span></div>;
  }

  return (
    <div className="rc">
      <div className="rc-axis" aria-hidden="true">
        {axis.map(value => <span key={value} style={{ top: y(value) - 7 }} className={value === 0 ? "base" : ""}>{value === 0 ? "0%" : signedPercent(value, 0)}</span>)}
      </div>
      <div ref={ref} className="rc-plot" onPointerMove={onMove} onPointerLeave={() => setHover(null)} role="img"
        aria-label={`Cumulative return from ${monthLabel(points[0].date)} to ${monthLabel(last.date)}: ${signedPercent(pct(last))}`}>
        <svg viewBox={`0 0 100 ${HEIGHT}`} preserveAspectRatio="none" width="100%" height={HEIGHT}>
          {axis.filter(value => value !== 0).map(value => (
            <line key={value} x1="0" x2="100" y1={y(value)} y2={y(value)} stroke="var(--grid)" strokeWidth="1" vectorEffect="non-scaling-stroke" />
          ))}
          <line x1="0" x2="100" y1={y(0)} y2={y(0)} stroke="var(--axis)" strokeWidth="1" strokeDasharray="4 4" vectorEffect="non-scaling-stroke" />
          {split >= 0 ? (
            <>
              <path d={paperArea} fill="var(--accent-soft)" stroke="none" />
              <line x1={x(split)} x2={x(split)} y1={PAD.top} y2={HEIGHT - PAD.bottom} stroke="var(--ink-3)" strokeWidth="1" strokeDasharray="3 3" vectorEffect="non-scaling-stroke" />
            </>
          ) : null}
          <path d={backtestPath} fill="none" stroke={split >= 0 ? "var(--rc-backtest)" : "var(--accent)"} strokeWidth="2"
            strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" />
          {paperPath ? <path d={paperPath} fill="none" stroke="var(--accent)" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" /> : null}
          {hover != null ? <line x1={x(hover)} x2={x(hover)} y1={PAD.top} y2={HEIGHT - PAD.bottom} stroke="var(--line-strong)" strokeWidth="1" vectorEffect="non-scaling-stroke" /> : null}
        </svg>
        {split >= 0 ? <span className="rc-split" style={{ left: `${x(split)}%`, top: PAD.top }}>Paper trading from {monthLabel(points[split].date)}</span> : null}
        <span className="rc-dot" style={{ left: `${x(hover ?? points.length - 1)}%`, top: y(pct(active ?? last)) }} />
        {active ? (
          <div className={`pb-tooltip${x(hover!) > 65 ? " left" : ""}`} style={{ left: `${x(hover!)}%`, top: Math.max(y(pct(active)) - 70, 0) }}>
            <strong>{monthLabel(active.date)} · {active.phase === "paper" ? "Paper trading" : "Backtest"}</strong>
            <span>{signedPercent(pct(active))} on capital</span>
            <span className={active.pnl >= 0 ? "positive" : "negative"}>{signedRupees(active.pnl)}</span>
          </div>
        ) : null}
        <div className="rc-x" aria-hidden="true">
          {monthTicks.map(tick => <span key={tick.index} style={{ left: `${x(tick.index)}%` }}>{tick.label}</span>)}
        </div>
      </div>
      {paperStart && split < 0 ? <p className="rc-note">Paper trading starts {monthLabel(paperStart)}; its days will continue this line.</p> : null}
    </div>
  );
}
