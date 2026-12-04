import { useCallback, useEffect, useMemo, useState } from "react";
import { navigate } from "../App";
import { IconLink, IconPlay, IconSearch } from "../components/icons";
import { Alert, Spinner } from "../components/ui";
import { api, postJson } from "../lib/api";
import { marketNumber } from "../lib/format";
import {
  DEFAULT_SORT, crore, indianInteger, nextSort, scanProgress, signedPercent, visibleMatches,
  type ScanMatch, type ScanSortKey, type ScannerStatus, type Zone,
} from "../lib/scanner";
import { useStore } from "../state/store";

interface Column { key: ScanSortKey; label: string; numeric?: boolean; title?: string }

const POLL_MS = 1000;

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

/** Open this stock's option chain on the Option chain page. */
function openChain(match: ScanMatch) {
  localStorage.setItem("shiv-chain-underlying", JSON.stringify({ symbol: match.symbol, exchange: "NFO", label: match.symbol, kind: "stock" }));
  navigate("chain");
}

export function ScannerPage() {
  const { brokerId, openDialog, toast } = useStore();
  const [status, setStatus] = useState<ScannerStatus | null>(null);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState(DEFAULT_SORT);
  const [starting, setStarting] = useState(false);

  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      const next = await api<ScannerStatus>("/api/scanner", { signal, cache: "no-store" });
      setStatus(next);
      setError("");
      return next;
    } catch (failure) {
      if ((failure as Error).name !== "AbortError") setError((failure as Error).message);
      return null;
    }
  }, []);

  const run = useCallback(async () => {
    setStarting(true);
    try {
      await postJson("/api/scanner/run", { brokerId });
      await load();
    } catch (failure) {
      toast((failure as Error).message, "error");
    } finally {
      setStarting(false);
    }
  }, [brokerId, load, toast]);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  // Poll while a scan runs; tell the user when it ends.
  const running = Boolean(status?.running);
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(async () => {
      const next = await load();
      if (next && !next.running) {
        if (next.error) toast(`Scan failed: ${next.error}`, "error");
        else toast(`Scan finished: ${next.result?.matches.length ?? 0} stocks`, "success");
      }
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [running, load, toast]);

  const result = status?.result || null;
  const rows = useMemo(() => visibleMatches(result?.matches || [], query, sort), [result, query, sort]);
  const headers = columns(result?.rsPeriod || 123);
  const percent = status ? scanProgress(status) : 0;

  return (
    <>
      <div className="page-head">
        <div>
          <p className="eyebrow">Market data</p>
          <h1>Scanner</h1>
          <p>F&amp;O stocks in an uptrend that closed strong today, on daily candles.</p>
        </div>
      </div>

      <section className="card" aria-label="Scan results">
        <div className="toolbar">
          <div className="left">
            <div className="search">
              <IconSearch size={15} />
              <input className="input" type="search" placeholder="Search stock or symbol" aria-label="Search scan results" value={query} onChange={event => setQuery(event.target.value)} />
            </div>
            {result ? (
              <span className="sc-meta">
                <strong>{result.matches.length}</strong> of {result.universe} F&amp;O stocks · session {result.session || "—"}
                {result.scannedAt ? <> · scanned {formatTime(result.scannedAt)}</> : null}
              </span>
            ) : null}
          </div>
          <div className="right">
            {running ? (
              <div className="sc-progress" role="progressbar" aria-label="Scan progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}>
                <Spinner />
                <span>Scanning {status!.done}/{status!.total || "…"}</span>
                <span className="track"><span className="bar" style={{ width: `${percent}%` }} /></span>
              </div>
            ) : null}
            <button type="button" className="btn primary sm" onClick={run} disabled={!brokerId || running || starting}>
              {starting ? <Spinner /> : <IconPlay size={15} />}{result ? "Run scan again" : "Run scan"}
            </button>
          </div>
        </div>

        {status?.error && !running ? <div className="card-body sc-alert"><Alert>{`Last scan failed: ${status.error}`}</Alert></div> : null}
        {error ? <div className="card-body sc-alert"><Alert>{error}</Alert></div> : null}

        {!brokerId && !result ? (
          <div className="empty">
            <strong>No market data account</strong>
            <span>Initialize a Zerodha account to scan F&amp;O stocks.</span>
            <button type="button" className="btn primary sm" onClick={() => openDialog({ kind: "broker", broker: "zerodha" })}><IconLink size={15} />Connect Zerodha</button>
          </div>
        ) : !status ? (
          <div className="empty"><Spinner /><span>Loading…</span></div>
        ) : !result ? (
          <div className="empty">
            <strong>{running ? "First scan running" : "No scan yet"}</strong>
            <span>{running ? "Checking every F&O stock. This takes about a minute and a half." : "Run the scan to list the stocks that pass every condition."}</span>
          </div>
        ) : (
          <div className="table-wrap" style={{ maxHeight: "calc(100vh - 330px)", minHeight: 220 }}>
            <table className="data sc-table" aria-label="Stocks that pass the scan">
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
                {rows.length ? rows.map((row, index) => (
                  <tr key={row.symbol}>
                    <td className="numeric muted sc-rank">{index + 1}</td>
                    <td className="sc-name">{row.name || row.symbol}</td>
                    <td>
                      <button type="button" className="sc-symbol" onClick={() => openChain(row)} title={`Open the ${row.symbol} option chain`}>{row.symbol}</button>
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
                )) : (
                  <tr><td colSpan={headers.length + 1} className="muted" style={{ textAlign: "center", padding: 28 }}>
                    {result.matches.length ? "No stock matches your search." : "No F&O stock passed every condition in this session."}
                  </td></tr>
                )}
              </tbody>
            </table>
          </div>
        )}

        {result?.conditions?.length ? (
          <details className="sc-conditions">
            <summary>Scan conditions ({result.conditions.length}) · futures stocks only · zones</summary>
            <ol>{result.conditions.map(condition => <li key={condition}>{condition}</li>)}</ol>
            <ul className="sc-zone-help">{ZONE_HELP.split("\n").map(line => {
              const [name, rule] = line.split(": ");
              return <li key={name}><ZoneBadge zone={name as Zone} /> {rule}</li>;
            })}</ul>
          </details>
        ) : null}
      </section>
    </>
  );
}
