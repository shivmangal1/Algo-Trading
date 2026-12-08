import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { navigate } from "../App";
import { IconCandles, IconDownload, IconLink, IconPlay, IconSearch, IconStop } from "../components/icons";
import { Alert, Spinner } from "../components/ui";
import { api, postJson } from "../lib/api";
import { marketNumber } from "../lib/format";
import {
  DEFAULT_SORT, SEGMENT_INFO, alphaCsv, crore, durationText, indianInteger, matchesCsv, nextSort, scanProgress, secondsLeft, signedPercent, tradingViewUrl,
  visibleMatches,
  type AlphaSignal, type ScanMatch, type ScanSegment, type ScanSort, type ScanSortKey, type ScannerStatus, type Zone,
} from "../lib/scanner";
import { useStore } from "../state/store";

interface Column { key: ScanSortKey; label: string; numeric?: boolean; title?: string }

const POLL_MS = 1000;
const SEGMENTS: ScanSegment[] = ["fno", "cash", "alpha"];
const ALPHA_SORT: ScanSort = { key: "signal", direction: "desc" };
const sortFor = (segment: ScanSegment) => (segment === "alpha" ? ALPHA_SORT : DEFAULT_SORT);

const ALPHA_COLUMNS: Column[] = [
  { key: "name", label: "Stock name" },
  { key: "symbol", label: "Symbol" },
  { key: "signal", label: "Signal", title: "BUY: the strategy buys today. SELL: it sells today. HOLD: bought earlier, still above the exit level." },
  { key: "close", label: "Close", numeric: true },
  { key: "change_pct", label: "% Chg", numeric: true },
  { key: "since", label: "Bought on", title: "The strategy's buy date of this trade" },
  { key: "trade_pct", label: "Trade %", numeric: true, title: "Return from that buy to today's close" },
  { key: "exit_gap_pct", label: "Exit level", numeric: true, title: "Sell on a close below EMA 50 − 1%; the % is how far the price is above it" },
  { key: "rsi", label: "RSI", numeric: true },
  { key: "rs65", label: "RS-65", numeric: true, title: "Relative strength vs Nifty 50 over 65 sessions" },
];

/** Signal filter on the ALPHA tab: today's buys and sells by default. */
type SignalFilter = "today" | AlphaSignal | "all";
const SIGNAL_FILTERS: { value: SignalFilter; label: string; test: (signal?: AlphaSignal) => boolean }[] = [
  { value: "today", label: "Buy + Sell today", test: s => s === "BUY" || s === "SELL" },
  { value: "BUY", label: "Buy", test: s => s === "BUY" },
  { value: "SELL", label: "Sell", test: s => s === "SELL" },
  { value: "HOLD", label: "Holding", test: s => s === "HOLD" },
  { value: "all", label: "All", test: () => true },
];
const SIGNAL_BADGE: Record<AlphaSignal, { label: string; className: string }> = {
  BUY: { label: "Buy today", className: "badge buy" },
  SELL: { label: "Sell today", className: "badge sell" },
  HOLD: { label: "Holding", className: "badge accent" },
};

function dayShort(value?: string) {
  if (!value) return "—";
  const day = new Date(`${value}T00:00:00`);
  return Number.isNaN(day.getTime()) ? value : day.toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "2-digit" });
}
const SEGMENT_KEY = "shiv-scanner-segment";
const SUPER_KEY = "shiv-scanner-super-only";

function columns(rsPeriod: number): Column[] {
  return [
    { key: "name", label: "Stock name" },
    { key: "symbol", label: "Symbol" },
    { key: "close", label: "Close", numeric: true },
    { key: "change_pct", label: "% Chg", numeric: true },
    { key: "volume", label: "Volume", numeric: true },
    { key: "turnover50", label: "Avg turnover (Cr)", numeric: true, title: "50-day average of volume × close, in ₹ crore" },
    { key: "rs21", label: "RS-21", numeric: true, title: "Relative strength vs Nifty 50 over 21 sessions" },
    { key: "rs51", label: "RS-51", numeric: true, title: "Relative strength vs Nifty 50 over 51 sessions" },
    { key: "rs", label: `RS-${rsPeriod}`, numeric: true, title: `Relative strength vs Nifty 50 over ${rsPeriod} sessions` },
    { key: "zone", label: "Zone", title: ZONE_HELP },
  ];
}

const ZONE_HELP = [
  "Super Bullish: above EMA 50, and RS-21, RS-51 and RS-123 all positive",
  "Bullish: above EMA 50 and RS-21 positive",
  "Mild Bullish: above EMA 50 but RS-51 negative",
].join("\n");

const ZONE_CLASS: Record<Zone, string> = { "Super Bullish": "super", Bullish: "bull", "Mild Bullish": "mild" };

function ZoneBadge({ zone }: { zone?: Zone | null }) {
  return zone ? <span className={`sc-zone ${ZONE_CLASS[zone]}`}>{zone}</span> : <span className="muted">—</span>;
}

function RsCell({ value }: { value?: number | null }) {
  return <td className={`numeric ${tone(value)}`}>{value == null ? "—" : signedPercent(value * 100)}</td>;
}

function tone(value: number | null | undefined) {
  return value == null ? "muted" : value > 0 ? "positive" : value < 0 ? "negative" : "";
}

function formatTime(iso?: string | null) {
  if (!iso) return "";
  const stamp = new Date(iso);
  return Number.isNaN(stamp.getTime()) ? "" : stamp.toLocaleString("en-GB", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
}

/** "2026-12-04" -> "04 Dec". The tab already shows when the scan ran. */
function formatSession(session?: string | null) {
  if (!session) return "—";
  const day = new Date(`${session}T00:00:00`);
  return Number.isNaN(day.getTime()) ? session : day.toLocaleDateString("en-GB", { day: "2-digit", month: "short" });
}

/** Open this stock's option chain on the Option chain page. */
function openChain(match: ScanMatch) {
  localStorage.setItem("shiv-chain-underlying", JSON.stringify({ symbol: match.symbol, exchange: "NFO", label: match.symbol, kind: "stock" }));
  navigate("chain");
}

/** Old F&O results were saved before the flag existed: every stock on the F&O scan has futures. */
const hasFno = (match: ScanMatch, segment: ScanSegment) => match.fno ?? segment === "fno";

function initialSegment(): ScanSegment {
  const linked = location.hash.split("/")[2];                    // #/scanner/cash
  const saved = linked === "cash" || linked === "fno" || linked === "alpha" ? linked : localStorage.getItem(SEGMENT_KEY);
  return saved === "cash" || saved === "alpha" ? saved : "fno";
}

export function ScannerPage() {
  const { brokerId, openDialog, toast } = useStore();
  const [segment, setSegment] = useState<ScanSegment>(initialSegment);
  const [status, setStatus] = useState<ScannerStatus | null>(null);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<ScanSort>(() => sortFor(initialSegment()));
  const [signalFilter, setSignalFilter] = useState<SignalFilter>("today");
  const [fnoOnly, setFnoOnly] = useState(false);
  const [superOnly, setSuperOnly] = useState(() => localStorage.getItem(SUPER_KEY) === "1");
  const [busy, setBusy] = useState<"start" | "stop" | null>(null);
  const [, tick] = useState(0);
  const wasRunning = useRef<Partial<Record<ScanSegment, boolean>>>({});
  const segmentRef = useRef(segment);
  segmentRef.current = segment;

  const load = useCallback(async (signal?: AbortSignal) => {
    const asked = segmentRef.current;
    try {
      const next = await api<ScannerStatus>(`/api/scanner?segment=${asked}`, { signal, cache: "no-store" });
      if (asked !== segmentRef.current) return null;       // the tab changed while loading
      setStatus(next);
      setError("");
      return next;
    } catch (failure) {
      if ((failure as Error).name !== "AbortError") setError((failure as Error).message);
      return null;
    }
  }, []);

  const choose = (next: ScanSegment) => {
    if (next === segment) return;
    localStorage.setItem(SEGMENT_KEY, next);
    history.replaceState(null, "", `#/scanner/${next}`);
    segmentRef.current = next;
    setSegment(next);
    setStatus(null);
    setQuery("");
    setFnoOnly(false);
    setSort(sortFor(next));
  };

  const run = useCallback(async () => {
    setBusy("start");
    try {
      await postJson("/api/scanner/run", { brokerId, segment });
      await load();
    } catch (failure) {
      toast((failure as Error).message, "error");
    } finally {
      setBusy(null);
    }
  }, [brokerId, segment, load, toast]);

  const stop = useCallback(async () => {
    setBusy("stop");
    try {
      await postJson("/api/scanner/stop", { segment });
      await load();
    } catch (failure) {
      toast((failure as Error).message, "error");
    } finally {
      setBusy(null);
    }
  }, [segment, load, toast]);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load, segment]);

  // Poll while any scan runs (the other tab's too, for its badge); tell the user when one ends.
  const anyRunning = Boolean(status?.running || SEGMENTS.some(name => status?.segments?.[name]?.running));
  useEffect(() => {
    if (!anyRunning) return;
    const timer = setInterval(() => { void load(); tick(value => value + 1); }, POLL_MS);
    return () => clearInterval(timer);
  }, [anyRunning, load]);

  useEffect(() => {
    if (!status?.segments) return;
    for (const name of SEGMENTS) {
      const running = Boolean(status.segments[name]?.running);
      if (wasRunning.current[name] && !running) {
        const label = SEGMENT_INFO[name].tab;
        if (name === segment && status.error) {
          if (status.error === "Scan stopped") toast(`${label} scan stopped. The previous result is kept.`, "info");
          else toast(`${label} scan failed: ${status.error}`, "error");
        } else {
          toast(`${label} scan finished: ${status.segments[name]?.matches ?? 0} stocks`, "success");
        }
      }
      wasRunning.current[name] = running;
    }
  }, [status, segment, toast]);

  const info = SEGMENT_INFO[segment];
  const running = Boolean(status?.running);
  const otherRunning = SEGMENTS.find(name => name !== segment && status?.segments?.[name]?.running);
  const result = status?.result || null;
  const isAlpha = segment === "alpha";
  const pool = useMemo(() => {
    const signalTest = SIGNAL_FILTERS.find(item => item.value === signalFilter)!.test;
    return (result?.matches || []).filter(row => (!fnoOnly || hasFno(row, segment))
      && (isAlpha ? signalTest(row.signal) : (!superOnly || row.zone === "Super Bullish")));
  }, [result, fnoOnly, superOnly, segment, isAlpha, signalFilter]);
  const signalCount = (filter: SignalFilter) => {
    const test = SIGNAL_FILTERS.find(item => item.value === filter)!.test;
    return (result?.matches || []).filter(row => test(row.signal) && (!fnoOnly || hasFno(row, segment))).length;
  };
  // Each count reflects the other filter, so it says how many rows ticking this box will show.
  const superCount = (result?.matches || []).filter(row => row.zone === "Super Bullish" && (!fnoOnly || hasFno(row, segment))).length;
  const toggleSuper = (checked: boolean) => {
    localStorage.setItem(SUPER_KEY, checked ? "1" : "0");
    setSuperOnly(checked);
  };
  const rows = useMemo(() => visibleMatches(pool, query, sort), [pool, query, sort]);
  const headers = isAlpha ? ALPHA_COLUMNS : columns(result?.rsPeriod || 123);
  const percent = status ? scanProgress(status) : 0;
  const left = status && running ? secondsLeft(status) : null;
  const signalTest = SIGNAL_FILTERS.find(item => item.value === signalFilter)!.test;
  const fnoCount = segment === "cash" ? (result?.matches || []).filter(row => row.fno && (!superOnly || row.zone === "Super Bullish")).length
    : isAlpha ? (result?.matches || []).filter(row => row.fno && signalTest(row.signal)).length : 0;

  const download = () => {
    const blob = new Blob([isAlpha ? alphaCsv(rows) : matchesCsv(rows, result?.rsPeriod || 123)], { type: "text/csv;charset=utf-8" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = `scanner_${segment}_${result?.session || "latest"}.csv`;
    link.click();
    URL.revokeObjectURL(link.href);
  };

  return (
    <>
      <div className="page-head">
        <div>
          <p className="eyebrow">Market data</p>
          <h1>Scanner</h1>
          <p>{info.subtitle}</p>
        </div>
      </div>

      <section className="card" aria-label="Scan results">
        <div className="sc-tabs" role="tablist" aria-label="Segment">
          {SEGMENTS.map(name => {
            const summary = status?.segments?.[name];
            const selected = name === segment;
            return (
              <button key={name} type="button" role="tab" aria-selected={selected} className="sc-tab" onClick={() => choose(name)}>
                <span className="sc-tab-label">{SEGMENT_INFO[name].tab}</span>
                {summary?.running ? <Spinner /> : summary?.matches != null ? <span className="sc-tab-count">{summary.matches}</span> : null}
                <small>{summary?.running ? "Scanning…" : summary?.scannedAt ? `Scanned ${formatTime(summary.scannedAt)}` : name === "cash" ? "All NSE stocks" : name === "alpha" ? "ALPHA green buy / sell" : "Stocks with futures"}</small>
              </button>
            );
          })}
        </div>

        <div className="toolbar">
          <div className="left">
            <div className="search">
              <IconSearch size={15} />
              <input className="input" type="search" placeholder="Search stock or symbol" aria-label="Search scan results" value={query} onChange={event => setQuery(event.target.value)} />
            </div>
            {isAlpha && result ? (
              <div className="segmented" role="group" aria-label="Signal">
                {SIGNAL_FILTERS.map(item => (
                  <button key={item.value} type="button" aria-pressed={signalFilter === item.value} onClick={() => setSignalFilter(item.value)}>
                    {item.label} ({signalCount(item.value)})
                  </button>
                ))}
              </div>
            ) : null}
            {segment !== "fno" && result ? (
              <label className="sc-filter" title="Show only stocks that also trade in F&O">
                <input type="checkbox" checked={fnoOnly} onChange={event => setFnoOnly(event.target.checked)} />
                F&amp;O only ({fnoCount})
              </label>
            ) : null}
            {result && !isAlpha ? (
              <label className="sc-filter" title="Show only Super Bullish stocks: above EMA 50 with RS-21, RS-51 and RS-123 all positive">
                <input type="checkbox" checked={superOnly} onChange={event => toggleSuper(event.target.checked)} />
                <span className="sc-zone super">Super Bullish</span> ({superCount})
              </label>
            ) : null}
            {result ? (
              <span className="sc-meta">
                {fnoOnly || (superOnly && !isAlpha) || query || isAlpha ? <><strong>{rows.length}</strong> shown · </> : null}
                <strong>{result.matches.length}</strong> of {indianInteger(result.universe)} stocks
                {" "}· <span title={result.scannedAt ? `Scanned ${formatTime(result.scannedAt)}` : undefined}>session {formatSession(result.session)}</span>
              </span>
            ) : null}
          </div>
          <div className="right">
            {running ? (
              <>
                <div className="sc-progress" role="progressbar" aria-label="Scan progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}>
                  <Spinner />
                  <span>
                    {status!.stopping ? "Stopping…"
                      : status!.phase === "prices" ? `Checking today's prices of ${indianInteger(status!.total)} stocks…`
                      : `Scanning ${indianInteger(status!.done)}/${status!.total ? indianInteger(status!.total) : "…"}${left != null ? ` · ${durationText(left)} left` : ""}`}
                  </span>
                  <span className="track"><span className="bar" style={{ width: `${percent}%` }} /></span>
                </div>
                <button type="button" className="btn sm" onClick={stop} disabled={busy !== null || status!.stopping}>
                  {busy === "stop" ? <Spinner /> : <IconStop size={15} />}Stop
                </button>
              </>
            ) : (
              <>
                {result && rows.length ? (
                  <button type="button" className="btn ghost sm" onClick={download} title="Download the visible rows as a CSV file">
                    <IconDownload size={15} />CSV
                  </button>
                ) : null}
                <button type="button" className="btn primary sm" onClick={run} disabled={!brokerId || busy !== null || Boolean(otherRunning)}
                  title={otherRunning ? `Wait for the ${SEGMENT_INFO[otherRunning].tab} scan to finish` : `Takes ${info.duration}`}>
                  {busy === "start" ? <Spinner /> : <IconPlay size={15} />}{result ? `Run ${info.tab} scan again` : `Run ${info.tab} scan`}
                </button>
              </>
            )}
          </div>
        </div>

        {otherRunning && !running ? (
          <div className="card-body sc-alert"><Alert tone="info">{`The ${SEGMENT_INFO[otherRunning].tab} scan is running. Scans run one at a time; this one can start when it finishes.`}</Alert></div>
        ) : null}
        {status?.error && !running && status.error !== "Scan stopped" ? <div className="card-body sc-alert"><Alert>{`Last scan failed: ${status.error}`}</Alert></div> : null}
        {error ? <div className="card-body sc-alert"><Alert>{error}</Alert></div> : null}

        {!brokerId && !result ? (
          <div className="empty">
            <strong>No market data account</strong>
            <span>Initialize a Zerodha account to scan {info.universe}.</span>
            <button type="button" className="btn primary sm" onClick={() => openDialog({ kind: "broker", broker: "zerodha" })}><IconLink size={15} />Connect Zerodha</button>
          </div>
        ) : !status ? (
          <div className="empty"><Spinner /><span>Loading…</span></div>
        ) : !result ? (
          <div className="empty">
            <strong>{running ? `First ${info.tab} scan running` : `No ${info.tab} scan yet`}</strong>
            <span>
              {running
                ? `It takes ${info.duration}. You can switch tabs or pages: the scan keeps running.`
                : `Run the scan to list the ${info.universe} that pass every condition. It takes ${info.duration}.`}
            </span>
          </div>
        ) : (
          <div className="table-wrap" style={{ maxHeight: "calc(100vh - 380px)", minHeight: 220 }}>
            <table className="data sc-table" aria-label={`${info.universe} that pass the scan`}>
              <thead>
                <tr>
                  <th className="numeric sc-rank">#</th>
                  {headers.map(column => {
                    const active = sort.key === column.key;
                    return (
                      <th key={column.key} className={column.numeric ? "numeric" : undefined} title={column.title}
                        aria-sort={active ? (sort.direction === "asc" ? "ascending" : "descending") : "none"}>
                        <button type="button" onClick={() => setSort(current => nextSort(current, column.key))}>
                          {column.label}<span aria-hidden="true" style={{ opacity: active ? 1 : 0.35 }}>{active ? (sort.direction === "asc" ? "↑" : "↓") : "↕"}</span>
                        </button>
                      </th>
                    );
                  })}
                </tr>
              </thead>
              <tbody>
                {rows.length ? rows.map((row, index) => {
                  const fno = hasFno(row, segment);
                  const symbolCell = (
                    <td>
                      <span className="sc-symbol-cell">
                        {fno
                          ? <button type="button" className="sc-symbol" onClick={() => openChain(row)} title={`Open the ${row.symbol} option chain`}>{row.symbol}</button>
                          : <a className="sc-symbol" href={tradingViewUrl(row.symbol)} target="_blank" rel="noopener noreferrer" title={`Open ${row.symbol} on TradingView`}>{row.symbol}</a>}
                        {segment !== "fno" && fno ? <span className="sc-fno" title="Also trades in F&O: click the symbol for its option chain">F&amp;O</span> : null}
                        {row.held_by_bot ? <span className="sc-fno" title="Held by the ALPHA green paper bot">Bot</span> : null}
                        <a className="sc-chart" href={tradingViewUrl(row.symbol)} target="_blank" rel="noopener noreferrer"
                          title={`Open ${row.symbol} on TradingView (your layout)`} aria-label={`Open ${row.symbol} chart on TradingView`}>
                          <IconCandles size={15} />
                        </a>
                      </span>
                    </td>
                  );
                  if (isAlpha) {
                    const badge = row.signal ? SIGNAL_BADGE[row.signal] : null;
                    return (
                      <tr key={row.symbol}>
                        <td className="numeric muted sc-rank">{index + 1}</td>
                        <td className="sc-name">{row.name || row.symbol}</td>
                        {symbolCell}
                        <td>{badge ? <span className={badge.className}>{badge.label}</span> : "—"}</td>
                        <td className="numeric">{marketNumber(row.close)}</td>
                        <td className={`numeric ${tone(row.change_pct)}`}>{signedPercent(row.change_pct)}</td>
                        <td title={row.entry != null ? `Bought at ${marketNumber(row.entry)}` : undefined}>{row.signal === "BUY" ? "Today" : dayShort(row.since)}</td>
                        <td className={`numeric ${row.signal === "BUY" ? "muted" : tone(row.trade_pct)}`}>{row.signal === "BUY" ? "—" : signedPercent(row.trade_pct)}</td>
                        <td className="numeric" title="Sell on a close below this level">
                          {row.exit_level != null ? <>{marketNumber(row.exit_level)} <small className={(row.exit_gap_pct ?? 0) < 3 ? "negative" : "muted"}>{signedPercent(row.exit_gap_pct, 1)}</small></> : "—"}
                        </td>
                        <td className="numeric">{row.rsi == null ? "—" : row.rsi.toFixed(1)}</td>
                        <td className={`numeric ${tone(row.rs65)}`}>{row.rs65 == null ? "—" : signedPercent(row.rs65)}</td>
                      </tr>
                    );
                  }
                  return (
                    <tr key={row.symbol}>
                      <td className="numeric muted sc-rank">{index + 1}</td>
                      <td className="sc-name">{row.name || row.symbol}</td>
                      <td>
                        <span className="sc-symbol-cell">
                          {fno
                            ? <button type="button" className="sc-symbol" onClick={() => openChain(row)} title={`Open the ${row.symbol} option chain`}>{row.symbol}</button>
                            : <a className="sc-symbol" href={tradingViewUrl(row.symbol)} target="_blank" rel="noopener noreferrer" title={`Open ${row.symbol} on TradingView`}>{row.symbol}</a>}
                          {segment === "cash" && fno ? <span className="sc-fno" title="Also trades in F&O: click the symbol for its option chain">F&amp;O</span> : null}
                          <a className="sc-chart" href={tradingViewUrl(row.symbol)} target="_blank" rel="noopener noreferrer"
                            title={`Open ${row.symbol} on TradingView (your layout)`} aria-label={`Open ${row.symbol} chart on TradingView`}>
                            <IconCandles size={15} />
                          </a>
                        </span>
                      </td>
                      <td className="numeric">{marketNumber(row.close)}</td>
                      <td className={`numeric ${tone(row.change_pct)}`}>{signedPercent(row.change_pct)}</td>
                      <td className="numeric">{indianInteger(row.volume)}</td>
                      <td className="numeric">{crore(row.turnover50)}</td>
                      <RsCell value={row.rs21} />
                      <RsCell value={row.rs51} />
                      <RsCell value={row.rs} />
                      <td><ZoneBadge zone={row.zone} /></td>
                    </tr>
                  );
                }) : (
                  <tr><td colSpan={headers.length + 1} className="muted" style={{ textAlign: "center", padding: 28 }}>
                    {isAlpha && result.matches.length
                      ? signalFilter === "today" ? "No ALPHA green buy or sell today. Switch to Holding to see the stocks the strategy is in." : "No stock matches your search or filter."
                      : result.matches.length ? "No stock matches your search or filter." : `No ${info.universe.replace(/s$/, "")} passed every condition in this session.`}
                  </td></tr>
                )}
              </tbody>
            </table>
          </div>
        )}

        {result?.conditions?.length ? (
          <details className="sc-conditions">
            <summary>{isAlpha ? `ALPHA green rules · ${indianInteger(result.checked)} of ${indianInteger(result.universe)} stocks checked`
              : <>Scan conditions ({result.conditions.length}) · {segment === "cash" ? "every NSE stock and ETF" : "futures stocks only"} · zones</>}</summary>
            <ol>{result.conditions.map(condition => <li key={condition}>{condition}</li>)}</ol>
            {isAlpha ? null : result.checked != null ? (
              <p className="sc-note">
                {indianInteger(result.universe)} stocks checked on today's price first; {indianInteger(result.checked)} were up on the day and closed in the upper part of their range, and only those needed their daily history.
              </p>
            ) : null}
            {isAlpha ? null : <ul className="sc-zone-help">{ZONE_HELP.split("\n").map(line => {
              const [name, rule] = line.split(": ");
              return <li key={name}><ZoneBadge zone={name as Zone} /> {rule}</li>;
            })}</ul>}
          </details>
        ) : null}
      </section>
    </>
  );
}
