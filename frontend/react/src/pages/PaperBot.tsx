import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { EquityChart, type EquityPoint } from "../components/EquityChart";
import { IconLink, IconRefresh } from "../components/icons";
import { Alert, Spinner } from "../components/ui";
import { api } from "../lib/api";
import { marketNumber, marketSession, money, pnlTone, signedMoney } from "../lib/format";
import {
  BOTS, ago, botStatus, dayLabel, legPnl, lots, nextMonday, nextRollover, nextSession, parseIst, prettySymbol, timeLabel, tradeEvents,
  type BotData, type BotId, type Leg, type Status,
} from "../lib/paperbot";
import { useStore } from "../state/store";

// Paper bots: two NIFTY swing strategies trading virtual money on live prices.
// Read-only: the bots run on their own (Windows scheduled tasks, 9:00 on weekdays).

const POLL_MS = 15000;
const IDS = Object.keys(BOTS) as BotId[];

const percent = (value: number) => `${value > 0 ? "+" : value < 0 ? "−" : ""}${Math.abs(value).toFixed(2)}%`;
const points = (value: number) => `${Math.round(Math.abs(value)).toLocaleString("en-IN")} pts`;

function account(id: BotId, data: BotData | undefined) {
  const state = data?.state;
  const capital = state?.capital || BOTS[id].capital;
  const legs = state?.legs || [];
  const open = legs.reduce((sum, leg) => sum + legPnl(leg), 0);
  const booked = state?.realized || 0;
  const equity = capital + booked + open;
  return { capital, legs, open, booked, equity, change: equity - capital, returnPct: (equity / capital - 1) * 100, costs: state?.costs || 0 };
}

function StatusPill({ status }: { status: Status }) {
  return (
    <span className={`pb-status ${status.tone}`}>
      <span className={`dot${status.tone === "good" ? " good" : status.tone === "bad" ? " bad" : ""}${status.pulse ? " pulse" : ""}`} />
      {status.label}
    </span>
  );
}

/** One line on what the bot will do next. */
function nextStep(id: BotId, data: BotData | undefined): string {
  const state = data?.state;
  if (id === "trishul") {
    if (!state?.cycle) return `First trade ${dayLabel(nextRollover(), true)} at 9:30`;
    return `Next monthly rollover ${dayLabel(nextRollover(new Date(), state.last_roll_month === new Date().toISOString().slice(0, 7)), true)} at 9:30`;
  }
  if (!state?.week) return `First trade ${dayLabel(nextSession(), true)} at 9:30`;
  const roll = state.pair ? ` · futures roll ${dayLabel(parseIst(state.pair.near_expiry))} 3 pm` : "";
  return `Weekly roll ${dayLabel(nextMonday(), true)} 9:30${roll}`;
}

// ---------------------------------------------------------------- top of page

function Readiness({ all }: { all: Partial<Record<BotId, BotData>> }) {
  const { data, brokerId, openDialog } = useStore();
  const broker = data?.brokers?.find(item => item.id === brokerId) || data?.brokers?.find(item => item.broker === "zerodha");
  const session = marketSession();
  const scheduled = IDS.filter(id => all[id]?.schedule?.enabled).length;
  const supported = IDS.some(id => all[id]?.schedule?.supported);
  return (
    <section className="card pb-ready" aria-label="Before the market opens">
      <div className="pb-ready-item">
        <span className={`dot ${broker?.initialized ? "good" : "bad"}`} />
        <div>
          <strong>{broker?.initialized ? "Zerodha connected" : "Zerodha login needed"}</strong>
          <small>{broker?.initialized ? "The bots read live prices through this login." : "Log in every morning before 9:30, or the bots wait."}</small>
        </div>
        {!broker?.initialized ? (
          <button type="button" className="btn primary sm" onClick={() => openDialog({ kind: "broker", broker: "zerodha" })}><IconLink size={15} />Log in</button>
        ) : null}
      </div>
      <div className="pb-ready-item">
        <span className={`dot ${session.open ? "good pulse" : ""}`} />
        <div><strong>{session.label}</strong><small>NSE trades 9:15 am – 3:30 pm on weekdays.</small></div>
      </div>
      <div className="pb-ready-item">
        <span className={`dot ${!supported ? "" : scheduled === IDS.length ? "good" : "bad"}`} />
        <div>
          <strong>{!supported ? "Auto-start: Windows only" : `Auto-start ${scheduled}/${IDS.length} bots`}</strong>
          <small>Each bot starts itself at 9:00 on weekdays. Keep this PC switched on.</small>
        </div>
      </div>
    </section>
  );
}

function BotCard({ id, data, selected, onSelect }: { id: BotId; data?: BotData; selected: boolean; onSelect: () => void }) {
  const bot = BOTS[id];
  const money_ = account(id, data);
  const status = data ? botStatus(data) : null;
  return (
    <button type="button" className="card pb-bot" aria-pressed={selected} onClick={onSelect}>
      <div className="pb-bot-head">
        <div>
          <strong>{bot.name}</strong>
          <small>{bot.style}</small>
        </div>
        {status ? <StatusPill status={status} /> : <Spinner />}
      </div>
      <div className="pb-bot-value">
        <span className={`num ${pnlTone(money_.change)}`}>{money(money_.equity)}</span>
        <span className={`pb-chip ${pnlTone(money_.change)}`}>{percent(money_.returnPct)}</span>
      </div>
      <div className="pb-bot-meta">
        <span>Started with {money(money_.capital)}</span>
        <span>Open P&amp;L <b className={pnlTone(money_.open)}>{signedMoney(money_.open)}</b></span>
      </div>
      <div className="pb-bot-next">{nextStep(id, data)}</div>
    </button>
  );
}

// ---------------------------------------------------------------- "right now"

/** Where the market is against the stop(s): a track with danger zones, the stops and a live marker. */
function RangeMeter({ value, valueLabel, low, high, lowLabel, highLabel, entry }: {
  value: number; valueLabel: string; low?: number; high?: number; lowLabel?: string; highLabel?: string; entry?: number;
}) {
  const known = [value, low, high, entry].filter((item): item is number => item != null && item > 0);
  let min = Math.min(...known), max = Math.max(...known);
  const pad = Math.max((max - min) * 0.25, 120);
  min -= pad; max += pad;
  const at = (price: number) => `${((price - min) / (max - min)) * 100}%`;
  const breached = (low != null && value <= low) || (high != null && value >= high);
  return (
    <div className="pb-range" role="img"
      aria-label={`${valueLabel} ${marketNumber(value)}${low ? `, ${lowLabel} ${marketNumber(low)}` : ""}${high ? `, ${highLabel} ${marketNumber(high)}` : ""}`}>
      <div className="pb-range-track">
        {low != null ? <span className="pb-range-danger" style={{ left: 0, width: at(low) }} /> : null}
        {high != null ? <span className="pb-range-danger" style={{ left: at(high), right: 0 }} /> : null}
        {low != null ? <span className="pb-range-stop" style={{ left: at(low) }} /> : null}
        {high != null ? <span className="pb-range-stop" style={{ left: at(high) }} /> : null}
        {entry != null ? <span className="pb-range-entry" style={{ left: at(entry) }} title={`Entry ${marketNumber(entry)}`} /> : null}
        <span className={`pb-range-marker${breached ? " breached" : ""}`} style={{ left: at(value) }}>
          <span className="pb-range-tag">{valueLabel} <b>{marketNumber(value)}</b></span>
        </span>
      </div>
      <div className="pb-range-labels">
        {low != null ? <span style={{ left: at(low) }}>{lowLabel}<b>{marketNumber(low)}</b></span> : null}
        {entry != null ? <span className="entry" style={{ left: at(entry) }}>Entry<b>{marketNumber(entry)}</b></span> : null}
        {high != null ? <span style={{ left: at(high) }}>{highLabel}<b>{marketNumber(high)}</b></span> : null}
      </div>
    </div>
  );
}

function RightNow({ id, data }: { id: BotId; data: BotData }) {
  const state = data.state;
  const spot = data.live?.spot;
  let headline: ReactNode;
  let body: ReactNode = null;
  let meter: ReactNode = null;

  if (id === "trishul") {
    const cycle = state?.cycle;
    if (!cycle) {
      headline = <>No position yet. The first trade is on <b>{dayLabel(nextRollover(), true)}</b> at 9:30.</>;
      body = <>At 9:30 the bot compares NIFTY with its daily 50 EMA. Above it, it goes LONG; below it, SHORT.</>;
    } else {
      const future = state!.legs.find(leg => leg.role === "FUTURE");
      const long = cycle.direction === "LONG";
      if (!cycle.stop_hit && future) {
        const gap = long ? future.last - cycle.stop : cycle.stop - future.last;
        headline = <>Holding a <b className={long ? "positive" : "negative"}>{cycle.direction}</b> swing on NIFTY. The future is <b>{points(gap)}</b> {long ? "above" : "below"} the stop-loss.</>;
        body = <>{long ? "Bought" : "Sold"} the future at {marketNumber(cycle.future_entry)} and sold an at-the-money {long ? "call" : "put"} for {marketNumber(cycle.sold_premium)}. It exits only at the next rollover.</>;
        meter = long
          ? <RangeMeter value={future.last} valueLabel="Future" low={cycle.stop} lowLabel="Stop-loss" entry={cycle.future_entry} />
          : <RangeMeter value={future.last} valueLabel="Future" high={cycle.stop} highLabel="Stop-loss" entry={cycle.future_entry} />;
      } else {
        const straddle = state!.legs.find(leg => leg.role === "STRADDLE_CE");
        headline = <>The stop-loss was hit on <b>{timeLabel(parseIst(cycle.stop_hit))}</b>. Now holding a hedged short straddle{straddle ? <> at <b>{straddle.strike}</b></> : null}.</>;
        body = <>The future was closed at the stop. The straddle earns time decay until the next rollover. There is no second stop.</>;
        if (spot && straddle?.strike) meter = <RangeMeter value={spot} valueLabel="NIFTY" entry={straddle.strike} />;
      }
    }
  } else {
    const week = state?.week;
    const pair = state?.pair;
    if (!week) {
      headline = <>No position yet. The first trade is on <b>{dayLabel(nextSession(), true)}</b> at 9:30.</>;
      body = <>It opens the futures calendar and the first weekly option position together.</>;
    } else {
      const stopped = pair?.stopped || [];
      const live = spot || 0;
      const toLow = live - week.be_low, toHigh = week.be_high - live;
      headline = live
        ? <>NIFTY is <b>{points(toLow)}</b> above the lower breakeven and <b>{points(toHigh)}</b> below the upper one.</>
        : <>Holding week {week.key}: options sold for the {dayLabel(parseIst(week.sell_expiry))} expiry.</>;
      body = (
        <>
          Sold {week.sold_pe} put and {week.sold_ce} call ({dayLabel(parseIst(week.sell_expiry))}) for a net credit of {marketNumber(week.credit)} points.
          {" "}{stopped.length
            ? <b className="negative">{stopped.map(role => role === "LONG_NEAR" ? "The long near-month future" : "The short next-month future").join(" and ")} was closed by its stop. It reopens if the market comes back 30 points.</b>
            : "Both futures are open; a future closes only if NIFTY reaches a breakeven."}
          {week.adjusted_put || week.adjusted_call ? <> ₹100 adjustment done on the {[week.adjusted_put && "put", week.adjusted_call && "call"].filter(Boolean).join(" and ")} side.</> : null}
        </>
      );
      if (live) meter = <RangeMeter value={live} valueLabel="NIFTY" low={week.be_low} lowLabel="Lower stop" high={week.be_high} highLabel="Upper stop" />;
    }
  }

  return (
    <section className="card pb-now" aria-label="What the bot is doing">
      <div className="card-head"><div><h2>Right now</h2><p>{data.live?.time ? `Prices from ${timeLabel(parseIst(data.live.time))}` : "Prices refresh every minute while the market is open"}</p></div></div>
      <div className="card-body">
        <p className="pb-headline">{headline}</p>
        {body ? <p className="pb-body">{body}</p> : null}
        {meter}
      </div>
    </section>
  );
}

// ---------------------------------------------------------------- positions, history, rules

function Positions({ legs }: { legs: Leg[] }) {
  const groups: [string, Leg[]][] = [["Futures", legs.filter(leg => leg.kind === "FUT")], ["Options", legs.filter(leg => leg.kind !== "FUT")]];
  return (
    <section className="card" aria-label="Open positions">
      <div className="card-head"><div><h2>Open positions</h2><p>{legs.length ? `${legs.length} legs · live prices every minute` : "Nothing open"}</p></div></div>
      {legs.length ? (
        <div className="table-wrap">
          <table className="data pb-table">
            <thead><tr><th>Position</th><th>Action</th><th className="numeric">Size</th><th className="numeric">Entry</th><th className="numeric">Now</th><th className="numeric">P&amp;L</th></tr></thead>
            {groups.filter(([, rows]) => rows.length).map(([name, rows]) => {
              const total = rows.reduce((sum, leg) => sum + legPnl(leg), 0);
              return (
                <tbody key={name}>
                  <tr className="pb-group"><td colSpan={5}>{name}</td><td className={`numeric ${pnlTone(total)}`}>{signedMoney(total)}</td></tr>
                  {rows.map(leg => (
                    <tr key={leg.symbol + leg.role}>
                      <td><span className="pb-leg">{prettySymbol(leg.symbol)}</span><small className="muted"> {leg.symbol}</small></td>
                      <td><span className={`badge ${leg.side > 0 ? "buy" : "sell"}`}>{leg.side > 0 ? "Bought" : "Sold"}</span></td>
                      <td className="numeric">{lots(leg.qty)}</td>
                      <td className="numeric">{marketNumber(leg.entry)}</td>
                      <td className="numeric">{marketNumber(leg.last)}</td>
                      <td className={`numeric ${pnlTone(legPnl(leg))}`}>{signedMoney(legPnl(leg))}</td>
                    </tr>
                  ))}
                </tbody>
              );
            })}
          </table>
        </div>
      ) : <div className="empty"><span>The bot has no open position.</span></div>}
    </section>
  );
}

function Performance({ id, data }: { id: BotId; data: BotData }) {
  const [table, setTable] = useState(false);
  const money_ = account(id, data);
  const series = useMemo<EquityPoint[]>(() => {
    const rows = data.daily.map(row => ({ label: dayLabel(parseIst(row.date)), value: Number(row.equity), note: row.stop_hit ? "Stop-loss hit" : undefined }));
    const started = parseIst(data.state?.started);
    if (rows.length && started) rows.unshift({ label: dayLabel(started), value: money_.capital, note: "Start" });
    const live = parseIst(data.live?.time);
    const lastDay = data.daily[data.daily.length - 1]?.date;
    if (live && data.live && (!lastDay || data.live.time.slice(0, 10) > lastDay)) rows.push({ label: `Now ${timeLabel(live).split(", ").pop()}`, value: data.live.equity, note: "Live" });
    return rows;
  }, [data, money_.capital]);
  return (
    <section className="card" aria-label="Performance">
      <div className="card-head">
        <div><h2>Account value</h2><p>Closing value each trading day, against the {money(money_.capital)} start.</p></div>
        {data.daily.length ? <button type="button" className="btn ghost sm" onClick={() => setTable(value => !value)}>{table ? "Show chart" : "Show table"}</button> : null}
      </div>
      <div className="pb-perf">
        <div><small>Return</small><b className={pnlTone(money_.returnPct)}>{percent(money_.returnPct)}</b></div>
        <div><small>Booked P&amp;L</small><b className={pnlTone(money_.booked)}>{signedMoney(money_.booked)}</b></div>
        <div><small>Open P&amp;L</small><b className={pnlTone(money_.open)}>{signedMoney(money_.open)}</b></div>
        <div><small>Charges paid</small><b>{money(money_.costs)}</b></div>
      </div>
      <div className="card-body">
        {series.length < 2 ? (
          <div className="empty pb-chart-empty"><strong>The chart starts after the first trading day</strong><span>The bot records the account value at 3:30 pm every trading day.</span></div>
        ) : table ? (
          <div className="table-wrap" style={{ maxHeight: 260 }}>
            <table className="data">
              <thead><tr><th>Date</th><th className="numeric">NIFTY</th><th className="numeric">Booked</th><th className="numeric">Open</th><th className="numeric">Account value</th><th className="numeric">Return</th></tr></thead>
              <tbody>{[...data.daily].reverse().map(row => (
                <tr key={row.date}>
                  <td>{dayLabel(parseIst(row.date), true)}</td>
                  <td className="numeric">{marketNumber(row.spot)}</td>
                  <td className={`numeric ${pnlTone(row.realized)}`}>{signedMoney(row.realized)}</td>
                  <td className={`numeric ${pnlTone(row.unrealized)}`}>{signedMoney(row.unrealized)}</td>
                  <td className="numeric">{money(row.equity)}</td>
                  <td className={`numeric ${pnlTone(row.return_pct)}`}>{percent(Number(row.return_pct))}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        ) : <EquityChart points={series} capital={money_.capital} />}
      </div>
    </section>
  );
}

function Activity({ data }: { data: BotData }) {
  const [all, setAll] = useState(false);
  const events = useMemo(() => tradeEvents(data.trades), [data.trades]);
  const shown = all ? events : events.slice(0, 6);
  return (
    <section className="card" aria-label="Activity">
      <div className="card-head"><div><h2>Activity</h2><p>Every virtual order, grouped by event. Newest first.</p></div></div>
      {events.length ? (
        <ol className="pb-feed">
          {shown.map(event => (
            <li key={event.key}>
              <span className={`pb-feed-dot ${event.tone}`} />
              <details>
                <summary>
                  <span className="pb-feed-time">{timeLabel(event.at)}</span>
                  <span className="pb-feed-title">{event.title}</span>
                  <span className={`pb-feed-pnl ${pnlTone(event.pnl)}`}>{signedMoney(event.pnl)}</span>
                </summary>
                <ul>
                  {event.rows.map((row, index) => (
                    <li key={index}>
                      <span className={`badge ${row.side === "BUY" ? "buy" : "sell"}`}>{row.side === "BUY" ? "Buy" : "Sell"}</span>
                      {" "}{lots(row.qty)} {prettySymbol(row.symbol)} @ {marketNumber(row.price)}
                      {row.action === "CLOSE" ? <span className={pnlTone(row.realized_pnl)}> · {signedMoney(row.realized_pnl)}</span> : null}
                    </li>
                  ))}
                </ul>
              </details>
            </li>
          ))}
        </ol>
      ) : <div className="empty"><span>No orders yet. They appear here as soon as the bot trades.</span></div>}
      {events.length > 6 ? <div className="card-body" style={{ paddingTop: 0 }}><button type="button" className="btn ghost sm" onClick={() => setAll(value => !value)}>{all ? "Show fewer" : `Show all ${events.length} events`}</button></div> : null}
    </section>
  );
}

function Rules({ id, data }: { id: BotId; data: BotData }) {
  const bot = BOTS[id];
  const schedule = data.schedule;
  return (
    <section className="card" aria-label="How this bot trades">
      <div className="card-head"><div><h2>How this bot trades</h2><p>Virtual money, live NIFTY prices. Fills at the real bid/ask, charges included.</p></div></div>
      <div className="card-body">
        <ol className="pb-steps">{bot.steps.map(step => <li key={step}>{step}</li>)}</ol>
        <details className="pb-tech">
          <summary>Technical details</summary>
          <dl>
            <dt>Auto-start</dt><dd>{schedule?.supported ? (schedule.enabled ? `On · next run ${schedule.next_run || "—"} · last run ${schedule.last_run || "—"}` : "Off") : "Not available on this system"}</dd>
            <dt>Files</dt><dd>paper_trading/{bot.folder}/</dd>
            <dt>Last saved</dt><dd>{data.state?.saved_at ? `${timeLabel(parseIst(data.state.saved_at))} (${ago(parseIst(data.state.saved_at))})` : "—"}</dd>
          </dl>
          <pre className="pb-log">{data.log.length ? data.log.join("\n") : "The bot has not run yet."}</pre>
        </details>
      </div>
    </section>
  );
}

// ---------------------------------------------------------------- page

export function PaperBotPage() {
  const [selected, setSelected] = useState<BotId>(() => {
    const linked = location.hash.split("/")[2] || "";            // #/paperbot/future-rollover
    const saved = linked in BOTS ? linked : localStorage.getItem("shiv-paper-bot") || "";
    return saved in BOTS ? saved as BotId : "trishul";
  });
  const [all, setAll] = useState<Partial<Record<BotId, BotData>>>({});
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const results = await Promise.all(IDS.map(id => api<BotData>(`/api/paper-bot/${id}`, { cache: "no-store" })));
      setAll(Object.fromEntries(IDS.map((id, index) => [id, results[index]])));
      setError("");
    } catch (failure) {
      setError((failure as Error).message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
    const timer = setInterval(() => void load(), POLL_MS);
    return () => clearInterval(timer);
  }, [load]);

  const choose = (id: BotId) => {
    localStorage.setItem("shiv-paper-bot", id);
    history.replaceState(null, "", `#/paperbot/${id}`);
    setSelected(id);
  };

  const data = all[selected];
  const totals = IDS.reduce((sum, id) => {
    const value = account(id, all[id]);
    return { capital: sum.capital + value.capital, change: sum.change + value.change };
  }, { capital: 0, change: 0 });

  return (
    <>
      <div className="page-head">
        <div>
          <p className="eyebrow">Swing trading · virtual money</p>
          <h1>Paper bots</h1>
          <p>Two NIFTY position strategies trade on their own with live prices. No real orders are ever placed.</p>
        </div>
        <div className="pb-total">
          <small>Both bots together</small>
          <b className={`num ${pnlTone(totals.change)}`}>{signedMoney(totals.change)}</b>
          <small>on {money(totals.capital)} · {percent(totals.capital ? totals.change / totals.capital * 100 : 0)}</small>
          <button type="button" className="btn ghost sm" onClick={() => void load()} disabled={loading} aria-label="Refresh">
            {loading ? <Spinner /> : <IconRefresh size={15} />}
          </button>
        </div>
      </div>

      {error ? <Alert>{error}</Alert> : null}

      <Readiness all={all} />

      <div className="pb-bots">
        {IDS.map(id => <BotCard key={id} id={id} data={all[id]} selected={selected === id} onSelect={() => choose(id)} />)}
      </div>

      {!data ? (
        <section className="card"><div className="empty"><Spinner /><span>Loading…</span></div></section>
      ) : (
        <div className="pb-detail">
          <div className="pb-detail-title">
            <h2>{BOTS[selected].name}</h2>
            <span className="muted">{botStatus(data).detail}</span>
          </div>
          <div className="pb-grid">
            <RightNow id={selected} data={data} />
            <Performance id={selected} data={data} />
          </div>
          <Positions legs={data.state?.legs || []} />
          <div className="pb-grid">
            <Activity data={data} />
            <Rules id={selected} data={data} />
          </div>
        </div>
      )}
    </>
  );
}
