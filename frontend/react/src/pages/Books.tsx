import { useEffect, useMemo, useState } from "react";
import { IconDownload, IconPlus, IconPulse, IconRefresh, IconSearch } from "../components/icons";
import { Segmented, Spinner } from "../components/ui";
import { api, downloadBlob, postJson } from "../lib/api";
import {
  analyzableGroups, BOOK_COLUMNS, TIME_COLUMNS, bookDateParts, bookModeRows, currentPnlRows, filterAndSort, groupPositions, orderRowKey, positionRowKey,
  rowMode, stopOf, venueRows, type BookSort, type BookTab, type BookVenue,
} from "../lib/books";
import { tradeBookCsv } from "../lib/csv";
import { dashboardUser } from "../lib/env";
import { exchangeDay, marketNumber, pnlTone, signedMoney } from "../lib/format";
import type { BookRow, Mode } from "../lib/types";
import { useStore } from "../state/store";

const TAB_LABELS: Record<BookTab, string> = { positions: "Positions", orders: "Order book", trades: "Trade book", pnl: "P&L" };
const TABLE_LABELS: Record<BookTab, string> = { positions: "Net positions", orders: "Order book", trades: "Trade book", pnl: "P&L by instrument" };

function TimeCell({ value }: { value: unknown }) {
  const parts = bookDateParts(value);
  if (!parts) return <span className="muted">—</span>;
  return <time className="cell-time" dateTime={parts.iso}><span>{parts.date}</span><small>{parts.time}</small></time>;
}

function TradeCsv() {
  const { data, books, bookMode } = useStore();
  const retention = data?.tradeCsv || {};
  const max = retention.maxDate || exchangeDay();
  const min = retention.minDate || "";
  const [day, setDay] = useState(max);
  const [message, setMessage] = useState<{ text: string; tone: "error" | "success" } | null>(null);
  const [busy, setBusy] = useState(false);

  const download = async () => {
    const runDay = day || exchangeDay();
    if (min && runDay < min) return setMessage({ text: "It stores only one month of data.", tone: "error" });
    if (max && runDay > max) return setMessage({ text: "Future trade CSV is not available.", tone: "error" });
    setMessage(null);
    setBusy(true);
    try {
      const response = await fetch(`/api/trades/download?kind=${bookMode}&runDay=${encodeURIComponent(runDay)}`, {
        credentials: "same-origin", headers: { "X-Dashboard-User": dashboardUser() },
      });
      if (response.status === 401 || (response.redirected && new URL(response.url).pathname === "/login")) {
        location.href = "/login";
        return;
      }
      if (!response.ok) {
        if (response.status === 404) {
          const csv = tradeBookCsv(bookModeRows(books.trades, bookMode), runDay);
          if (csv) {
            const filename = `shiv_${bookMode}_trades_${runDay}.csv`;
            downloadBlob(new Blob([csv], { type: "text/csv;charset=utf-8" }), filename);
            return setMessage({ text: `Downloaded ${filename}`, tone: "success" });
          }
        }
        let payload: { error?: string } = {};
        try { payload = await response.json(); } catch { /* not JSON */ }
        throw new Error(payload.error || "CSV download failed");
      }
      const blob = await response.blob();
      const match = (response.headers.get("Content-Disposition") || "").match(/filename="?([^"]+)"?/i);
      const filename = match?.[1] || `shiv_${bookMode}_${runDay}.csv`;
      downloadBlob(blob, filename);
      setMessage({ text: `Downloaded ${filename}`, tone: "success" });
    } catch (error) {
      setMessage({ text: (error as Error).message, tone: "error" });
    } finally { setBusy(false); }
  };

  return (
    <div className="right" style={{ gap: 8 }}>
      <label className="sr-only" htmlFor="tradeCsvDate">Trade CSV date</label>
      <input id="tradeCsvDate" className="input" type="date" style={{ width: 150, height: 34 }} value={day} min={min || undefined} max={max}
        onChange={event => { setDay(event.target.value); setMessage(null); }} />
      <button type="button" className="btn sm" onClick={download} disabled={busy} title={`Download ${bookMode} trades as CSV`}>
        {busy ? <Spinner /> : <IconDownload size={15} />}CSV
      </button>
      {message && <span className={message.tone === "error" ? "negative" : "positive"} role={message.tone === "error" ? "alert" : "status"} style={{ fontSize: 12 }}>{message.text}</span>}
    </div>
  );
}

export function BooksPage({ venue = "main" }: { venue?: BookVenue }) {
  const { books, booksLoaded, booksError, bookMode: storeMode, setBookMode, bookTab, setBookTab, loadBooks, openDialog, confirm, toast } = useStore();
  const kotak = venue === "kotak";
  const bookMode: Mode = kotak ? "live" : storeMode;     // Kotak has no paper book
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<BookSort | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [exiting, setExiting] = useState<Set<string>>(new Set());
  const [cancelling, setCancelling] = useState<Set<string>>(new Set());

  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const [selected, setSelected] = useState<Set<string>>(new Set());

  useEffect(() => setSort(null), [bookTab]);
  useEffect(() => setSelected(new Set()), [bookMode]);

  const isPnl = bookTab === "pnl";
  const isPositions = bookTab === "positions";
  const hasDetails = isPositions || bookTab === "orders";
  const columns = BOOK_COLUMNS[bookTab];
  const allRows = useMemo(() => venueRows(bookModeRows(isPnl ? currentPnlRows(books) : books[bookTab as "positions" | "orders" | "trades"], bookMode), venue), [books, bookTab, bookMode, isPnl, venue]);
  const rows = useMemo(() => filterAndSort(allRows, query, sort, bookTab), [allRows, query, sort, bookTab]);
  const modeLabel = bookMode === "paper" ? "Paper" : "Live";
  const filtered = Boolean(query.trim());
  const groups = useMemo(() => (isPositions ? groupPositions(rows) : []), [isPositions, rows]);
  const analyzable = useMemo(() => new Set(analyzableGroups(groups).map(group => group.key)), [groups]);
  const canExit = (row: BookRow) => Boolean(row.exitable) && Number(row.quantity) !== 0;
  const exitableRows = isPositions ? rows.filter(canExit) : [];
  const selectedRows = exitableRows.filter(row => selected.has(positionRowKey(row)));
  const toggleSelection = (targets: BookRow[], on: boolean) => setSelected(current => {
    const next = new Set(current);
    targets.forEach(row => (on ? next.add(positionRowKey(row)) : next.delete(positionRowKey(row))));
    return next;
  });
  const toggleGroup = (key: string) => setCollapsed(current => {
    const next = new Set(current);
    if (next.has(key)) next.delete(key); else next.add(key);
    return next;
  });

  const refresh = async () => {
    setRefreshing(true);
    try { await loadBooks(); } finally { setRefreshing(false); }
  };

  const toggleSort = (key: string) => {
    setSort(current => current?.key === key ? { key, direction: current.direction === "asc" ? "desc" : "asc" } : { key, direction: "desc" });
  };

  const detailKey = (row: BookRow) => (isPositions ? positionRowKey(row) : orderRowKey(row));
  const openDetails = (row: BookRow) => openDialog({ kind: "bookDetails", tab: isPositions ? "positions" : "orders", key: detailKey(row) });

  /** Square off one or more positions with MARKET orders, one request per position (same API as a single exit). */
  const exitPositions = async (candidates: BookRow[], title?: string) => {
    const targets = candidates.filter(row => row.exitable && Number(row.quantity) !== 0 && !exiting.has(positionRowKey(row)));
    if (!targets.length) { toast("No open positions to square off.", "info"); return; }
    const sideOf = (row: BookRow) => (Number(row.quantity) > 0 ? "SELL" : "BUY");
    const single = targets.length === 1 ? targets[0] : null;
    const ok = await confirm(single ? {
      title: `Exit ${single.tradingsymbol}?`,
      message: `Exit ${Math.abs(Number(single.quantity))} units of ${single.tradingsymbol}? A ${sideOf(single)} MARKET order will be submitted.`,
      confirmLabel: `${sideOf(single)} at market`, danger: rowMode(single) === "live",
    } : {
      title: title || `Square off ${targets.length} positions?`,
      message: `${targets.length} MARKET orders will be submitted${targets.some(row => rowMode(row) === "live") ? " to your broker" : ""}:`,
      lines: targets.map(row => `${sideOf(row)} ${Math.abs(Number(row.quantity))} × ${row.tradingsymbol}`),
      confirmLabel: `Square off ${targets.length} positions`, danger: true,
    });
    if (!ok) return;
    const keys = targets.map(positionRowKey);
    setExiting(current => new Set([...current, ...keys]));
    const failures: string[] = [];
    let lastMessage = "";
    for (const row of targets) {
      try {
        const result = await postJson("/api/net-positions/exit", {
          mode: rowMode(row), brokerId: row.broker_id, tradingsymbol: row.tradingsymbol, exchange: row.exchange,
          product: row.product, tradeId: row.trade_id || "", positionOrigin: row.position_origin || "broker",
        });
        lastMessage = result.message || `Exit submitted for ${row.tradingsymbol}.`;
      } catch (error) {
        failures.push(`${row.tradingsymbol}: ${(error as Error).message}`);
      } finally {
        setExiting(current => { const next = new Set(current); next.delete(positionRowKey(row)); return next; });
      }
    }
    setSelected(current => { const next = new Set(current); keys.forEach(key => next.delete(key)); return next; });
    if (failures.length) toast(`${targets.length - failures.length} of ${targets.length} exits submitted. Failed: ${failures.join("; ")}`);
    else toast(single ? lastMessage : `Exit orders submitted for ${targets.length} positions.`, "success");
    await loadBooks();
  };
  const exitPosition = (row: BookRow) => exitPositions([row]);

  const cancelOrder = async (row: BookRow) => {
    const key = orderRowKey(row);
    if (!row.cancellable || cancelling.has(key)) return;
    const mode = rowMode(row);
    const ok = await confirm({
      title: "Cancel order?",
      message: `Cancel ${mode.toUpperCase()} ${row.transaction_type} order for ${row.quantity} units of ${row.tradingsymbol}?`,
      lines: [`Order ${row.order_id}`], confirmLabel: "Cancel order", danger: true,
    });
    if (!ok) return;
    setCancelling(current => new Set(current).add(key));
    try {
      const result = await api(`/api/manual-orders/${encodeURIComponent(String(row.order_id))}`, {
        method: "DELETE", body: JSON.stringify({ mode, brokerId: row.broker_id }),
      });
      if (result.ok === false) throw new Error(result.error || result.message || "Cancellation rejected");
      toast(result.message || `Order ${row.order_id} cancellation submitted.`, "success");
      await loadBooks();
    } catch (error) {
      toast((error as Error).message);
    } finally {
      setCancelling(current => { const next = new Set(current); next.delete(key); return next; });
    }
  };

  const cell = (row: BookRow, key: string) => {
    if (TIME_COLUMNS.has(key)) return <td key={key}><TimeCell value={row[key]} /></td>;
    if (key === "tradingsymbol") {
      return (
        <td key={key}>
          <div className="cell-sym">
            {hasDetails
              ? <button type="button" aria-haspopup="dialog" aria-label={`View ${isPositions ? "position" : "order"} details for ${row.tradingsymbol}`}
                  onClick={event => { event.stopPropagation(); openDetails(row); }}>{row.tradingsymbol || "—"}</button>
              : <span style={{ fontWeight: 600 }}>{row.tradingsymbol || "—"}</span>}
            <small>{row.exchange || ""}{isPnl ? ` · ${row.source || "Zerodha Live"}${row.broker_id ? ` #${row.broker_id}` : ""}` : ""}</small>
          </div>
        </td>
      );
    }
    if (key === "product") return <td key={key}><span className="badge">{row.product || "—"}</span></td>;
    if (key === "transaction_type") {
      const side = String(row.transaction_type || "");
      return <td key={key}>{side ? <span className={`badge ${side === "BUY" ? "buy" : "sell"}`}>{side}</span> : "—"}</td>;
    }
    if (key === "status") {
      const status = String(row.status || "");
      const tone = /COMPLETE/.test(status) ? "good" : /REJECT|CANCEL/.test(status) ? "bad" : /OPEN|PENDING|TRIGGER/.test(status) ? "warn" : "";
      return <td key={key}>{status ? <span className={`badge ${tone}`}>{status}</span> : "—"}</td>;
    }
    if (key === "stoploss") {
      const stop = stopOf(row);
      const basis = row.stoploss_basis || (Number(row.trigger_price) > 0 ? "Order trigger" : "");
      if (!(Number(stop) > 0)) return <td key={key} className="numeric muted">—</td>;
      return (
        <td key={key} className="numeric cell-sl" title={basis}>
          {marketNumber(stop)}
          {row.protection ? <small className={row.protection.status === "Failed" ? "negative" : ""}>{row.protection.status} · {row.protection.quantity || 0} units</small> : null}
        </td>
      );
    }
    if (key === "actions") {
      const busy = cancelling.has(orderRowKey(row));
      return (
        <td key={key} onClick={event => event.stopPropagation()}>
          <div className="cell-actions" style={{ justifyContent: "flex-start" }}>
            {row.modifiable && <button type="button" className="btn sm" disabled={busy} onClick={() => openDialog({ kind: "manualOrder", row })}>Modify</button>}
            {row.cancellable && <button type="button" className="btn sm danger-ghost" disabled={busy} onClick={() => cancelOrder(row)}>{busy ? <Spinner /> : null}Cancel</button>}
            {!row.modifiable && !row.cancellable && <span className="muted">—</span>}
          </div>
        </td>
      );
    }
    if (key === "position_actions") {
      const busy = exiting.has(positionRowKey(row));
      return (
        <td key={key} onClick={event => event.stopPropagation()}>
          {row.exitable
            ? <button type="button" className="btn sm danger-ghost" disabled={busy} onClick={() => exitPosition(row)}>{busy ? <><Spinner />Exiting…</> : "Exit"}</button>
            : <span className="muted">—</span>}
        </td>
      );
    }
    if (["pnl", "realized", "unrealized", "total"].includes(key)) return <td key={key} className={`numeric ${pnlTone(row[key])}`}>{signedMoney(row[key])}</td>;
    if (["average_price", "last_price", "price"].includes(key)) {
      const value = row[key];
      return <td key={key} className="numeric">{value == null || (key === "price" && Number(value) <= 0) ? "—" : marketNumber(value)}</td>;
    }
    if (key === "quantity") return <td key={key} className={`numeric ${Number(row.quantity) < 0 ? "negative" : ""}`}>{Number(row.quantity || 0).toLocaleString("en-IN")}</td>;
    const value = row[key];
    return <td key={key}>{value == null || value === "" ? "—" : String(value)}</td>;
  };

  // P&L totals: the account totals stay authoritative unless a search filter is active.
  const pnlTotals = useMemo(() => {
    const totals = rows.reduce<{ realized: number; unrealized: number }>((sum, row) => ({ realized: sum.realized + Number(row.realized || 0), unrealized: sum.unrealized + Number(row.unrealized || 0) }), { realized: 0, unrealized: 0 });
    if (!filtered) {
      // Live totals include Kotak: Kotak's page shows its share, Trading books the rest.
      const kotakRealized = Number(books.kotakRealizedPnl || 0), kotakUnrealized = Number(books.kotakUnrealizedPnl || 0);
      if (kotak) {
        totals.realized = kotakRealized;
        totals.unrealized = kotakUnrealized;
      } else {
        totals.realized = Number((bookMode === "paper" ? books.paperRealizedPnl : books.liveRealizedPnl) || 0) - (bookMode === "paper" ? 0 : kotakRealized);
        totals.unrealized = Number((bookMode === "paper" ? books.paperUnrealizedPnl : books.liveUnrealizedPnl) || 0) - (bookMode === "paper" ? 0 : kotakUnrealized);
      }
    }
    return { ...totals, total: totals.realized + totals.unrealized };
  }, [rows, filtered, bookMode, books, kotak]);

  const positionsTotal = rows.reduce((sum, row) => sum + Number(row.pnl || 0), 0);
  const positionCount = venueRows(bookModeRows(books.positions, bookMode), venue).length;
  const emptyText = kotak && booksLoaded && !books.kotakConnected ? "Kotak Neo is not connected. Use the Kotak Neo menu in the top bar to connect or initialize it."
    : !booksLoaded ? booksError || "Connect a broker to view your books."
    : filtered ? "No instruments match your filters."
    : `No ${modeLabel.toLowerCase()} ${isPnl ? "P&L activity today" : bookTab} available.`;

  return (
    <>
      <div className="page-head">
        <div>
          <p className="eyebrow">{kotak ? "Kotak Neo · live account" : "Account activity · Zerodha and paper"}</p>
          <h1>{kotak ? "Kotak Neo" : "Trading books"}</h1>
          <p>{kotak
            ? (booksLoaded && !books.kotakConnected ? "Kotak Neo is not connected." : "Positions, orders and fills at Kotak Neo only. Exit and Cancel send real orders to Kotak.")
            : booksError || (booksLoaded ? `${modeLabel} account · ${isPnl ? "Today's P&L" : "Positions, orders and fills"} · Kotak Neo has its own page` : "Connect a broker to load account activity")}</p>
        </div>
        <div className="actions">
          <button type="button" className="btn primary" onClick={() => openDialog({ kind: "manualOrder", row: null })}><IconPlus size={16} />Manual order</button>
        </div>
      </div>

      <section className="card" aria-label="Books">
        <div className="toolbar">
          <div className="left">
            {kotak ? null : <Segmented<Mode> label="Book mode" className="mode" value={bookMode} onChange={setBookMode}
              options={[{ value: "live", label: "Live" }, { value: "paper", label: "Paper" }]} />}
            <div className="search">
              <IconSearch size={15} />
              <input className="input" type="search" placeholder="Search instrument or exchange" aria-label="Search books" value={query} onChange={event => setQuery(event.target.value)} />
            </div>
          </div>
          <div className="left">
            {isPositions && selectedRows.length > 0 && (
              <button type="button" className="btn sm danger" onClick={() => exitPositions(selectedRows)}>
                Square off selected ({selectedRows.length})
              </button>
            )}
            {isPositions && exitableRows.length > 1 && selectedRows.length === 0 && (
              <button type="button" className="btn sm danger-ghost" onClick={() => exitPositions(exitableRows, `Square off all ${modeLabel.toLowerCase()} positions${filtered ? " shown" : ""}?`)}>
                Square off all
              </button>
            )}
            {isPositions && groups.length > 1 && (
              <button type="button" className="btn sm ghost" onClick={() => setCollapsed(collapsed.size ? new Set() : new Set(groups.map(group => group.key)))}>
                {collapsed.size ? "Expand all" : "Collapse all"}
              </button>
            )}
            {kotak ? null : <TradeCsv />}
            <button type="button" className="btn sm ghost icon" onClick={refresh} disabled={refreshing} aria-label="Refresh books" title="Refresh books">
              {refreshing ? <Spinner /> : <IconRefresh size={16} />}
            </button>
          </div>
        </div>

        <div className="tabs" role="tablist" aria-label="Book">
          {(Object.keys(TAB_LABELS) as BookTab[]).map(tab => (
            <button key={tab} type="button" role="tab" id={`${tab}Tab`} aria-selected={bookTab === tab} aria-controls="bookView" onClick={() => setBookTab(tab)}>
              {TAB_LABELS[tab]}{tab === "positions" ? <span className="nav-count">{positionCount}</span> : null}
            </button>
          ))}
        </div>

        {isPnl && (
          <div className="pnl-cards" style={{ paddingTop: 14 }}>
            {(["realized", "unrealized", "total"] as const).map(key => (
              <div key={key} className="card">
                <span>{{ realized: "Realized", unrealized: "Unrealized", total: "Total" }[key]}</span>
                <strong className={booksLoaded ? pnlTone(pnlTotals[key]) : "muted"}>{booksLoaded ? signedMoney(pnlTotals[key]) : "—"}</strong>
              </div>
            ))}
          </div>
        )}

        <div id="bookView" role="tabpanel" aria-labelledby={`${bookTab}Tab`} className="table-wrap" style={{ maxHeight: "calc(100vh - 300px)", minHeight: 220 }}>
          <table className="data" aria-label={TABLE_LABELS[bookTab]}>
            <thead>
              <tr>
                {isPositions && (
                  <th className="check">
                    <input type="checkbox" aria-label="Select all open positions" disabled={!exitableRows.length}
                      checked={exitableRows.length > 0 && selectedRows.length === exitableRows.length}
                      ref={node => { if (node) node.indeterminate = selectedRows.length > 0 && selectedRows.length < exitableRows.length; }}
                      onChange={event => toggleSelection(exitableRows, event.target.checked)} />
                  </th>
                )}
                {columns.map(column => {
                  if (column.key === "actions" || column.key === "position_actions") return <th key={column.key}><span className="sr-only">Actions</span></th>;
                  const active = sort?.key === column.key;
                  return (
                    <th key={column.key} className={column.numeric ? "numeric" : undefined} aria-sort={active ? (sort!.direction === "asc" ? "ascending" : "descending") : "none"}>
                      <button type="button" onClick={() => toggleSort(column.key)}>
                        {column.label}<span aria-hidden="true" style={{ opacity: active ? 1 : 0.35 }}>{active ? (sort!.direction === "asc" ? "↑" : "↓") : "↕"}</span>
                      </button>
                    </th>
                  );
                })}
              </tr>
            </thead>
            {isPositions && rows.length ? groups.map(group => {
              const open = !collapsed.has(group.key);
              const groupExitable = group.rows.filter(canExit);
              const groupSelected = groupExitable.filter(row => selected.has(positionRowKey(row)));
              const busy = groupExitable.some(row => exiting.has(positionRowKey(row)));
              return (
                <tbody key={group.key}>
                  <tr className="group-row">
                    <td className="check">
                      <input type="checkbox" aria-label={`Select all ${group.name} positions`} disabled={!groupExitable.length}
                        checked={groupExitable.length > 0 && groupSelected.length === groupExitable.length}
                        ref={node => { if (node) node.indeterminate = groupSelected.length > 0 && groupSelected.length < groupExitable.length; }}
                        onChange={event => toggleSelection(groupExitable, event.target.checked)} />
                    </td>
                    <td colSpan={3}>
                      <button type="button" className="group-toggle" aria-expanded={open} onClick={() => toggleGroup(group.key)}>
                        <svg className="group-icon" width="18" height="18" viewBox="0 0 18 18" aria-hidden="true">
                          <circle cx="9" cy="9" r="9" />
                          <path d={open ? "M5 9h8" : "M5 9h8M9 5v8"} />
                        </svg>
                        <strong>{group.name}</strong>
                        {group.exchange ? <span className="badge">{group.exchange}</span> : null}
                        <small>{group.rows.length} position{group.rows.length === 1 ? "" : "s"}{group.open !== group.rows.length ? ` · ${group.open} open` : ""}</small>
                      </button>
                      {analyzable.has(group.key) ? (
                        <button type="button" className="btn sm ghost pa-analyze" title={`Payoff, breakevens and Greeks for ${group.name}`}
                          onClick={() => openDialog({ kind: "analyzer", groupKey: group.key, venue })}>
                          <IconPulse size={14} />Analyze
                        </button>
                      ) : null}
                    </td>
                    <td className={`numeric ${group.quantity < 0 ? "negative" : ""}`}>{group.quantity.toLocaleString("en-IN")}</td>
                    <td colSpan={3} className="muted" style={{ fontSize: 12 }}>Group total</td>
                    <td className={`numeric ${pnlTone(group.pnl)}`}><strong>{signedMoney(group.pnl)}</strong></td>
                    <td>
                      {groupExitable.length
                        ? <button type="button" className="btn sm danger-ghost" disabled={busy} onClick={() => exitPositions(groupExitable, `Square off ${group.name}?`)}>{busy ? <Spinner /> : null}Square off</button>
                        : <span className="muted">—</span>}
                    </td>
                  </tr>
                  {open && group.rows.map(row => (
                    <tr key={positionRowKey(row)} className={`clickable${Number(row.quantity) === 0 ? " closed" : ""}${selected.has(positionRowKey(row)) ? " selected" : ""}`}
                      onClick={event => { if (!(event.target as HTMLElement).closest("button, a, input, select, label")) openDetails(row); }}>
                      <td className="check" onClick={event => event.stopPropagation()}>
                        <input type="checkbox" aria-label={`Select ${row.tradingsymbol}`} disabled={!canExit(row)}
                          checked={selected.has(positionRowKey(row))} onChange={event => toggleSelection([row], event.target.checked)} />
                      </td>
                      {columns.map(column => cell(row, column.key))}
                    </tr>
                  ))}
                </tbody>
              );
            }) : (
            <tbody>
              {rows.length ? rows.map(row => {
                const key = hasDetails ? detailKey(row) : `${row.trade_id || ""}|${row.tradingsymbol}|${row.fill_timestamp || ""}|${row.source || ""}|${row.broker_id || ""}`;
                return (
                  <tr key={key} className={`${hasDetails ? "clickable" : ""}${isPositions && Number(row.quantity) === 0 ? " closed" : ""}`}
                    onClick={hasDetails ? event => { if (!(event.target as HTMLElement).closest("button, a, input, select, label")) openDetails(row); } : undefined}>
                    {columns.map(column => cell(row, column.key))}
                  </tr>
                );
              }) : (
                <tr><td colSpan={columns.length + (isPositions ? 1 : 0)}><div className="empty"><strong>{emptyText}</strong></div></td></tr>
              )}
            </tbody>
            )}
            {booksLoaded && isPositions && (
              <tfoot>
                <tr>
                  <td colSpan={8}>{filtered ? "Filtered positions" : "Positions"} P&amp;L</td>
                  <td className={`numeric ${pnlTone(positionsTotal)}`}>{signedMoney(positionsTotal)}</td>
                  <td />
                </tr>
              </tfoot>
            )}
            {booksLoaded && isPnl && (
              <tfoot>
                <tr>
                  <td colSpan={2}>{filtered ? "Filtered" : modeLabel} P&amp;L</td>
                  {(["realized", "unrealized", "total"] as const).map(key => <td key={key} className={`numeric ${pnlTone(pnlTotals[key])}`}>{signedMoney(pnlTotals[key])}</td>)}
                </tr>
              </tfoot>
            )}
          </table>
        </div>
        {isPnl && <p className="foot-note">{filtered ? "Showing totals for matching instruments. " : ""}Today's realized P&amp;L plus open-position P&amp;L against entry cost. Before brokerage, taxes and other charges.</p>}
      </section>
    </>
  );
}
