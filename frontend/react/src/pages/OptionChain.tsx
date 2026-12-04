import { Fragment, useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { IconLink, IconSearch } from "../components/icons";
import { Alert, Segmented, Spinner } from "../components/ui";
import { api } from "../lib/api";
import { indexScripts } from "../lib/env";
import { marketNumber, strikeLabel } from "../lib/format";
import {
  atmIv, compactVolume, formatGreek, isItm, maxOi, oiLakh, putCallRatio, searchUnderlyings, spotMarkerIndex, syntheticFuture,
  type ChainSide, type Underlying,
} from "../lib/optionChain";
import type { ChainLeg, OptionChainData, PriceChange } from "../lib/types";
import { useStore } from "../state/store";

type View = "greeks" | "ltp";
interface Column { key: string; label: string; cell: (leg: ChainLeg, side: ChainSide, scale: number) => ReactNode; className?: string }

const REFRESH_MS = 5000;

function Change({ value }: { value?: PriceChange | null }) {
  if (!value) return <span className="muted">—</span>;
  const tone = value.percent > 0 ? "positive" : value.percent < 0 ? "negative" : "neutral";
  return <span className={tone}>{value.percent > 0 ? "+" : ""}{value.percent.toFixed(2)}%</span>;
}

/** OI value with a bar that grows away from the strike column. */
function OiCell({ leg, side, scale }: { leg: ChainLeg; side: ChainSide; scale: number }) {
  const width = scale > 0 && leg.oi ? Math.max(2, (Number(leg.oi) / scale) * 100) : 0;
  return (
    <div className={`oc-oi ${side}`}>
      <span className="value">{oiLakh(leg.oi)}</span>
      <span className="track"><span className="bar" style={{ width: `${width}%` }} /></span>
    </div>
  );
}

const GREEK = (key: "gamma" | "vega" | "theta" | "delta" | "iv", label: string): Column =>
  ({ key, label, cell: leg => formatGreek[key](leg[key]) });
const OI: Column = { key: "oi", label: "OI (lakh)", className: "oc-oi-col", cell: (leg, side, scale) => <OiCell leg={leg} side={side} scale={scale} /> };
const LTP: Column = { key: "ltp", label: "LTP", className: "oc-ltp", cell: leg => marketNumber(leg.ltp) };
const CHANGE: Column = { key: "change", label: "Chg %", cell: leg => <Change value={leg.change} /> };
const VOLUME: Column = { key: "volume", label: "Volume", cell: leg => compactVolume(leg.volume) };

/** Call columns read left to right towards the strike; puts mirror them. */
const CALL_COLUMNS: Record<View, Column[]> = {
  greeks: [GREEK("gamma", "Gamma"), GREEK("vega", "Vega"), GREEK("theta", "Theta"), GREEK("delta", "Delta"), OI, LTP],
  ltp: [VOLUME, GREEK("iv", "IV"), OI, CHANGE, LTP],
};

const STORAGE_KEY = "shiv-chain-underlying";

/** The indices the page knows without asking the server, so the search works before the full list loads. */
function knownIndices(): Underlying[] {
  return Object.values(indexScripts()).map(info => ({ symbol: info.underlying, exchange: info.exchange, label: info.label, kind: "index" as const }));
}

function savedUnderlying(): Underlying {
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || "null");
    if (saved?.symbol && /^(NFO|BFO)$/.test(saved.exchange)) return saved;
  } catch { /* fall through to the default */ }
  return knownIndices().find(item => item.symbol === "NIFTY") || knownIndices()[0];
}

export function OptionChainPage() {
  const { brokerId, openDialog } = useStore();
  const [underlying, setUnderlying] = useState<Underlying>(savedUnderlying);
  const [expiry, setExpiry] = useState("");
  const [width, setWidth] = useState(15);
  const [view, setView] = useState<View>("greeks");
  const [chain, setChain] = useState<OptionChainData | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [updatedAt, setUpdatedAt] = useState<Date | null>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const centred = useRef("");

  // Load now, then refresh every five seconds while the tab is visible. A slow reply never overlaps the next one.
  useEffect(() => {
    if (!brokerId) return;
    let cancelled = false;
    let busy = false;
    let controller: AbortController | null = null;
    const load = async (first: boolean) => {
      if (busy || (!first && document.hidden)) return;
      busy = true;
      if (first) setLoading(true);
      controller = new AbortController();
      try {
        const query = new URLSearchParams({
          underlying: underlying.symbol, exchange: underlying.exchange, brokerId: String(brokerId), strikes: String(width), expiry,
        });
        const result = await api<OptionChainData>(`/api/option-chain?${query}`, { signal: controller.signal, cache: "no-store" });
        if (cancelled) return;
        setChain(result);
        setError("");
        setUpdatedAt(new Date());
      } catch (failure) {
        if (!cancelled && (failure as Error).name !== "AbortError") setError((failure as Error).message);
      } finally {
        busy = false;
        if (!cancelled && first) setLoading(false);
      }
    };
    void load(true);
    const timer = setInterval(() => void load(false), REFRESH_MS);
    return () => { cancelled = true; controller?.abort(); clearInterval(timer); };
  }, [brokerId, underlying, expiry, width]);

  // Centre the ATM strike once per index and expiry, not on every refresh.
  useLayoutEffect(() => {
    const wrap = wrapRef.current;
    const key = chain ? `${chain.index}|${chain.expiry}|${width}` : "";
    if (!wrap || !chain || centred.current === key) return;
    const atm = wrap.querySelector<HTMLElement>("tr.atm");
    if (atm) wrap.scrollTop = atm.offsetTop - wrap.clientHeight / 2 + atm.offsetHeight / 2;
    centred.current = key;
  }, [chain, width]);

  const changeUnderlying = (next: Underlying) => {
    if (next.symbol === underlying.symbol && next.exchange === underlying.exchange) return;
    localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    setUnderlying(next);
    setExpiry("");
    setChain(null);
    setError("");
  };
  const changeExpiry = (value: string) => {
    setExpiry(value);
    setChain(current => (current ? { ...current, rows: [] } : current));
  };

  const rows = chain?.rows || [];
  const spot = chain?.spot || 0;
  const callColumns = CALL_COLUMNS[view];
  const putColumns = [...callColumns].reverse();
  const scale = { call: maxOi(rows, "call"), put: maxOi(rows, "put") };
  const marker = spotMarkerIndex(rows, spot);
  const columnCount = callColumns.length * 2 + 1;
  const lotSize = rows.find(row => row.atm)?.call.lotSize;
  const pcr = putCallRatio(rows);
  const synthetic = syntheticFuture(rows);
  const iv = atmIv(rows);

  const legCells = (leg: ChainLeg, side: ChainSide, strike: number) => {
    const itm = spot > 0 && isItm(strike, spot, side);
    return (side === "call" ? callColumns : putColumns).map(column => (
      <td key={`${side}-${column.key}`} className={`numeric ${side}${itm ? " itm" : ""} ${column.className || ""}`}>{column.cell(leg, side, scale[side])}</td>
    ));
  };

  return (
    <>
      <div className="page-head">
        <div>
          <p className="eyebrow">Market data</p>
          <h1>Option chain</h1>
          <p>Live prices, open interest and Greeks around the at-the-money strike.</p>
        </div>
      </div>

      <section className="card" aria-label="Option chain">
        <div className="toolbar">
          <div className="left">
            <UnderlyingSearch value={underlying} chain={chain} brokerId={brokerId} onSelect={changeUnderlying} />
            <label className="oc-control">
              <span>Expiry</span>
              <select className="input" value={expiry || chain?.expiry || ""} disabled={!chain?.expiries?.length} onChange={event => changeExpiry(event.target.value)}>
                {(chain?.expiries || []).length ? chain!.expiries.map(value => <option key={value} value={value}>{value}</option>) : <option value="">{loading ? "Loading…" : "—"}</option>}
              </select>
            </label>
            <label className="oc-control">
              <span>Strikes</span>
              <select className="input" value={width} onChange={event => setWidth(Number(event.target.value))}>
                {[10, 15, 20, 30].map(value => <option key={value} value={value}>±{value}</option>)}
              </select>
            </label>
          </div>
          <div className="right">
            <Segmented label="Columns" value={view} onChange={setView} options={[{ value: "greeks", label: "Greeks" }, { value: "ltp", label: "LTP & OI" }]} />
            <span className="oc-updated" aria-live="off">
              {loading ? <><Spinner /> Loading</> : updatedAt ? <><span className="dot good pulse" />Updated {updatedAt.toLocaleTimeString("en-GB", { hourCycle: "h23" })}</> : null}
            </span>
          </div>
        </div>

        {chain ? (
          <div className="oc-stats">
            <div><span>{chain.label}</span><strong>{marketNumber(chain.spot)}</strong><Change value={chain.spotChange} /></div>
            <div><span>Synthetic future</span><strong>{synthetic == null ? "—" : marketNumber(synthetic)}</strong></div>
            <div><span>India VIX</span><strong>{chain.vix == null ? "—" : marketNumber(chain.vix)}</strong><Change value={chain.vixChange} /></div>
            <div><span>ATM IV</span><strong>{iv == null ? "—" : `${iv.toFixed(1)}%`}</strong></div>
            <div><span>PCR (OI)</span><strong>{pcr == null ? "—" : pcr.toFixed(2)}</strong></div>
            <div><span>Lot size</span><strong>{lotSize ?? "—"}</strong></div>
          </div>
        ) : null}

        {!brokerId ? (
          <div className="empty">
            <strong>No market data account</strong>
            <span>Initialize a Zerodha account to load the option chain.</span>
            <button type="button" className="btn primary sm" onClick={() => openDialog({ kind: "broker", broker: "zerodha" })}><IconLink size={15} />Connect Zerodha</button>
          </div>
        ) : error && !rows.length ? (
          <div className="card-body"><Alert>{error}</Alert></div>
        ) : (
          <div className="oc-wrap" ref={wrapRef}>
            {error ? <div className="oc-stale"><Alert tone="warn">{`Showing the last prices. ${error}`}</Alert></div> : null}
            <table className="oc">
              <thead>
                <tr className="oc-sides">
                  <th colSpan={callColumns.length} className="call-side">Calls</th>
                  <th className="strike" />
                  <th colSpan={putColumns.length} className="put-side">Puts</th>
                </tr>
                <tr>
                  {callColumns.map(column => <th key={`c-${column.key}`} className="numeric">{column.label}</th>)}
                  <th className="strike">Strike</th>
                  {putColumns.map(column => <th key={`p-${column.key}`} className="numeric">{column.label}</th>)}
                </tr>
              </thead>
              <tbody>
                {rows.length ? rows.map((row, index) => (
                  <Fragment key={row.strike}>
                    {index === marker ? <SpotRow columns={columnCount} chain={chain!} /> : null}
                    <tr className={row.atm ? "atm" : undefined}>
                      {legCells(row.call, "call", row.strike)}
                      <td className="strike">{strikeLabel(row.strike)}</td>
                      {legCells(row.put, "put", row.strike)}
                    </tr>
                  </Fragment>
                )) : (
                  <tr><td colSpan={columnCount}><div className="empty"><Spinner /><span>Loading option chain…</span></div></td></tr>
                )}
                {rows.length && marker === rows.length ? <SpotRow columns={columnCount} chain={chain!} /> : null}
              </tbody>
            </table>
          </div>
        )}
        {chain ? (
          <p className="oc-note">
            Shaded cells are in the money. OI in lakh. IV and Greeks are calculated from the last traded price
            (Black-Scholes, 6.5% rate). Refreshes every {REFRESH_MS / 1000} seconds.
          </p>
        ) : null}
      </section>
    </>
  );
}

/** Search box for any F&O underlying. Closed, it shows the selected symbol with its spot price and change. */
function UnderlyingSearch({ value, chain, brokerId, onSelect }: {
  value: Underlying; chain: OptionChainData | null; brokerId: number | null; onSelect: (item: Underlying) => void;
}) {
  const [list, setList] = useState<Underlying[]>(knownIndices);
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const listId = useId();

  // The full list of F&O underlyings comes from the instrument master; the server caches it.
  useEffect(() => {
    if (!brokerId) return;
    let cancelled = false;
    api<{ underlyings: Underlying[] }>(`/api/option-chain/underlyings?brokerId=${brokerId}`)
      .then(result => { if (!cancelled && result.underlyings?.length) setList(result.underlyings); })
      .catch(() => { /* the known indices stay searchable */ });
    return () => { cancelled = true; };
  }, [brokerId]);

  const results = open ? searchUnderlyings(list, query) : [];
  const shown = chain && chain.underlying === value.symbol ? chain : null;

  const choose = (item: Underlying | undefined) => {
    if (!item) return;
    onSelect(item);
    setOpen(false);
    setQuery("");
    inputRef.current?.blur();
  };

  return (
    <div className="oc-search">
      <IconSearch size={16} />
      <input
        ref={inputRef}
        className="input"
        role="combobox"
        aria-label="Search index or stock"
        aria-expanded={open}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={open && results[active] ? `${listId}-${active}` : undefined}
        placeholder={open ? "Search index or stock" : ""}
        value={open ? query : ""}
        onFocus={() => { setOpen(true); setActive(0); }}
        onBlur={() => { setOpen(false); setQuery(""); }}
        onChange={event => { setQuery(event.target.value); setActive(0); }}
        onKeyDown={event => {
          if (event.key === "ArrowDown") { event.preventDefault(); setActive(index => Math.min(index + 1, results.length - 1)); }
          else if (event.key === "ArrowUp") { event.preventDefault(); setActive(index => Math.max(index - 1, 0)); }
          else if (event.key === "Enter") { event.preventDefault(); choose(results[active]); }
          else if (event.key === "Escape") { event.preventDefault(); inputRef.current?.blur(); }
        }}
      />
      {!open ? (
        <span className="oc-search-value" aria-hidden="true">
          <strong>{value.symbol}</strong>
          {shown ? <><span className="num">{marketNumber(shown.spot)}</span><Change value={shown.spotChange} /></> : null}
        </span>
      ) : null}
      {open ? (
        <ul className="oc-search-list" id={listId} role="listbox" aria-label="Underlyings">
          {results.length ? results.map((item, index) => (
            <li key={`${item.symbol}-${item.exchange}`} id={`${listId}-${index}`} role="option" aria-selected={index === active}
              className={index === active ? "active" : undefined}
              onMouseDown={event => { event.preventDefault(); choose(item); }} onMouseEnter={() => setActive(index)}>
              <strong>{item.symbol}</strong>
              {item.label !== item.symbol ? <span className="muted">{item.label}</span> : null}
              <span className={`badge ${item.kind === "index" ? "accent" : ""}`}>{item.kind === "index" ? "Index" : item.exchange}</span>
            </li>
          )) : <li className="empty-option">No F&amp;O underlying matches “{query}”.</li>}
        </ul>
      ) : null}
    </div>
  );
}

function SpotRow({ columns, chain }: { columns: number; chain: OptionChainData }) {
  return (
    <tr className="oc-spot" aria-label={`Spot ${marketNumber(chain.spot)}`}>
      <td colSpan={columns}><span>{chain.underlying} {marketNumber(chain.spot)}</span></td>
    </tr>
  );
}
