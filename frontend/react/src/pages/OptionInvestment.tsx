import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { IconChevronLeft, IconRefresh } from "../components/icons";
import { Alert, Spinner } from "../components/ui";
import { api } from "../lib/api";

/** NIFTY option investment: premium held in puts and calls for one expiry and day (backend/option_investment.py). */

interface Side {
  inv: number; curr: number; profit: number; invChange: number | null;
  maxStrike: number | null; maxInv: number | null; maxInvBefore: number | null; maxStrikeBefore: number | null; shift: number | null;
}
interface Move { price: number; fromOpen: number; change: number | null; oi: number; oiChange: number | null; oiChangePct: number | null }
interface Snapshot {
  time: string; put: Side; call: Side; pcrInv: number | null; pcrCurr: number | null;
  future: Move | null; spot: Move | null; buildup: string | null;
}
interface StrikeSide { inv: number; curr: number; profit: number; oi: number }
interface DayData {
  expiry: string; day: string; previousDay: string | null; snapshots: Snapshot[];
  strikes: { strike: number; put: StrikeSide; call: StrikeSide }[]; missing: string[]; final: boolean; fetchedAt: string;
}
interface Choice { expiry: string; dates: string[] }

const dayText = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric" });
const num = (value: number, digits = 0) => value.toLocaleString("en-IN", { minimumFractionDigits: digits, maximumFractionDigits: digits });
const signed = (value: number, digits = 0) => `${value > 0 ? "+" : value < 0 ? "−" : ""}${num(Math.abs(value), digits)}`;
const cr = (value: number | null) => (value == null ? "—" : `${num(value, 1)} Cr`);
const signedCr = (value: number) => `${signed(value, 1)} Cr`;
const tone = (value: number | null | undefined) => (value == null ? "muted" : value > 0 ? "positive" : value < 0 ? "negative" : "");

/** Big block arrow: green up, red down, nothing for no change. */
function Arrow({ value }: { value: number | null | undefined }) {
  if (!value) return null;
  return (
    <svg className={`oinv-arrow ${value > 0 ? "up" : "down"}`} viewBox="0 0 24 26" role="img" aria-label={value > 0 ? "up" : "down"}>
      <path d="M7 1h10v12h6L12 25 1 13h6z" />
    </svg>
  );
}

const BUILDUP_HELP: Record<string, string> = {
  "Long buildup": "Price up, open interest up: new buyers",
  "Short buildup": "Price down, open interest up: new sellers",
  "Short covering": "Price up, open interest down: sellers closing",
  "Long unwinding": "Price down, open interest down: buyers closing",
};

function SideRow({ name, side, previousDay, middle }: { name: "PE" | "CE"; side: Side; previousDay: string | null; middle?: React.ReactNode }) {
  const word = name === "PE" ? "put" : "call";
  return (
    <div className={`oinv-row ${word}`}>
      <div className="oinv-left">
        <div><span>{name} INV</span> <b className="num">{cr(side.inv)}</b>{side.invChange != null ? <small className={tone(side.invChange)} title={`Against ${previousDay}, same strikes`}> [{signedCr(side.invChange)}]</small> : null}</div>
        <div><span>{name} CURR</span> <b className="num">{cr(side.curr)}</b></div>
        <div className="oinv-profit" title={`INV − CURR: the ${word} sellers' estimated profit at the day's average price`}>
          <span>{name} PROFIT</span> <b className={`num ${tone(side.profit)}`}>{signedCr(side.profit)}</b> <Arrow value={side.profit} />
        </div>
      </div>
      <div className="oinv-line"><span>{middle}</span></div>
      <div className="oinv-right">
        <strong>{side.maxStrike ?? "—"} {name}</strong>
        <small>MAX INVESTMENT {name}</small>
        <div title={previousDay ? `This strike on ${previousDay} → now` : undefined}>{side.maxInvBefore == null ? "N/A" : cr(side.maxInvBefore)} → <b>{cr(side.maxInv)}</b></div>
        <small>SHIFT {side.shift == null ? "N/A" : side.shift === 0 ? `none (still ${side.maxStrike})` : `${side.maxStrikeBefore} → ${side.maxStrike} (${signed(side.shift)})`}</small>
      </div>
    </div>
  );
}

/** Put-call ratio of the premium through the day: at the average price and now. */
function PcrChart({ rows, selected, onSelect }: { rows: Snapshot[]; selected: number; onSelect: (index: number) => void }) {
  const points = rows.filter(row => row.pcrInv != null && row.pcrCurr != null);
  if (points.length < 2) return null;
  const values = points.flatMap(row => [row.pcrInv!, row.pcrCurr!, 1]);
  const low = Math.min(...values), high = Math.max(...values), pad = (high - low) * 0.1 || 0.1;
  const x = (i: number) => 44 + (i / (rows.length - 1)) * 640;
  const y = (v: number) => 12 + (1 - (v - low + pad) / (high - low + 2 * pad)) * 150;
  const line = (key: "pcrInv" | "pcrCurr") => rows.map((row, i) => (row[key] == null ? "" : `${x(i).toFixed(1)},${y(row[key]!).toFixed(1)}`)).filter(Boolean).join(" ");
  return (
    <figure className="oinv-chart">
      <figcaption><b>PCR through the day</b> <span className="key curr">Current</span> <span className="key inv">Investment</span></figcaption>
      <svg viewBox="0 0 700 190" role="img" aria-label="Put-call ratio of premium after each half hour">
        <line className="one" x1="44" x2="684" y1={y(1)} y2={y(1)} /><text x="38" y={y(1) + 4} textAnchor="end">1.00</text>
        <line className="now" x1={x(selected)} x2={x(selected)} y1="8" y2="166" />
        <polyline className="inv" points={line("pcrInv")} /><polyline className="curr" points={line("pcrCurr")} />
        {rows.map((row, i) => (
          <g key={row.time} onClick={() => onSelect(i)}>
            <rect x={x(i) - 25} y="0" width="50" height="190" fill="transparent"><title>{`${row.time}: PCR current ${row.pcrCurr ?? "—"}, investment ${row.pcrInv ?? "—"}`}</title></rect>
            <text x={x(i)} y="184" textAnchor="middle" className={i === selected ? "on" : ""}>{row.time}</text>
          </g>
        ))}
      </svg>
    </figure>
  );
}

export function OptionInvestmentPage() {
  const [choices, setChoices] = useState<Choice[] | null>(null);
  const [expiry, setExpiry] = useState("");
  const [day, setDay] = useState("");
  const [data, setData] = useState<DayData | null>(null);
  const [index, setIndex] = useState(0);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [showStrikes, setShowStrikes] = useState(false);
  const request = useRef(0);

  useEffect(() => {
    api<{ expiries: Choice[] }>("/api/option-investment/choices").then(({ expiries }) => {
      setChoices(expiries);
      const today = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
      const current = [...expiries].reverse().find(item => item.expiry >= today) || expiries[0];     // the nearest expiry
      if (current) { setExpiry(current.expiry); setDay(current.dates[0]); }
    }).catch(failure => { setChoices([]); setError((failure as Error).message); });
  }, []);

  const load = useCallback(async (refresh = false) => {
    if (!expiry || !day) return;
    const id = ++request.current;          // an answer to an older choice is dropped
    setLoading(true);
    setError("");
    try {
      const next = await api<DayData>(`/api/option-investment?expiry=${expiry}&date=${day}${refresh ? "&refresh=1" : ""}`, { cache: "no-store" });
      if (id !== request.current) return;
      setData(next);
      setIndex(next.snapshots.length - 1);
    } catch (failure) {
      if (id !== request.current) return;
      setData(null);
      setError((failure as Error).message);
    } finally {
      if (id === request.current) setLoading(false);
    }
  }, [expiry, day]);
  useEffect(() => { void load(); }, [load]);

  const dates = useMemo(() => choices?.find(item => item.expiry === expiry)?.dates || [], [choices, expiry]);
  const position = dates.indexOf(day);
  const pickExpiry = (value: string) => {
    const next = choices?.find(item => item.expiry === value)?.dates || [];
    setExpiry(value);
    setDay(next.includes(day) ? day : next[0] || "");
  };
  const shown = data && data.expiry === expiry && data.day === day ? data : null;
  const now = shown?.snapshots[Math.min(index, shown.snapshots.length - 1)];

  return (
    <>
      <div className="page-head">
        <div>
          <p className="eyebrow">NIFTY options</p>
          <h1>Option investment</h1>
          <p>How much premium sits in puts and calls for one expiry, where most of it is, and whether the sellers are ahead.</p>
        </div>
      </div>

      <section className="card" aria-label="Option investment">
        <div className="oinv-bar">
          <label className="oinv-pick"><span>Expiry</span>
            <select className="select" value={expiry} onChange={event => pickExpiry(event.target.value)} disabled={!choices?.length}>
              {choices?.map(item => <option key={item.expiry} value={item.expiry}>{dayText(item.expiry)}</option>)}
            </select>
          </label>
          <div className="oinv-pick"><span id="oinv-date">Date</span>
            <div className="oinv-step">
              <button type="button" className="btn icon" title="Previous day" aria-label="Previous day" disabled={position < 0 || position >= dates.length - 1} onClick={() => setDay(dates[position + 1])}><IconChevronLeft size={17} /></button>
              <select className="select" aria-labelledby="oinv-date" value={day} onChange={event => setDay(event.target.value)} disabled={!dates.length}>
                {dates.map(item => <option key={item} value={item}>{dayText(item)}</option>)}
              </select>
              <button type="button" className="btn icon next" title="Next day" aria-label="Next day" disabled={position <= 0} onClick={() => setDay(dates[position - 1])}><IconChevronLeft size={17} /></button>
            </div>
          </div>
          {shown && !shown.final ? <button type="button" className="btn oinv-refresh" disabled={loading} onClick={() => void load(true)}><IconRefresh size={15} />Refresh</button> : null}
        </div>

        {error ? <div className="card-body"><Alert>{error}</Alert></div> : null}
        {loading && !shown ? <div className="empty"><Spinner /><strong>Fetching {day ? dayText(day) : ""} from ICICI Direct</strong><span>About 20–30 seconds the first time; a finished day is then saved and opens at once.</span></div> : null}
        {choices && !choices.length && !error ? <div className="empty"><span>No expiries found.</span></div> : null}

        {shown && now ? (
          <div className="card-body oinv">
            <div className="oinv-times" role="group" aria-label="Time of day">
              {shown.snapshots.map((row, i) => <button key={row.time} type="button" className={i === index ? "on" : ""} aria-pressed={i === index} onClick={() => setIndex(i)}>{row.time}</button>)}
            </div>
            <h2>{dayText(shown.day)}, {now.time}</h2>

            <SideRow name="PE" side={now.put} previousDay={shown.previousDay} middle={<>PCR INV = <b>{now.pcrInv ?? "—"}</b> · PCR CURR = <b>{now.pcrCurr ?? "—"}</b></>} />
            <SideRow name="CE" side={now.call} previousDay={shown.previousDay} />
            <div className="oinv-row price">
              <div className="oinv-left">
                {now.future ? <>
                  <div><span>PRICE</span> <b className="num">{num(now.future.price, 2)}</b>{now.future.change != null ? <small className={tone(now.future.change)}> [{signed(now.future.change)}]</small> : null} <Arrow value={now.future.change} /></div>
                  <div><span>OI</span> <b className="num">{now.future.oiChangePct == null ? "—" : `${signed(now.future.oiChangePct, 1)}%`}</b>{now.future.oiChange != null ? <small> | {signed(now.future.oiChange / 1e5, 1)} L</small> : null} <Arrow value={now.future.oiChange} /></div>
                  <div><small className="muted">{signed(now.future.fromOpen)} from the day's open</small></div>
                </> : <span className="muted">No futures data</span>}
              </div>
              <div className="oinv-line"><span title={now.buildup ? BUILDUP_HELP[now.buildup] : undefined}><b>{now.buildup?.toUpperCase() || "—"}</b></span></div>
              <div className="oinv-right">
                <strong>{now.spot ? num(now.spot.price, 2) : "—"}</strong>
                <small>NIFTY SPOT</small>
                {now.spot?.change != null ? <div className={tone(now.spot.change)}>{signed(now.spot.change)} <Arrow value={now.spot.change} /></div> : null}
              </div>
            </div>

            <PcrChart rows={shown.snapshots} selected={index} onSelect={setIndex} />

            <p className="muted oinv-note">
              INV = open interest × the day's average price; CURR = open interest × the price now; PROFIT = INV − CURR, the option sellers' side.
              It is an estimate: open interest doesn't show who holds a contract or when it was opened. PCR here compares premium value, not open interest,
              so the usual PCR rules don't apply directly. Changes are against {shown.previousDay ? dayText(shown.previousDay) : "the previous day"}.
              {shown.missing.length ? ` No trades that day in: ${shown.missing.join(", ")}.` : ""}
            </p>

            <button type="button" className="btn sm" aria-expanded={showStrikes} onClick={() => setShowStrikes(value => !value)}>{showStrikes ? "Hide strikes" : "Show every strike"}</button>
            {showStrikes ? (
              <div className="table-wrap">
                <table className="data">
                  <thead>
                    <tr><th className="numeric">PE INV (Cr)</th><th className="numeric">PE CURR</th><th className="numeric">PE profit</th><th className="numeric">Strike</th><th className="numeric">CE INV (Cr)</th><th className="numeric">CE CURR</th><th className="numeric">CE profit</th></tr>
                  </thead>
                  <tbody>
                    {shown.strikes.map(({ strike, put, call }) => (
                      <tr key={strike}>
                        <td className="numeric">{num(put.inv, 1)}</td><td className="numeric">{num(put.curr, 1)}</td><td className={`numeric ${tone(put.profit)}`}>{signed(put.profit, 1)}</td>
                        <td className="numeric"><strong>{strike}</strong></td>
                        <td className="numeric">{num(call.inv, 1)}</td><td className="numeric">{num(call.curr, 1)}</td><td className={`numeric ${tone(call.profit)}`}>{signed(call.profit, 1)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <small className="muted">At the last reading of the day ({shown.snapshots[shown.snapshots.length - 1].time}).</small>
              </div>
            ) : null}
          </div>
        ) : null}
      </section>
    </>
  );
}
