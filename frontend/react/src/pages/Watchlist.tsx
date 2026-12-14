import { useEffect, useState } from "react";
import { IconBell, IconCandles, IconDownload, IconEdit, IconHeart, IconPlus, IconSearch, IconStar, IconTrash, IconTrend, IconTrendDown } from "../components/icons";
import { Alert, Field, Overlay, Segmented, Spinner } from "../components/ui";
import { api, downloadBlob, postJson } from "../lib/api";
import { exchangeDay, marketNumber, pnlTone } from "../lib/format";
import { parseIst, timeLabel } from "../lib/paperbot";
import { tradingViewUrl } from "../lib/scanner";
import type { CatalogItem } from "../lib/types";
import {
  alertText, filterItems, isTriggered, levelError, levelToPercent, percentToLevel, watchlistCsv,
  type AlertSide, type Freq, type WatchFilter, type WatchItem, type WatchState,
} from "../lib/watchlist";
import { useStore } from "../state/store";

const NOTES_MAX = 200;
const PRICE_TIMEOUT_MS = 8000;
const compact = (value: number) => new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 2 }).format(value);

// ---------------------------------------------------------------- add / edit

interface Picked { symbol: string; name: string }

function StockSearch({ taken, onPick }: { taken: Set<string>; onPick: (stock: Picked) => void }) {
  const [query, setQuery] = useState("");
  const [result, setResult] = useState<{ query: string; items: CatalogItem[]; error: string }>({ query: "", items: [], error: "" });
  const [active, setActive] = useState(0);
  const text = query.trim();
  useEffect(() => {
    if (!text) return;
    let alive = true;
    const timer = setTimeout(() => {
      api<{ symbols: CatalogItem[] }>(`/api/instruments/search?exchange=NSE&category=EQ&q=${encodeURIComponent(text)}`)
        .then(reply => { if (alive) { setResult({ query: text, items: reply.symbols.slice(0, 12), error: "" }); setActive(0); } })
        .catch(failure => { if (alive) setResult({ query: text, items: [], error: (failure as Error).message }); });
    }, 200);
    return () => { alive = false; clearTimeout(timer); };
  }, [text]);
  const items = text ? result.items : [];
  const pick = (item?: CatalogItem) => { if (item && !taken.has(item.symbol)) onPick({ symbol: item.symbol, name: item.name || "" }); };
  return (
    <div className="combo wl-search">
      <IconSearch size={16} />
      <input className="input" data-autofocus role="combobox" aria-label="Search stocks" aria-expanded={Boolean(text)} aria-controls="wl-options"
        aria-activedescendant={items[active] ? `wl-option-${active}` : undefined}
        placeholder="Search by name or symbol, e.g. BAJFINANCE" value={query} onChange={event => setQuery(event.target.value)}
        onKeyDown={event => {
          if (event.key === "ArrowDown") { event.preventDefault(); setActive(value => Math.min(value + 1, items.length - 1)); }
          if (event.key === "ArrowUp") { event.preventDefault(); setActive(value => Math.max(value - 1, 0)); }
          if (event.key === "Enter") { event.preventDefault(); pick(items[active]); }
          if (event.key === "Escape" && text) setQuery("");
        }} />
      {text ? (
        <div className="combo-list wl-options" id="wl-options" role="listbox">
          {items.map((item, index) => (
            <button key={item.symbol} id={`wl-option-${index}`} type="button" role="option" tabIndex={-1} aria-selected={index === active} disabled={taken.has(item.symbol)} onClick={() => pick(item)}>
              <strong>{item.symbol}</strong><small>{taken.has(item.symbol) ? "Already in your watchlist" : item.name || "NSE"}</small>
            </button>
          ))}
          {!items.length ? <p className="menu-empty">{result.query !== text ? "Searching…" : result.error || `No NSE stock matches “${text}”.`}</p> : null}
        </div>
      ) : null}
    </div>
  );
}

function StockDialog({ item, taken, onClose, onSaved }: { item: WatchItem | null; taken: Set<string>; onClose: () => void; onSaved: () => void }) {
  const { brokerId, toast } = useStore();
  const [stock, setStock] = useState<Picked | null>(item);
  const [price, setPrice] = useState<number | null>(item?.price ?? null);
  const [levels, setLevels] = useState({ above: item?.above ? String(item.above) : "", below: item?.below ? String(item.below) : "" });
  const [percents, setPercents] = useState({ above: levelToPercent(levels.above, price, "above"), below: levelToPercent(levels.below, price, "below") });
  const [freq, setFreq] = useState<Freq>(item?.freq || "every");
  const [notes, setNotes] = useState(item?.notes || "");
  const [error, setError] = useState("");
  const [priceError, setPriceError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [saving, setSaving] = useState(false);

  const symbol = stock?.symbol;
  useEffect(() => {
    if (item || !symbol) return;
    let alive = true;
    setPrice(null);
    setPriceError("");
    api<{ price: number }>(`/api/watchlist/price?symbol=${encodeURIComponent(symbol)}${brokerId ? `&brokerId=${brokerId}` : ""}`, { signal: AbortSignal.timeout(PRICE_TIMEOUT_MS) })
      .then(reply => {
        if (!alive) return;
        setPrice(reply.price);
        // Rupee levels typed while the price was loading get their percentages now.
        setLevels(current => {
          setPercents({ above: levelToPercent(current.above, reply.price, "above"), below: levelToPercent(current.below, reply.price, "below") });
          return current;
        });
      })
      .catch(failure => { if (alive) setPriceError((failure as Error).name === "TimeoutError" ? "The price is taking too long to load." : (failure as Error).message); });
    return () => { alive = false; };
  }, [symbol, item, brokerId, attempt]);

  const setLevel = (side: AlertSide, value: string) => {
    setLevels(current => ({ ...current, [side]: value }));
    setPercents(current => ({ ...current, [side]: levelToPercent(value, price, side) }));
  };
  const setPercent = (side: AlertSide, value: string) => {
    setPercents(current => ({ ...current, [side]: value }));
    setLevels(current => ({ ...current, [side]: percentToLevel(value, price, side) }));
  };
  const levelsChanged = !item || levels.above !== String(item.above ?? "") || levels.below !== String(item.below ?? "") || freq !== item.freq;
  const problem = levelsChanged ? levelError(levels.above, levels.below, price) : "";
  const ready = Boolean(stock) && !problem;      // the server checks the levels against the price again

  const save = async () => {
    if (!stock || !ready || saving) return;
    setSaving(true);
    setError("");
    try {
      const body = { brokerId, symbol: stock.symbol, name: stock.name, above: levels.above, below: levels.below, freq, notes };
      await (item ? postJson(`/api/watchlist/${item.id}`, body, "PUT") : postJson("/api/watchlist", body));
      toast(item ? `${stock.symbol} updated.` : `${stock.symbol} added to your watchlist.`, "success");
      onSaved();
      onClose();
    } catch (failure) {
      setError((failure as Error).message);
      setSaving(false);
    }
  };

  return (
    <Overlay title={item ? `Edit ${item.symbol}` : "Add to watchlist"} subtitle={item ? item.name : "Follow a stock and get told when it reaches your price."}
      onClose={onClose} closable={!saving} onSubmit={event => { event.preventDefault(); void save(); }}
      footer={(
        <>
          <button type="button" className="btn" onClick={onClose} disabled={saving}>Cancel</button>
          <button type="submit" className="btn primary" disabled={!ready || saving}>{saving ? <Spinner /> : <IconHeart size={15} />}{item ? "Save changes" : "Add to watchlist"}</button>
        </>
      )}>
      {stock ? (
        <div className="wl-picked">
          <span className="wl-avatar" aria-hidden="true">{stock.symbol.slice(0, 2)}</span>
          <div><strong>{stock.symbol}</strong><small>{stock.name || "NSE"}</small></div>
          <b className="num">{price ? `₹${marketNumber(price)}` : priceError || item ? "—" : <Spinner />}</b>
          {item ? null : <button type="button" className="btn ghost sm" onClick={() => { setStock(null); setPrice(null); setError(""); setPriceError(""); setLevels({ above: "", below: "" }); setPercents({ above: "", below: "" }); }}>Change</button>}
        </div>
      ) : <StockSearch taken={taken} onPick={setStock} />}

      {stock && priceError ? (
        <Alert tone="warn">{priceError} You can still set alerts in rupees. <button type="button" className="db-link" onClick={() => setAttempt(value => value + 1)}>Try again</button></Alert>
      ) : null}

      <fieldset className="wl-levels" disabled={!stock}>
        <legend>Price alerts <span className="muted">(optional)</span></legend>
        {(["above", "below"] as const).map(side => (
          <div key={side} className={`wl-level ${side}`}>
            <span>{side === "above" ? "▲ Goes above" : "▼ Falls below"}</span>
            <label><span>₹</span><input className="input" inputMode="decimal" aria-label={`Alert ${side} price in rupees`} placeholder="Price" value={levels[side]} onChange={event => setLevel(side, event.target.value)} /></label>
            <label><input className="input" inputMode="decimal" aria-label={`Alert ${side} in percent from the current price`} placeholder="Percent" disabled={!price} title={price ? undefined : "Needs the live price"} value={percents[side]} onChange={event => setPercent(side, event.target.value)} /><span>%</span></label>
          </div>
        ))}
        <div className="wl-freq">
          <Segmented<Freq> label="How often to alert" value={freq} onChange={setFreq} options={[{ value: "every", label: "Every time" }, { value: "once", label: "Only once" }]} />
          <small className="muted">{freq === "every" ? "Alerts each time the price crosses a level." : "Stops after the first alert."}</small>
        </div>
      </fieldset>

      <Field label={`Notes (optional) · ${notes.length}/${NOTES_MAX}`}>
        <textarea className="textarea wl-note-input" rows={3} maxLength={NOTES_MAX} placeholder="Why you are watching it, target, stop-loss…" value={notes} onChange={event => setNotes(event.target.value)} />
      </Field>
      {problem || error ? <Alert>{problem || error}</Alert> : null}
    </Overlay>
  );
}

// ---------------------------------------------------------------- table parts

function AlertCell({ item }: { item: WatchItem }) {
  if (!item.above && !item.below) return <span className="muted">No alert</span>;
  const away = (level: number) => item.price ? `${Math.abs((level / item.price - 1) * 100).toFixed(1)}% from the price` : "";
  return (
    <>
      {item.above ? <span className="wl-line positive" title={away(item.above)}>₹{marketNumber(item.above)} <small>Above</small></span> : null}
      {item.below ? <span className="wl-line negative" title={away(item.below)}>₹{marketNumber(item.below)} <small>Below</small></span> : null}
    </>
  );
}

function ChangeCell({ item }: { item: WatchItem }) {
  if (item.change == null || item.changePct == null) return <span className="muted">—</span>;
  const sign = item.change > 0 ? "+" : item.change < 0 ? "−" : "";
  return (
    <div className={pnlTone(item.change)}>
      <span className="wl-line">{item.change > 0 ? <IconTrend size={13} /> : item.change < 0 ? <IconTrendDown size={13} /> : null} {Math.abs(item.changePct).toFixed(2)}%</span>
      <small className="wl-sub">{sign}₹{marketNumber(Math.abs(item.change))}</small>
    </div>
  );
}

function StatusCell({ item }: { item: WatchItem }) {
  if (!item.above && !item.below) return <span className="badge">Watching</span>;
  const title = item.hits ? `Triggered ${item.hits} time${item.hits === 1 ? "" : "s"}` : "Not triggered yet";
  return isTriggered(item) ? <span className="badge wl-hit" title={title}>Triggered</span> : <span className="badge accent" title={title}>Active</span>;
}

function NotificationButton() {
  const [permission, setPermission] = useState(() => "Notification" in window ? Notification.permission : "denied");
  if (permission !== "default") return null;
  return <button type="button" className="db-link" onClick={() => void Notification.requestPermission().then(setPermission)}>Turn on browser notifications</button>;
}

// ---------------------------------------------------------------- page

export function WatchlistPage({ watch }: { watch: WatchState }) {
  const { confirm, toast } = useStore();
  const { list, error, reload } = watch;
  const [dialog, setDialog] = useState<{ item: WatchItem | null } | null>(null);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<WatchFilter>("all");
  const items = list?.items || [];
  const shown = filterItems(items, query, filter);
  const today = exchangeDay();
  const alertsToday = (list?.alerts || []).filter(alert => alert.time.slice(0, 10) === today).length;
  const weekStart = exchangeDay(new Date(Date.now() - 6 * 86400000));
  const addedThisWeek = items.filter(item => item.added.slice(0, 10) >= weekStart).length;
  const up = items.filter(item => (item.change ?? 0) > 0).length;

  const remove = async (item: WatchItem) => {
    if (!await confirm({ title: `Remove ${item.symbol}?`, message: "Its alerts and notes are removed too.", confirmLabel: "Remove", danger: true })) return;
    try {
      await api(`/api/watchlist/${item.id}`, { method: "DELETE" });
      await reload();
    } catch (failure) { toast((failure as Error).message); }
  };
  const exportCsv = () => downloadBlob(new Blob(["﻿", watchlistCsv(shown)], { type: "text/csv;charset=utf-8" }), `watchlist-${today}.csv`);
  const addButton = <button type="button" className="btn primary wl-add" disabled={!list} onClick={() => setDialog({ item: null })}><IconPlus size={16} />Add Stock</button>;

  return (
    <>
      <div className="page-head">
        <div><h1>Watchlist Analysis</h1><p>Monitor your tracked stocks and price alerts</p></div>
        <div className="actions">
          {addButton}
          <button type="button" className="btn" disabled={!shown.length} onClick={exportCsv}><IconDownload size={16} />Export Data</button>
        </div>
      </div>

      {error ? <Alert tone="warn">{error}</Alert> : list?.error ? <Alert tone="warn">{list.error}. Alerts are paused until prices return.</Alert> : null}

      <section className="wl-stats" aria-label="Summary">
        <article className="card"><span className="db-icon" aria-hidden="true"><IconStar size={16} /></span><span>Total Stocks</span><div><b className="num">{list ? items.length : "—"}</b>{addedThisWeek ? <small>+{addedThisWeek} this week</small> : null}</div></article>
        <article className="card"><span className="db-icon" aria-hidden="true"><IconBell size={16} /></span><span>Alerts Triggered</span><div><b className="num">{list ? alertsToday : "—"}</b>{list ? <small>today</small> : null}</div></article>
        <article className="card"><span className="db-icon" aria-hidden="true"><IconTrend size={16} /></span><span>Positive Trend</span><div><b className="num">{list ? up : "—"}</b>{list ? <small>{up} of {items.length} stocks</small> : null}</div></article>
      </section>

      <section className="card wl-card" aria-label="Watchlist stocks">
        {items.length ? (
          <>
            <div className="wl-tools">
              <h2>Watchlist Stocks</h2>
              <div className="search"><IconSearch size={15} /><input className="input" aria-label="Search your watchlist" placeholder="Search stocks..." value={query} onChange={event => setQuery(event.target.value)} /></div>
              <select className="select" aria-label="Filter" value={filter} onChange={event => setFilter(event.target.value as WatchFilter)}>
                <option value="all">All Stocks</option><option value="up">Up today</option><option value="down">Down today</option><option value="alerts">Alert active</option><option value="triggered">Alert triggered</option>
              </select>
            </div>
            {shown.length ? (
              <div className="table-wrap">
                <table className="data wl-table">
                  <thead><tr>{["Stock", "Added", "Price", "Alert", "Change", "Status", "Freq", "Notes", "Actions"].map(name => <th key={name}>{name}</th>)}</tr></thead>
                  <tbody>
                    {shown.map(item => (
                      <tr key={item.id}>
                        <td className="wl-stock"><strong>{item.symbol}</strong><small>{item.name || item.exchange}</small></td>
                        <td className="wl-added">{item.added.slice(0, 10).split("-").reverse().join("/")}</td>
                        <td className="wl-price"><span className={`wl-line ${pnlTone(item.change)}`}>{item.price == null ? "—" : `₹${marketNumber(item.price)}`}</span><small className="wl-sub">{item.volume ? `Vol. ${compact(item.volume)}` : ""}</small></td>
                        <td className="wl-alert"><AlertCell item={item} /></td>
                        <td className="wl-change"><ChangeCell item={item} /></td>
                        <td className="wl-status"><StatusCell item={item} /></td>
                        <td className="wl-repeat">{item.above || item.below ? <span className="badge good">{item.freq === "once" ? "once" : "everytime"}</span> : <span className="muted">—</span>}</td>
                        <td className="wl-notes" title={item.notes}>{item.notes || <span className="muted">—</span>}</td>
                        <td>
                          <div className="wl-actions">
                            <a className="btn ghost icon sm" href={tradingViewUrl(item.symbol)} target="_blank" rel="noopener noreferrer" aria-label={`Open ${item.symbol} chart`} title="Chart"><IconCandles size={16} /></a>
                            <button type="button" className="btn ghost icon sm" aria-label={`Edit ${item.symbol}`} title="Edit" onClick={() => setDialog({ item })}><IconEdit size={16} /></button>
                            <button type="button" className="btn ghost icon sm" aria-label={`Remove ${item.symbol}`} title="Remove" onClick={() => void remove(item)}><IconTrash size={16} /></button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : <div className="empty"><strong>No stocks match</strong><button type="button" className="btn sm" onClick={() => { setQuery(""); setFilter("all"); }}>Show all stocks</button></div>}
            <p className="foot-note">Showing {shown.length} of {items.length}{list?.time && !list.error ? ` · prices from ${timeLabel(parseIst(list.time))}` : ""}. Alerts work while the dashboard is open and never place orders. <NotificationButton /></p>
          </>
        ) : (
          <div className="db-empty">
            <span className="db-orb" aria-hidden="true"><IconHeart size={30} /></span>
            <strong>{list || error ? "Your watchlist is empty" : "Loading your watchlist…"}</strong>
            {list ? <><p>Add a stock you are waiting on, with the price that should get your attention.</p>{addButton}</> : null}
          </div>
        )}
      </section>

      {list?.alerts.length ? (
        <section className="card" aria-label="Recent alerts">
          <div className="card-head"><div><h2>Recent alerts</h2><p>The latest 10, newest first</p></div></div>
          <ul className="wl-history">
            {list.alerts.slice(0, 10).map(alert => <li key={alert.id}><span className={alert.side === "above" ? "positive" : "negative"} aria-hidden="true">{alert.side === "above" ? "▲" : "▼"}</span><span>{alertText(alert)}</span><time className="muted">{timeLabel(parseIst(alert.time))}</time></li>)}
          </ul>
        </section>
      ) : null}

      {dialog ? <StockDialog item={dialog.item} taken={new Set(items.map(item => item.symbol))} onClose={() => setDialog(null)} onSaved={() => void reload()} /> : null}
    </>
  );
}
