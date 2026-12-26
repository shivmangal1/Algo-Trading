import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { IconCandles, IconPlay, IconSearch, IconStop } from "../components/icons";
import { AlphaChart } from "../components/AlphaChart";
import { Alert, Segmented, Spinner } from "../components/ui";
import { api, postJson } from "../lib/api";
import { marketNumber } from "../lib/format";
import { indianInteger, signedPercent, tradingViewUrl } from "../lib/scanner";
import { useStore } from "../state/store";
import { AdviceBadge, Checks, scannedText, TimeframeTabs, tone, type Option, type Show, type Side, type SideFilter, type Status, type Timeframe } from "./Advisory";

interface SwingSide { checks: [string, boolean][]; score: number; out_of: number; status: Status; exit_level: number | null }
interface SwingMatch {
  symbol: string; name: string; close: number; change_pct: number; rsi: number | null; rs65: number | null; rs21: number | null;
  side: Side; sides: { CALL: SwingSide; PUT?: SwingSide }; fno: boolean; since: string | null; fresh: boolean; ignored: string[]; option?: Option;
  gap_pct?: number; ema50?: number; vol_ratio?: number; high_volume?: boolean;  // weekly, near EMA 50 only
  rs65_daily?: number | null;  // weekly ALPHA green only
}
interface SwingFrame { candle: string; forming: boolean; checked: number; matches: SwingMatch[]; green?: SwingMatch[]; greenChecked?: number }
interface SwingResult { session: string; universe: number; cashOnly: number; cashSession: string | null; failed: string[]; conditions: string[]; weeklyConditions: string[]; greenConditions?: string[]; timeframes: Record<"daily" | "weekly", SwingFrame>; scannedAt: string }
interface SwingStatus { running: boolean; stopping: boolean; done: number; total: number; phase: string | null; error: string | null; result: SwingResult | null }

type WeeklyList = "GREEN" | "NEAR";
const NO_MATCHES: SwingMatch[] = [];

/** "2026-12-24" -> "24 Dec", with the year when it is not this year. */
function dayText(iso: string) {
  const day = new Date(`${iso}T00:00:00`);
  const year = day.getFullYear() === new Date().getFullYear() ? undefined : "numeric";
  return day.toLocaleDateString("en-GB", { day: "2-digit", month: "short", year });
}

/** The stock's move against the trade, in %, if it is closed at the exit level: a fall for shares and calls, a rise for puts. */
function lossAtExit(m: SwingMatch, exit: number) {
  return m.side === "PUT" ? (exit / m.close - 1) * 100 : (1 - exit / m.close) * 100;
}

/** The advised side. A stock without F&O has only the CALL side. */
const sideOf = (m: SwingMatch) => m.sides[m.side] ?? m.sides.CALL;

/** The Advisory page's Daily tab (ALPHA green, and its mirror for puts, on F&O and Cash scan stocks) and Weekly tab
 *  (two lists: ALPHA green on weekly candles, and Cash scan stocks whose weekly close is 0 to 8% above EMA 50).
 *  One scan (backend/strategies/alpha/swing_advisory.py) fills both. */
export function SwingAdvisory({ timeframe, onTimeframe, show, onShow, sideFilter, onSideFilter, query, onQuery }: {
  timeframe: "daily" | "weekly"; onTimeframe: (value: Timeframe) => void; show: Show; onShow: (value: Show) => void;
  sideFilter: SideFilter; onSideFilter: (value: SideFilter) => void; query: string; onQuery: (value: string) => void;
}) {
  const { brokerId, toast } = useStore();
  const [status, setStatus] = useState<SwingStatus | null>(null);
  const [error, setError] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [highVolume, setHighVolume] = useState(false);
  const [weeklyList, setWeeklyList] = useState<WeeklyList>("GREEN");
  const [fnoOnly, setFnoOnly] = useState(false);
  const [busy, setBusy] = useState(false);
  const wasRunning = useRef(false);

  const load = useCallback(async () => {
    try {
      setStatus(await api<SwingStatus>("/api/scanner?segment=swing", { cache: "no-store" }));
      setError("");
    } catch (failure) {
      setError((failure as Error).message);
    }
  }, []);

  const post = async (action: "run" | "stop") => {
    setBusy(true);
    try {
      await postJson(`/api/scanner/${action}`, { brokerId, segment: "swing" });
      await load();
    } catch (failure) {
      toast((failure as Error).message, "error");
    } finally {
      setBusy(false);
    }
  };

  const running = Boolean(status?.running);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    const timer = setInterval(() => void load(), running ? 1000 : 20_000);
    return () => clearInterval(timer);
  }, [running, load]);

  useEffect(() => {
    if (wasRunning.current && !running) {
      if (status?.error && status.error !== "Scan stopped") toast(`Daily/weekly scan failed: ${status.error}`, "error");
      else if (!status?.error) toast("Daily and weekly scan done", "success");
    }
    wasRunning.current = running;
  }, [running, status, toast]);

  const result = status?.result || null;
  const frame = result?.timeframes[timeframe] || null;
  const isWeekly = timeframe === "weekly";
  const isNear = isWeekly && weeklyList === "NEAR";
  const isGreen = isWeekly && !isNear;
  const columns = isGreen ? 11 : 13;
  const needsRescan = Boolean(isGreen && frame && !frame.green);  // saved by a scan from before this list existed
  const matches = useMemo(() => {
    if (!frame) return NO_MATCHES;
    if (isWeekly) return isNear ? frame.matches : (frame.green || NO_MATCHES).filter(m => !fnoOnly || m.fno);
    return frame.matches.filter(m => sideFilter === "BOTH" || m.side === sideFilter);
  }, [frame, sideFilter, isWeekly, isNear, fnoOnly]);
  const passes = (m: SwingMatch, which: Show) => which === "ALL" || sideOf(m).status === which;
  const count = (which: Show) => matches.filter(m => passes(m, which)).length;
  const text = query.trim().toUpperCase();
  const rows = matches.filter(m => (isNear ? !highVolume || m.high_volume : passes(m, show)) && (!text || m.symbol.includes(text) || m.name.toUpperCase().includes(text)));
  const percent = status?.total ? Math.round((status.done / status.total) * 100) : 0;
  const conditions = (isNear ? result?.weeklyConditions : isGreen ? result?.greenConditions : result?.conditions) || [];
  const unit = timeframe === "daily" ? "day" : "week";

  return (
    <>
      <div className="page-head">
        <div>
          <p className="eyebrow">{isNear ? "Swing · near EMA 50" : isGreen ? "Swing · ALPHA green weekly" : "Swing · ALPHA green"}</p>
          <h1>Advisory</h1>
          {isNear ? <p>Your Cash scan&apos;s stocks whose weekly close is 0 to 8% above the weekly EMA 50, the closest first. Buy ideas only.</p>
            : isGreen ? <p>Every F&amp;O stock and your Cash scan&apos;s stocks that pass the ALPHA green buy rule on weekly candles, the highest daily RS 65 first. For buying shares.</p>
            : <p>Every F&amp;O stock and your Cash scan&apos;s stocks on daily candles: buy ideas when the ALPHA green buy rule passes, buy-put ideas (F&amp;O only) when its exact mirror does.</p>}
        </div>
      </div>

      <Alert tone="warn">
        {isGreen ? <>Backtest on today&apos;s F&amp;O stocks, 2022 to December 2026, 10 equal slots: +290% against +150% for daily and +43% for NIFTY. It rests on only 42 closed
        trades and a few big winners, lost 34% of the starting capital in 2025, and trades lasted about a year. Buy only at the week&apos;s last close; sell on a weekly close below the exit level.</> : isNear ? <>Being near EMA 50 has not been an edge by itself: on about 360 stocks&apos; past data these picks rose 2.9% on average over the next
        13 weeks, against 6.3% for all Cash scan picks. Use the list to find charts to study, not as a buy signal.</> : <>The ALPHA green buy rule was backtested on buying stocks, on daily candles. The put side and the option prices have not been tested. Check the chart, size small, and always use the exit level.</>}
      </Alert>

      <section className="card" aria-label={`${timeframe === "daily" ? "Daily" : "Weekly"} advisory list`} style={{ marginTop: 14 }}>
        <div className="toolbar">
          <div className="left">
            <div className="search">
              <IconSearch size={15} />
              <input className="input" type="search" placeholder="Search stock" aria-label="Search stock" value={query} onChange={event => onQuery(event.target.value)} />
            </div>
            <TimeframeTabs value={timeframe} onChange={onTimeframe} />
            {isWeekly ? (
              <Segmented<WeeklyList> label="Weekly list" value={weeklyList} onChange={value => { setWeeklyList(value); setOpen(null); }}
                options={[{ value: "GREEN", label: "ALPHA green" }, { value: "NEAR", label: "Near EMA 50" }]} />
            ) : null}
            {isNear ? (
              <Segmented<"ALL" | "HIGH"> label="Volume" value={highVolume ? "HIGH" : "ALL"} onChange={value => setHighVolume(value === "HIGH")}
                options={[{ value: "ALL", label: `All (${matches.length})` }, { value: "HIGH", label: `High volume (${matches.filter(m => m.high_volume).length})` }]} />
            ) : <>
            <Segmented<Show> label="Show" value={show} onChange={onShow}
              options={[{ value: "ADVISED", label: `Advised (${count("ADVISED")})` }, { value: "WATCH", label: `Watch (${count("WATCH")})` }, { value: "ALL", label: `All (${count("ALL")})` }]} />
            {isGreen ? <Segmented<"ALL" | "FNO"> label="Stocks" value={fnoOnly ? "FNO" : "ALL"} onChange={value => setFnoOnly(value === "FNO")}
              options={[{ value: "ALL", label: "F&O + Cash scan" }, { value: "FNO", label: "F&O only" }]} /> : <Segmented<SideFilter> label="Side" value={sideFilter} onChange={onSideFilter}
              options={[{ value: "BOTH", label: "Calls + puts" }, { value: "CALL", label: "Calls" }, { value: "PUT", label: "Puts" }]} />}
            </>}
            {result && frame ? (
              <span className="sc-meta">
                {timeframe === "daily" ? "candle " : "week of "}<strong>{dayText(frame.candle)}</strong>
                {frame.forming ? <span title={`Signals can still change until the ${unit} closes`}> (still forming)</span> : null}
                {" "}· {indianInteger(isGreen ? frame.greenChecked ?? 0 : frame.checked)}{isNear ? "" : ` of ${indianInteger(result.universe)}`} checked · scanned {dayText(result.scannedAt.slice(0, 10))} {scannedText(result.scannedAt)}
                {" "}· <span title="Stocks without F&O come from the last Cash scan. Run Scanner → Cash first to refresh that list.">{result.cashSession ? `${isNear ? "" : `${result.cashOnly} `}from the Cash scan of ${dayText(result.cashSession)}` : "no Cash scan yet"}</span>
              </span>
            ) : null}
          </div>
          <div className="right">
            {running ? (
              <>
                <div className="sc-progress" role="progressbar" aria-label="Scan progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}>
                  <Spinner />
                  <span>{status!.stopping ? "Stopping…" : status!.phase === "prices" ? "Reading prices…" : `Scanning ${status!.done}/${status!.total}`}</span>
                  <span className="track"><span className="bar" style={{ width: `${percent}%` }} /></span>
                </div>
                <button type="button" className="btn sm" onClick={() => void post("stop")} disabled={status!.stopping}><IconStop size={15} />Stop</button>
              </>
            ) : (
              <button type="button" className="btn primary sm" onClick={() => void post("run")} disabled={!brokerId || busy} title="One scan fills both the Daily and Weekly tabs">
                {busy ? <Spinner /> : <IconPlay size={15} />}{result ? "Scan again" : "Scan now"}
              </button>
            )}
          </div>
        </div>

        {error ? <div className="card-body"><Alert>{error}</Alert></div> : null}
        {status?.error && !running && status.error !== "Scan stopped" ? <div className="card-body"><Alert>{`Last scan failed: ${status.error}`}</Alert></div> : null}

        {isNear && result && result.cashSession !== result.session ? (
          <div className="card-body"><Alert tone="info">{result.cashSession ? `This list uses the Cash scan of ${dayText(result.cashSession)}, but prices are from ${dayText(result.session)}.` : "This list needs a Cash scan."} Run Scanner → Cash, then scan here again.</Alert></div>
        ) : null}

        {!status ? (
          <div className="empty"><Spinner /><span>Loading…</span></div>
        ) : !frame ? (
          <div className="empty">
            <strong>{running ? "First scan running" : "No scan yet"}</strong>
            <span>{brokerId ? "One scan fills both the Daily and Weekly tabs." : "Connect Zerodha to scan."}</span>
          </div>
        ) : needsRescan ? (
          <div className="empty">
            <strong>Scan again to fill this list</strong>
            <span>The saved scan is from before ALPHA green weekly was added.</span>
          </div>
        ) : (
          <div className="table-wrap" style={{ maxHeight: "calc(100vh - 340px)", minHeight: 220 }}>
            <table className="data sc-table" aria-label={isNear ? "Stocks near the weekly EMA 50" : `ALPHA green ideas on ${timeframe} candles`}>
              <thead>
                <tr>
                  <th className="numeric sc-rank">#</th>
                  <th>Stock</th>
                  <th>{isNear ? "Buy as" : "Advice"}</th>
                  {isNear ? <th className="numeric" title="How far the weekly close is above EMA 50">vs EMA 50</th>
                    : <th className="numeric" title="Conditions passed for this side">Score</th>}
                  {isNear ? <th className="numeric" title="This week's volume against the average of the previous 5 weeks; 1.2x or more counts as high">Volume</th>
                    : <th title={`The ${timeframe} candle from which every condition has passed without a break`}>Since</th>}
                  <th className="numeric">Close</th>
                  <th className="numeric" title={`Change against the previous ${unit}'s close`}>{timeframe === "daily" ? "Day %" : "Week %"}</th>
                  <th className="numeric">RSI</th>
                  <th className="numeric" title={isGreen ? "Strength against NIFTY over 65 days. The backtest bought the highest first; the weekly RS 65 is in the row's checks" : `Strength against NIFTY over 65 ${unit}s`}>{isGreen ? "RS 65 daily" : "RS 65"}</th>
                  <th className="numeric" title={`Strength against NIFTY over 21 ${unit}s`}>RS 21</th>
                  <th className="numeric" title={`A ${timeframe} close beyond this ends the trade: 1% below EMA 50 for a call, 1% above for a put. The small % is how far the stock would move against you to get there`}>Exit level</th>
                  {isGreen ? null : <>
                    <th title="ATM option, first expiry at least 14 days away; premium = best ask">Option</th>
                    <th className="numeric" title="Premium x lot size">₹ / lot</th>
                  </>}
                </tr>
              </thead>
              <tbody>
                {rows.length ? rows.map((m, index) => {
                  const s = sideOf(m);
                  const option = m.option;
                  const rs65 = isGreen ? m.rs65_daily : m.rs65;
                  const expanded = open === m.symbol;
                  return (
                    <Fragment key={m.symbol}>
                      <tr className="adv-row" onClick={() => setOpen(expanded ? null : m.symbol)} aria-expanded={expanded}>
                        <td className="numeric muted sc-rank">{index + 1}</td>
                        <td>
                          <span className="sc-symbol-cell">
                            <a className="sc-symbol" href={tradingViewUrl(m.symbol, isWeekly ? "W" : "D")} target="_blank" rel="noopener noreferrer" onClick={event => event.stopPropagation()}
                              title={`Open ${m.symbol} on TradingView, ${timeframe} candles`}>{m.symbol}</a>
                            <a className="sc-chart" href={tradingViewUrl(m.symbol, isWeekly ? "W" : "D")} target="_blank" rel="noopener noreferrer" onClick={event => event.stopPropagation()}
                              title={`Open ${m.symbol} on TradingView`} aria-label={`Open ${m.symbol} chart on TradingView`}><IconCandles size={15} /></a>
                          </span>
                          <small className="muted adv-name">{m.name}</small>
                        </td>
                        <td>{isNear ? <span className="badge">{m.fno ? "Call or shares" : "Shares"}</span> : <AdviceBadge side={m.side} status={s.status} shares={isGreen || !m.fno} watchHelp="One or two conditions do not pass yet" />}</td>
                        <td className="numeric">{isNear ? signedPercent(m.gap_pct) : `${s.score}/${s.out_of}`}</td>
                        {isNear ? <td className="numeric"><span className={m.high_volume ? "badge buy" : undefined}>{m.vol_ratio?.toFixed(1)}x</span></td> : <td>{m.since ? <span className={m.fresh ? "badge buy" : undefined}>{m.fresh ? "New " : ""}{dayText(m.since)}</span> : <span className="muted">—</span>}</td>}
                        <td className="numeric">{marketNumber(m.close)}</td>
                        <td className={`numeric ${tone(m.change_pct)}`}>{signedPercent(m.change_pct)}</td>
                        <td className="numeric">{m.rsi == null ? "—" : m.rsi.toFixed(1)}</td>
                        <td className={`numeric ${tone(rs65)}`}>{rs65 == null ? "—" : signedPercent(rs65)}</td>
                        <td className={`numeric ${tone(m.rs21)}`}>{m.rs21 == null ? "—" : signedPercent(m.rs21)}</td>
                        <td className="numeric">{s.exit_level == null ? "—" : <>{marketNumber(s.exit_level)} {lossAtExit(m, s.exit_level) > 0 ? <small className="muted" title={m.side === "PUT" ? "How far the stock would rise to the exit level" : "Loss on the shares if you buy at this close and sell at the exit level"}>{m.side === "PUT" ? "+" : "-"}{lossAtExit(m, s.exit_level).toFixed(1)}%</small>
                          : <small className="muted" title="The close is already beyond the exit level">past exit</small>}</>}</td>
                        {isGreen ? null : <><td>{option ? <span title={`Expiry ${option.expiry}, lot ${option.lot}`}>{option.symbol}{option.premium ? <small className="muted"> @ {option.premium.toFixed(2)}</small> : null}</span> : <span className="muted">{m.fno ? "—" : "No options"}</span>}</td>
                        <td className="numeric">{option?.cost ? `₹${indianInteger(option.cost)}` : "—"}</td></>}
                      </tr>
                      {expanded ? (
                        <tr className="adv-detail">
                          <td />
                          <td colSpan={columns - 1}>
                            {brokerId ? <AlphaChart key={`${m.symbol}-${timeframe}-${result?.scannedAt}`} symbol={m.symbol} timeframe={timeframe} brokerId={brokerId} />
                              : <p className="muted">Connect Zerodha to see the chart.</p>}
                            <div className="adv-detail-grid">
                              {(["CALL", "PUT"] as Side[]).map(side => {
                                const checked = m.sides[side];
                                return checked ? (
                                  <div key={side}>
                                    <strong>{isNear ? "ALPHA green (for information)" : isGreen || !m.fno ? "Buy SHARES" : side === "CALL" ? "Buy CALL" : "Buy PUT"} · {checked.score}/{checked.out_of}</strong>
                                    <Checks result={checked} />
                                  </div>
                                ) : null;
                              })}
                            </div>
                            <small className="muted">➖ Ignored by ALPHA green: {m.ignored.join(" · ")}</small>
                          </td>
                        </tr>
                      ) : null}
                    </Fragment>
                  );
                }) : (
                  <tr><td colSpan={columns} className="muted" style={{ textAlign: "center", padding: 28 }}>
                    {isNear && !text ? `No Cash scan stock is 0 to 8% above its weekly EMA 50${highVolume ? " on high volume" : ""}.`
                      : show === "ADVISED" && !text ? `No stock passes every condition on this candle. Look at Watch for the nearest ones.` : "No stock matches this filter."}
                  </td></tr>
                )}
              </tbody>
            </table>
          </div>
        )}

        {result ? (
          <details className="sc-conditions">
            <summary>Conditions ({conditions.length}) · click a row to see its chart and ✅ / ❌</summary>
            <ol>{conditions.map(condition => <li key={condition}>{condition}</li>)}</ol>
          </details>
        ) : null}
      </section>
    </>
  );
}
