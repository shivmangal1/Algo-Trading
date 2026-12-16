import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { BOTS, ago, parseIst, signedRupees as signedMoney, type BotId } from "../lib/paperbot";

interface BotRisk { bot: BotId; legs: number; priced: string; unread_vol: number; pnl: Record<string, number>; delta_per_point: number }
interface Risk { spot: number; spot_time: string; scenarios: number[]; total: Record<string, number>; delta_per_point: number; bots: BotRisk[] }

const key = (gap: number) => gap.toFixed(1);
const gapLabel = (gap: number) => `${gap > 0 ? "+" : gap < 0 ? "−" : ""}${Math.abs(gap)}%`;

/** All bots' open NIFTY options and futures together: what an overnight gap does to the whole paper account. */
export function GapRisk({ refresh }: { refresh: number }) {
  const [risk, setRisk] = useState<Risk | null>(null);
  const [error, setError] = useState("");
  const [hover, setHover] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  const [open, setOpen] = useState(() => localStorage.getItem("gap-risk-open") === "1");
  const toggle = () => setOpen(value => { localStorage.setItem("gap-risk-open", value ? "0" : "1"); return !value; });

  useEffect(() => {
    api<Risk>("/api/paper-bots/risk", { cache: "no-store" }).then(value => { setRisk(value); setError(""); })
      .catch(failure => setError((failure as Error).message));
  }, [refresh]);

  if (error) return null;               // an older server without the endpoint: the rest of the page still works
  if (!risk) return null;
  if (!risk.bots.length) {
    return (
      <section className="card gr" aria-label="NIFTY gap risk">
        <div className="gr-head"><div><h2>If NIFTY gaps overnight</h2><p>No bot holds NIFTY options or futures right now.</p></div></div>
      </section>
    );
  }
  const values = risk.scenarios.map(gap => risk.total[key(gap)] ?? 0);
  const worstIndex = values.indexOf(Math.min(...values));
  const extent = Math.max(...values.map(Math.abs), 1);
  const focus = hover ?? worstIndex;
  const focusValue = values[focus];
  const both = values[0] < 0 && values[values.length - 1] < 0;
  const delta = risk.delta_per_point;
  const shape = both ? "Loses both ways" : values[0] < values[values.length - 1] ? "Long NIFTY" : "Short NIFTY";

  if (!open) {
    return (
      <section className="card gr gr-folded" aria-label="NIFTY gap risk">
        <button type="button" className="gr-fold" aria-expanded={false} onClick={toggle}>
          <span className="gr-fold-title">If NIFTY gaps overnight</span>
          <span className="gr-fold-facts">
            <span>Worst of ±3% <b className={`num ${values[worstIndex] < 0 ? "negative" : "positive"}`}>{signedMoney(values[worstIndex])}</b> at NIFTY {gapLabel(risk.scenarios[worstIndex])}</span>
            <span>{shape}</span>
            <span><b className="num">{signedMoney(delta)}</b> per point</span>
          </span>
          <span className="gr-fold-more">Details</span>
        </button>
      </section>
    );
  }

  return (
    <section className="card gr" aria-label="NIFTY gap risk">
      <div className="gr-head">
        <div>
          <h2>If NIFTY gaps overnight</h2>
          <p>All {risk.bots.length} bots with NIFTY options or futures, together. NIFTY {risk.spot.toLocaleString("en-IN", { maximumFractionDigits: 2 })} · prices {ago(parseIst(risk.spot_time))}.</p>
        </div>
        <div className="gr-actions">
          <button type="button" className="btn ghost sm" aria-pressed={table} onClick={() => setTable(value => !value)}>{table ? "Chart" : "By bot"}</button>
          <button type="button" className="btn ghost sm" aria-expanded onClick={toggle}>Hide</button>
        </div>
      </div>
      <div className="gr-tiles">
        <div><small>Worst of ±3%</small><b className="num negative">{signedMoney(values[worstIndex])}</b><span>NIFTY {gapLabel(risk.scenarios[worstIndex])}</span></div>
        <div><small>Net exposure</small><b className="num">{signedMoney(delta)}</b><span>per NIFTY point ({delta >= 0 ? "gains when NIFTY rises" : "gains when NIFTY falls"})</span></div>
        <div><small>Shape</small><b>{shape}</b><span>{both ? "short options: big moves hurt in either direction" : "one direction carries the risk"}</span></div>
      </div>
      {table ? (
        <div className="table-wrap">
          <table className="data gr-table">
            <thead><tr><th>Bot</th>{risk.scenarios.map(gap => <th key={gap} className="numeric">{gapLabel(gap)}</th>)}<th className="numeric">Per point</th></tr></thead>
            <tbody>
              {risk.bots.map(row => (
                <tr key={row.bot}>
                  <td>{BOTS[row.bot]?.short || row.bot}<small className="muted"> · {row.legs} legs, prices {ago(parseIst(row.priced))}{row.unread_vol ? ` · ${row.unread_vol} at an assumed 13% volatility` : ""}</small></td>
                  {risk.scenarios.map(gap => <td key={gap} className={`numeric num ${row.pnl[key(gap)] < 0 ? "negative" : "positive"}`}>{signedMoney(row.pnl[key(gap)])}</td>)}
                  <td className="numeric num">{signedMoney(row.delta_per_point)}</td>
                </tr>
              ))}
              <tr className="gr-total">
                <td>All bots</td>
                {values.map((value, index) => <td key={index} className={`numeric num ${value < 0 ? "negative" : "positive"}`}>{signedMoney(value)}</td>)}
                <td className="numeric num">{signedMoney(delta)}</td>
              </tr>
            </tbody>
          </table>
        </div>
      ) : (
        <div className="gr-chart">
          <p className="gr-readout" aria-live="polite">NIFTY {gapLabel(risk.scenarios[focus])}: <b className={`num ${focusValue < 0 ? "negative" : "positive"}`}>{signedMoney(focusValue)}</b></p>
          <div className="gr-bars" role="img" aria-label={`P&L if NIFTY gaps: ${risk.scenarios.map((gap, i) => `${gapLabel(gap)} ${signedMoney(values[i])}`).join(", ")}`}
            onMouseLeave={() => setHover(null)}>
            {risk.scenarios.map((gap, index) => {
              const value = values[index];
              const height = `${(Math.abs(value) / extent) * 100}%`;
              return (
                <button key={gap} type="button" className={`gr-col${index === focus ? " on" : ""}`} onMouseEnter={() => setHover(index)} onFocus={() => setHover(index)}
                  aria-label={`NIFTY ${gapLabel(gap)}: ${signedMoney(value)}`}>
                  <span className="gr-half up">{value > 0 ? <span className="gr-bar gain" style={{ height }} /> : null}</span>
                  <span className="gr-half down">{value < 0 ? <span className="gr-bar loss" style={{ height }} /> : null}</span>
                  <span className="gr-x">{gapLabel(gap)}</span>
                </button>
              );
            })}
          </div>
          <p className="gr-note muted">Each option repriced at its own volatility with NIFTY moved and the expiry unchanged; futures move point for point. Stocks are not included.</p>
        </div>
      )}
    </section>
  );
}
