import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { EquityChart, type EquityPoint } from "../components/EquityChart";
import { IconChevronLeft, IconLink, IconRefresh } from "../components/icons";
import { MonthGrid } from "../components/MonthGrid";
import { RecordChart } from "../components/RecordChart";
import { Alert, Spinner } from "../components/ui";
import { api } from "../lib/api";
import { marketNumber, marketSession, money, pnlTone, signedMoney } from "../lib/format";
import {
  BOTS, MANUAL_BOTS, ago, botStatus, isAlphaBot, dayLabel, isStockRow, legPnl, lots, monthLabel, nextMonday, nextRollover, nextSession, parseIst, prettySymbol, riskLevel,
  rupees, signedPercent, signedRupees, timeLabel, tradeEvents,
  type BotData, type BotId, type BotRecord, type Leg, type Status,
} from "../lib/paperbot";
import { useStore } from "../state/store";

// Paper bots: NIFTY and stock swing strategies trading virtual money on live prices.
// Read-only: the bots run on their own (Windows scheduled tasks, 9:00 on weekdays).

const POLL_MS = 15000;
const LIVE_POLL_MS = 5000;     // the Paper account tab: near real time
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
  if (id === "om") {
    return state?.legs.length ? `Holding a ${state.side === "BULL" ? "bull put" : "bear call"} spread · target ${marketNumber(state.target)} / stop ${marketNumber(state.stop)} on its value`
      : `Next trend check ${dayLabel(nextMonday(), true)} 3:15 pm`;
  }
  if (id === "blaze-butterfly") {
    return state?.legs.length ? `Holding the ${dayLabel(parseIst(state.expiry || ""))} butterfly · exits at ±1% (${signedMoney(state.target || 0)}) or 3:16 pm the day before expiry`
      : `Next butterfly ${dayLabel(nextMonday(), true)} 3:16 pm`;
  }
  if (id === "alpha-green-1m") return `Checks every minute while running · ${state?.legs.length || 0}/${state?.slots || 10} stocks held`;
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

function Readiness({ all }: { all: Partial<Record<BotId, BotData>> }) {
  const { data, brokerId, openDialog } = useStore();
  const broker = data?.brokers?.find(item => item.id === brokerId) || data?.brokers?.find(item => item.broker === "zerodha");
  const session = marketSession();
  const auto = IDS.filter(id => !MANUAL_BOTS.includes(id));    // bots started by hand have no task
  const scheduled = auto.filter(id => all[id]?.schedule?.enabled).length;
  const supported = auto.some(id => all[id]?.schedule?.supported);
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
          <strong>{!supported ? "Auto-start: Windows only" : `Auto-start ${scheduled}/${auto.length} bots`}</strong>
          <small>Each bot starts itself at 9:00 on weekdays. Keep this PC switched on.</small>
        </div>
      </div>
    </section>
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
      : id === "alpha-green-1m" ? <>No stocks held yet. While it runs, it checks <b>every minute</b>.</>
      : <>No stocks held yet. The next check is <b>{dayLabel(nextDecision(state?.last_decision), true)}</b> at 3:20 pm.</>;
    body = signals ? (
      <>
        Last check {timeLabel(parseIst(signals.time))}: {signals.checked} stocks.
        {" "}{signals.sold.length ? `Sold ${signals.sold.join(", ")}. ` : "Nothing to sell. "}
        {signals.bought.length ? `Bought ${signals.bought.join(", ")}. ` : "Nothing new to buy. "}
        {signals.waiting.length ? `${signals.waiting.length} more qualified but no slot was free: ${signals.waiting.slice(0, 8).map(item => item.symbol).join(", ")}${signals.waiting.length > 8 ? "…" : ""}.` : ""}
      </>
    ) : <>{id === "alpha-green-1m" ? "Every minute" : "At 3:20 pm"} it checks the Cash scanner stocks: it sells closes more than 1% below the 50 EMA, then buys ALPHA green stocks with RSI above 60.</>;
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

function Positions({ legs }: { legs: Leg[] }) {
  const groups: [string, Leg[]][] = [
    ["Stocks", legs.filter(leg => leg.kind === "EQ")],
    ["Futures", legs.filter(leg => leg.kind === "FUT")],
    ["Options", legs.filter(leg => leg.kind !== "FUT" && leg.kind !== "EQ")],
  ];
  const stocks = legs.length > 0 && legs.every(leg => leg.kind === "EQ");
  return (
    <section className="card" aria-label="Open positions">
      <div className="card-head"><div><h2>Open positions</h2><p>{legs.length ? `${legs.length} ${stocks ? "stocks" : "legs"} · live prices every minute` : "Nothing open"}</p></div></div>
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
                      <td>
                        {leg.kind === "EQ" ? (
                          <><span className="pb-leg">{leg.symbol}</span><small className="muted"> since {dayLabel(parseIst(leg.opened))}{leg.exit_level ? ` · exit below ${marketNumber(leg.exit_level)}` : ""}</small></>
                        ) : (
                          <><span className="pb-leg">{prettySymbol(leg.symbol)}</span><small className="muted"> {leg.symbol}</small></>
                        )}
                      </td>
                      <td><span className={`badge ${leg.side > 0 ? "buy" : "sell"}`}>{leg.side > 0 ? "Bought" : "Sold"}</span></td>
                      <td className="numeric">{leg.kind === "EQ" ? `${leg.qty} shares` : lots(leg.qty)}</td>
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
        <small className="muted">{legs.length ? `${legs.length} of ${data.state?.slots || 10} slots · live prices every minute` : "Nothing open"}</small>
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
        <small className="muted">{held ? `${held} stocks · live prices every minute` : "Nothing open"}</small>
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
          <small>Order type: <span className="badge accent">Market</span><span>Product: Delivery (CNC)</span><span>Paper trading</span><span>{legs.length}/{state?.slots || 10} slots</span></small>
        </div>
        <div className="ap-sum"><small>Capital invested</small><b className="num">{money(invested)}</b></div>
        <div className="ap-sum"><small>Today's P&amp;L</small><b className={`num ${pnlTone(todayTotal)}`}>{signedMoney(todayTotal)}</b></div>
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
      ) : <div className="empty ap-empty"><span>No stock held. {id === "alpha-green-1m" ? "Every minute while it runs" : "At 3:20 pm"} it buys Cash scanner stocks that turn ALPHA green with RSI above 60.</span></div>}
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

function Rules({ id, data }: { id: BotId; data: BotData }) {
  const bot = BOTS[id];
  const schedule = data.schedule;
  return (
    <section className="card" aria-label="How this bot trades">
      <div className="card-head"><div><h2>How this bot trades</h2><p>Virtual money, live {bot.market} prices. Fills at the real bid/ask, charges included.</p></div></div>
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

function Tags({ id, record, data }: { id: BotId; record?: BotRecord; data?: BotData }) {
  const bot = BOTS[id];
  const risk = riskLevel(record?.max_drawdown.pct);
  const status = data ? botStatus(data) : null;
  return (
    <div className="bc-tags">
      {bot.instruments.map(name => <span key={name} className="bc-tag outline">{name}</span>)}
      <span className="bc-tag">{bot.direction}</span>
      <span className="bc-tag">{bot.cadence}</span>
      {risk ? <span className={`bc-tag ${risk.tone}`} title="From the deepest fall in the record, as a share of capital">{risk.label}</span> : null}
      {status ? <StatusPill status={status} /> : null}
    </div>
  );
}

function BotCard({ id, data, record }: { id: BotId; data?: BotData; record?: BotRecord }) {
  const bot = BOTS[id];
  const acct = account(id, data);
  const year = record?.trailing["1y"];
  return (
    <article className="card bc">
      <div className="bc-in">
      <header className="bc-head">
        <span className="bc-mark" aria-hidden="true">{bot.mark}</span>
        <div className="bc-title"><h2>{bot.name}</h2><small>{bot.kind}</small></div>
        <div className="bc-capital"><small>Paper capital</small><b className="num">{rupees(bot.capital)}</b></div>
      </header>
      <Tags id={id} record={record} data={data} />
      <p className="bc-summary">{bot.summary}</p>
      <dl className="bc-stats">
        <div><dt>Win rate</dt><dd className="num">{record?.periods.win_rate != null ? `${record.periods.win_rate.toFixed(1)}%` : "—"}</dd></div>
        <div><dt>1-year return</dt><dd className={`num ${pnlTone(year)}`}>{signedPercent(year)}</dd></div>
        <div><dt>Max drawdown</dt><dd className="num">{record ? `${Math.abs(record.max_drawdown.pct).toFixed(1)}%` : "—"}</dd></div>
      </dl>
      <p className="bc-source">{record?.available ? `Backtest ${monthLabel(record.backtest.start)} – ${monthLabel(record.backtest.end)}, after charges` : record ? "No backtest yet" : <Spinner />}</p>
      <div className="bc-account">
        <span>Paper account</span>
        <b className="num">{money(acct.equity)}</b>
        <span className={`pb-chip ${pnlTone(acct.change)}`}>{percent(acct.returnPct)}</span>
        <small>{nextStep(id, data)}</small>
      </div>
      <div className="bc-actions">
        <a className="btn primary" href={`#/paperbot/${id}`}>View details</a>
        <a className="btn" href={`#/paperbot/${id}/live`}>Live position</a>
      </div>
      </div>
    </article>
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

function Profile({ id, data, record }: { id: BotId; data?: BotData; record?: BotRecord }) {
  const bot = BOTS[id];
  const periods = record?.periods;
  const ratio = periods?.avg_win && periods.avg_loss ? periods.avg_win / Math.abs(periods.avg_loss) : null;
  return (
    <section className="card bd-head" aria-label={`${bot.name} profile`}>
      <div className="bd-top">
        <span className="bc-mark lg" aria-hidden="true">{bot.mark}</span>
        <div className="bd-title">
          <h1>{bot.name}</h1>
          <p>{bot.kind} · virtual money on live {bot.market} prices</p>
        </div>
        <div className="bc-capital"><small>Paper capital</small><b className="num">{rupees(bot.capital)}</b></div>
      </div>
      <Tags id={id} record={record} data={data} />
      <p className="bd-desc">{bot.description}</p>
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
        Paper trading uses live prices and virtual money; no real orders are placed. Past results do not predict future returns.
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
  "alpha-green-1m": { good: [18, 22, 27, 25, 32, 38, 36, 44, 50, 48, 57, 63, 72], bad: [44, 50, 42, 52, 40, 49, 38, 50, 41, 47, 30, 42, 36] },
  "nifty-intraday": { good: [30, 31, 30, 33, 38, 44, 49, 55, 60, 64, 68, 72, 75], bad: [40, 52, 44, 58, 42, 60, 38, 56, 40, 62, 36, 54, 42] },
  "blaze-butterfly": { good: [55, 53, 54, 51, 52, 49, 50, 47, 48, 46, 47, 45, 46], bad: [50, 52, 49, 56, 62, 70, 78, 84, 88, 80, 72, 64, 22] },
  om: { good: [22, 26, 25, 31, 34, 33, 40, 44, 43, 50, 55, 54, 62], bad: [60, 52, 45, 38, 30, 26, 34, 48, 62, 70, 58, 46, 52] },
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

  const totals = IDS.filter(id => id !== "alpha-green-1m").reduce((sum, id) => {   // the test account is not real capital
    const value = account(id, all[id]);
    return { capital: sum.capital + value.capital, change: sum.change + value.change };
  }, { capital: 0, change: 0 });

  if (selected) {
    const data = all[selected];
    const record = records[selected];
    return (
      <>
        <a className="bd-back" href="#/paperbot"><IconChevronLeft size={16} />All paper bots</a>
        {error ? <Alert>{error}</Alert> : null}
        <Profile id={selected} data={data} record={record} />
        <nav className="bd-tabs" role="tablist" aria-label="Bot sections">
          <a role="tab" aria-selected={tab === "strategy"} href={`#/paperbot/${selected}`}>Strategy &amp; record</a>
          <a role="tab" aria-selected={tab === "live"} href={`#/paperbot/${selected}/live`}>
            Paper account {data ? <StatusPill status={botStatus(data)} /> : null}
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
            {isAlphaBot(selected) ? <StockPositions id={selected} data={data} /> : <Positions legs={data.state?.legs || []} />}
            <LiveLog data={data} />
            <Activity data={data} />
          </div>
        )}
      </>
    );
  }

  return (
    <>
      <div className="page-head">
        <div>
          <p className="eyebrow">Swing trading · virtual money</p>
          <h1>Paper bots <span className="muted">({IDS.length})</span></h1>
          <p>NIFTY and stock swing strategies that trade on their own with live prices. No real orders are ever placed.</p>
        </div>
        <div className="pb-total">
          <small>All bots together</small>
          <b className={`num ${pnlTone(totals.change)}`}>{signedMoney(totals.change)}</b>
          <small>on {money(totals.capital)} · {percent(totals.capital ? totals.change / totals.capital * 100 : 0)}</small>
          <button type="button" className="btn ghost sm" onClick={() => void load()} disabled={loading} aria-label="Refresh">
            {loading ? <Spinner /> : <IconRefresh size={15} />}
          </button>
        </div>
      </div>

      {error ? <Alert>{error}</Alert> : null}

      <Readiness all={all} />

      <div className="bc-grid">
        {IDS.map(id => <BotCard key={id} id={id} data={all[id]} record={records[id]} />)}
      </div>

      <AllStockPositions all={all} />
    </>
  );
}
