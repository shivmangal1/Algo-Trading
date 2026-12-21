import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { EquityChart, type EquityPoint } from "../components/EquityChart";
import { GapRisk } from "../components/GapRisk";
import { IconChevronLeft, IconExit, IconLink, IconPlay, IconPulse, IconRefresh, IconStop } from "../components/icons";
import { MonthGrid } from "../components/MonthGrid";
import { RecordChart } from "../components/RecordChart";
import { Alert, ModeBadge, Overlay, Segmented, Spinner } from "../components/ui";
import { api, postJson } from "../lib/api";
import { marketNumber, marketSession, money, pnlTone, signedMoney } from "../lib/format";
import {
  BOTS, MANUAL_BOTS, MODE_PAIRS, account, ago, botStatus, isAlphaBot, isLiveBot, isStraddleTrend, isWeeklyEarning, dayLabel, isStockRow, legPnl, lots, monthLabel, nextMonday, nextRollover, nextSession, parseIst, prettySymbol, riskLevel,
  priceAge, rupees, signedPercent, signedRupees, timeLabel, tradeEvents,
  type BotData, type BotId, type BotRecord, type Leg, type Live, type Status,
} from "../lib/paperbot";
import type { BookRow } from "../lib/types";
import { useStore } from "../state/store";

// Paper bots: NIFTY and stock swing strategies trading virtual money on live prices.
// Read-only: the bots run on their own (Windows scheduled tasks, 9:00 on weekdays).

const POLL_MS = 15000;
const LIVE_POLL_MS = 5000;     // the Paper account tab: near real time
const IDS = Object.keys(BOTS) as BotId[];

const percent = (value: number) => `${value > 0 ? "+" : value < 0 ? "−" : ""}${Math.abs(value).toFixed(2)}%`;
const points = (value: number) => `${Math.round(Math.abs(value)).toLocaleString("en-IN")} pts`;

function StatusPill({ status }: { status: Status }) {
  return (
    <span className={`pb-status ${status.tone}`}>
      <span className={`dot${status.tone === "good" ? " good" : status.tone === "bad" ? " bad" : ""}${status.pulse ? " pulse" : ""}`} />
      {status.label}
    </span>
  );
}

/** ALPHA green's next 3:20 pm check: today if it has not run yet and the market is still open, else the next weekday. */
function nextDecision(lastDecision?: string, now = new Date()): Date {
  const india = now.toLocaleString("en-CA", { timeZone: "Asia/Kolkata", hourCycle: "h23" });   // "2026-12-08, 14:05:00"
  const [today, clock] = india.split(", ");
  const weekday = new Date(`${today}T12:00:00+05:30`).getUTCDay();
  if (weekday >= 1 && weekday <= 5 && lastDecision !== today && clock < "15:30") return new Date(`${today}T15:20:00+05:30`);
  const next = new Date(`${today}T15:20:00+05:30`);
  do next.setUTCDate(next.getUTCDate() + 1); while (next.getUTCDay() === 0 || next.getUTCDay() === 6);
  return next;
}

/** One line on what the bot will do next. */
function nextStep(id: BotId, data: BotData | undefined): string {
  const state = data?.state;
  if (id === "nifty-intraday") {
    const leg = state?.legs[0];
    return leg ? `Holding sold ${prettySymbol(leg.symbol)} · stop ${marketNumber(state?.stop)} · target ${marketNumber(state?.target)}`
      : `Checks every 5-minute candle 9:30 am – 2:45 pm · ${state?.trades_today || 0}/3 trades today`;
  }
  if (id === "gann-buying") {
    const leg = state?.legs[0];
    return leg ? `Holding bought ${prettySymbol(leg.symbol)} · stop a close across ${marketNumber(state?.level)} · target NIFTY ${marketNumber(state?.target)}`
      : `Checks every 5-minute candle 9:20 am – 2:45 pm · ${state?.trades_today || 0}/2 trades today`;
  }
  if (id === "advisory-trader") {
    const held = state?.legs.length || 0;
    return held ? `Holding ${held} option${held > 1 ? "s" : ""} · sold at each signal's stop or target, or at 3:15 pm`
      : `Buys new Advisory signals 9:30 am – 2:30 pm · ${state?.trades_today || 0} trades today`;
  }
  if (id === "om") {
    return state?.legs.length ? `Holding a ${state.side === "BULL" ? "bull put" : "bear call"} spread · target ${marketNumber(state.target)} / stop ${marketNumber(state.stop)} on its value`
      : `Next trend check ${dayLabel(nextMonday(), true)} 3:15 pm`;
  }
  if (isWeeklyEarning(id)) {
    const held = state?.positions || [];
    return held.length ? `Holding ${held.map(p => p.name.toLowerCase()).join(", ")} · targets checked every few seconds · time exit the day before expiry`
      : "Checks the three structures at 3:15 pm on the first weekday it runs each week";
  }
  if (isStraddleTrend(id)) {
    if (!state?.legs.length) return "Opens the next iron fly at the next decision time (9:20, 10:00, 12:30, 3:00 pm)";
    return `Holding the ${dayLabel(parseIst(state.expiry || ""))} iron fly · rolls ${state.rolls || 0}/2 · hedges ${state.hedges_used || 0}/2 · next check at the next decision time`;
  }
  if (id === "delta-calendar") {
    if (!state?.legs.length) return "Opens the next calendar as soon as it runs in market hours";
    const kept = state.legs.filter(leg => leg.kept).length;
    if (kept === state.legs.length) return `Holding ${kept} kept far option${kept > 1 ? "s" : ""} · opens the set for the next weekly expiry in market hours`;
    return `Holding the ${dayLabel(parseIst(state.expiry || ""))} calendar${kept ? ` and ${kept} kept option${kept > 1 ? "s" : ""}` : ""} · stops: bought call 200, bought put 180`;
  }
  if (id === "blaze-butterfly") {
    return state?.legs.length ? `Holding the ${dayLabel(parseIst(state.expiry || ""))} butterfly · exits at ±1% (${signedMoney(state.target || 0)}) or 3:16 pm the day before expiry`
      : `Next butterfly ${dayLabel(nextMonday(), true)} 3:16 pm`;
  }
  if (id === "alpha-green") {
    return `Next check ${dayLabel(nextDecision(state?.last_decision), true)} 3:20 pm · ${state?.legs.length || 0}/${state?.slots || 10} stocks held`;
  }
  if (id === "trishul") {
    if (!state?.cycle) return `First trade ${dayLabel(nextRollover(), true)} at 9:30`;
    return `Next monthly rollover ${dayLabel(nextRollover(new Date(), state.last_roll_month === new Date().toISOString().slice(0, 7)), true)} at 9:30`;
  }
  if (!state?.week) return `First trade ${dayLabel(nextSession(), true)} at 9:30`;
  const roll = state.pair ? ` · futures roll ${dayLabel(parseIst(state.pair.near_expiry))} 3 pm` : "";
  return `Weekly roll ${dayLabel(nextMonday(), true)} 9:30${roll}`;
}

// ---------------------------------------------------------------- top of page

// ---------------------------------------------------------------- overview: control room

/** The bot's status for the overview: a halt first, then a running session, then the usual status. */
function rowStatus(data?: BotData): Status | null {
  if (!data) return null;
  const process = data.process;
  if (process?.halt) return { tone: "bad", label: "Halted", detail: `${process.halt.reason}. Check Kite, then clear the halt on the bot's page.` };
  const status = botStatus(data);
  if (process?.running && status.tone !== "good") {
    return { tone: "good", label: process.mode === "live" ? "Running LIVE" : "Running", pulse: true,
      detail: `Session running${process.started ? ` since ${timeLabel(parseIst(process.started))}` : ""}; it trades in market hours.` };
  }
  return status;
}

const isRunningNow = (data?: BotData) => Boolean(data?.process?.running) || rowStatus(data)?.tone === "good";

/** Today's P&L: equity now minus the equity at the last close before today (the account's daily.csv). */
function todayPnl(id: BotId, data?: BotData): number | null {
  if (!data) return null;
  const today = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
  const acct = account(id, data);
  const before = [...(data.daily || [])].reverse().find(row => (row.date || "").slice(0, 10) < today);
  const base = before ? Number(before.equity) : acct.capital;
  return Number.isFinite(base) ? acct.equity - base : null;
}

/** One line of the summary strip. */
function Tile({ tone, pulse, title, sub, children }: { tone?: "good" | "bad" | "warn" | ""; pulse?: boolean; title: ReactNode; sub: ReactNode; children?: ReactNode }) {
  return (
    <div className={`cr-tile${tone ? ` ${tone}` : ""}`}>
      <span className={`dot${tone === "good" ? " good" : tone === "bad" ? " bad" : ""}${tone === "warn" ? " warn" : ""}${pulse ? " pulse" : ""}`} />
      <div><strong>{title}</strong><small>{sub}</small></div>
      {children}
    </div>
  );
}

/** Before and during the session: login, market, what is running, what is open, what needs a look, auto-start. */
function Readiness({ all, onAttention }: { all: Partial<Record<BotId, BotData>>; onAttention: () => void }) {
  const { data, brokerId, openDialog } = useStore();
  const broker = data?.brokers?.find(item => item.id === brokerId) || data?.brokers?.find(item => item.broker === "zerodha");
  const session = marketSession();
  const auto = IDS.filter(id => !MANUAL_BOTS.includes(id));    // bots started by hand have no task
  const scheduled = auto.filter(id => all[id]?.schedule?.enabled).length;
  const supported = auto.some(id => all[id]?.schedule?.supported);
  const paper = IDS.filter(id => !isLiveBot(id));
  const running = paper.filter(id => isRunningNow(all[id])).length;
  const holding = IDS.filter(id => (all[id]?.state?.legs.length || 0) > 0);
  const legs = holding.reduce((sum, id) => sum + (all[id]?.state?.legs.length || 0), 0);
  const attention = IDS.filter(id => { const s = rowStatus(all[id]); return s?.tone === "bad" || s?.tone === "warn"; });
  return (
    <section className="card cr-strip" aria-label="Status of the bots">
      <Tile tone={broker?.initialized ? "good" : "bad"} title={broker?.initialized ? "Zerodha connected" : "Zerodha login needed"}
        sub={broker?.initialized ? "Live prices through this login" : "Log in before 9:30 or the bots wait"}>
        {!broker?.initialized ? (
          <button type="button" className="btn primary sm" onClick={() => openDialog({ kind: "broker", broker: "zerodha" })}><IconLink size={15} />Log in</button>
        ) : null}
      </Tile>
      <Tile tone={session.open ? "good" : ""} pulse={session.open} title={session.label} sub="NSE 9:15 am – 3:30 pm, weekdays" />
      <Tile tone={running ? "good" : ""} pulse={running > 0 && session.open} title={<>Running <span className="num">{running}/{paper.length}</span></>}
        sub={running ? "paper bots watching the market" : "no paper bot is running now"} />
      <Tile title={<>Open <span className="num">{legs}</span> legs</>} sub={holding.length ? `in ${holding.length} bot${holding.length > 1 ? "s" : ""}` : "every bot is flat"} />
      <Tile tone={attention.length ? "warn" : "good"} title={attention.length ? `${attention.length} need${attention.length > 1 ? "" : "s"} a look` : "All clear"}
        sub={attention.length ? attention.map(id => BOTS[id].short).join(", ") : "no warning on any bot"}>
        {attention.length ? <button type="button" className="btn ghost sm" onClick={onAttention}>Show</button> : null}
      </Tile>
      <Tile tone={!supported ? "" : scheduled === auto.length ? "good" : "bad"} title={!supported ? "Auto-start: Windows only" : <>Auto-start <span className="num">{scheduled}/{auto.length}</span></>}
        sub="9:00 on weekdays · keep the PC on" />
    </section>
  );
}

/** Start or stop a paper bot from its row. Live bots are started from their page (it asks for a confirmation). */
function RowAction({ id, data, onChange }: { id: BotId; data?: BotData; onChange: () => void }) {
  const { confirm, toast } = useStore();
  const [busy, setBusy] = useState(false);
  const process = data?.process;
  if (!process || !process.supported) return <a className="btn sm ghost" href={`#/paperbot/${id}/live`}>Open</a>;
  if (process.mode === "live" || process.halt) {
    return <a className={`btn sm ${process.halt ? "danger-ghost" : "ghost"}`} href={`#/paperbot/${id}`}>{process.halt ? "Check" : "Manage"}</a>;
  }
  const legs = data?.state?.legs.length || 0;
  const act = async (action: "start" | "stop") => {
    if (action === "stop" && !await confirm({
      title: `Stop ${BOTS[id].short}?`,
      message: legs ? `It stops watching the market. Its ${legs} open ${positionWord(id)} stay open. ${runNotes(id).stopped}` : "It stops watching the market. Nothing is open.",
      confirmLabel: "Stop bot", danger: true,
    })) return;
    setBusy(true);
    try {
      await postJson(`/api/paper-bot/${id}/${action}`, action === "start" ? { mode: "paper" } : undefined);
      toast(action === "start" ? `${BOTS[id].short} started in paper mode.` : `${BOTS[id].short} stopped. Open positions were kept.`, "success");
    } catch (failure) {
      toast((failure as Error).message);
    } finally {
      setBusy(false);
      onChange();
    }
  };
  if (process.running) {
    return <button type="button" className="btn sm danger-ghost" disabled={busy} onClick={() => void act("stop")}>{busy ? <Spinner /> : <IconStop size={14} />}Stop</button>;
  }
  const startable = canStartToday();
  return (
    <button type="button" className="btn sm primary" disabled={busy || !startable} title={startable ? undefined : "The market is closed for today"}
      onClick={() => void act("start")}>{busy ? <Spinner /> : <IconPlay size={14} />}Start</button>
  );
}

/** One row per bot: what it is, its status, today's and total P&L, what is open, what it does next. */
function BotTable({ ids, all, onChange, live = false }: { ids: BotId[]; all: Partial<Record<BotId, BotData>>; onChange: () => void; live?: boolean }) {
  return (
    <div className="table-wrap">
      <table className="data cr-table">
        <thead>
          <tr>
            <th>{live ? "Live account" : "Bot"}</th><th>Status</th><th className="numeric">Today</th><th className="numeric">Total P&amp;L</th>
            <th className="numeric">Open</th><th className="cr-next-head">Next</th><th aria-label="Action" />
          </tr>
        </thead>
        <tbody>
          {ids.map(id => {
            const bot = BOTS[id];
            const data = all[id];
            const status = rowStatus(data);
            const acct = account(id, data);
            const today = todayPnl(id, data);
            const legs = data?.state?.legs.length || 0;
            return (
              <tr key={id} className={`cr-row fam-${FAMILY[id]}`}>
                <td>
                  <a className="cr-bot" href={`#/paperbot/${id}`}>
                    <span className="bc-mark" aria-hidden="true">{bot.mark}</span>
                    <span><b>{bot.short}</b><small>{bot.style}</small></span>
                  </a>
                </td>
                <td>{status ? <span title={status.detail}><StatusPill status={status} /></span> : <Spinner />}</td>
                <td className={`numeric num ${pnlTone(today ?? 0)}`}>{data && today != null ? signedRupees(today) : "—"}</td>
                <td className="numeric">
                  {data ? <><b className={`num ${pnlTone(acct.change)}`}>{signedRupees(acct.change)}</b><small className="cr-sub">{signedPercent(acct.returnPct, 2)}</small></> : "—"}
                </td>
                <td className="numeric num">{legs ? `${legs} leg${legs > 1 ? "s" : ""}` : <span className="muted">flat</span>}</td>
                <td className="cr-next"><span title={nextStep(id, data)}>{nextStep(id, data)}</span></td>
                <td className="cr-act"><RowAction id={id} data={data} onChange={onChange} /></td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

// ---------------------------------------------------------------- "right now"

/** Where the market is against the stop(s): a track with danger zones, the stops and a live marker. */
function RangeMeter({ value, valueLabel, low, high, lowLabel, highLabel, entry, minPad = 120 }: {
  value: number; valueLabel: string; low?: number; high?: number; lowLabel?: string; highLabel?: string; entry?: number; minPad?: number;
}) {
  const known = [value, low, high, entry].filter((item): item is number => item != null && item > 0);
  let min = Math.min(...known), max = Math.max(...known);
  const pad = Math.max((max - min) * 0.25, minPad);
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
  } else if (id === "nifty-intraday") {
    const leg = state?.legs[0];
    const last = state?.last_signal;
    if (leg) {
      const sold = leg.kind === "PE" ? "put" : "call";
      headline = <>Sold the <b>{prettySymbol(leg.symbol)}</b> at {marketNumber(leg.entry)} ({state?.side === "BULL" ? "bullish" : "bearish"} setup). Now <b>{marketNumber(leg.last)}</b>, P&amp;L <b className={pnlTone(legPnl(leg))}>{signedMoney(legPnl(leg))}</b>.</>;
      body = <>The {sold} is bought back at {marketNumber(state?.stop)} (stop-loss, +30 points) or {marketNumber(state?.target)} (target, −60 points), or at 3:15 pm.</>;
      meter = <RangeMeter value={leg.last} valueLabel="Premium" low={state?.target} lowLabel="Target" high={state?.stop} highLabel="Stop-loss" entry={leg.entry} minPad={8} />;
    } else {
      headline = <>No position. Next check when the current 5-minute candle closes{state?.trades_today ? <> · <b>{state.trades_today}/3</b> trades today</> : null}.</>;
      body = <>Bullish setup → sell the ATM put; bearish setup → sell the ATM call. Entries 9:30 am – 2:45 pm.</>;
    }
    meter = (
      <>
        {meter}
        {last ? (
          <div className="ni-checks">
            <small className="muted">Last candle {last.time.slice(11)} · close {marketNumber(last.close)}{last.signal ? ` · ${last.signal === "BULL" ? "BULLISH" : "BEARISH"} SETUP` : ""}</small>
            <div className="ni-cols">
              {(["BULL", "BEAR"] as const).map(name => (
                <ul key={name}>
                  <li><b>{name === "BULL" ? "Bullish → sell PUT" : "Bearish → sell CALL"}</b> {last.checks[name].filter(([, ok]) => ok).length}/6</li>
                  {last.checks[name].map(([text, ok]) => <li key={text}>{ok ? "✅" : "❌"} {text}</li>)}
                </ul>
              ))}
            </div>
          </div>
        ) : null}
      </>
    );
  } else if (id === "gann-buying") {
    const leg = state?.legs[0];
    const last = state?.last_signal;
    const long = state?.side === "LONG";
    if (leg) {
      headline = <>Bought the <b>{prettySymbol(leg.symbol)}</b> at {marketNumber(leg.entry)} (<b className={long ? "positive" : "negative"}>{state?.side}</b> at GANN {marketNumber(state?.level)}). Now <b>{marketNumber(leg.last)}</b>, P&amp;L <b className={pnlTone(legPnl(leg))}>{signedMoney(legPnl(leg))}</b>.</>;
      body = <>It sells when a 5-minute candle closes back {long ? "below" : "above"} {marketNumber(state?.level)} (stop-loss), when NIFTY reaches {marketNumber(state?.target)} (the next GANN level, target), or at 3:15 pm.</>;
      if (spot) {
        meter = long
          ? <RangeMeter value={spot} valueLabel="NIFTY" low={state?.level} lowLabel="Stop (GANN)" high={state?.target} highLabel="Target (GANN)" entry={state?.entry_spot} minPad={20} />
          : <RangeMeter value={spot} valueLabel="NIFTY" low={state?.target} lowLabel="Target (GANN)" high={state?.level} highLabel="Stop (GANN)" entry={state?.entry_spot} minPad={20} />;
      }
    } else {
      headline = <>No position. Next check when the current 5-minute candle closes{state?.trades_today ? <> · <b>{state.trades_today}/3</b> trades today</> : null}.</>;
      body = <>NIFTY regains a GANN level with all four ALPHA boxes green → buy the ATM call; loses one with all four red → buy the ATM put. Entries 9:20 am – 2:45 pm.</>;
    }
    meter = (
      <>
        {meter}
        {last?.checks ? (
          <div className="ni-checks">
            <small className="muted">Last candle {last.time.slice(11)} · close {marketNumber(last.close)}{last.level ? ` · GANN ${marketNumber(last.level)}` : ""}{last.ema50 ? ` · EMA50 ${marketNumber(last.ema50)}` : ""}{last.signal ? ` · ${last.signal} SETUP` : ""}</small>
            <div className="ni-cols">
              {(["LONG", "SHORT"] as const).map(name => (
                <ul key={name}>
                  <li><b>{name === "LONG" ? "LONG → buy CALL" : "SHORT → buy PUT"}</b> {(last.checks[name] || []).filter(([, ok]) => ok).length}/{(last.checks[name] || []).length}</li>
                  {(last.checks[name] || []).map(([text, ok]) => <li key={text}>{ok ? "✅" : "❌"} {text}</li>)}
                </ul>
              ))}
            </div>
          </div>
        ) : null}
      </>
    );
  } else if (id === "advisory-trader") {
    const legs = state?.legs || [];
    const seen = Object.values(state?.signals || {}).sort((a, b) => b.at.localeCompare(a.at));
    const open = legs.reduce((sum, leg) => sum + legPnl(leg), 0);
    headline = legs.length
      ? <>Holding <b>{legs.length}</b> option{legs.length > 1 ? "s" : ""} from Advisory signals. Open P&amp;L <b className={pnlTone(open)}>{signedMoney(open)}</b>.</>
      : <>No position. It buys the next new signal from the <a href="#/advisory">Advisory page</a>.</>;
    body = <>Each option is sold when its stock touches the signal's stop or target, or at 3:15 pm. Signals come after every 15-minute candle, 9:30 am – 2:30 pm; the Advisory auto-scan must be on.</>;
    if (seen.length) {
      const words: Record<string, string> = { BOUGHT: "Open", SKIPPED: "Skipped", SIGNAL_TARGET: "Target", SIGNAL_STOP: "Stop", SQUARE_OFF: "3:15 pm exit", CLOSED_BY_HAND: "Closed by hand" };
      meter = (
        <div className="table-wrap">
          <table className="data pb-table" aria-label="Signals of the last session">
            <thead><tr><th>Signal</th><th>Stock</th><th>Side</th><th>Result</th><th className="numeric">P&amp;L</th><th>Details</th></tr></thead>
            <tbody>
              {seen.map(s => (
                <tr key={s.symbol + s.side}>
                  <td>{s.at}</td><td><strong>{s.symbol}</strong></td>
                  <td><span className={`badge ${s.side === "CALL" ? "buy" : "sell"}`}>{s.side === "CALL" ? "Call" : "Put"}</span></td>
                  <td>{words[s.status] || s.status}</td>
                  <td className={`numeric ${pnlTone(s.pnl)}`}>{s.pnl == null ? "—" : signedMoney(s.pnl)}</td><td className="muted">{s.note}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    }
  } else if (id === "om") {
    const legs = state?.legs || [];
    const signal = state?.last_signal as unknown as {
      time: string; spot: number; ema20: number; ema50: number; signal: string; ok: boolean; note: string;
      checks: Record<"BULL" | "BEAR", [string, boolean][]>; credit_checks: [string, boolean][];
    } | undefined;
    if (legs.length) {
      const sold = legs.find(leg => leg.side < 0)!, bought = legs.find(leg => leg.side > 0)!;
      const value = sold.last - bought.last;
      const open = legs.reduce((sum, leg) => sum + legPnl(leg), 0);
      headline = <>Holding a <b className={state?.side === "BULL" ? "positive" : "negative"}>{state?.side === "BULL" ? "bull put" : "bear call"}</b> spread: sold {prettySymbol(sold.symbol)}, bought {prettySymbol(bought.symbol)}. Open P&amp;L <b className={pnlTone(open)}>{signedMoney(open)}</b>.</>;
      body = <>Credit {marketNumber(state?.credit)} points, now worth {marketNumber(value)}. It closes at {marketNumber(state?.target)} (target, half the credit kept) or {marketNumber(state?.stop)} (stop-loss, 2× the credit), when NIFTY closes on the wrong side of its 20 EMA, or the day before expiry.</>;
      meter = <RangeMeter value={value} valueLabel="Spread" low={state?.target} lowLabel="Target" high={state?.stop} highLabel="Stop-loss" entry={state?.credit} minPad={8} />;
    } else {
      headline = <>No position. The next trend check is <b>{dayLabel(nextMonday(), true)}</b> at 3:15 pm.</>;
      body = <>Uptrend → sell a put spread ~1.5% below NIFTY; downtrend → a call spread ~1.5% above; mixed → no trade.</>;
    }
    if (signal) {
      meter = (
        <>
          {meter}
          <div className="ni-checks">
            <small className="muted">Last Monday check {timeLabel(parseIst(signal.time))} · NIFTY {marketNumber(signal.spot)} · {signal.signal || "MIXED"}{signal.note ? ` · ${signal.note}` : ""}</small>
            <div className="ni-cols">
              {(["BULL", "BEAR"] as const).map(name => (
                <ul key={name}>
                  <li><b>{name === "BULL" ? "Uptrend → put spread" : "Downtrend → call spread"}</b></li>
                  {signal.checks[name].map(([text, ok]) => <li key={text}>{ok ? "✅" : "❌"} {text}</li>)}
                </ul>
              ))}
            </div>
            {signal.credit_checks.length ? <ul>{signal.credit_checks.map(([text, ok]) => <li key={text}>{ok ? "✅" : "❌"} {text}</li>)}</ul> : null}
          </div>
        </>
      );
    }
  } else if (isWeeklyEarning(id)) {
    const legs = state?.legs || [];
    const held = state?.positions || [];
    const plan = state?.weekly_plan;
    const pnlOf = (code: string) => (held.find(p => p.code === code)?.booked || 0)
      + legs.filter(leg => leg.role.startsWith(`${code}:`)).reduce((sum, leg) => sum + legPnl(leg), 0);
    if (held.length) {
      const total = held.reduce((sum, p) => sum + pnlOf(p.code), 0);
      headline = <>Holding <b>{held.length}</b> of 3 structures. Open P&amp;L <b className={pnlTone(total)}>{signedMoney(total)}</b>.</>;
      body = (
        <ul className="we-held">
          {held.map(p => (
            <li key={p.code}>
              <b>{p.name}</b>: {p.note}, expiry {dayLabel(parseIst(p.expiry))}. {p.credit >= 0 ? "Credit" : "Debit"} {marketNumber(Math.abs(p.credit))} pts,
              target {marketNumber(p.take)} pts, max loss {money(p.max_loss * p.lot)}. P&amp;L <b className={pnlTone(pnlOf(p.code))}>{signedMoney(pnlOf(p.code))}</b>
            </li>
          ))}
        </ul>
      );
    } else {
      headline = <>No structure open. It checks all three at 3:15 pm on the first weekday it runs each week.</>;
      body = <>Credit spread with the trend, broken-wing put butterfly for a credit, and a double calendar when India VIX is low.</>;
    }
    if (plan) {
      meter = (
        <>
          {meter}
          <div className="ni-checks">
            <small className="muted">Last entry check {timeLabel(parseIst(plan.time))} · NIFTY {marketNumber(plan.spot)}</small>
            <div className="ni-cols">
              {Object.entries(plan.plans).map(([code, p]) => (
                <ul key={code}>
                  <li><b>{p.name}: {p.ok ? "ENTRY" : "NO TRADE"}</b></li>
                  {p.checks.map(([text, ok]) => <li key={text}>{ok ? "✅" : "❌"} {text}</li>)}
                </ul>
              ))}
            </div>
          </div>
        </>
      );
    }
  } else if (isStraddleTrend(id)) {
    const legs = state?.legs || [];
    const check = state?.last_check;
    if (legs.length) {
      const open = (state?.position_pnl || 0) + legs.reduce((sum, leg) => sum + legPnl(leg), 0);
      const strike = (role: string) => legs.find(leg => leg.role === role)?.strike;
      const hedge = legs.find(leg => leg.role === "HEDGE");
      headline = <>Holding the <b>{dayLabel(parseIst(state?.expiry || ""))}</b> iron fly: sold call <b>{strike("SHORT_CE")}</b>, put <b>{strike("SHORT_PE")}</b>{strike("WING_CE") ? <>, wings {strike("WING_PE")} / {strike("WING_CE")}</> : null}. Position P&amp;L <b className={pnlTone(open)}>{signedMoney(open)}</b>.</>;
      body = <>Rolls used {state?.rolls || 0}/2, hedges {state?.hedges_used || 0}/2{hedge ? <>; {hedge.side > 0 ? "long" : "short"} hedge from {marketNumber(state?.hedge_entry)}, stopped 300 points against it</> : null}. Reference {marketNumber(state?.ref_price)}: a 500-point move from it is a trigger. Hard stop −₹40,000; time exit 7 days before expiry.</>;
    } else {
      headline = <>No position. It opens the next iron fly at the next decision time.</>;
      body = <>Wings 1000 points away, then the ATM call and put of the first monthly NIFTY expiry at least 30 days away.</>;
    }
    if (check) {
      meter = (
        <>
          {meter}
          <div className="ni-checks">
            <small className="muted">Last check {timeLabel(parseIst(check.time))} · future {marketNumber(check.future)} · {check.action.replace(/_/g, " ")}</small>
            <ul>{check.checks.map(([text, ok]) => <li key={text}>{ok ? "✅" : "❌"} {text}</li>)}</ul>
          </div>
        </>
      );
    }
  } else if (id === "delta-calendar") {
    const legs = state?.legs || [];
    const plan = state?.last_plan;
    if (legs.length) {
      const open = legs.reduce((sum, leg) => sum + legPnl(leg), 0);
      const net = state?.net_points || 0;
      const bought = (kind: string) => marketNumber(legs.find(leg => leg.side > 0 && leg.kind === kind)?.last);
      const kept = legs.filter(leg => leg.kept);
      const keptNote = kept.length ? (
        <>Kept from earlier sets after a stop: {kept.map((leg, index) => (
          <span key={leg.symbol + leg.cycle}>{index ? ", " : ""}<b>{prettySymbol(leg.symbol)}</b> sold at {marketNumber(leg.entry)}, stop-loss {marketNumber(leg.stop)} (+35%), else closed {dayLabel(parseIst(leg.exit_day || leg.expiry))} 1:00 pm</span>
        ))}.</>
      ) : null;
      if (kept.length === legs.length) {
        headline = <>No six-leg set open, only kept options. Open P&amp;L <b className={pnlTone(open)}>{signedMoney(open)}</b>.</>;
        body = <>{keptNote} The set for the next weekly expiry opens beside {kept.length > 1 ? "them" : "it"} in market hours.</>;
      } else {
        headline = <>Holding the <b>{dayLabel(parseIst(state?.expiry || ""))}</b> / <b>{dayLabel(parseIst(state?.far_expiry || ""))}</b> calendar. Open P&amp;L <b className={pnlTone(open)}>{signedMoney(open)}</b>.</>;
        body = <>Opened for a net {net >= 0 ? "credit" : "debit"} of {marketNumber(Math.abs(net))} points. Bought call {bought("CE")} (stop 200), bought put {bought("PE")} (stop 180). With no stop it closes on the near expiry at 3:16 pm. {keptNote}</>;
      }
    } else {
      headline = <>No position. It opens the next calendar as soon as it runs in market hours.</>;
      body = <>Six NIFTY options over two expiries, each strike chosen by its delta.</>;
    }
    if (plan) {
      meter = (
        <>
          {meter}
          <div className="ni-checks">
            <small className="muted">Last entry check {timeLabel(parseIst(plan.time))} · NIFTY {marketNumber(plan.spot)} · {plan.ok ? "TRADED" : "NO TRADE"}</small>
            <ul>{plan.checks.map(([text, ok]) => <li key={text}>{ok ? "✅" : "❌"} {text}</li>)}</ul>
          </div>
        </>
      );
    }
  } else if (id === "blaze-butterfly") {
    const legs = state?.legs || [];
    const plan = state?.last_plan;
    if (legs.length) {
      const open = legs.reduce((sum, leg) => sum + legPnl(leg), 0);
      const net = state?.net_points || 0;
      headline = <>Holding a put butterfly on the <b>{dayLabel(parseIst(state?.expiry || ""))}</b> expiry. Open P&amp;L <b className={pnlTone(open)}>{signedMoney(open)}</b>.</>;
      body = <>Opened for a net {net >= 0 ? "credit" : "debit"} of {marketNumber(Math.abs(net))} points{state?.shift ? `, strikes moved ${state.shift} points further OTM` : ""}, deployed capital {money(state?.deployed || 0)}. It closes at {signedMoney(state?.target || 0)} (target, +1%) or {signedMoney(state?.stop || 0)} (stop-loss, −1%), or at 3:16 pm the day before expiry.</>;
      meter = <RangeMeter value={open} valueLabel="P&L ₹" low={state?.stop} lowLabel="Stop-loss" high={state?.target} highLabel="Target" entry={0} minPad={100} />;
    } else {
      headline = <>No position. The next butterfly is opened on <b>{dayLabel(nextMonday(), true)}</b> at 3:16 pm.</>;
      body = <>Buy 1 put 200 points OTM, sell 2 puts 400 OTM, buy 1 put 800 OTM, on the expiry 8 days out.</>;
    }
    if (plan) {
      meter = (
        <>
          {meter}
          <div className="ni-checks">
            <small className="muted">Last Monday check {timeLabel(parseIst(plan.time))} · NIFTY {marketNumber(plan.spot)} · VIX {plan.vix.toFixed(2)} · ATM {plan.atm} · {plan.ok ? "TRADED" : "NO TRADE"}</small>
            <ul>
              {plan.tried.map(line => <li key={line}>{line}</li>)}
              {plan.checks.map(([text, ok]) => <li key={text}>{ok ? "✅" : "❌"} {text}</li>)}
            </ul>
          </div>
        </>
      );
    }
  } else if (isAlphaBot(id)) {
    const legs = state?.legs || [];
    const slots = state?.slots || 10;
    const open = legs.reduce((sum, leg) => sum + legPnl(leg), 0);
    const signals = data.signals;
    headline = legs.length
      ? <>Holding <b>{legs.length} of {slots}</b> stocks. Open P&amp;L <b className={pnlTone(open)}>{signedMoney(open)}</b>{state?.cash != null ? <>, cash {money(state.cash)}</> : null}.</>
      : <>No stocks held yet. The next check is <b>{dayLabel(nextDecision(state?.last_decision), true)}</b> at 3:20 pm.</>;
    body = signals ? (
      <>
        Last check {timeLabel(parseIst(signals.time))}: {signals.checked} stocks.
        {" "}{signals.sold.length ? `Sold ${signals.sold.join(", ")}. ` : "Nothing to sell. "}
        {signals.bought.length ? `Bought ${signals.bought.join(", ")}. ` : "Nothing new to buy. "}
        {signals.waiting.length ? `${signals.waiting.length} more qualified but no slot was free: ${signals.waiting.slice(0, 8).map(item => item.symbol).join(", ")}${signals.waiting.length > 8 ? "…" : ""}.` : ""}
      </>
    ) : <>At 3:20 pm it checks the Cash scanner stocks: it sells closes more than 1% below the 50 EMA, then buys ALPHA green stocks with RSI above 60.</>;
    const nearest = legs.filter(leg => leg.exit_level).map(leg => ({ leg, gap: (leg.last / leg.exit_level! - 1) * 100 })).sort((a, b) => a.gap - b.gap).slice(0, 3);
    meter = nearest.length ? (
      <ul className="pb-body">
        {nearest.map(({ leg, gap }) => (
          <li key={leg.symbol}><b>{leg.symbol}</b> is <b className={gap < 3 ? "negative" : ""}>{gap.toFixed(1)}%</b> above its exit level {marketNumber(leg.exit_level!)}</li>
        ))}
      </ul>
    ) : null;
  } else {
    const week = state?.week;
    if (!week) {
      headline = <>No position yet. The first trade is on <b>{dayLabel(nextSession(), true)}</b> at 9:30.</>;
      body = <>It opens the futures calendar and the first weekly option position together.</>;
    } else {
      const sides = (["CE", "PE"] as const).map(kind => {
        const lower = kind === "CE" ? "ce" : "pe";
        return {
          kind, name: kind === "CE" ? "call" : "put",
          leg: state!.legs.find(leg => leg.role === `SELL_${kind}`),
          stop: week[`${lower}_stop`], target: week[`${lower}_target`], exit: week[`${lower}_exit`],
        };
      });
      const done = sides.filter(side => side.exit);
      headline = done.length
        ? <>{done.map(side => <span key={side.kind}>The sold {side.name} hit its <b className={side.exit === "STOP" ? "negative" : "positive"}>{side.exit === "STOP" ? "stop-loss" : "target"}</b>; 2 lots were bought back. </span>)}</>
        : <>Holding week {week.key}: watching the 35% stop-loss and 45% target on 2 lots of each sold side.</>;
      body = (
        <>
          Sold 4 lots each of the {week.sold_pe} put and {week.sold_ce} call ({dayLabel(parseIst(week.sell_expiry))}) for a net premium of {marketNumber(week.credit)} points.
          {" "}The other 2 sold lots, the bought options and the futures have no stop-loss; everything rolls on Monday.
        </>
      );
      meter = (
        <>
          {sides.filter(side => side.leg && !side.exit).map(side => (
            <RangeMeter key={side.kind} value={side.leg!.last} valueLabel={`Sold ${side.name}`}
              low={side.target} lowLabel="Target" high={side.stop} highLabel="Stop-loss" entry={side.leg!.entry} />
          ))}
        </>
      );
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

/** "live prices every minute", or a red warning when the bot has stopped updating them. */
function PriceNote({ live, prefix = "" }: { live: Live | null | undefined; prefix?: string }) {
  const age = priceAge(live);
  return <span className={age.stale ? "negative" : undefined} title={age.stale ? "These prices are not current" : undefined}>{prefix}{age.stale ? `⚠ ${age.text}` : age.text}</span>;
}

/** The bot's NIFTY futures and options as broker-style position rows, for the payoff analyzer. */
function analyzerRows(legs: Leg[]): BookRow[] {
  return legs.filter(leg => leg.kind !== "EQ").map(leg => ({
    source: "paper", exchange: "NFO", product: "NRML", trade_id: leg.role, tradingsymbol: leg.symbol,
    quantity: leg.side * leg.qty, average_price: leg.entry, last_price: leg.last, pnl: legPnl(leg),
  }));
}

/** Opens the payoff analyzer (the Books page's) on a bot's futures and options. Nothing for a stocks-only bot. */
function AnalyzeButton({ legs, title }: { legs: Leg[]; title: string }) {
  const { openDialog } = useStore();
  const rows = legs.some(leg => leg.stock) ? [] : analyzerRows(legs);      // the payoff chart is for one NIFTY price axis
  if (!rows.length) return null;
  return (
    <button type="button" className="btn sm ghost pa-analyze" title="Payoff, breakevens and Greeks for these positions"
      onClick={() => openDialog({ kind: "analyzer", groupKey: "", paper: { title, rows } })}>
      <IconPulse size={14} />Analyze
    </button>
  );
}

interface PositionGroup { name: string; rows: Leg[]; tag?: "New" | "Old"; note?: string }

/** Delta Calendar legs by the set they were opened with ("2026-12-21#2"): the open set first, then the kept options, newest first. */
function setGroups(legs: Leg[]): PositionGroup[] {
  const setNumber = (leg: Leg) => Number(leg.cycle?.split("#")[1] || 0);
  const keys = [...new Set(legs.map(leg => `${leg.kept ? 1 : 0}|${leg.cycle}`))];
  return keys.map(key => legs.filter(leg => `${leg.kept ? 1 : 0}|${leg.cycle}` === key))
    .sort((a, b) => Number(!!a[0].kept) - Number(!!b[0].kept) || setNumber(b[0]) - setNumber(a[0]))
    .map(rows => {
      const expiries = [...new Set(rows.map(leg => leg.expiry))].sort().map(day => dayLabel(parseIst(day))).join(" / ");
      return {
        name: `Set ${setNumber(rows[0])}`, rows, tag: rows[0].kept ? "Old" as const : "New" as const,
        note: `${rows[0].kept ? "kept after a stop · " : ""}opened ${timeLabel(parseIst(rows[0].opened))} · expiry ${expiries}`,
      };
    });
}

function Positions({ legs, live, title }: { legs: Leg[]; live?: Live | null; title: string }) {
  const groups: PositionGroup[] = legs.length && legs.every(leg => leg.cycle) ? setGroups(legs) : [
    { name: "Stocks", rows: legs.filter(leg => leg.kind === "EQ") },
    { name: "Futures", rows: legs.filter(leg => leg.kind === "FUT") },
    { name: "Options", rows: legs.filter(leg => leg.kind !== "FUT" && leg.kind !== "EQ") },
  ];
  const stocks = legs.length > 0 && legs.every(leg => leg.kind === "EQ");
  return (
    <section className="card" aria-label="Open positions">
      <div className="card-head"><div><h2>Open positions</h2><p>{legs.length ? <PriceNote live={live} prefix={`${legs.length} ${stocks ? "stocks" : "legs"} · `} /> : "Nothing open"}</p></div>
        <AnalyzeButton legs={legs} title={title} />
      </div>
      {legs.length ? (
        <div className="table-wrap">
          <table className="data pb-table">
            <thead><tr><th>Position</th><th>Action</th><th className="numeric">Size</th><th className="numeric">Entry</th><th className="numeric">Now</th><th className="numeric">P&amp;L</th></tr></thead>
            {groups.filter(group => group.rows.length).map(({ name, rows, tag, note }) => {
              const total = rows.reduce((sum, leg) => sum + legPnl(leg), 0);
              return (
                <tbody key={name} className={tag ? `pb-set ${tag.toLowerCase()}` : undefined}>
                  <tr className="pb-group"><td colSpan={5}>{tag ? <span className={`badge ${tag === "New" ? "accent" : "warn"}`}>{tag}</span> : null}{name}{note ? <small>{note}</small> : null}</td><td className={`numeric ${pnlTone(total)}`}>{signedMoney(total)}</td></tr>
                  {rows.map(leg => (
                    <tr key={leg.symbol + leg.role + leg.opened}>
                      <td>
                        {leg.kind === "EQ" ? (
                          <><span className="pb-leg">{leg.symbol}</span><small className="muted"> since {dayLabel(parseIst(leg.opened))}{leg.exit_level ? ` · exit below ${marketNumber(leg.exit_level)}` : ""}</small></>
                        ) : (
                          <><span className="pb-leg">{prettySymbol(leg.symbol)}</span><small className="muted"> {leg.symbol}{leg.kept ? ` · SL ${marketNumber(leg.stop)} · exit ${dayLabel(parseIst(leg.exit_day || leg.expiry))} 1 pm` : ""}{leg.stock ? ` · ${leg.stock} ${marketNumber(leg.stock_last)} · SL ${marketNumber(leg.stop)} · target ${marketNumber(leg.target)}` : ""}</small></>
                        )}
                      </td>
                      <td><span className={`badge ${leg.side > 0 ? "buy" : "sell"}`}>{leg.side > 0 ? "Bought" : "Sold"}</span></td>
                      <td className="numeric">{leg.kind === "EQ" ? `${leg.qty} shares` : leg.stock ? `1 lot (${leg.qty})` : lots(leg.qty)}</td>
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

const MONTH_CODES = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"];
const ROLE_NOTES: Record<string, string> = {
  FUTURE: "Trend future", SOLD_CE: "Sold ATM call", SOLD_PE: "Sold ATM put",
  HEDGE10_CE: "Hedge call", HEDGE10_PE: "Hedge put", HEDGE40_CE: "Straddle hedge", HEDGE40_PE: "Straddle hedge",
  STRADDLE_CE: "Straddle call", STRADDLE_PE: "Straddle put",
};

/** 1 = opened at the rollover (★), 2 = opened when the stop-loss converted the position (★★). */
const legPhase = (role: string) => (/^(HEDGE40|STRADDLE)_/.test(role) ? 2 : 1);

/** Every Trishul stop-loss hit, rebuilt from the ledger: the future it closed and the straddle that replaced it. */
function stopHits(trades: BotData["trades"]) {
  return trades.flatMap((row, index) => {
    if (row.action !== "CLOSE" || row.role !== "STOP") return [];
    const opened = [...trades.slice(0, index)].reverse().find(item => item.action === "OPEN" && item.symbol === row.symbol && item.cycle === row.cycle);
    const added = trades.filter(item => item.action === "OPEN" && item.cycle === row.cycle && /^(STRADDLE|HEDGE40)_/.test(item.role) && item.time >= row.time);
    const straddle = added.find(item => /^STRADDLE_/.test(item.role));
    const strike = straddle ? /(\d+)(CE|PE)$/.exec(straddle.symbol)?.[1] : undefined;
    const pnl = Number(row.realized_pnl) + (opened ? Number(opened.realized_pnl) : 0);    // entry + exit charges included
    return [{ row, opened, strike, added, pnl }];
  }).reverse();
}

/** The stop-loss hit of the running cycle, opened from the "SL details" button. */
function StopDetails({ data, onClose }: { data: BotData; onClose: () => void }) {
  const cycle = data.state?.cycle;
  const hit = stopHits(data.trades).find(item => item.row.cycle === cycle?.cycle_id);
  if (!cycle || !hit) return <div className="fno-sld"><span className="muted">No stop-loss record found for this cycle in the trade log.</span></div>;
  const { row, opened, strike, added, pnl } = hit;
  const long = cycle.direction === "LONG";
  const entry = opened ? Number(opened.price) : cycle.future_entry;
  const exit = Number(row.price);
  const points = (exit - entry) * (long ? 1 : -1);
  const slippage = (exit - cycle.stop) * (long ? 1 : -1);      // negative = filled worse than the stop
  return (
    <div className="fno-sld" role="region" aria-label="Stop-loss details">
      <div className="fno-sld-head">
        <strong>Stop-loss hit · {timeLabel(parseIst(cycle.stop_hit))}</strong>
        <button type="button" className="btn ghost sm" onClick={onClose}>Close</button>
      </div>
      <dl className="fno-sld-grid">
        <div><dt>Contract closed</dt><dd><span className="fno-stars">★</span>{prettySymbol(row.symbol)} <small className="muted">{row.symbol}</small></dd></div>
        <div><dt>Position</dt><dd>{long ? "Long" : "Short"} · {row.qty} qty ({lots(row.qty)})</dd></div>
        <div><dt>Entry</dt><dd className="num">{marketNumber(entry)} <small className="muted">{opened ? dayLabel(parseIst(opened.time)) : ""}</small></dd></div>
        <div><dt>Stop-loss level</dt><dd className="num">{marketNumber(cycle.stop)} <small className="muted">entry {long ? "−" : "+"} sold premium {marketNumber(cycle.sold_premium)}</small></dd></div>
        <div><dt>Exit fill</dt><dd className="num">{marketNumber(exit)} <small className={slippage < 0 ? "negative" : "muted"}>{slippage < 0 ? `${Math.abs(slippage).toFixed(2)} pts past the stop` : "at or better than the stop"}</small></dd></div>
        <div><dt>Move</dt><dd className={`num ${pnlTone(points)}`}>{points > 0 ? "+" : "−"}{Math.abs(points).toFixed(2)} pts</dd></div>
        <div><dt>Booked P&amp;L</dt><dd className={`num ${pnlTone(pnl)}`}><b>{signedMoney(pnl)}</b> <small className="muted">charges included</small></dd></div>
        <div><dt>Then opened ★★</dt><dd>{strike ? `Short straddle ${strike}` : "—"}{added.length ? <small className="muted"> · {added.map(item => prettySymbol(item.symbol)).join(", ")}</small> : null}</dd></div>
      </dl>
    </div>
  );
}

function StopRecord({ data }: { data: BotData }) {
  const hits = stopHits(data.trades);
  return (
    <section className="card fno-sl" aria-label="Stop-loss record">
      <div className="card-head">
        <div><h2>Stop-loss record</h2><p>Every time the future hit its stop: what was closed, at what loss, and the ★★ straddle that replaced it. Newest first.</p></div>
      </div>
      {hits.length ? (
        <div className="table-wrap">
          <table className="fno-table">
            <thead>
              <tr><th>Cycle</th><th>Stop hit</th><th>Contract closed</th><th>Position</th><th className="numeric">Qty</th><th className="numeric">Entry</th><th className="numeric">Exit</th><th className="numeric">Booked P&amp;L</th><th>Then opened</th></tr>
            </thead>
            <tbody>
              {hits.map(({ row, opened, strike, pnl }) => (
                <tr key={row.time + row.symbol}>
                  <td className="num">{row.cycle || "—"}</td>
                  <td className="num">{timeLabel(parseIst(row.time))}</td>
                  <td><span className="fno-stars">★</span><span className="fno-contract">{prettySymbol(row.symbol)}</span><small className="muted">{row.symbol}</small></td>
                  <td className="fno-side"><span className={row.side === "SELL" ? "positive" : "negative"}>{row.side === "SELL" ? "Long" : "Short"}</span></td>
                  <td className="numeric num">{row.qty}</td>
                  <td className="numeric num">{opened ? marketNumber(Number(opened.price)) : "—"}</td>
                  <td className="numeric num">{marketNumber(Number(row.price))}</td>
                  <td className={`numeric num ${pnlTone(pnl)}`}>{signedMoney(pnl)}</td>
                  <td>{strike ? <><span className="fno-stars">★★</span>Short straddle {strike} + 40% hedges</> : <span className="muted">—</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <div className="empty"><span>No stop-loss hit yet.</span></div>}
    </section>
  );
}

/** Broker-style contract name: NIFTY-29-DEC-2026-24500-PE, or NIFTY-29-DEC-2026-FUT. */
function contractName(leg: Leg): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(leg.expiry || "");
  if (!match) return leg.symbol;
  const date = `${match[3]}-${MONTH_CODES[Number(match[2]) - 1]}-${match[1]}`;
  return leg.kind === "FUT" ? `NIFTY-${date}-FUT` : `NIFTY-${date}-${leg.strike}-${leg.kind}`;
}

/** Broker-style summary bar: open F&O P&L and the day's gain (live value against the last close before today). */
function FnoBar({ id, data }: { id: BotId; data: BotData }) {
  const legs = data.state?.legs || [];
  const total = legs.reduce((sum, leg) => sum + legPnl(leg), 0);
  const today = istDay();
  const before = [...data.daily].reverse().find(row => row.date.slice(0, 10) < today);
  const dayGain = data.live && data.live.time.slice(0, 10) === today ? data.live.equity - (before ? Number(before.equity) : account(id, data).capital) : null;
  return (
    <div className="fno-bar">
      <div><span>P&amp;L (FUT/OPT : Open Positions)</span><b className={`num ${pnlTone(total)}`}>{signedMoney(total)}</b></div>
      <div><span>Day's Gain/Loss</span><b className={`num ${pnlTone(dayGain)}`}>{dayGain == null ? "—" : signedMoney(dayGain)}</b></div>
      <small className="muted">{legs.length ? <PriceNote live={data.live} prefix={`${legs.length} legs · `} /> : "Nothing open"}</small>
      <AnalyzeButton legs={legs} title={BOTS[id].short} />
    </div>
  );
}

// ---------------------------------------------------------------- Future Rollover: same board, partial SL/target exits

const ROLLOVER_NOTES: Record<string, string> = {
  LONG_NEAR: "Long near month", SHORT_FAR: "Short far month",
  BUY_CE: "Bought call (hedge)", BUY_PE: "Bought put (hedge)", SELL_CE: "Sold call", SELL_PE: "Sold put",
};
const SOLD_LOTS = 4, EXIT_LOTS = 2;

/** Every Future Rollover stop-loss / target buy-back, rebuilt from the ledger. Newest first. */
function rolloverExits(trades: BotData["trades"]) {
  return trades.flatMap((row, index) => {
    const match = /^SOLD_(STOP|TARGET)_(CE|PE)$/.exec(row.role || "");
    if (row.action !== "CLOSE" || !match) return [];
    const opened = [...trades.slice(0, index)].reverse().find(item => item.action === "OPEN" && item.symbol === row.symbol);
    const entry = opened ? Number(opened.price) : 0;
    const reason = match[1] as "STOP" | "TARGET", kind = match[2] as "CE" | "PE";
    const level = reason === "STOP" ? entry * 1.35 : entry * 0.55;
    return [{ row, opened, entry, reason, kind, level, pnl: Number(row.realized_pnl) }];
  }).reverse();
}

function exitLabel(reason: "STOP" | "TARGET") { return reason === "STOP" ? "SL hit" : "Target hit"; }

/** This week's buy-backs, opened from the header button. */
function RolloverDetails({ data, onClose }: { data: BotData; onClose: () => void }) {
  const week = data.state?.week;
  const hits = rolloverExits(data.trades).filter(item => item.row.cycle === week?.key);
  const sold = (kind: "CE" | "PE") => data.state?.legs.find(leg => leg.role === `SELL_${kind}`);
  return (
    <div className="fno-sld" role="region" aria-label="Stop-loss and target details">
      <div className="fno-sld-head">
        <strong>Week {week?.key}: stop-loss / target buy-backs</strong>
        <button type="button" className="btn ghost sm" onClick={onClose}>Close</button>
      </div>
      {hits.length ? hits.map(({ row, entry, reason, kind, pnl }) => {
        const planned = week ? (reason === "STOP" ? week[kind === "CE" ? "ce_stop" : "pe_stop"] : week[kind === "CE" ? "ce_target" : "pe_target"]) : 0;
        const exit = Number(row.price);
        const slip = reason === "STOP" ? planned - exit : planned - exit;     // buy-back: lower fill is better
        const left = sold(kind);
        return (
          <dl key={row.time + row.symbol} className={`fno-sld-grid fno-sld-item ${reason === "STOP" ? "stop" : "target"}`}>
            <div><dt>{exitLabel(reason)}</dt><dd><b>{timeLabel(parseIst(row.time))}</b></dd></div>
            <div><dt>Contract</dt><dd>{left ? contractName(left) : prettySymbol(row.symbol)} <small className="muted">{row.symbol}</small></dd></div>
            <div><dt>Bought back</dt><dd className="num">{row.qty} qty ({lots(row.qty)}) of {SOLD_LOTS} sold</dd></div>
            <div><dt>Sold at</dt><dd className="num">{marketNumber(entry)}</dd></div>
            <div><dt>{reason === "STOP" ? "Stop-loss level (+35%)" : "Target level (−45%)"}</dt><dd className="num">{marketNumber(planned)}</dd></div>
            <div><dt>Buy-back fill</dt><dd className="num">{marketNumber(exit)} <small className={slip < 0 ? "negative" : "muted"}>{slip < 0 ? `${Math.abs(slip).toFixed(2)} pts worse than the level` : "at or better than the level"}</small></dd></div>
            <div><dt>Booked P&amp;L</dt><dd className={`num ${pnlTone(pnl)}`}><b>{signedMoney(pnl)}</b> <small className="muted">charges included</small></dd></div>
            <div><dt>Still open</dt><dd className="num">{left ? `${lots(left.qty)} · now ${marketNumber(left.last)} · ${signedMoney(legPnl(left))}` : "—"} <small className="muted">no stop, rolls Monday</small></dd></div>
          </dl>
        );
      }) : <span className="muted">No buy-back found for this week in the trade log.</span>}
    </div>
  );
}

function RolloverPositions({ data }: { data: BotData }) {
  const [showExits, setShowExits] = useState(false);
  const state = data.state;
  const week = state?.week;
  const pair = state?.pair;
  const spot = data.live?.spot;
  const legs = state?.legs || [];
  const exitOf = (leg: Leg) => (leg.role === "SELL_CE" ? week?.ce_exit : leg.role === "SELL_PE" ? week?.pe_exit : "") || "";
  const groups = [
    { key: "fut", title: "Futures calendar", note: pair ? `long ${prettySymbol(pair.near_symbol)}, short ${prettySymbol(pair.far_symbol)} · rolls ${dayLabel(parseIst(pair.near_expiry))} 3 pm` : "rolls on expiry day",
      rows: legs.filter(leg => leg.kind === "FUT").sort((a, b) => a.expiry.localeCompare(b.expiry)) },
    { key: "opt", title: `Weekly options${week ? ` · week ${week.key}` : ""}`, note: week ? `sold ${dayLabel(parseIst(week.sell_expiry))} expiry, bought ${dayLabel(parseIst(week.buy_expiry))} · net premium ${marketNumber(week.credit)} pts · rolls Monday` : "",
      rows: legs.filter(leg => leg.kind !== "FUT").sort((a, b) => (a.strike || 0) - (b.strike || 0) || a.kind.localeCompare(b.kind)) },
  ].filter(group => group.rows.length);
  const total = legs.reduce((sum, leg) => sum + legPnl(leg), 0);
  const exits = (["CE", "PE"] as const).map(kind => ({ kind, reason: (week?.[kind === "CE" ? "ce_exit" : "pe_exit"] || "") as "" | "STOP" | "TARGET" })).filter(item => item.reason);
  const trigger = (leg: Leg) => {
    if (!week || leg.side > 0 || leg.kind === "FUT") return leg.kind === "FUT" ? "—" : "";
    if (exitOf(leg)) return "NA";
    const prefix = leg.role === "SELL_CE" ? "ce" : "pe";
    return <>SL {marketNumber(week[`${prefix}_stop`])}<small className="muted">target {marketNumber(week[`${prefix}_target`])}</small></>;
  };
  return (
    <section className="card fno" aria-label="Open positions">
      <FnoBar id="future-rollover" data={data} />
      {legs.length ? (
        <div className="fno-group">
          <header className="fno-head">
            <span className="fno-mark" aria-hidden="true">–</span>
            <strong>NIFTY</strong><span className="fno-tag">NFO</span>
            {exits.map(({ kind, reason }) => (
              <span key={kind} className={`badge ${reason === "STOP" ? "sell" : "buy"}`}>{kind === "CE" ? "Call" : "Put"} · {exitLabel(reason as "STOP" | "TARGET").toLowerCase()}</span>
            ))}
            {exits.length ? (
              <button type="button" className={`btn sm fno-sl-btn${showExits ? " on" : ""}`} aria-expanded={showExits} onClick={() => setShowExits(value => !value)}>
                {showExits ? "Hide details" : exits.some(item => item.reason === "STOP") ? "SL details" : "Target details"}
              </button>
            ) : null}
            <small className="muted">Paper trading · NRML</small>
          </header>
          {showExits && exits.length ? <RolloverDetails data={data} onClose={() => setShowExits(false)} /> : null}
          <div className="table-wrap">
            <table className="fno-table">
              <thead>
                <tr>
                  <th>Contract</th><th>Position</th><th className="numeric">Qty</th><th className="numeric">Avg. Cost Price</th>
                  <th className="numeric">Spot Price</th><th className="numeric">LTP</th><th className="numeric">Trigger Price</th><th className="numeric">P&amp;L</th>
                </tr>
              </thead>
              {groups.map(group => {
                const subtotal = group.rows.reduce((sum, leg) => sum + legPnl(leg), 0);
                return (
                  <tbody key={group.key} className={`fno-phase ${group.key === "fut" ? "p1" : "p2"}`}>
                    <tr className="fno-phase-row">
                      <td colSpan={7}>{group.title}<small className="muted"> · {group.note}</small></td>
                      <td className={`numeric num ${pnlTone(subtotal)}`}>{signedMoney(subtotal)}</td>
                    </tr>
                    {group.rows.map(leg => {
                      const pnl = legPnl(leg);
                      const exit = exitOf(leg) as "" | "STOP" | "TARGET";
                      return (
                        <tr key={leg.symbol + leg.role} className={exit ? `fno-exited ${exit === "STOP" ? "stop" : "target"}` : ""}>
                          <td>
                            <span className="fno-contract">{contractName(leg)}</span>
                            {exit ? <span className={`fno-chip ${exit === "STOP" ? "stop" : "target"}`}>{exitLabel(exit)} · {EXIT_LOTS} lots bought back</span> : null}
                            <small className="muted">{ROLLOVER_NOTES[leg.role] || leg.role} · since {dayLabel(parseIst(leg.opened))}</small>
                          </td>
                          <td className="fno-side"><span className={leg.side > 0 ? "positive" : "negative"}>{leg.side > 0 ? "Buy" : "Sell"}</span></td>
                          <td className="numeric num">{leg.qty}<small className="muted">{lots(leg.qty)}{exit ? ` left of ${SOLD_LOTS}` : ""}</small></td>
                          <td className="numeric num">{marketNumber(leg.entry)}</td>
                          <td className="numeric num">{spot ? marketNumber(spot) : "—"}</td>
                          <td className="numeric num fno-ltp">{marketNumber(leg.last)}</td>
                          <td className="numeric num">{trigger(leg)}</td>
                          <td className={`numeric num ${pnlTone(pnl)}`}>{signedMoney(pnl)}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                );
              })}
              <tfoot>
                <tr><td colSpan={7}>Group Total</td><td className={`numeric num ${pnlTone(total)}`}>{signedMoney(total)}</td></tr>
              </tfoot>
            </table>
          </div>
        </div>
      ) : <div className="empty"><span>The bot has no open position.</span></div>}
    </section>
  );
}

function RolloverRecord({ data }: { data: BotData }) {
  const hits = rolloverExits(data.trades);
  return (
    <section className="card fno-sl" aria-label="Stop-loss and target record">
      <div className="card-head">
        <div><h2>Stop-loss &amp; target record</h2><p>Every time a sold option hit +35% (stop-loss) or −45% (target) and {EXIT_LOTS} of its {SOLD_LOTS} lots were bought back. Newest first.</p></div>
      </div>
      {hits.length ? (
        <div className="table-wrap">
          <table className="fno-table">
            <thead>
              <tr><th>Week</th><th>Hit</th><th>Exit</th><th>Contract</th><th className="numeric">Qty bought back</th><th className="numeric">Sold at</th><th className="numeric">Level</th><th className="numeric">Fill</th><th className="numeric">Booked P&amp;L</th></tr>
            </thead>
            <tbody>
              {hits.map(({ row, entry, reason, level, pnl }) => (
                <tr key={row.time + row.symbol}>
                  <td className="num">{row.cycle || "—"}</td>
                  <td className="num">{timeLabel(parseIst(row.time))}</td>
                  <td><span className={`fno-chip ${reason === "STOP" ? "stop" : "target"}`}>{exitLabel(reason)}</span></td>
                  <td><span className="fno-contract">{prettySymbol(row.symbol)}</span><small className="muted">{row.symbol}</small></td>
                  <td className="numeric num">{row.qty}<small className="muted">{lots(row.qty)}</small></td>
                  <td className="numeric num">{entry ? marketNumber(entry) : "—"}</td>
                  <td className="numeric num">{entry ? marketNumber(level) : "—"}</td>
                  <td className="numeric num">{marketNumber(Number(row.price))}</td>
                  <td className={`numeric num ${pnlTone(pnl)}`}>{signedMoney(pnl)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <div className="empty"><span>No stop-loss or target hit yet.</span></div>}
    </section>
  );
}

/** Trishul's legs as a broker F&O positions board: summary bar, one NFO group, a group total. */
function FnoPositions({ data }: { data: BotData }) {
  const [showStop, setShowStop] = useState(false);
  const state = data.state;
  const cycle = state?.cycle;
  const legs = [...(state?.legs || [])].sort((a, b) =>
    (a.kind === "FUT" ? 0 : 1) - (b.kind === "FUT" ? 0 : 1) || (a.strike || 0) - (b.strike || 0) || a.kind.localeCompare(b.kind));
  const total = legs.reduce((sum, leg) => sum + legPnl(leg), 0);
  const spot = data.live?.spot;
  const trigger = (leg: Leg) => {
    if (leg.role === "FUTURE") return cycle && !cycle.stop_hit ? marketNumber(cycle.stop) : "—";
    return leg.side < 0 ? "NA" : "";
  };
  const phases = ([1, 2] as const).map(phase => ({ phase, rows: legs.filter(leg => legPhase(leg.role) === phase) })).filter(group => group.rows.length);
  const firstOpened = (rows: Leg[]) => dayLabel(parseIst(rows.map(leg => leg.opened).sort()[0]));
  return (
    <section className="card fno" aria-label="Open positions">
      <FnoBar id="trishul" data={data} />
      {legs.length ? (
        <div className="fno-group">
          <header className="fno-head">
            <span className="fno-mark" aria-hidden="true">–</span>
            <strong>NIFTY</strong><span className="fno-tag">NFO</span>
            {cycle ? <span className={`badge ${cycle.direction === "LONG" ? "buy" : "sell"}`}>{cycle.direction}{cycle.stop_hit ? " · stop hit" : ""}</span> : null}
            {cycle?.stop_hit ? (
              <button type="button" className={`btn sm fno-sl-btn${showStop ? " on" : ""}`} aria-expanded={showStop} onClick={() => setShowStop(value => !value)}>
                {showStop ? "Hide SL details" : "SL details"}
              </button>
            ) : null}
            <small className="muted">Paper trading · NRML</small>
          </header>
          {showStop && cycle?.stop_hit ? <StopDetails data={data} onClose={() => setShowStop(false)} /> : null}
          <div className="table-wrap">
            <table className="fno-table">
              <thead>
                <tr>
                  <th>Contract</th><th>Position</th><th className="numeric">Qty</th><th className="numeric">Avg. Cost Price</th>
                  <th className="numeric">Spot Price</th><th className="numeric">LTP</th><th className="numeric">Trigger Price</th><th className="numeric">P&amp;L</th>
                </tr>
              </thead>
              {phases.map(({ phase, rows }) => {
                const subtotal = rows.reduce((sum, leg) => sum + legPnl(leg), 0);
                return (
                <tbody key={phase} className={`fno-phase p${phase}`}>
                  <tr className="fno-phase-row">
                    <td colSpan={7}>
                      <span className="fno-stars" aria-hidden="true">{"★".repeat(phase)}</span>
                      {phase === 1 ? "Initial position" : "Added after the stop-loss"}
                      <small className="muted"> · opened {firstOpened(rows)}{phase === 1 ? " at the monthly rollover" : cycle?.stop_hit ? ` · stop hit ${timeLabel(parseIst(cycle.stop_hit))}` : ""}</small>
                    </td>
                    <td className={`numeric num ${pnlTone(subtotal)}`}>{signedMoney(subtotal)}</td>
                  </tr>
                {rows.map(leg => {
                  const pnl = legPnl(leg);
                  return (
                    <tr key={leg.symbol + leg.role}>
                      <td>
                        <span className="fno-stars" title={phase === 1 ? "Initial position" : "Added after the stop-loss"}>{"★".repeat(phase)}</span>
                        <span className="fno-contract">{contractName(leg)}</span>
                        <small className="muted">{ROLE_NOTES[leg.role] || leg.role} · since {dayLabel(parseIst(leg.opened))}</small>
                      </td>
                      <td className="fno-side"><span className={leg.side > 0 ? "positive" : "negative"}>{leg.side > 0 ? "Buy" : "Sell"}</span></td>
                      <td className="numeric num">{leg.qty}<small className="muted">{lots(leg.qty)}</small></td>
                      <td className="numeric num">{marketNumber(leg.entry)}</td>
                      <td className="numeric num">{spot ? marketNumber(spot) : "—"}</td>
                      <td className="numeric num fno-ltp">{marketNumber(leg.last)}</td>
                      <td className="numeric num">{trigger(leg)}</td>
                      <td className={`numeric num ${pnlTone(pnl)}`}>{signedMoney(pnl)}</td>
                    </tr>
                  );
                })}
                </tbody>
                );
              })}
              <tfoot>
                <tr><td colSpan={7}>Group Total</td><td className={`numeric num ${pnlTone(total)}`}>{signedMoney(total)}</td></tr>
              </tfoot>
            </table>
          </div>
        </div>
      ) : <div className="empty"><span>The bot has no open position.</span></div>}
    </section>
  );
}

const istDay = (when = new Date()) => when.toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });   // "2026-12-08"
const fillTime = (iso: string) => {
  const when = parseIst(iso);
  return when ? when.toLocaleString("en-IN", { timeZone: "Asia/Kolkata", day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" }).replace(",", "") : iso;
};

/** ALPHA green's stocks as a broker-style "Active Positions" board: one card, one row per stock. */
function StockPositions({ id, data }: { id: BotId; data: BotData }) {
  const legs = data.state?.legs || [];
  return (
    <section className="card ap" aria-label="Active positions">
      <div className="ap-title">
        <span className="ap-live" aria-hidden="true"><span /></span>
        <h2>Active Positions</h2>
        <small className="muted">{legs.length ? <PriceNote live={data.live} prefix={`${legs.length} of ${data.state?.slots || 10} slots · `} /> : "Nothing open"}</small>
      </div>
      <StockGroup id={id} data={data} />
    </section>
  );
}

/** Active Positions of every ALPHA bot on the overview page: one block per bot, as on a broker's strategy page. */
function AllStockPositions({ all }: { all: Partial<Record<BotId, BotData>> }) {
  const bots = IDS.filter(id => isAlphaBot(id) && all[id]);
  if (!bots.length) return null;
  const held = bots.reduce((sum, id) => sum + (all[id]?.state?.legs.length || 0), 0);
  return (
    <section className="card ap" aria-label="Active positions">
      <div className="ap-title">
        <span className="ap-live" aria-hidden="true"><span /></span>
        <h2>Active Positions</h2>
        <small className="muted">{held ? `${held} stocks` : "Nothing open"}</small>
      </div>
      {bots.map(id => <StockGroup key={id} id={id} data={all[id]!} link />)}
    </section>
  );
}

function StockGroup({ id, data, link = false }: { id: BotId; data: BotData; link?: boolean }) {
  const state = data.state;
  const legs = [...(state?.legs || [])].sort((a, b) => a.opened.localeCompare(b.opened));
  const today = istDay();
  const invested = legs.reduce((sum, leg) => sum + leg.entry * leg.qty, 0);
  const total = legs.reduce((sum, leg) => sum + legPnl(leg), 0);
  const dayPnl = (leg: Leg) => (leg.opened.slice(0, 10) === today || !leg.prev_close ? leg.last - leg.entry : leg.last - leg.prev_close) * leg.qty;
  const todayTotal = legs.reduce((sum, leg) => sum + dayPnl(leg), 0);
  const stale = priceAge(data.live).stale;
  const priced = parseIst(data.live?.time);
  // Trade id = the BUY's row number in the bot's ledger (trades.csv), so it matches the Activity list.
  const tradeId = (leg: Leg) => {
    let found = -1;
    data.trades.forEach((row, index) => { if (row.action === "BUY" && row.symbol === leg.symbol && row.time <= leg.opened) found = index; });
    return found >= 0 ? String(found + 1) : "—";
  };
  return (
    <div className="ap-group">
      <header className="ap-head">
        <span className="ap-mark" aria-hidden="true">{BOTS[id].mark}</span>
        <div className="ap-name">
          <strong>{link ? <a href={`#/paperbot/${id}/live`}>{BOTS[id].name}</a> : BOTS[id].name}</strong>
          <small>Order type: <span className="badge accent">Market</span><span>Product: Delivery (CNC)</span><span>Paper trading</span><span>{legs.length}/{state?.slots || 10} slots</span>{legs.length && stale ? <PriceNote live={data.live} /> : null}</small>
        </div>
        <div className="ap-sum"><small>Capital invested</small><b className="num">{money(invested)}</b></div>
        <div className="ap-sum"><small>{stale && priced ? `Day P&L on ${dayLabel(priced)}` : "Today's P&L"}</small><b className={`num ${pnlTone(todayTotal)}`}>{signedMoney(todayTotal)}</b></div>
      </header>
      {legs.length ? (
        <div className="table-wrap">
          <table className="ap-table">
            <thead>
              <tr><th>T.Id</th><th>Instrument</th><th>Entry</th><th>Exit</th><th className="numeric">LTP</th><th>Trade Status</th><th className="numeric">Profit/Loss</th><th className="numeric">Total P&amp;L</th></tr>
            </thead>
            <tbody>
              {legs.map((leg, index) => {
                const pnl = legPnl(leg);
                const roi = leg.entry ? (leg.last / leg.entry - 1) * 100 : 0;
                const below = leg.exit_level ? leg.last < leg.exit_level : false;
                return (
                  <tr key={leg.symbol}>
                    <td className="ap-id num">{tradeId(leg)}</td>
                    <td>
                      <div className="ap-inst">
                        <div><b>{leg.symbol}</b><small>NSE · Equity · since {dayLabel(parseIst(leg.opened))}</small></div>
                        <div className="ap-qty"><b className="num">{leg.qty}</b><small>Qty</small></div>
                      </div>
                    </td>
                    <td>
                      <div className="ap-fill">
                        <b className="num">{money(leg.entry)}</b><span className="badge buy">Buy</span>
                        <small className="positive"><span className="dot good" />Successful</small><small className="muted num">{fillTime(leg.opened)}</small>
                      </div>
                    </td>
                    <td className="ap-exit">
                      <span className="muted">—</span>
                      {leg.exit_level ? <small className={below ? "negative" : "muted"}>Sells on a close below {money(leg.exit_level)}</small> : null}
                    </td>
                    <td className="numeric num">{money(leg.last)}</td>
                    <td><span className="ap-status"><span className="dot good pulse" />Active</span></td>
                    <td className={`numeric ${pnlTone(pnl)}`}>
                      <b className="num">{signedMoney(pnl)}</b>
                      <small className="ap-roi num">(ROI: {percent(roi)})</small>
                    </td>
                    {index === 0 ? <td className={`numeric ap-total ${pnlTone(total)}`} rowSpan={legs.length}><b className="num">{signedMoney(total)}</b></td> : null}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : <div className="empty ap-empty"><span>No stock held. At 3:20 pm it buys Cash scanner stocks that turn ALPHA green with RSI above 60.</span></div>}
    </div>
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
                  <td className="numeric">{marketNumber(row.spot ?? row.nifty)}</td>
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
                  {event.rows.map((row, index) => isStockRow(row) ? (
                    <li key={index}>
                      <span className={`badge ${row.action === "BUY" ? "buy" : "sell"}`}>{row.action === "BUY" ? "Buy" : "Sell"}</span>
                      {" "}{row.qty} {row.symbol} @ {marketNumber(row.price)}
                      {row.action === "SELL" ? <span className={pnlTone(row.pnl)}> · {signedMoney(row.pnl)}</span> : null}
                      {row.reason ? <small className="muted"> · {row.reason}</small> : null}
                    </li>
                  ) : (
                    <li key={index}>
                      <span className={`badge ${row.side === "BUY" ? "buy" : "sell"}`}>{row.side === "BUY" ? "Buy" : "Sell"}</span>
                      {" "}{/^NIFTY\d/.test(row.symbol) ? lots(row.qty) : `${row.qty} ×`} {prettySymbol(row.symbol)} @ {marketNumber(row.price)}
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

/** The bot's own log, newest first, refreshed every few seconds: what it is doing right now. */
function LiveLog({ data }: { data: BotData }) {
  const lines = [...data.log].reverse().slice(0, 40).map(line => {
    const match = line.match(/^\[(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})\] (.*)$/);
    const text = match ? match[3] : line;
    const kind = /^BUY\b/.test(text) ? "buy" : /^SELL\b/.test(text) ? "sell" : /ERROR|WARNING/.test(text) ? "warn"
      : /DECISION|END OF DAY|Session started/.test(text) ? "key" : "";
    return { time: match ? match[2] : "", text, kind };
  });
  return (
    <section className="card" aria-label="Live log">
      <div className="card-head">
        <div><h2><span className="ap-live" aria-hidden="true"><span /></span> Live log</h2><p>What the bot does, as it happens · refreshes every 5 seconds · newest first</p></div>
      </div>
      {lines.length ? (
        <ol className="ll">
          {lines.map((line, index) => (
            <li key={`${line.time}-${index}`} className={line.kind}>
              <time className="num">{line.time}</time>
              {line.kind === "buy" || line.kind === "sell" ? <span className={`badge ${line.kind}`}>{line.kind === "buy" ? "Buy" : "Sell"}</span> : null}
              <span>{line.kind === "buy" || line.kind === "sell" ? line.text.replace(/^(BUY|SELL)\s+/, "") : line.text}</span>
            </li>
          ))}
        </ol>
      ) : <div className="empty"><span>The bot has not run yet today.</span></div>}
    </section>
  );
}

/** Creates a bot's missing 9:00 weekday task in Windows Task Scheduler. */
function CreateAutoStart({ id, onCreated }: { id: BotId; onCreated: (next: string) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const create = async () => {
    setBusy(true);
    setError("");
    try {
      const result = await postJson<{ schedule: { next_run?: string } }>(`/api/paper-bot/${id}/schedule`);
      onCreated(result.schedule?.next_run || "next weekday 9:00");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <button type="button" className="btn primary" disabled={busy} onClick={create}>{busy ? "Creating…" : "Create the 9:00 auto-start"}</button>
      <Alert>{error}</Alert>
    </>
  );
}

function Rules({ id, data }: { id: BotId; data: BotData }) {
  const bot = BOTS[id];
  const schedule = data.schedule;
  const [created, setCreated] = useState("");
  const missing = schedule?.supported && schedule.exists === false && !MANUAL_BOTS.includes(id) && !created;
  return (
    <section className="card" aria-label="How this bot trades">
      <div className="card-head"><div><h2>How this bot trades</h2><p>Virtual money, live {bot.market} prices. Fills at the real bid/ask, charges included.</p></div></div>
      <div className="card-body">
        <ol className="pb-steps">{bot.steps.map(step => <li key={step}>{step}</li>)}</ol>
        <details className="pb-tech">
          <summary>Technical details</summary>
          <dl>
            <dt>Auto-start</dt><dd>{created ? `Created · next run ${created}`
              : missing ? <>Missing: the bot will not start by itself. <CreateAutoStart id={id} onCreated={setCreated} /></>
              : schedule?.supported ? (schedule.enabled ? `On · next run ${schedule.next_run || "—"} · last run ${schedule.last_run || "—"}` : "Off (disabled in Task Scheduler)") : "Not available on this system"}</dd>
            <dt>Files</dt><dd>paper_trading/{bot.folder}/</dd>
            <dt>Last saved</dt><dd>{data.state?.saved_at ? `${timeLabel(parseIst(data.state.saved_at))} (${ago(parseIst(data.state.saved_at))})` : "—"}</dd>
          </dl>
          <pre className="pb-log">{data.log.length ? data.log.join("\n") : "The bot has not run yet."}</pre>
        </details>
      </div>
    </section>
  );
}

// ---------------------------------------------------------------- routing: #/paperbot, #/paperbot/<id>, #/paperbot/<id>/live

type Tab = "strategy" | "live";

function readRoute(): { id: BotId | null; tab: Tab } {
  const parts = location.hash.replace(/^#\/?/, "").split("/");
  const id = parts[1] && parts[1] in BOTS ? parts[1] as BotId : null;
  return { id, tab: parts[2] === "live" ? "live" : "strategy" };
}

function useBotRoute() {
  const [route, setRoute] = useState(readRoute);
  useEffect(() => {
    const onHash = () => setRoute(readRoute());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  return route;
}

// ---------------------------------------------------------------- catalog

function Tags({ id, record, data, family = false }: { id: BotId; record?: BotRecord; data?: BotData; family?: boolean }) {
  const bot = BOTS[id];
  const risk = riskLevel(record?.max_drawdown.pct);
  const status = data && !family ? botStatus(data) : null;
  return (
    <div className="bc-tags">
      {family ? <span className="bc-tag fam">{FAMILIES[FAMILY[id]].label}</span> : null}
      {bot.instruments.map(name => <span key={name} className="bc-tag outline">{name}</span>)}
      <span className="bc-tag">{bot.direction}</span>
      <span className="bc-tag">{bot.cadence}</span>
      {risk ? <span className={`bc-tag ${risk.tone}`} title="From the deepest fall in the record, as a share of capital">{risk.label}</span> : null}
      {status ? <StatusPill status={status} /> : null}
    </div>
  );
}

const DEPLOY = {
  dhan: { name: "Dhan", mark: "ध" },
  zerodha: { name: "Zerodha", mark: "Z" },
  kotak: { name: "Kotak", mark: "K" },
  icici: { name: "ICICI", mark: "i" },
} as const;
type DeployBroker = keyof typeof DEPLOY;
const DEPLOY_BROKERS = Object.keys(DEPLOY) as DeployBroker[];
const PAPER_DAYS_GOAL = 20;      // about one month of trading days before real money

/** The connected account of each broker, if any. */
function useDeployAccounts() {
  const { data } = useStore();
  return (broker: DeployBroker) => data?.brokers?.find(item => item.broker === broker && item.initialized && item.health?.valid !== false);
}

/** "Deploy live with": one compact strip, one tile per broker. Every tile opens the same launch window. */
function DeployDock({ id, record }: { id: BotId; record?: BotRecord }) {
  const [broker, setBroker] = useState<DeployBroker | null>(null);
  const accountOf = useDeployAccounts();
  return (
    <div className="dock" role="group" aria-label={`Deploy ${BOTS[id].short} live`}>
      <span className="dock-label">Deploy live with</span>
      <div className="dock-tiles">
        {DEPLOY_BROKERS.map(key => {
          const connected = Boolean(accountOf(key));
          return (
            <button key={key} type="button" className={`dock-tile ${key}`} aria-haspopup="dialog"
              aria-label={`Deploy on ${DEPLOY[key].name}, ${connected ? "connected" : "not connected"}`} onClick={() => setBroker(key)}>
              <span className="dock-mark" aria-hidden="true">{DEPLOY[key].mark}</span>
              <span className="dock-name">{DEPLOY[key].name}<small className={connected ? "on" : ""}>{connected ? "Connected" : "Not linked"}</small></span>
            </button>
          );
        })}
      </div>
      {broker ? createPortal(
        <LaunchWindow id={id} record={record} broker={broker} onBroker={setBroker} onClose={() => setBroker(null)} />,
        document.body,     // a card is a CSS container, which would trap the fixed overlay
      ) : null}
    </div>
  );
}

/** Launch check before real money. The bots have no real-order code yet, so this window never places an order. */
function LaunchWindow({ id, record, broker, onBroker, onClose }: {
  id: BotId; record?: BotRecord; broker: DeployBroker; onBroker: (broker: DeployBroker) => void; onClose: () => void;
}) {
  const { openDialog } = useStore();
  const accountOf = useDeployAccounts();
  const bot = BOTS[id];
  const { name } = DEPLOY[broker];
  const connected = accountOf(broker);
  const days = record?.paper.days ?? 0;
  const ownBacktest = Boolean(record?.backtest.start);
  const result = ownBacktest ? record?.total.pct : days ? record?.paper.pct : undefined;
  const fall = ownBacktest ? Math.abs(record?.max_drawdown.pnl ?? 0) : 0;
  const steps: { title: string; detail: ReactNode; done: boolean }[] = [
    { title: "Practised on paper", done: days >= PAPER_DAYS_GOAL, detail: `${days} of ${PAPER_DAYS_GOAL} suggested trading days` },
    { title: "In profit after charges", done: (result ?? 0) > 0,
      detail: result == null ? "No results yet" : `${signedPercent(result)} ${ownBacktest ? "in backtest and paper trading" : "in paper trading"}` },
    { title: `${name} connected`, done: Boolean(connected), detail: connected ? connected.name : "Link your account to continue" },
    { title: "Real orders switched on", done: false, detail: "Not built yet. Nothing is sent to your broker." },
  ];
  const ready = steps.filter(step => step.done).length;
  return (
    <Overlay title={`Take ${bot.short} live`} subtitle="Pick a broker and see what is left before real money." onClose={onClose}
      footer={(
        <>
          <span className="status launch-note">Still virtual money</span>
          <a className={`btn${connected ? " primary" : ""}`} style={{ textDecoration: "none" }} href={`#/paperbot/${id}/live`} onClick={onClose}>Watch paper account</a>
          {!connected ? <button type="button" className="btn primary" onClick={() => { onClose(); openDialog({ kind: "broker", broker }); }}><IconLink size={15} />Connect {name}</button> : null}
        </>
      )}>
      <div className="launch-brokers" role="group" aria-label="Broker">
        {DEPLOY_BROKERS.map(key => (
          <button key={key} type="button" className={`dock-tile ${key}`} aria-pressed={key === broker} data-autofocus={key === broker ? true : undefined} onClick={() => onBroker(key)}>
            <span className="dock-mark" aria-hidden="true">{DEPLOY[key].mark}</span>
            <span className="dock-name">{DEPLOY[key].name}<small className={accountOf(key) ? "on" : ""}>{accountOf(key) ? "Connected" : "Not linked"}</small></span>
          </button>
        ))}
      </div>
      <section aria-label="Launch check">
        <div className="launch-head"><h3>Launch check</h3><span><b className="num">{ready}</b> of {steps.length} ready</span></div>
        <ol className="launch-steps">
          {steps.map((step, index) => (
            <li key={index} className={step.done ? "done" : ""}>
              <span className="launch-dot" aria-hidden="true">{step.done ? "✓" : index + 1}</span>
              <div><strong>{step.title}</strong><small>{step.detail}</small></div>
              <span className="launch-state">{step.done ? "Ready" : index === steps.length - 1 ? "Not available" : "To do"}</span>
            </li>
          ))}
        </ol>
      </section>
      <dl className="launch-money">
        <div><dt>Capital it is tested with</dt><dd className="num">{rupees(bot.capital)}</dd></div>
        <div><dt>Deepest fall so far</dt><dd className={`num${fall ? " negative" : ""}`}>{fall ? `−${rupees(fall)}` : "Not known yet"}</dd></div>
      </dl>
    </Overlay>
  );
}

/** Strategy families: one categorical hue each (validated palette slots 1, 2, 7, 3), always shown with their name. */
type Family = "options" | "futures" | "intraday" | "swing" | "stocks";
const FAMILIES: Record<Family, { label: string; filter: string }> = {
  options: { label: "NIFTY options", filter: "Options" },
  futures: { label: "Futures", filter: "Futures" },
  intraday: { label: "Intraday", filter: "Intraday" },
  swing: { label: "Swing", filter: "Swing" },          // held for days to weeks (ALPHA + EMA 50)
  stocks: { label: "Stocks", filter: "Stocks" },        // filter is hidden while no bot uses it
};
const FAMILY: Record<BotId, Family> = {
  trishul: "futures", "future-rollover": "futures", "alpha-green": "swing",
  "nifty-intraday": "intraday", "gann-buying": "intraday", "advisory-trader": "intraday",
  "blaze-butterfly": "options", om: "options", "delta-calendar": "options", "straddle-trend": "options",
  "straddle-trend-live": "options", "weekly-earning": "options", "weekly-earning-live": "options",
};

/** The paper account's daily equity as a small line: one series, so no legend; the value beside it carries the number. */
function Sparkline({ data, capital }: { data?: BotData; capital: number }) {
  const points = (data?.daily || []).map(row => ({ day: row.date.slice(0, 10), value: Number(row.equity) })).filter(p => Number.isFinite(p.value));
  if (points.length < 2) return <div className="bc-spark empty">The equity line starts after two paper days</div>;
  const values = points.map(p => p.value);
  const low = Math.min(...values, capital), high = Math.max(...values, capital);
  const span = high - low || 1;
  const x = (i: number) => (i / (points.length - 1)) * 100;
  const y = (v: number) => 30 - ((v - low) / span) * 28;
  const line = points.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(2)},${y(p.value).toFixed(2)}`).join(" ");
  const first = points[0], last = points[points.length - 1];
  const summary = `Paper equity ${money(first.value)} on ${dayLabel(parseIst(first.day))} to ${money(last.value)} on ${dayLabel(parseIst(last.day))}`;
  return (
    <svg className="bc-spark" viewBox="0 0 100 32" preserveAspectRatio="none" role="img" aria-label={summary}>
      <title>{summary}</title>
      <line className="base" x1="0" x2="100" y1={y(capital)} y2={y(capital)} vectorEffect="non-scaling-stroke" />
      <path d={`${line} L100,32 L0,32 Z`} className="area" />
      <path d={line} className="line" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

function BotCard({ id, data, record }: { id: BotId; data?: BotData; record?: BotRecord }) {
  const bot = BOTS[id];
  const acct = account(id, data);
  const year = record?.trailing["1y"];
  const status = data ? botStatus(data) : null;
  return (
    <article className={`card bc fam-${FAMILY[id]}`}>
      <div className="bc-in">
        <header className="bc-head">
          <span className="bc-mark" aria-hidden="true">{bot.mark}</span>
          <div className="bc-title">
            <h2><a href={`#/paperbot/${id}`}>{bot.name}</a></h2>
            <small>{bot.kind}</small>
          </div>
          {status ? <span title={status.detail}><StatusPill status={status} /></span> : null}
        </header>
        <Tags id={id} record={record} data={data} family />
        <p className="bc-summary">{bot.summary}</p>
        <div className="bc-hero">
          <div className="bc-hero-top">
            <div>
              <small>Paper account · {rupees(bot.capital)} virtual</small>
              <b className="num">{money(acct.equity)}</b>
            </div>
            <span className={`pb-chip ${pnlTone(acct.change)}`}>{percent(acct.returnPct)}</span>
          </div>
          <Sparkline data={data} capital={acct.capital} />
          <small className="bc-next">{nextStep(id, data)}</small>
        </div>
        <div className="bc-back">
          <small>{record?.available ? `Backtest ${monthLabel(record.backtest.start)} – ${monthLabel(record.backtest.end)}, after charges` : record ? "No backtest yet" : <Spinner />}</small>
          <dl>
            <div><dt>Win rate</dt><dd className="num">{record?.periods.win_rate != null ? `${record.periods.win_rate.toFixed(1)}%` : "—"}</dd></div>
            <div><dt>1-year return</dt><dd className={`num ${pnlTone(year)}`}>{signedPercent(year)}</dd></div>
            <div><dt>Max drawdown</dt><dd className="num">{record?.available ? `${Math.abs(record.max_drawdown.pct).toFixed(1)}%` : "—"}</dd></div>
          </dl>
        </div>
        <div className="bc-actions">
          <a className="btn primary" href={`#/paperbot/${id}`}>Open</a>
          <a className="btn" href={`#/paperbot/${id}/live`}>Live position</a>
        </div>
      </div>
    </article>
  );
}

// ---------------------------------------------------------------- detail: start / stop / exit

type RunMode = "paper" | "live";

/** What the panel says about each controllable bot: while running, and what Start does when flat. */
const RUN_NOTES: Partial<Record<BotId, { running: string; flat: string; stopped: string }>> = {
  "straddle-trend": {
    running: "Checks at 9:20, 10:00, 12:30 and 3:00 pm; the hard stop every few seconds. Stopping keeps the positions open.",
    flat: "Start it to open the next iron fly at the next decision time.",
    stopped: "Nothing watches the hard stop until it runs again.",
  },
  "gann-buying": {
    running: "Checks every 5-minute candle 9:20 am – 2:45 pm; the stop and target every few seconds; square-off at 3:15 pm.",
    flat: "Start it to watch today's 5-minute candles for a GANN level setup.",
    stopped: "Nothing watches the stop-loss, the target or the 3:15 pm square-off until it runs again.",
  },
};
RUN_NOTES["advisory-trader"] = {
  running: "Buys each new Advisory signal; checks every stock's stop and target every few seconds; square-off at 3:15 pm.",
  flat: "Start it before 9:30 am to trade today's Advisory signals. The Advisory auto-scan must be on.",
  stopped: "Nothing watches the stops, the targets or the 3:15 pm square-off until it runs again.",
};
RUN_NOTES["straddle-trend-live"] = RUN_NOTES["straddle-trend"];
RUN_NOTES["weekly-earning"] = {
  running: "Enters at 3:15 pm once a week; checks each structure's target every few seconds; time exit 3:15 pm the day before expiry. Stopping keeps the positions open.",
  flat: "Start it to check the three structures at 3:15 pm today (once a week).",
  stopped: "Nothing watches the targets or the time exit until it runs again.",
};
RUN_NOTES["weekly-earning-live"] = RUN_NOTES["weekly-earning"];

/** The bot's own notes, or generic ones from its profile: every bot is started and stopped the same way. */
function runNotes(id: BotId) {
  return RUN_NOTES[id] || {
    running: `${BOTS[id].cadence}. Stopping keeps the positions open.`,
    flat: `Start it to watch the market today (${BOTS[id].cadence.toLowerCase()}).`,
    stopped: "Nothing watches its exits until it runs again.",
  };
}

/** "legs" for derivatives bots, "stocks" for the stock bot, in start/stop messages. */
const positionWord = (id: BotId) => (BOTS[id].market === "stock" ? "stocks" : "legs");

/** What each live account's Start confirmation says: its first orders, its order tag, margin and risk. */
const LIVE_TEXT: Partial<Record<BotId, { entry: string; tag: string; margin: string; risk: string }>> = {
  "straddle-trend-live": {
    entry: "At the next decision time (9:20, 10:00, 12:30 or 3:00 pm) it sends REAL Zerodha orders: it buys a call and a put 1000 points away, then sells the ATM call and put of the first monthly expiry 30+ days away, 1 lot (65) each.",
    tag: "STRADDLETREND", margin: "Margin about ₹1 lakh for the iron fly, more with a futures hedge.",
    risk: "worst backtest drop ₹37,128; a gap open can pass the ₹40,000 hard stop",
  },
  "weekly-earning-live": {
    entry: "At 3:15 pm on the first weekday it runs this week it sends REAL Zerodha orders for up to three structures, 1 lot each: a credit spread, a broken-wing put butterfly and a double calendar (bought legs first).",
    tag: "WEEKLYEARN", margin: "Each structure opens only if Zerodha's margin for it fits your free margin; otherwise it is skipped for the week.",
    risk: "the backtest lost ₹70,749 over 2.5 years; one credit spread can lose about ₹30,000, and there is no stop-loss",
  },
};

/** Can a session started now still trade today? Weekdays until 3:30 pm (before 9:15 the bot waits for the open). */
function canStartToday(now = new Date()): boolean {
  const session = marketSession(now);
  return session.open || session.label === "Pre-open"
    || (session.label === "Market closed" && Number(now.toLocaleString("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", hourCycle: "h23" })) < 9);
}

/** Start, stop and exit the bot's session, as on the Strategies page: the same panel for every bot, paper or live.
 *  The Mode switch moves between the strategy's paper page and its live page; each page runs its own bot. */
function BotControl({ id, data, onChange }: { id: BotId; data?: BotData; onChange: () => void }) {
  const { confirm, toast, data: dashboard } = useStore();
  const [busy, setBusy] = useState<"" | "start" | "stop" | "exit" | "clear-halt">("");
  const [understood, setUnderstood] = useState(false);
  const process = data?.process;
  if (!process) return null;
  const mode: RunMode = process.mode;
  const live = mode === "live";
  const pair = MODE_PAIRS[id];
  const running = process.running;
  const halt = process.halt;
  const legs = data?.state?.legs.length || 0;
  const startable = canStartToday();
  const since = process.started ? timeLabel(parseIst(process.started)) : "";
  const nextRun = data?.schedule?.enabled && data.schedule.next_run ? data.schedule.next_run.replace(/:00$/, "") : "";
  const zerodha = dashboard?.brokers?.find(item => item.broker === "zerodha" && item.initialized);
  const confirmLive = live ? { confirm: "LIVE" } : {};

  const call = async <T,>(action: "start" | "stop" | "exit" | "clear-halt", body?: object) => {
    setBusy(action);
    try {
      return await postJson<T>(`/api/paper-bot/${id}/${action}`, body);
    } catch (failure) {
      toast((failure as Error).message);
      return null;
    } finally {
      setBusy("");
      onChange();
    }
  };

  const text = LIVE_TEXT[id];
  const start = async () => {
    if (live && !await confirm({
      title: "Start LIVE trading with real money?",
      message: legs ? `The bot takes over the ${legs} open legs and sends REAL Zerodha orders for every change and exit.` : text?.entry || "",
      lines: [
        `Account: ${zerodha?.name || "your Zerodha login"} · NFO · NRML · tag ${text?.tag || ""}`,
        "Limit at the touch, then market after 10 s. A failed order halts the bot.",
        text?.margin || "",
      ],
      confirmLabel: "Start live", danger: true,
    })) return;
    const result = await call<{ started: boolean }>("start", { mode, ...confirmLive });
    if (result) toast(`${BOTS[id].short} started${live ? ": REAL orders are on" : " in paper mode"}.`, "success");
    setUnderstood(false);
  };
  const clearHalt = async () => {
    if (!await confirm({
      title: "Clear the halt?",
      message: "Only after checking the NIFTY positions in Kite match the open legs listed on this page. Fix any difference in Kite first. The bot is not started.",
      confirmLabel: "Positions checked, clear", danger: true,
    })) return;
    const result = await call<{ cleared: boolean }>("clear-halt");
    if (result) toast("Halt cleared. Start the bot when ready.", "success");
  };
  const stop = async () => {
    if (!await confirm({
      title: `Stop ${BOTS[id].short}?`,
      message: legs
        ? `The bot stops watching the market. Its ${legs} open ${positionWord(id)} stay open. ${runNotes(id).stopped} Use Exit to close them.`
        : "The bot stops watching the market. Nothing is open.",
      confirmLabel: "Stop bot", danger: true,
    })) return;
    const result = await call<{ stopped: boolean; forced: boolean }>("stop");
    if (result) toast(result.stopped ? `Stopped${result.forced ? " (forced)" : ""}. Open positions were kept.` : "The bot was not running.", "success");
  };
  const exit = async () => {
    if (!await confirm({
      title: live ? `Close all ${legs} legs with REAL orders?` : `Exit ${BOTS[id].short}?`,
      message: live
        ? `Stops the bot, then sends REAL Zerodha orders to close every open leg now (sold legs bought back first). It opens a new position only when it is started again.`
        : `Stops the bot, then closes all ${legs} open legs at live prices (paper fills, charges included). It opens a new position only when it is started again.`,
      confirmLabel: live ? "Stop and close with real orders" : "Stop and close all", danger: true,
    })) return;
    const result = await call<{ ok: boolean; closed: number; pnl: number }>("exit", confirmLive);
    if (result) toast(`Closed ${result.closed} legs · booked ${signedMoney(result.pnl)}. The bot is stopped.`, "success");
  };

  const summary = halt ? <>HALTED{halt.time ? ` since ${timeLabel(parseIst(halt.time))}` : ""}</>
    : running ? <>Running {live ? "LIVE with real orders" : "in paper mode"}{since ? ` since ${since}` : ""}</>
    : legs ? <>Stopped with {legs} {positionWord(id)} open</> : <>Stopped · nothing open</>;
  const notes = runNotes(id);
  const autoStart = live ? " Live has no auto-start: start it every trading day."
    : nextRun ? ` Auto-start: ${nextRun}.` : " No auto-start: start it every trading day, or create the 9:00 auto-start under Technical details.";
  const detail = halt ? halt.reason
    : running ? notes.running
    : legs ? `${notes.stopped}${autoStart}`
    : `${startable ? notes.flat : "Market closed for today."}${autoStart}`;
  const blocked = running ? "Already running" : halt ? "Halted: clear the halt first" : !startable ? "The market is closed for today"
    : live && !zerodha ? "Log in to Zerodha first" : live && !understood ? "Tick the box above first" : "";

  return (
    <div className={`card strategy bot-control${running ? " running" : ""}${live ? " live" : ""}`} role="group" aria-label={`Run ${BOTS[id].short}`}>
      <div className="head">
        <div className="title">
          <span className="glyph" aria-hidden="true">{BOTS[id].mark}</span>
          <div><h3>Run this bot</h3><small>{BOTS[id].market === "stock" ? "NSE stocks · delivery" : `${BOTS[id].market} · NFO options and futures`}{live ? " · REAL orders" : " · virtual money"}</small></div>
        </div>
        <span className={`badge ${halt ? "bad" : running ? "good" : ""}`}>{running ? <span className="dot good pulse" /> : null}{halt ? "halted" : running ? "running" : "stopped"}</span>
      </div>
      <div className="facts">
        <div>
          <span>Mode</span>
          <span title={pair ? undefined : "No live (real-order) version of this bot yet"}>
            <Segmented label="Trading mode" value={mode} disabled={busy !== ""} className="bot-mode"
              onChange={next => { if (pair && next !== mode) location.hash = `#/paperbot/${pair[next]}`; }}
              options={[{ value: "paper", label: "Paper" }, { value: "live", label: "Live", disabled: !pair }]} />
          </span>
        </div>
        <div><span>{live ? "Orders on" : "Prices from"}</span><strong>{live ? <ModeBadge live>Zerodha{zerodha ? ` · ${zerodha.name}` : ""}</ModeBadge> : "Zerodha"}</strong></div>
        <div><span>Open legs</span><strong className="num">{legs}</strong></div>
      </div>
      {halt ? (
        <Alert>
          <b>Halted after an order problem.</b> {halt.reason}. Compare the NIFTY positions in Kite with the open legs below and fix any
          difference in Kite. Then clear the halt.
          <div style={{ marginTop: 8 }}>
            <button type="button" className="btn sm danger-ghost" disabled={busy !== ""} onClick={clearHalt}>
              {busy === "clear-halt" ? <Spinner /> : null}Positions checked: clear the halt
            </button>
          </div>
        </Alert>
      ) : null}
      {live && !running && !halt ? (
        <label className="bot-ack">
          <input type="checkbox" checked={understood} onChange={event => setUnderstood(event.target.checked)} />
          <span>I understand this sends <b>real orders</b> on my Zerodha account and can lose real money
            ({text?.risk}).</span>
        </label>
      ) : null}
      <div className={`summary${halt ? " error" : ""}`}><strong>{summary}</strong><span>{detail}</span></div>
      <div className="actions">
        <button type="button" className={`btn grow ${live ? "danger" : "primary"}`} onClick={start}
          disabled={Boolean(blocked) || busy !== "" || !process.supported} title={blocked || undefined}>
          {busy === "start" ? <Spinner /> : <IconPlay size={16} />}Start {live ? "live" : "paper"}
        </button>
        <button type="button" className="btn danger-ghost" disabled={!legs || busy !== ""} onClick={exit}>
          {busy === "exit" ? <Spinner /> : <IconExit size={16} />}Exit
        </button>
        <button type="button" className="btn danger-ghost" disabled={!running || busy !== ""} onClick={stop}>
          {busy === "stop" ? <Spinner /> : <IconStop size={16} />}Stop
        </button>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- detail: profile header

function Metric({ label, value, sub, tone }: { label: string; value: ReactNode; sub?: ReactNode; tone?: "good" | "bad" }) {
  return (
    <div className={`bd-metric${tone ? ` ${tone}` : ""}`}>
      <small>{label}</small>
      <b className="num">{value}</b>
      {sub ? <span>{sub}</span> : null}
    </div>
  );
}

function Profile({ id, data, record, onChange }: { id: BotId; data?: BotData; record?: BotRecord; onChange: () => void }) {
  const bot = BOTS[id];
  const periods = record?.periods;
  const ratio = periods?.avg_win && periods.avg_loss ? periods.avg_win / Math.abs(periods.avg_loss) : null;
  return (
    <section className={`card bd-head fam-${FAMILY[id]}`} aria-label={`${bot.name} profile`}>
      <div className="bd-top">
        <span className="bc-mark lg" aria-hidden="true">{bot.mark}</span>
        <div className="bd-title">
          <h1>{bot.name}</h1>
          <p>{bot.kind} · {isLiveBot(id) ? <ModeBadge live>REAL orders on Zerodha</ModeBadge> : `virtual money on live ${bot.market} prices`}</p>
        </div>
        <div className="bc-capital"><small>{isLiveBot(id) ? "Capital for returns" : "Paper capital"}</small><b className="num">{rupees(bot.capital)}</b></div>
      </div>
      <Tags id={id} record={record} data={data} />
      <p className="bd-desc">{bot.description}</p>
      <BotControl id={id} data={data} onChange={onChange} />
      {isLiveBot(id) ? null : <DeployDock id={id} record={record} />}
      {record?.available ? (
        <>
          <div className="bd-metrics">
            <Metric label="Win rate" value={periods?.win_rate != null ? `${periods.win_rate.toFixed(1)}%` : "—"} sub={`${periods?.wins} of ${periods?.count} ${periods?.name}s in profit`} />
            <Metric label="Profit factor" value={periods?.profit_factor?.toFixed(2) ?? "—"} sub="Total gains ÷ total losses" />
            <Metric label="Average win ÷ average loss" value={ratio ? `${ratio.toFixed(2)}×` : "—"} sub={`${rupees(periods?.avg_win)} vs ${rupees(periods?.avg_loss)}`} />
            <Metric label="Max drawdown" tone="bad" value={signedPercent(record.max_drawdown.pct)} sub={`${signedRupees(record.max_drawdown.pnl)} from the peak`} />
          </div>
          <div className="bd-returns">
            {([["6 months", record.trailing["6m"]], ["1 year", record.trailing["1y"]], ["2 years", record.trailing["2y"]]] as const).map(([label, value]) => (
              <div key={label}><small>{label}</small><b className={`num ${pnlTone(value)}`}>{value == null ? "—" : signedPercent(value)}</b></div>
            ))}
            <div className="bd-since"><small>Paper trading</small><b>{record.paper.start ? `since ${monthLabel(record.paper.start)}` : record.paper_start ? `from ${monthLabel(record.paper_start)}` : "not started"}</b></div>
          </div>
        </>
      ) : null}
      <p className="bd-disclaimer">
        <b>About these numbers.</b> Figures before paper trading come from {bot.backtestNote}.
        {isLiveBot(id)
          ? "This account places REAL orders; its P&L uses the actual fill prices with estimated charges (your contract note is exact). "
          : "Paper trading uses live prices and virtual money; no real orders are placed. "}
        Past results do not predict future returns.
      </p>
    </section>
  );
}

// ---------------------------------------------------------------- detail: strategy tab

function Record({ record }: { record: BotRecord }) {
  const periods = record.periods;
  const paperOn = record.paper.days > 0;
  return (
    <section className="card bd-section" aria-label="Track record">
      <h2 className="bd-h">The record, in full</h2>
      <div className="bd-figures">
        <div className="bd-figure"><b className="num">{signedPercent(record.total.pct)}</b><span>return on capital, after charges</span></div>
        <div className="bd-figure"><b className="num">{signedRupees(record.total.pnl)}</b><span>profit and loss in rupees</span></div>
        <div className="bd-figure"><b className="num">{periods.win_rate != null ? `${periods.win_rate.toFixed(1)}%` : "—"}</b><span>win rate, {periods.count} {periods.name}s</span></div>
        <div className="bd-figure warn"><b className="num">{Math.abs(record.max_drawdown.pct).toFixed(1)}%</b><span>max drawdown</span></div>
      </div>
      <div className="bd-record">
        <div>
          <p className="bd-caption">Cumulative return on {rupees(record.capital)}</p>
          <RecordChart points={record.curve} capital={record.capital} paperStart={record.paper_start} />
        </div>
        <aside className="bd-side">
          <div className="bd-phase backtest">
            <small>Backtest</small>
            <b className={`num ${pnlTone(record.backtest.pnl)}`}>{signedPercent(record.backtest.pct)}</b>
            <span>{monthLabel(record.backtest.start)} to {monthLabel(record.backtest.end)}</span>
            <span>{signedRupees(record.backtest.pnl)} on {rupees(record.capital)}{record.backtest.costs ? ` · ${rupees(record.backtest.costs)} charges` : ""}</span>
          </div>
          <div className="bd-phase paper">
            <small>Paper trading</small>
            {paperOn ? (
              <>
                <b className={`num ${pnlTone(record.paper.pnl)}`}>{signedPercent(record.paper.pct)}</b>
                <span>{monthLabel(record.paper.start)} to {monthLabel(record.paper.end)} · {record.paper.days} days</span>
                <span>{signedRupees(record.paper.pnl)} on {rupees(record.capital)}</span>
              </>
            ) : (
              <>
                <b className="num muted">—</b>
                <span>{record.paper_start ? `Started ${monthLabel(record.paper_start)}. ` : ""}The first closing value is recorded at 3:30 pm on a trading day.</span>
              </>
            )}
          </div>
        </aside>
      </div>
    </section>
  );
}

function Months({ record }: { record: BotRecord }) {
  const stats = record.month_stats;
  return (
    <section className="card bd-section" aria-label="Month by month">
      <h2 className="bd-h">Month by month</h2>
      <p className="bd-lede">Return on {rupees(record.capital)} each calendar month. Months with paper trading have an underline.</p>
      <MonthGrid months={record.months} capital={record.capital} />
      <div className="bd-figures small">
        <div className="bd-figure"><b className="num">{stats.positive} of {stats.count}</b><span>months ended in profit</span></div>
        <div className="bd-figure"><b className="num positive">{signedPercent(stats.best?.pct)}</b><span>best month{stats.best ? `, ${monthLabel(stats.best.month)}` : ""}</span></div>
        <div className="bd-figure warn"><b className="num">{signedPercent(stats.worst?.pct)}</b><span>worst month{stats.worst ? `, ${monthLabel(stats.worst.month)}` : ""}</span></div>
        <div className="bd-figure warn"><b className="num">{signedRupees(record.periods.worst)}</b><span>worst single {record.periods.name}</span></div>
      </div>
    </section>
  );
}

/** Illustrative market shapes (not price data) for "works well in" / "struggles in". */
const SHAPES: Record<BotId, { good: number[]; bad: number[] }> = {
  trishul: { good: [20, 26, 24, 33, 31, 40, 38, 47, 45, 55, 53, 62, 70], bad: [30, 36, 34, 48, 56, 60, 46, 40, 30, 34, 26, 30, 22] },
  "future-rollover": { good: [42, 50, 44, 52, 46, 51, 43, 50, 45, 52, 47, 50, 46], bad: [40, 42, 40, 44, 43, 50, 58, 66, 72, 80, 84, 90, 94] },
  "alpha-green": { good: [18, 22, 27, 25, 32, 38, 36, 44, 50, 48, 57, 63, 72], bad: [44, 50, 42, 52, 40, 49, 38, 50, 41, 47, 30, 42, 36] },
  "nifty-intraday": { good: [30, 31, 30, 33, 38, 44, 49, 55, 60, 64, 68, 72, 75], bad: [40, 52, 44, 58, 42, 60, 38, 56, 40, 62, 36, 54, 42] },
  "blaze-butterfly": { good: [55, 53, 54, 51, 52, 49, 50, 47, 48, 46, 47, 45, 46], bad: [50, 52, 49, 56, 62, 70, 78, 84, 88, 80, 72, 64, 22] },
  "delta-calendar": { good: [50, 53, 49, 52, 47, 50, 46, 51, 48, 52, 49, 50, 48], bad: [52, 50, 54, 48, 40, 34, 28, 30, 24, 20, 16, 18, 12] },
  om: { good: [22, 26, 25, 31, 34, 33, 40, 44, 43, 50, 55, 54, 62], bad: [60, 52, 45, 38, 30, 26, 34, 48, 62, 70, 58, 46, 52] },
  "straddle-trend": { good: [50, 52, 49, 51, 48, 50, 47, 49, 46, 48, 45, 47, 44], bad: [50, 46, 52, 40, 54, 36, 30, 46, 28, 44, 22, 40, 30] },
  "straddle-trend-live": { good: [50, 52, 49, 51, 48, 50, 47, 49, 46, 48, 45, 47, 44], bad: [50, 46, 52, 40, 54, 36, 30, 46, 28, 44, 22, 40, 30] },
  "weekly-earning": { good: [50, 49, 51, 50, 48, 50, 49, 51, 50, 49, 50, 48, 50], bad: [50, 48, 44, 38, 30, 22, 16, 20, 26, 22, 18, 14, 12] },
  "weekly-earning-live": { good: [50, 49, 51, 50, 48, 50, 49, 51, 50, 49, 50, 48, 50], bad: [50, 48, 44, 38, 30, 22, 16, 20, 26, 22, 18, 14, 12] },
  "advisory-trader": { good: [40, 38, 41, 45, 44, 50, 55, 54, 60, 66, 65, 72, 78], bad: [46, 52, 45, 53, 44, 51, 43, 52, 45, 50, 42, 49, 44] },
  "gann-buying": { good: [34, 30, 28, 33, 32, 38, 44, 50, 56, 61, 66, 70, 74], bad: [44, 40, 47, 42, 48, 41, 47, 42, 49, 43, 48, 42, 46] },
};

function Shape({ values, tone }: { values: number[]; tone: "fit" | "misfit" }) {
  const path = values.map((value, index) => `${index ? "L" : "M"}${(index / (values.length - 1)) * 300},${100 - value}`).join(" ");
  const lastX = 300, lastY = 100 - values[values.length - 1];
  return (
    <svg className={`bd-shape ${tone}`} viewBox="-6 0 312 100" aria-hidden="true" preserveAspectRatio="none">
      {[25, 50, 75].map(line => <line key={line} x1="0" x2="300" y1={line} y2={line} />)}
      <path d={path} />
      <circle cx={lastX} cy={lastY} r="4" />
    </svg>
  );
}

function Fit({ id }: { id: BotId }) {
  const bot = BOTS[id];
  return (
    <section className="bd-fit" aria-label="When it works and when it does not">
      <div className="bd-fit-head">
        <h2 className="bd-h">Where it earns, and where it hurts</h2>
        <p className="bd-lede">The market conditions this bot is designed for, and the ones that cost it.</p>
      </div>
      <div className="bd-fit-grid">
        {([["fit", "Built for", bot.builtFor, SHAPES[id].good], ["misfit", "Expected to struggle in", bot.struggles, SHAPES[id].bad]] as const).map(([tone, eyebrow, block, shape]) => (
          <div key={tone} className={`bd-fit-panel ${tone}`}>
            <small>{eyebrow}</small>
            <h3>{block.title}</h3>
            <Shape values={[...shape]} tone={tone} />
            <ul>{block.points.map(point => <li key={point}>{point}</li>)}</ul>
          </div>
        ))}
      </div>
      <p className="bd-foot">The lines are illustrations, not price data, and do not show entries or exits.</p>
    </section>
  );
}

function Risks({ id, record }: { id: BotId; record: BotRecord }) {
  const bot = BOTS[id];
  const capital = record.capital;
  const bars = [
    { label: "Max drawdown", value: Math.abs(record.max_drawdown.pnl), strong: true },
    { label: "Worst month", value: Math.abs(Math.min(record.month_stats.worst?.pnl ?? 0, 0)), strong: true },
    { label: `Worst ${record.periods.name}`, value: Math.abs(Math.min(record.periods.worst ?? 0, 0)), strong: false },
  ];
  const fall = Math.abs(record.max_drawdown.pnl);
  return (
    <section className="card bd-section bd-risk" aria-label="What could go wrong">
      <h2 className="bd-h">What could go wrong</h2>
      <p className="bd-lede">Know these numbers before trusting the bot with money. A stretch like this is part of running it.</p>
      <div className="bd-risk-grid">
        <div>
          {bars.map(bar => (
            <div key={bar.label} className="bd-bar">
              <div className="bd-bar-label"><span>{bar.label}</span><span><b className="num">{rupees(bar.value)}</b> {(bar.value / capital * 100).toFixed(1)}%</span></div>
              <div className="bd-bar-track"><span className={bar.strong ? "strong" : ""} style={{ width: `${Math.min(bar.value / capital * 100, 100)}%` }} /></div>
            </div>
          ))}
          <p className="bd-foot">Bars show each figure against the {rupees(capital)} paper capital.</p>
          {fall ? <p className="bd-warning">If a fall of {rupees(fall)} on {rupees(capital)} would make you stop halfway, this bot is not the right one to run with real money.</p> : null}
        </div>
        <ul className="bd-risk-list">{bot.risks.map(risk => <li key={risk}>{risk}</li>)}</ul>
      </div>
    </section>
  );
}

// ---------------------------------------------------------------- page

export function PaperBotPage() {
  const { id: selected, tab } = useBotRoute();
  const [all, setAll] = useState<Partial<Record<BotId, BotData>>>({});
  const [records, setRecords] = useState<Partial<Record<BotId, BotRecord>>>({});
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [refreshes, setRefreshes] = useState(0);

  const load = useCallback(async () => {
    setLoading(true);
    setRefreshes(count => count + 1);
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
    const timer = setInterval(() => void load(), selected && tab === "live" ? LIVE_POLL_MS : POLL_MS);
    return () => clearInterval(timer);
  }, [load, selected, tab]);

  useEffect(() => {          // the record changes once a day at most: load it once per visit
    let cancelled = false;
    void Promise.all(IDS.map(id => api<BotRecord>(`/api/paper-bot/${id}/record`).catch(() => null))).then(results => {
      if (!cancelled) setRecords(Object.fromEntries(IDS.map((id, index) => [id, results[index] ?? undefined])));
    });
    return () => { cancelled = true; };
  }, []);

  const [filter, setFilter] = useState<"all" | Family | "attention">("all");
  const attention = (id: BotId) => { const s = rowStatus(all[id]); return s?.tone === "bad" || s?.tone === "warn"; };
  const inFilter = (id: BotId, value: typeof filter) => value === "all" || (value === "attention" ? attention(id) : FAMILY[id] === value);
  const paperIds = IDS.filter(id => !isLiveBot(id));
  const liveIds = IDS.filter(id => isLiveBot(id));
  const filters = ([["all", "All"], ...(Object.keys(FAMILIES) as Family[]).map(key => [key, FAMILIES[key].filter]), ["attention", "Needs attention"]] as [typeof filter, string][])
    .map(([value, label]) => [value, label, paperIds.filter(id => inFilter(id, value)).length] as const)
    .filter(([value, , count]) => count > 0 || value === "attention");
  const shown = paperIds.filter(id => inFilter(id, filter));
  const [view, setView] = useState<"rows" | "cards">(() => (localStorage.getItem("pb-view") === "cards" ? "cards" : "rows"));
  const changeView = (next: "rows" | "cards") => { setView(next); localStorage.setItem("pb-view", next); };

  const totals = paperIds.reduce((sum, id) => {   // virtual money only: no live account
    const value = account(id, all[id]);
    return { capital: sum.capital + value.capital, change: sum.change + value.change, today: sum.today + (todayPnl(id, all[id]) || 0) };
  }, { capital: 0, change: 0, today: 0 });

  if (selected) {
    const data = all[selected];
    const record = records[selected];
    return (
      <>
        <a className="bd-back" href="#/paperbot"><IconChevronLeft size={16} />All paper bots</a>
        {error ? <Alert>{error}</Alert> : null}
        <Profile id={selected} data={data} record={record} onChange={() => void load()} />
        <nav className="bd-tabs" role="tablist" aria-label="Bot sections">
          <a role="tab" aria-selected={tab === "strategy"} href={`#/paperbot/${selected}`}>Strategy &amp; record</a>
          <a role="tab" aria-selected={tab === "live"} href={`#/paperbot/${selected}/live`}>
            {isLiveBot(selected) ? "Live account" : "Paper account"} {data ? <StatusPill status={botStatus(data)} /> : null}
          </a>
        </nav>
        {tab === "strategy" ? (
          !record ? (
            <section className="card"><div className="empty"><Spinner /><span>Loading the record…</span></div></section>
          ) : !record.available ? (
            <section className="card"><div className="empty"><strong>No backtest yet</strong><span>Run this bot's backtest to see its record.</span></div></section>
          ) : (
            <div className="pb-detail">
              <Record record={record} />
              <Months record={record} />
              <Fit id={selected} />
              <Risks id={selected} record={record} />
              {data ? <Rules id={selected} data={data} /> : null}
            </div>
          )
        ) : !data ? (
          <section className="card"><div className="empty"><Spinner /><span>Loading…</span></div></section>
        ) : (
          <div className="pb-detail">
            <div className="pb-detail-title"><span className="muted">{botStatus(data).detail}</span></div>
            <div className="pb-grid">
              <RightNow id={selected} data={data} />
              <Performance id={selected} data={data} />
            </div>
            {isAlphaBot(selected) ? <StockPositions id={selected} data={data} />
              : selected === "trishul" ? <><FnoPositions data={data} /><StopRecord data={data} /></>
              : selected === "future-rollover" ? <><RolloverPositions data={data} /><RolloverRecord data={data} /></>
              : <Positions legs={data.state?.legs || []} live={data.live} title={BOTS[selected].short} />}
            <LiveLog data={data} />
            <Activity data={data} />
          </div>
        )}
      </>
    );
  }

  return (
    <>
      <div className="page-head cr-head">
        <div>
          <p className="eyebrow">Control room · virtual money</p>
          <h1>Paper bots <span className="muted">({paperIds.length})</span></h1>
          <p>NIFTY and stock strategies that trade on their own with live prices. Paper bots place no real orders; live accounts are listed apart.</p>
        </div>
        <div className="cr-totals">
          <div>
            <small>Today</small>
            <b className={`num ${pnlTone(totals.today)}`}>{signedRupees(totals.today)}</b>
          </div>
          <div>
            <small>All paper bots</small>
            <b className={`num ${pnlTone(totals.change)}`}>{signedRupees(totals.change)}</b>
            <small>on {rupees(totals.capital)} · {percent(totals.capital ? totals.change / totals.capital * 100 : 0)}</small>
          </div>
          <button type="button" className="btn ghost sm" onClick={() => void load()} disabled={loading} aria-label="Refresh">
            {loading ? <Spinner /> : <IconRefresh size={15} />}
          </button>
        </div>
      </div>

      {error ? <Alert>{error}</Alert> : null}

      <Readiness all={all} onAttention={() => { changeView("rows"); setFilter("attention"); }} />

      <GapRisk refresh={refreshes} />

      <section className="card cr-section" aria-label="Paper bots">
        <div className="cr-section-head">
          <div><h2>Paper bots</h2><small>Virtual money · click a bot for its record, rules and positions</small></div>
          <div className="cr-tools">
            <Segmented label="Show bots" value={filter} onChange={setFilter} options={filters.map(([value, label, count]) => ({
              value, label: <>{label} <span className="bc-count">{count}</span></>,
            }))} />
            <Segmented label="View" value={view} onChange={changeView} options={[{ value: "rows", label: "Rows" }, { value: "cards", label: "Cards" }]} />
          </div>
        </div>
        {!shown.length ? <div className="empty"><span>No bot needs attention right now.</span></div>
          : view === "rows" ? <BotTable ids={shown} all={all} onChange={() => void load()} />
          : <div className="bc-grid cr-cards">{shown.map(id => <BotCard key={id} id={id} data={all[id]} record={records[id]} />)}</div>}
      </section>

      {liveIds.length ? (
        <section className="card cr-section live" aria-label="Live accounts">
          <div className="cr-section-head">
            <div><h2><ModeBadge live>REAL money</ModeBadge> Live accounts</h2><small>Real Zerodha orders · started by hand from each page, never automatically</small></div>
          </div>
          <BotTable ids={liveIds} all={all} onChange={() => void load()} live />
        </section>
      ) : null}

      <AllStockPositions all={all} />
    </>
  );
}
