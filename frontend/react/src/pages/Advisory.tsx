import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { IconCandles, IconPlay, IconSearch, IconStop } from "../components/icons";
import { Alert, Segmented, Spinner, Switch } from "../components/ui";
import { api, postJson } from "../lib/api";
import { marketNumber } from "../lib/format";
import { indianInteger, signedPercent, tradingViewUrl } from "../lib/scanner";
import { useStore } from "../state/store";
import { SwingAdvisory } from "./SwingAdvisory";

export type Side = "CALL" | "PUT";
export type Status = "ADVISED" | "WATCH" | "";
interface SideResult { checks: [string, boolean][]; score: number; out_of: number; status: Status; advised: boolean; stop: number; target: number; risk_pct: number }
export interface Option { symbol: string; strike: number; expiry: string; lot: number; premium: number | null; cost: number | null }
interface Match {
  symbol: string; name: string; index: boolean; candle: string; close: number; change_pct: number; relative_pct: number;
  rsi: number | null; adx: number | null; vol_ratio: number | null; side: Side; sides: Record<Side, SideResult>; option?: Option;
  since?: string | null;      // start of the candle from which every condition has passed without a break today
  oi_change?: number | null;  // futures OI change today, all expiries together, in %
  buildup?: "Long buildup" | "Short covering" | "Short buildup" | "Long unwinding" | null;
}
/** One signal of today's log: kept across scans, with the time it first appeared and how it went since. */
interface Signal {
  symbol: string; name: string; index: boolean; side: Side; candle: string; at: string; since: string | null; found: string;
  entry: number; stop: number; target: number; risk_pct: number; option: string | null; premium: number | null; lot: number | null;
  result: "OPEN" | "TARGET" | "STOP"; result_at?: string; last: number; move_pct?: number; r?: number; score?: string;
  exit_premium?: number | null;  // the option's price at the stop / target; its bid at the last scan while open
  exit_at?: string;
  pnl?: number | null;           // for one lot, before charges
}
interface Result {
  session: string; candle: string | null; entryWindow: boolean; universe: number; checked: number; movers: number;
  niftyChange: number | null; conditions: string[]; matches: Match[]; advisedCount: number; watchCount: number; scannedAt: string;
  signals?: Signal[];
}
interface AutoState { enabled: boolean; telegram: boolean; telegramToken: boolean }
interface ScanStatus { running: boolean; stopping: boolean; done: number; total: number; phase: string | null; error: string | null; result: Result | null }

export type Show = "ADVISED" | "WATCH" | "ALL";
export type SideFilter = "BOTH" | Side;
export type Timeframe = "15m" | "daily" | "weekly";

export function TimeframeTabs({ value, onChange }: { value: Timeframe; onChange: (value: Timeframe) => void }) {
  return <Segmented<Timeframe> label="Timeframe" value={value} onChange={onChange}
    options={[{ value: "15m", label: "15 min" }, { value: "daily", label: "Daily" }, { value: "weekly", label: "Weekly" }]} />;
}

const rupees = (value: number) => `${value > 0 ? "+" : value < 0 ? "−" : ""}₹${indianInteger(Math.abs(value))}`;
const PNL_HELP = "Profit or loss for one lot of the option, before charges: bought at the ask when the signal was found, sold when the stock touched the stop or target. While open: at the bid of the last scan";

/** The signal's profit or loss for one lot; `outcome` adds how it ended, for the table that has no Result column. */
function PnlCell({ signal, outcome = false }: { signal?: Signal; outcome?: boolean }) {
  if (!signal) return <td className="numeric muted" title="Not tracked: only signals found from 9:30 am to 2:30 pm are followed">—</td>;
  const state = signal.result === "TARGET" ? `target ${signal.result_at}` : signal.result === "STOP" ? `stop ${signal.result_at}` : "open";
  const detail = signal.pnl == null || signal.premium == null || signal.exit_premium == null ? "No option price yet"
    : `${signal.option}, signal ${signal.at}: ${signal.premium.toFixed(2)} → ${signal.exit_premium.toFixed(2)}${signal.exit_at ? ` at ${signal.exit_at}` : " now"} × ${signal.lot}`;
  return (
    <td className={`numeric ${tone(signal.pnl)}`} title={detail}>
      {signal.pnl == null ? "—" : <strong>{rupees(signal.pnl)}</strong>}
      {outcome ? <small className="muted adv-name">{signal.at} → {state}</small> : null}
    </td>
  );
}

function SignalLog({ signals }: { signals: Signal[] }) {
  const closed = signals.filter(s => s.result !== "OPEN");
  const wins = closed.filter(s => s.result === "TARGET").length;
  const priced = signals.filter(s => s.pnl != null);
  const total = priced.reduce((sum, s) => sum + s.pnl!, 0);
  return (
    <section className="card" aria-label="Today's signals">
      <div className="card-head">
        <div>
          <h2>Today's signals ({signals.length})</h2>
          <p className="muted">Each advised idea with the time it first appeared (9:30 am – 2:30 pm), kept across scans, and how it has done since.
            {closed.length ? ` So far ${wins} of ${closed.length} closed reached the target.` : ""}</p>
          {priced.length ? <p title={PNL_HELP}>One lot of each{priced.length < signals.length ? ` (${priced.length} of ${signals.length} priced)` : ""}: <strong className={tone(total)}>{rupees(total)}</strong> <span className="muted">before charges, open ones included</span></p> : null}
        </div>
      </div>
      {signals.length ? (
        <div className="table-wrap">
          <table className="data sc-table">
            <thead>
              <tr>
                <th title="When the 15-minute candle closed and the signal could be acted on">Time</th>
                <th>Stock</th><th>Advice</th>
                <th className="numeric">Entry</th><th className="numeric">Stop</th><th className="numeric">Target</th>
                <th title="ATM option of the nearest expiry and its ask at the signal">Option</th>
                <th>Result</th><th className="numeric" title="In the trade's direction">Move</th><th className="numeric" title="Result in units of the risk (entry to stop)">R</th>
                <th className="numeric" title={PNL_HELP}>P/L ₹</th>
              </tr>
            </thead>
            <tbody>
              {[...signals].reverse().map(s => (
                <tr key={`${s.symbol}-${s.side}`}>
                  <td><strong>{s.at}</strong>{s.found !== s.at ? <small className="muted" title="When the scan found it"> · seen {s.found}</small> : null}</td>
                  <td><strong>{s.symbol}</strong></td>
                  <td><span className={`badge ${s.side === "CALL" ? "buy" : "sell"}`}>{s.side === "CALL" ? "Buy CALL" : "Buy PUT"}</span></td>
                  <td className="numeric">{marketNumber(s.entry)}</td>
                  <td className="numeric">{marketNumber(s.stop)}</td>
                  <td className="numeric">{marketNumber(s.target)}</td>
                  <td>{s.option ? <>{s.option}{s.premium ? <small className="muted"> @ {s.premium.toFixed(2)}</small> : null}</> : <span className="muted">—</span>}</td>
                  <td>{s.result === "TARGET" ? <span className="badge buy">Target {s.result_at}</span>
                    : s.result === "STOP" ? <span className="badge sell">Stop {s.result_at}</span>
                    : <span className="badge">Open · {marketNumber(s.last)}</span>}</td>
                  <td className={`numeric ${tone(s.move_pct)}`}>{s.move_pct == null ? "—" : signedPercent(s.move_pct)}</td>
                  <td className={`numeric ${tone(s.r)}`}>{s.r == null ? "—" : `${s.r > 0 ? "+" : ""}${s.r.toFixed(1)}`}</td>
                  <PnlCell signal={s} />
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <div className="empty"><span>No advised signal in the entry window yet today.</span></div>}
    </section>
  );
}

export function scannedText(iso?: string) {
  if (!iso) return "";
  const stamp = new Date(iso);
  return Number.isNaN(stamp.getTime()) ? "" : stamp.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
}

export const tone = (value: number | null | undefined) => (value == null ? "muted" : value > 0 ? "positive" : value < 0 ? "negative" : "");

const BUILDUP_HELP: Record<string, string> = {
  "Long buildup": "Price up, OI up: new longs. Strong uptrend, supports calls",
  "Short covering": "Price up, OI down: sellers closing. The rise may be short-lived: wait",
  "Short buildup": "Price down, OI up: new shorts. Strong downtrend, supports puts",
  "Long unwinding": "Price down, OI down: buyers closing. Weakness, less aggressive: wait",
};

function BuildupCell({ match }: { match: Match }) {
  if (match.buildup == null) return <td className="muted" title={match.oi_change == null ? "No futures OI data" : "OI change under 0.5%: no buildup"}>{match.oi_change == null ? "—" : `Flat ${signedPercent(match.oi_change)}`}</td>;
  const strong = match.buildup === "Long buildup" ? "positive" : match.buildup === "Short buildup" ? "negative" : "muted";
  return <td className={strong} title={BUILDUP_HELP[match.buildup]}>{match.buildup} <small className="muted">OI {signedPercent(match.oi_change)}</small></td>;
}

export function AdviceBadge({ side, status, watchHelp = "The four ALPHA boxes pass; one or two other conditions do not yet", shares = false }: { side: Side; status: Status; watchHelp?: string; shares?: boolean }) {
  const label = shares ? "Buy SHARES" : side === "CALL" ? "Buy CALL" : "Buy PUT";
  if (status === "ADVISED") return <span className={`badge ${side === "CALL" ? "buy" : "sell"}`}>{label}</span>;
  if (status === "WATCH") return <span className="badge" title={watchHelp}>{label} · watch</span>;
  return <span className="muted">—</span>;
}

export function Checks({ result }: { result: Pick<SideResult, "checks"> }) {
  return (
    <ul className="adv-checks">
      {result.checks.map(([text, ok]) => <li key={text}>{ok ? "✅" : "❌"} {text}</li>)}
    </ul>
  );
}

export function AdvisoryPage() {
  const { brokerId, toast } = useStore();
  const [status, setStatus] = useState<ScanStatus | null>(null);
  const [error, setError] = useState("");
  const [timeframe, setTimeframe] = useState<Timeframe>("15m");
  const [show, setShow] = useState<Show>("ADVISED");
  const [sideFilter, setSideFilter] = useState<SideFilter>("BOTH");
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [auto, setAuto] = useState<AutoState | null>(null);
  const [busy, setBusy] = useState(false);
  const wasRunning = useRef(false);

  const load = useCallback(async () => {
    try {
      const next = await api<ScanStatus>("/api/scanner?segment=intraday", { cache: "no-store" });
      setStatus(next);
      setError("");
      return next;
    } catch (failure) {
      setError((failure as Error).message);
      return null;
    }
  }, []);

  const run = useCallback(async (quiet = false) => {
    setBusy(true);
    try {
      await postJson("/api/scanner/run", { brokerId, segment: "intraday" });
      await load();
    } catch (failure) {
      if (!quiet) toast((failure as Error).message, "error");
    } finally {
      setBusy(false);
    }
  }, [brokerId, load, toast]);

  const stop = async () => {
    try {
      await postJson("/api/scanner/stop", { segment: "intraday" });
      await load();
    } catch (failure) {
      toast((failure as Error).message, "error");
    }
  };

  useEffect(() => {
    void load();
    api<AutoState>("/api/advisory/auto", { cache: "no-store" }).then(setAuto).catch(() => setAuto(null));
  }, [load]);

  // Every second while a scan runs; every 20 s otherwise, to pick up the server's automatic scans.
  const running = Boolean(status?.running);
  useEffect(() => {
    const timer = setInterval(() => void load(), running ? 1000 : 20_000);
    return () => clearInterval(timer);
  }, [running, load]);

  useEffect(() => {
    if (wasRunning.current && !running) {
      if (status?.error && status.error !== "Scan stopped") toast(`Advisory scan failed: ${status.error}`, "error");
      else if (status?.result) toast(`Advisory scan done: ${status.result.advisedCount} advised, ${status.result.watchCount} to watch`, "success");
    }
    wasRunning.current = running;
  }, [running, status, toast]);

  const toggleAuto = async (value: boolean) => {
    try {
      await postJson("/api/advisory/auto", { enabled: value });
      setAuto(current => ({ telegram: false, telegramToken: false, ...current, enabled: value }));
      toast(value ? "Auto-scan on: every 15 minutes, 9:30 am – 3:15 pm, even with this page closed" : "Auto-scan off", "info");
    } catch (failure) {
      toast((failure as Error).message, "error");
    }
  };

  const result = status?.result || null;
  const nifty = result?.matches.find(m => m.index) || null;
  const stocks = useMemo(() => (result?.matches || []).filter(m => !m.index), [result]);
  const rows = useMemo(() => {
    const text = query.trim().toUpperCase();
    return stocks.filter(m => {
      const s = m.sides[m.side];
      return (show === "ALL" || s.status === show) && (sideFilter === "BOTH" || m.side === sideFilter)
        && (!text || m.symbol.includes(text) || m.name.toUpperCase().includes(text));
    });
  }, [stocks, show, sideFilter, query]);
  const signalOf = (m: Match) => result?.signals?.find(s => s.symbol === m.symbol && s.side === m.side);
  const count = (which: Show) => stocks.filter(m => (which === "ALL" || m.sides[m.side].status === which)
    && (sideFilter === "BOTH" || m.side === sideFilter)).length;
  const percent = status?.total ? Math.round((status.done / status.total) * 100) : 0;

  if (timeframe !== "15m") {
    return <SwingAdvisory timeframe={timeframe} onTimeframe={setTimeframe} show={show} onShow={setShow}
      sideFilter={sideFilter} onSideFilter={setSideFilter} query={query} onQuery={setQuery} />;
  }

  return (
    <>
      <div className="page-head">
        <div>
          <p className="eyebrow">Intraday · option buying</p>
          <h1>Advisory</h1>
          <p>Every F&amp;O stock and NIFTY on 15-minute candles: buy-call and buy-put ideas when the trend, VWAP, opening-range breakout, strength against NIFTY and volume all agree.</p>
        </div>
      </div>

      <Alert tone="warn">
        These are rule-based ideas, not a tested strategy. The rules have not been backtested on option prices, and our
        machine-learning test found no reliable edge in intraday direction. Check the chart, size small, and always use the stop.
      </Alert>

      {nifty ? (
        <section className="card adv-nifty" aria-label="NIFTY now">
          <div>
            <small className="muted">NIFTY · {nifty.candle} candle</small>
            <strong>{marketNumber(nifty.close)} <span className={tone(nifty.change_pct)}>{signedPercent(nifty.change_pct)}</span></strong>
          </div>
          <div>
            <small className="muted">Market bias</small>
            <AdviceBadge side={nifty.side} status={nifty.sides[nifty.side].status} />
            <span className="muted"> {nifty.sides[nifty.side].score}/{nifty.sides[nifty.side].out_of}</span>
          </div>
          <div>
            <small className="muted">NIFTY futures OI</small>
            <span title={nifty.buildup ? BUILDUP_HELP[nifty.buildup] : undefined}>{nifty.buildup ?? (nifty.oi_change == null ? "—" : "Flat")} {nifty.oi_change != null ? <small className="muted">OI {signedPercent(nifty.oi_change)}</small> : null}</span>
          </div>
          <details>
            <summary>NIFTY conditions</summary>
            <Checks result={nifty.sides[nifty.side]} />
          </details>
        </section>
      ) : null}

      <section className="card" aria-label="Advisory list">
        <div className="toolbar">
          <div className="left">
            <div className="search">
              <IconSearch size={15} />
              <input className="input" type="search" placeholder="Search stock" aria-label="Search stock" value={query} onChange={event => setQuery(event.target.value)} />
            </div>
            <TimeframeTabs value={timeframe} onChange={setTimeframe} />
            <Segmented<Show> label="Show" value={show} onChange={setShow}
              options={[{ value: "ADVISED", label: `Advised (${count("ADVISED")})` }, { value: "WATCH", label: `Watch (${count("WATCH")})` }, { value: "ALL", label: `All (${count("ALL")})` }]} />
            <Segmented<SideFilter> label="Side" value={sideFilter} onChange={setSideFilter}
              options={[{ value: "BOTH", label: "Calls + puts" }, { value: "CALL", label: "Calls" }, { value: "PUT", label: "Puts" }]} />
            {result ? (
              <span className="sc-meta">
                {result.candle ? <>candle <strong>{result.candle}</strong> · </> : null}
                {indianInteger(result.checked)} of {indianInteger(result.universe)} checked · scanned {scannedText(result.scannedAt)}
              </span>
            ) : null}
          </div>
          <div className="right">
            <span className="adv-auto" title="The dashboard rescans 30 seconds after every 15-minute candle closes, 9:30 am – 3:15 pm on weekdays, even with this page closed. New signals and target/stop hits go to Telegram when it is set up.">
              <Switch checked={Boolean(auto?.enabled)} onChange={value => void toggleAuto(value)} label="Auto-scan every 15 min" disabled={!auto} />
              Auto every 15 min
              {auto?.enabled ? (auto.telegram ? <span className="badge buy">Telegram on</span>
                : <span className="badge" title={auto.telegramToken ? "Send any message to @shivsms_bot, then set TELEGRAM_CHAT_ID in .env" : "Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in .env"}>Telegram off</span>) : null}
            </span>
            {running ? (
              <>
                <div className="sc-progress" role="progressbar" aria-label="Scan progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}>
                  <Spinner />
                  <span>{status!.stopping ? "Stopping…" : status!.phase === "prices" ? "Checking today's prices…" : `Scanning ${status!.done}/${status!.total}`}</span>
                  <span className="track"><span className="bar" style={{ width: `${percent}%` }} /></span>
                </div>
                <button type="button" className="btn sm" onClick={stop} disabled={status!.stopping}><IconStop size={15} />Stop</button>
              </>
            ) : (
              <button type="button" className="btn primary sm" onClick={() => void run()} disabled={!brokerId || busy} title="About 1–2 minutes">
                {busy ? <Spinner /> : <IconPlay size={15} />}{result ? "Scan again" : "Scan now"}
              </button>
            )}
          </div>
        </div>

        {error ? <div className="card-body"><Alert>{error}</Alert></div> : null}
        {status?.error && !running && status.error !== "Scan stopped" ? <div className="card-body"><Alert>{`Last scan failed: ${status.error}`}</Alert></div> : null}
        {result && !result.entryWindow ? (
          <div className="card-body"><Alert tone="info">Outside the entry window (9:30 am – 2:30 pm on a trading day): this list is for reference, not for new trades.</Alert></div>
        ) : null}

        {!status ? (
          <div className="empty"><Spinner /><span>Loading…</span></div>
        ) : !result ? (
          <div className="empty">
            <strong>{running ? "First scan running" : "No scan yet"}</strong>
            <span>{brokerId ? "Scan now, or switch on Auto to rescan after every 15-minute candle (with Telegram alerts). A scan takes 1–2 minutes." : "Connect Zerodha to scan."}</span>
          </div>
        ) : (
          <div className="table-wrap" style={{ maxHeight: "calc(100vh - 420px)", minHeight: 220 }}>
            <table className="data sc-table" aria-label="Option-buying ideas">
              <thead>
                <tr>
                  <th className="numeric sc-rank">#</th>
                  <th>Stock</th>
                  <th>Advice</th>
                  <th className="numeric" title="Conditions passed for this side">Score</th>
                  <th title="The 15-minute candle from which every condition has passed without a break today. A recent time is a fresh signal; an early one means the move is already well under way.">Since</th>
                  <th className="numeric">Close</th>
                  <th className="numeric">% Chg</th>
                  <th className="numeric" title="Today's change minus NIFTY's">vs NIFTY</th>
                  <th title="Price + futures open interest today (all expiries): long buildup supports calls, short buildup supports puts; short covering and long unwinding mean wait">OI buildup</th>
                  <th className="numeric" title="Stop: the signal candle's low (high for a put), at least 0.3% away">Stop</th>
                  <th className="numeric" title="2x the risk">Target</th>
                  <th title="ATM option of the nearest expiry; premium = best ask">Option</th>
                  <th className="numeric" title="Premium x lot size">₹ / lot</th>
                  <th className="numeric" title={PNL_HELP}>P/L ₹</th>
                </tr>
              </thead>
              <tbody>
                {rows.length ? rows.map((m, index) => {
                  const s = m.sides[m.side];
                  const expanded = open === m.symbol;
                  return (
                    <Fragment key={m.symbol}>
                      <tr className="adv-row" onClick={() => setOpen(expanded ? null : m.symbol)} aria-expanded={expanded}>
                        <td className="numeric muted sc-rank">{index + 1}</td>
                        <td>
                          <span className="sc-symbol-cell">
                            <a className="sc-symbol" href={tradingViewUrl(m.symbol, "15")} target="_blank" rel="noopener noreferrer" onClick={event => event.stopPropagation()}
                              title={`Open ${m.symbol} on TradingView, 15-minute candles`}>{m.symbol}</a>
                            <a className="sc-chart" href={tradingViewUrl(m.symbol, "15")} target="_blank" rel="noopener noreferrer" onClick={event => event.stopPropagation()}
                              title={`Open ${m.symbol} on TradingView`} aria-label={`Open ${m.symbol} chart on TradingView`}><IconCandles size={15} /></a>
                          </span>
                          <small className="muted adv-name">{m.name}</small>
                        </td>
                        <td><AdviceBadge side={m.side} status={s.status} /></td>
                        <td className="numeric">{s.score}/{s.out_of}</td>
                        <td>{m.since ? <span className={m.since === m.candle ? "badge buy" : undefined} title={m.since === m.candle ? "New on this candle" : undefined}>{m.since === m.candle ? `New ${m.since}` : m.since}</span> : <span className="muted">—</span>}</td>
                        <td className="numeric">{marketNumber(m.close)}</td>
                        <td className={`numeric ${tone(m.change_pct)}`}>{signedPercent(m.change_pct)}</td>
                        <td className={`numeric ${tone(m.relative_pct)}`}>{signedPercent(m.relative_pct)}</td>
                        <BuildupCell match={m} />
                        <td className="numeric">{marketNumber(s.stop)} <small className="muted">{s.risk_pct.toFixed(1)}%</small></td>
                        <td className="numeric">{marketNumber(s.target)}</td>
                        <td>{m.option ? <span title={`Expiry ${m.option.expiry}, lot ${m.option.lot}`}>{m.option.symbol}{m.option.premium ? <small className="muted"> @ {m.option.premium.toFixed(2)}</small> : null}</span> : <span className="muted">—</span>}</td>
                        <td className="numeric">{m.option?.cost ? `₹${indianInteger(m.option.cost)}` : "—"}</td>
                        <PnlCell signal={signalOf(m)} outcome />
                      </tr>
                      {expanded ? (
                        <tr className="adv-detail">
                          <td />
                          <td colSpan={13}>
                            <div className="adv-detail-grid">
                              {(["CALL", "PUT"] as Side[]).map(side => (
                                <div key={side}>
                                  <strong>{side === "CALL" ? "Buy CALL" : "Buy PUT"} · {m.sides[side].score}/{m.sides[side].out_of}</strong>
                                  <Checks result={m.sides[side]} />
                                </div>
                              ))}
                            </div>
                          </td>
                        </tr>
                      ) : null}
                    </Fragment>
                  );
                }) : (
                  <tr><td colSpan={14} className="muted" style={{ textAlign: "center", padding: 28 }}>
                    {show === "ADVISED" ? "No stock passes every condition on this candle. Look at Watch for the nearest ones." : "No stock matches this filter."}
                  </td></tr>
                )}
              </tbody>
            </table>
          </div>
        )}

        {result?.conditions?.length ? (
          <details className="sc-conditions">
            <summary>Conditions ({result.conditions.length}) · click a row to see its ✅ / ❌</summary>
            <ol>{result.conditions.map(condition => <li key={condition}>{condition}</li>)}</ol>
          </details>
        ) : null}
      </section>

      {result && result.session === new Date().toLocaleDateString("en-CA") ? <SignalLog signals={result.signals || []} /> : null}
    </>
  );
}
