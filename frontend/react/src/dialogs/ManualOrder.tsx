import { useEffect, useMemo, useRef, useState } from "react";
import { navigate } from "../App";
import { IconLayers, IconPlus, IconTrash } from "../components/icons";
import { Alert, Field, ModeBadge, Overlay, Segmented, Spinner, Switch } from "../components/ui";
import { api, newRequestId } from "../lib/api";
import { rowMode } from "../lib/books";
import { exchangeDay, marketNumber, money, strikeLabel } from "../lib/format";
import {
  CatalogCache, EXCHANGES, cashExchangeFor, categorySymbols, derivativeExchangeFor, describePayload, filterSymbols, isDerivativeExchange,
  nearestFuture, nextExpiries, saveSelection, selectionPayload, submitSelections, updateSelection, validatePayloads,
  type Category, type Draft, type OrderType, type Selection, type SelectionInput, type Side,
} from "../lib/manualOrder";
import { BROKER_LABELS } from "../lib/strategy";
import type { BookRow, CatalogItem, ManualChain, Mode } from "../lib/types";
import { useStore } from "../state/store";

const catalogCache = new CatalogCache(exchange => api(`/api/instruments/search?catalog=1&exchange=${encodeURIComponent(exchange)}`));
const CATEGORIES: { value: Category; label: string }[] = [
  { value: "INDEX", label: "Indices" }, { value: "EQ", label: "Equities" }, { value: "FUT", label: "Futures" }, { value: "OPTIONS", label: "Options" },
];
const PRODUCTS = [["CNC", "CNC · Delivery"], ["MIS", "MIS · Intraday"], ["NRML", "NRML · Carry forward"]];
const isOption = (item: Selection) => ["CE", "PE"].includes(item.optionType || "");

interface Underlying { symbol: string; name: string }

// ------------------------------------------------------------ option chain

function OptionChainDialog({ chain, error, loading, selections, onExpiry, onPick, onClose, onApply }: {
  chain: ManualChain | null; error: string; loading: boolean; selections: Selection[];
  onExpiry: (expiry: string) => void; onPick: (leg: { symbol: string; optionType: string; lotSize: number; strike: string }, action: Side) => void;
  onClose: () => void; onApply: () => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const picked = selections.filter(isOption);
  useEffect(() => {
    if (chain?.rows.length) requestAnimationFrame(() => ref.current?.querySelector(".chain-row.atm")?.scrollIntoView({ block: "center" }));
  }, [chain?.instrument, chain?.expiry, chain?.rows.length]);

  const leg = (row: ManualChain["rows"][number], side: "call" | "put") => {
    const data = side === "call" ? row.call : row.put;
    const optionType = side === "call" ? "CE" : "PE";
    if (!data?.symbol) return <span className="muted">—</span>;
    const on = (action: Side) => picked.some(item => item.symbol === data.symbol && item.action === action);
    const buttons = (["BUY", "SELL"] as Side[]).map(action => (
      <button key={action} type="button" className={`leg-btn ${action.toLowerCase()}${on(action) ? " on" : ""}`} aria-pressed={on(action)}
        aria-label={`${action === "BUY" ? "Buy" : "Sell"} ${data.symbol}`}
        onClick={() => onPick({ symbol: data.symbol!, optionType, lotSize: Number(data.lotSize || 1), strike: String(row.strike) }, action)}>
        {action === "BUY" ? "B" : "S"}
      </button>
    ));
    const ltp = <span className="ltp">{data.ltp == null ? "--" : marketNumber(data.ltp)}</span>;
    return side === "call" ? <>{buttons}{ltp}</> : <>{ltp}{buttons}</>;
  };

  return (
    <Overlay
      size="lg"
      title="Select option contract"
      subtitle={chain ? `${chain.instrument || "Index"} · ${chain.expiry || "Current expiry"} · Reference ${marketNumber(chain.referencePrice)}` : "Choose a contract and action."}
      onClose={onClose}
      footer={<>
        <span className="status">{picked.length ? `${picked.length} contract${picked.length === 1 ? "" : "s"} selected` : "No contracts selected"}</span>
        <button type="button" className="btn" onClick={onClose}>Close</button>
        <button type="button" className="btn primary" disabled={!picked.length} onClick={onApply}>{picked.length > 1 ? "Use contracts" : "Use contract"}</button>
      </>}
    >
      <div className="grid two">
        <Field label="Expiry" hint="Next 10 available expiries">
          <select className="select" value={chain?.expiry || ""} disabled={loading || !(chain?.expiries || []).length} onChange={event => onExpiry(event.target.value)}>
            {(chain?.expiries || []).length ? chain!.expiries!.map(value => <option key={value} value={value}>{value}</option>) : <option value="">{loading ? "Loading expiries…" : "—"}</option>}
          </select>
        </Field>
        <div className="field" style={{ justifyContent: "flex-end" }}><small>B = Buy, S = Sell. Pick as many legs as you need.</small></div>
      </div>
      {error ? <Alert>{error}</Alert> : (
        <div className="chain" ref={ref} role="group" aria-label="Manual order option chain">
          <div className="chain-row head"><div className="call-head" style={{ textAlign: "right" }}>Calls · LTP</div><div style={{ textAlign: "center" }}>Strike</div><div className="put-head">Puts · LTP</div></div>
          {loading ? <div className="empty"><Spinner /><span>Loading live option chain…</span></div>
            : chain?.rows.length ? chain.rows.map(row => (
              <div key={row.strike} className={`chain-row${row.atm ? " atm" : ""}${picked.some(item => item.strike === String(row.strike)) ? " selected" : ""}`}>
                <div className="call">{leg(row, "call")}</div>
                <div className="strike">{row.atm ? <b>ATM</b> : null}{strikeLabel(row.strike)}</div>
                <div className="put">{leg(row, "put")}</div>
              </div>
            )) : <div className="empty"><span>Live option chain is unavailable. Check the broker connection and selected underlying.</span></div>}
        </div>
      )}
    </Overlay>
  );
}

// ------------------------------------------------------------ ticket

export function ManualOrder({ row }: { row: BookRow | null }) {
  const store = useStore();
  const { data, closeDialog, confirm, toast, loadBooks, setBookMode, setBookTab } = store;
  const modify = Boolean(row);

  const [mode, setMode] = useState<Mode>(row ? rowMode(row) : store.bookMode);
  const [brokerId, setBrokerId] = useState(String(row?.broker_id || store.brokerId || ""));
  const [exchange, setExchange] = useState(String(row?.exchange || "NSE"));
  const [category, setCategory] = useState<Category>(isDerivativeExchange(String(row?.exchange || "NSE")) ? "OPTIONS" : "INDEX");
  const [expiry, setExpiry] = useState("");
  const [symbol, setSymbol] = useState(String(row?.tradingsymbol || ""));
  const [underlying, setUnderlying] = useState("");
  const [side, setSide] = useState<Side>((row?.transaction_type as Side) || "BUY");
  const [quantity, setQuantity] = useState(String(row?.quantity ?? 1));
  const [product, setProduct] = useState(String(row?.product || "CNC"));
  const [orderType, setOrderType] = useState<OrderType>((row?.order_type as OrderType) || "MARKET");
  const [price, setPrice] = useState(row?.price != null && Number(row.price) > 0 ? String(row.price) : "");
  const [selections, setSelections] = useState<Selection[]>([]);
  const [instrument, setInstrument] = useState<CatalogItem | null>(null);
  const [futurePending, setFuturePending] = useState<Underlying | null>(null);
  const [futureUnderlying, setFutureUnderlying] = useState<Underlying | null>(null);
  const [catalog, setCatalog] = useState<{ exchange: string; items: CatalogItem[] } | null>(null);
  const [catalogError, setCatalogError] = useState("");
  const [listOpen, setListOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const [helpOverride, setHelpOverride] = useState<string | null>(null);
  const [chain, setChain] = useState<ManualChain | null>(null);
  const [chainOpen, setChainOpen] = useState(false);
  const [chainLoading, setChainLoading] = useState(false);
  const [chainError, setChainError] = useState("");
  const [chainMode, setChainMode] = useState(false);
  const [chainSource, setChainSource] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const symbolRef = useRef<HTMLInputElement>(null);
  const chainSequence = useRef(0);

  // ---------------------------------------------------------- brokers
  const brokers = (data?.brokers || []).filter(item => item.initialized && (mode === "live" ? ["zerodha", "kotak"].includes(item.broker) : item.broker === "zerodha"));
  const brokerValid = brokers.some(item => String(item.id) === brokerId);
  useEffect(() => {
    if (!brokerValid && !modify && brokers.length) setBrokerId(String(brokers[0].id));
  }, [brokerValid, modify, brokers]);
  const brokerOption = brokers.find(item => String(item.id) === brokerId);
  const brokerName = brokerOption ? `${brokerOption.name} · ${BROKER_LABELS[brokerOption.broker]}` : brokerId;

  // ---------------------------------------------------------- instruments
  useEffect(() => {
    if (modify) return;
    let alive = true;
    setCatalogError("");
    const cached = catalogCache.cached(exchange);
    if (cached) setCatalog({ exchange, items: cached });
    catalogCache.load(exchange).then(items => { if (alive) setCatalog({ exchange, items }); })
      .catch(failure => { if (alive) { setCatalogError((failure as Error).message); setListOpen(false); } });
    return () => { alive = false; };
  }, [exchange, modify]);

  const items = catalog?.exchange === exchange ? catalog.items : null;
  const inCategory = useMemo(() => (items ? categorySymbols(items, exchange, category) : []), [items, exchange, category]);
  const expiries = useMemo(() => nextExpiries(inCategory), [inCategory]);
  const selectedExpiry = expiries.includes(expiry) ? expiry : "";
  const matches = useMemo(() => filterSymbols(inCategory.filter(item => !selectedExpiry || item.expiry === selectedExpiry), symbol), [inCategory, selectedExpiry, symbol]);
  const shown = matches.slice(0, 80);
  const listVisible = listOpen && shown.length > 0 && !modify;
  const help = helpOverride ?? (catalogError || (!items ? (modify ? "" : `Loading ${exchange} symbols…`)
    : matches.length ? `${matches.length} ${exchange} matches${matches.length > 80 ? " · Showing first 80; keep typing to narrow the list" : " · Click a symbol or use ↑ / ↓ and Enter"}.`
    : `No ${exchange} symbols match “${symbol.trim().toUpperCase()}”.`));

  const draft = (overrides: Partial<Draft> = {}): Draft => ({
    mode, brokerId: Number(brokerId), brokerName, category, quantity: Number(quantity), product, orderType, price: Number(price), ...overrides,
  });
  const addSelection = (input: SelectionInput, overrides: Partial<Draft> = {}) => {
    const next = draft(overrides);
    setSelections(list => saveSelection(list, input, next).list);
  };

  /** Typing in the symbol box forgets the chosen contract (as the original input handler did). */
  const resetForTyping = (value: string) => {
    setUnderlying(value.trim().toUpperCase());
    setInstrument(null);
    setFuturePending(null);
    setFutureUnderlying(null);
    if (selections.length) { setChain(null); setChainMode(false); }
  };

  const chooseSymbol = (item: CatalogItem) => {
    resetForTyping(item.symbol);
    setSymbol(item.symbol);
    const qty = isDerivativeExchange(exchange) ? item.lotSize || 1 : 1;
    setQuantity(String(qty));
    setHelpOverride(`${item.symbol} · ${item.name || item.type}${Number(item.lotSize) > 1 ? ` · Lot ${item.lotSize}` : ""}`);
    setListOpen(false);
    setActive(-1);
    setInstrument(item);
    if (item.category === "FUT") setFutureUnderlying({ symbol: item.name || "", name: item.name || "" });
    if (item.category !== "INDEX") {
      addSelection({ symbol: item.symbol, exchange: item.exchange, action: side, optionType: item.category, strike: item.strike || "", expiry: item.expiry, lotSize: item.lotSize },
        { quantity: qty });
    }
  };

  // Switching to Futures picks the nearest contract for the current underlying.
  useEffect(() => {
    if (!futurePending || category !== "FUT" || !items) return;
    const target = futurePending;
    setFuturePending(null);
    const contract = nearestFuture(items, exchange, target, selectedExpiry, exchangeDay());
    if (!contract) {
      setHelpOverride(`No matching future for ${target.symbol || target.name}. Search manually.`);
      return;
    }
    setExpiry(contract.expiry || "");
    chooseSymbol(contract);
    setFutureUnderlying({ symbol: contract.name || target.symbol, name: contract.name || target.name });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [futurePending, category, items, exchange]);

  const currentUnderlying = (): Underlying => {
    const text = (underlying || symbol).trim().toUpperCase();
    const item = instrument?.symbol === text ? instrument : items?.find(entry => entry.symbol === text);
    return { symbol: item && ["CE", "PE", "FUT"].includes(item.category) ? item.name || "" : text, name: item?.name || "" };
  };

  // ---------------------------------------------------------- field changes
  const changeExchange = (next: string, keepCategory?: Category) => {
    setExchange(next);
    setProduct(isDerivativeExchange(next) ? "NRML" : "CNC");
    if (!modify) {
      setSymbol(""); setUnderlying(""); setChain(null); setChainMode(false);
      setInstrument(null); setFuturePending(null); setFutureUnderlying(null);
    }
    setCategory(keepCategory || (isDerivativeExchange(next) ? "OPTIONS" : "INDEX"));
    setExpiry("");
    setHelpOverride(null);
    if (!modify) setTimeout(() => symbolRef.current?.focus());
  };

  const changeCategory = (next: Category) => {
    const target = next === "FUT" ? currentUnderlying() : null;
    const derivatives = next === "FUT" || next === "OPTIONS";
    if (derivatives && !isDerivativeExchange(exchange)) changeExchange(derivativeExchangeFor(exchange), next);
    else if (!derivatives && isDerivativeExchange(exchange)) changeExchange(cashExchangeFor(exchange), next);
    else setCategory(next);
    setFuturePending(target?.symbol ? target : null);
    if (target?.symbol) {
      setSymbol(""); setUnderlying(""); setExpiry(""); setChain(null); setChainMode(false); setInstrument(null);
      setFutureUnderlying(target);
    }
    setHelpOverride(null);
    symbolRef.current?.focus();
  };

  const changeExpiry = (next: string) => {
    setExpiry(next);
    if (category === "FUT" && futureUnderlying) {
      setFuturePending(futureUnderlying);
      setSymbol("");
      setInstrument(null);
    }
    setHelpOverride(null);
    symbolRef.current?.focus();
  };

  const onSymbolKey = (event: React.KeyboardEvent<HTMLInputElement>) => {
    // Enter in the search box never submits the ticket.
    if (!listVisible) { if (event.key === "Enter") event.preventDefault(); return; }
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const count = shown.length;
      setActive(current => (event.key === "ArrowDown" ? (current + 1) % count : current <= 0 ? count - 1 : current - 1));
    } else if (event.key === "Enter") {
      event.preventDefault();
      chooseSymbol(shown[active < 0 ? 0 : active]);
    } else if (event.key === "Escape") {
      event.preventDefault();
      setListOpen(false);
      setActive(-1);
    }
  };
  useEffect(() => {
    if (active >= 0) document.getElementById(`manual-symbol-${active}`)?.scrollIntoView({ block: "nearest" });
  }, [active]);

  const addOrder = () => {
    if (busy || modify) return;
    const text = symbol.trim().toUpperCase();
    if (!text) { setError("Search and select a trading symbol first."); symbolRef.current?.focus(); return; }
    if (!(Number.isInteger(Number(quantity)) && Number(quantity) >= 1)) { setError("Quantity must be a positive whole number."); return; }
    if (orderType === "LIMIT" && !(Number(price) > 0)) { setError("Enter a limit price above zero."); return; }
    if (instrument?.symbol === text && instrument.category === "INDEX") { setError("Select a futures or options contract for this index."); return; }
    setError("");
    addSelection({ symbol: text, action: side, exchange, optionType: instrument?.symbol === text ? instrument.category : "", strike: instrument?.strike || "", expiry: instrument?.expiry });
  };

  // ---------------------------------------------------------- option chain
  const openChain = async (chainExpiry = "") => {
    if (!brokerId) { setError("Select an initialized broker account first."); return; }
    const text = (underlying || symbol).trim().toUpperCase();
    if (!text) { setError("Search and select a trading symbol before opening the option chain."); return; }
    setError("");
    const source = chain?.instrument === text && chainSource ? chainSource : exchange;
    setChainSource(source);
    setChainMode(true);
    setUnderlying(text);
    const sequence = ++chainSequence.current;
    setChainOpen(true);
    setChainLoading(true);
    setChainError("");
    try {
      const result = await api<ManualChain>(`/api/manual-option-chain?symbol=${encodeURIComponent(text)}&exchange=${encodeURIComponent(source)}&brokerId=${encodeURIComponent(brokerId)}&expiry=${encodeURIComponent(chainExpiry)}`);
      if (sequence !== chainSequence.current) return;
      setChain(result);
    } catch (failure) {
      if (sequence !== chainSequence.current) return;
      setChain(null);
      setChainMode(false);
      setChainError((failure as Error).message);
    } finally {
      if (sequence === chainSequence.current) setChainLoading(false);
    }
  };

  const pickLeg = (leg: { symbol: string; optionType: string; lotSize: number; strike: string }, action: Side) => {
    if (!chain) return;
    addSelection({ symbol: leg.symbol, action, optionType: leg.optionType, exchange: chain.exchange, lotSize: leg.lotSize, expiry: chain.expiry, strike: leg.strike,
      quantity: leg.lotSize, product: product === "CNC" ? "NRML" : product });
    setSymbol(leg.symbol);
    setSide(action);
    setHelpOverride("Option contract(s) selected. Review the selected orders below.");
  };

  const closeChain = () => {
    setChainOpen(false);
    if (!selections.length) setChainMode(false);
  };

  const applyChain = () => {
    const options = selections.filter(isOption);
    if (!options.length) return;
    const last = options[options.length - 1];
    setSymbol(last.symbol);
    setSide(last.action);
    setExchange(last.exchange);
    setProduct("NRML");
    setQuantity(String(last.lotSize || 1));
    setCategory(isDerivativeExchange(last.exchange) ? "OPTIONS" : "INDEX");
    setExpiry("");
    setChainOpen(false);
    setHelpOverride(`${options.length} option contract${options.length === 1 ? "" : "s"} selected from the live option chain.`);
  };

  // ---------------------------------------------------------- submit
  const finish = async (lastMode: Mode, message: string, tone: "success" | "error") => {
    closeDialog();
    setBookMode(lastMode);
    setBookTab("orders");
    navigate("books");
    toast(message, tone);
    await loadBooks();
  };

  const submit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (busy) return;
    if (row) {
      const payload = { mode, brokerId: Number(brokerId), quantity: Number(quantity), order_type: orderType, price: orderType === "LIMIT" ? Number(price) : 0 };
      const problem = validatePayloads([{ ...payload, transaction_type: side }]);
      if (problem) { setError(problem); return; }
      if (mode === "live" && !await confirm({
        title: `Modify LIVE order on ${brokerName}?`,
        lines: [`${side} ${payload.quantity} units of ${symbol.trim().toUpperCase()}`, `${exchange} · ${product} · ${payload.order_type}`, ...(payload.price ? [`Limit: ${money(payload.price)}`] : [])],
        confirmLabel: "Modify live order", danger: true,
      })) return;
      setBusy(true);
      setError("");
      try {
        const result = await api(`/api/manual-orders/${encodeURIComponent(String(row.order_id))}`, { method: "PUT", body: JSON.stringify(payload) });
        if (result.ok === false) throw new Error(result.error || result.message || "Order rejected");
        const failed = result.protection?.status === "Failed";
        await finish(mode, failed ? "Entry submitted, but stop-loss protection failed. Check the order book." : result.message || `Order ${result.orderId || row.order_id || ""} modification submitted.`, failed ? "error" : "success");
      } catch (failure) {
        setError((failure as Error).message);
      } finally { setBusy(false); }
      return;
    }

    if (!selections.length) { setError("Select an instrument or add an order first."); return; }
    const payloads = selections.map(selectionPayload);
    const problem = validatePayloads(payloads);
    if (problem) { setError(problem); return; }
    if (payloads.some(item => item.mode === "live") && !await confirm({
      title: `Place ${payloads.length} order${payloads.length === 1 ? "" : "s"}?`,
      message: "At least one order is LIVE and will be sent to your broker.",
      lines: payloads.map((item, index) => describePayload(item, selections[index].brokerName)),
      confirmLabel: `Place ${payloads.length === 1 ? "order" : `${payloads.length} orders`}`, danger: true,
    })) return;
    setBusy(true);
    setError("");
    const count = selections.length;
    const outcome = await submitSelections(selections, payload => api("/api/manual-orders", { method: "POST", body: JSON.stringify(payload) }), newRequestId);
    setBusy(false);
    if (outcome.error) {
      setSelections(outcome.remaining);
      setError(outcome.error);
      if (outcome.results.length) void loadBooks();
      return;
    }
    const last = outcome.results[outcome.results.length - 1] || {};
    const failed = outcome.results.some(item => item.protection?.status === "Failed");
    await finish(payloads[payloads.length - 1].mode,
      failed ? "Entry submitted, but stop-loss protection failed. Check the order book."
        : count > 1 ? `${count} manual orders submitted.` : last.message || `Order ${last.orderId || ""} submitted.`,
      failed ? "error" : "success");
  };

  const patch = (index: number, value: Partial<Selection>) => setSelections(list => updateSelection(list, index, value));
  const anyLive = modify ? mode === "live" : selections.some(item => item.mode === "live");
  const optionsEnabled = !modify;
  const submitLabel = modify ? "Save changes" : selections.length > 1 ? `Place ${selections.length} orders` : "Place order";

  return (
    <>
      <Overlay
        as="drawer"
        wide
        title={row ? `Modify ${row.transaction_type} order` : "Manual order"}
        subtitle={row ? `${row.tradingsymbol} · ${row.exchange} · Order ${row.order_id}` : "Build one or more orders, review, then place them together."}
        onClose={closeDialog}
        closable={!busy}
        onSubmit={submit}
        footer={<>
          <button type="button" className="btn" onClick={closeDialog} disabled={busy}>Cancel</button>
          <button type="submit" className={`btn ${anyLive ? "danger" : "primary"}`} disabled={busy || (modify ? !brokerValid : !selections.length)}>
            {busy ? <><Spinner />{modify ? "Saving…" : "Submitting…"}</> : submitLabel}
          </button>
        </>}
      >
        <div className={`ticket-mode ${mode}`}>
          <Segmented<Mode> label="Trading mode" className="mode" value={mode} disabled={modify || busy} onChange={next => { setMode(next); setHelpOverride(null); }}
            options={[{ value: "paper", label: "Paper" }, { value: "live", label: "Live" }]} />
          <select className="select" style={{ maxWidth: 300 }} aria-label="Broker account" value={brokerId} disabled={modify || busy} onChange={event => setBrokerId(event.target.value)}>
            {brokers.length ? brokers.map(item => <option key={item.id} value={item.id}>{item.name} · {BROKER_LABELS[item.broker]}</option>)
              : <option value="">Initialize a broker account first</option>}
            {modify && !brokerValid && <option value={brokerId}>Original broker · Initialization required</option>}
          </select>
        </div>
        <p className="note">{mode === "paper"
          ? "Paper orders are simulated from available quotes while the dashboard refreshes. Quantity is in units; use the contract lot multiple for options."
          : "Live orders are sent to the selected broker account. Quantity is in units; use the contract lot multiple for options."}</p>
        <Alert>{error}</Alert>

        <div className="grid two">
          <div className="field">
            <span>Exchange</span>
            <Segmented label="Exchange" value={exchange} disabled={modify || busy} onChange={next => changeExchange(next)}
              options={EXCHANGES.map(value => ({ value, label: value }))} />
          </div>
          <Field label="Instrument category">
            <select className="select" value={category} disabled={modify || busy} onChange={event => changeCategory(event.target.value as Category)}>
              {CATEGORIES.map(item => <option key={item.value} value={item.value}>{item.label}</option>)}
            </select>
          </Field>
          {isDerivativeExchange(exchange) && (
            <Field label="Expiry">
              <select className="select" value={selectedExpiry} disabled={modify || busy || !expiries.length} onChange={event => changeExpiry(event.target.value)}>
                <option value="">All expiries</option>
                {expiries.map(value => <option key={value} value={value}>{value}</option>)}
              </select>
            </Field>
          )}
          <div className="field wide">
            <label htmlFor="manualSymbol" style={{ color: "var(--ink-2)", fontSize: 12, fontWeight: 600 }}>Trading symbol</label>
            <div style={{ display: "flex", gap: 8 }}>
              <div className="combo" style={{ flex: 1 }}>
                <input id="manualSymbol" ref={symbolRef} className="input" role="combobox" aria-autocomplete="list" aria-expanded={listVisible}
                  aria-controls="manualSymbolOptions" aria-activedescendant={listVisible && active >= 0 ? `manual-symbol-${active}` : undefined}
                  aria-describedby="manualSymbolHelp" placeholder="Search symbol or company name" autoComplete="off" autoCapitalize="characters"
                  value={symbol} disabled={modify || busy} data-autofocus={modify ? undefined : true}
                  onChange={event => { setSymbol(event.target.value); resetForTyping(event.target.value); setHelpOverride(null); setListOpen(true); setActive(-1); }}
                  onFocus={() => setListOpen(true)} onBlur={() => { setListOpen(false); setActive(-1); }} onKeyDown={onSymbolKey} />
                {listVisible && (
                  <div id="manualSymbolOptions" className="combo-list" role="listbox" aria-label="Matching instruments" onPointerDown={event => event.preventDefault()}>
                    {shown.map((item, index) => (
                      <button key={`${item.symbol}|${item.exchange}`} id={`manual-symbol-${index}`} type="button" role="option" tabIndex={-1}
                        aria-selected={index === active} onClick={() => chooseSymbol(item)}>
                        <strong>{item.symbol}</strong>
                        <small>{[item.exchange, item.name, item.type, item.expiry, item.strike ? `Strike ${item.strike}` : "", Number(item.lotSize) > 1 ? `Lot ${item.lotSize}` : ""].filter(Boolean).join(" · ")}</small>
                      </button>
                    ))}
                  </div>
                )}
              </div>
              {optionsEnabled && (
                <button type="button" className="btn" aria-haspopup="dialog" onClick={() => openChain()} disabled={busy} title="Select the underlying, then choose CE/PE Buy or Sell contracts">
                  <IconLayers size={16} />Option chain
                </button>
              )}
            </div>
            <small id="manualSymbolHelp">{help || "Select an exchange, then search by symbol or company name."}</small>
          </div>

          {!(optionsEnabled && chainMode) && (
            <div className="field">
              <span>Buy / Sell</span>
              <Segmented<Side> label="Buy or sell" value={side} disabled={modify || busy} onChange={setSide}
                options={[{ value: "BUY", label: "Buy" }, { value: "SELL", label: "Sell" }]} />
            </div>
          )}
          <Field label="Quantity (units)">
            <input className="input num" type="number" min={1} step={1} required value={quantity} disabled={busy} onChange={event => setQuantity(event.target.value)} data-autofocus={modify ? true : undefined} />
          </Field>
          <Field label="Product">
            <select className="select" value={product} disabled={modify || busy} onChange={event => setProduct(event.target.value)}>
              {PRODUCTS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          </Field>
          <div className="field">
            <span>Order type</span>
            <Segmented<OrderType> label="Order type" value={orderType} disabled={modify || busy} onChange={setOrderType}
              options={[{ value: "MARKET", label: "Market" }, { value: "LIMIT", label: "Limit" }]} />
          </div>
          {orderType === "LIMIT" && (
            <Field label="Limit price (₹)">
              <input className="input num" type="number" min={0.01} step={0.01} inputMode="decimal" required value={price} disabled={busy} onChange={event => setPrice(event.target.value)} />
            </Field>
          )}
        </div>

        {!modify && (
          <div><button type="button" className="btn" onClick={addOrder} disabled={busy}><IconPlus size={16} />Add order</button></div>
        )}

        {!modify && (
          <section aria-label="Selected orders" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
              <h3 className="section-title">Selected orders <span className="nav-count">{selections.length}</span></h3>
              {selections.length ? <button type="button" className="btn sm ghost" disabled={busy} onClick={() => { setSelections([]); setFuturePending(null); }}>Clear all</button> : null}
            </div>
            {selections.length ? (
              <ol className="orders-list">
                {selections.map((item, index) => (
                  <li key={`${item.symbol}|${item.action}|${item.exchange}|${item.mode}|${item.brokerId}`} className="order-item">
                    <div className="row">
                      <span className={`badge ${item.action === "BUY" ? "buy" : "sell"}`}>{item.action}</span>
                      <span className="sym">{item.symbol}</span>
                      <ModeBadge live={item.mode === "live"} />
                      <label className="qty">
                        <input className="input num" type="number" min={1} step={1} value={Number.isFinite(item.quantity) && item.quantity !== 0 ? item.quantity : ""} disabled={busy}
                          aria-label={`Quantity for ${item.symbol}`} onChange={event => patch(index, { quantity: event.target.value === "" ? 0 : Number(event.target.value) })} />
                        units
                      </label>
                      <button type="button" className="btn sm ghost icon" disabled={busy} aria-label={`Remove ${item.action} ${item.symbol}`}
                        onClick={() => setSelections(list => list.filter((_, position) => position !== index))}><IconTrash size={15} /></button>
                    </div>
                    <div className="meta">
                      {[item.optionType, item.strike ? `Strike ${strikeLabel(item.strike)}` : "", item.expiry, item.exchange, item.product, item.order_type,
                        item.order_type === "LIMIT" ? money(item.price) : "", item.brokerName].filter(Boolean).join(" · ")}
                    </div>
                    <div className="sl">
                      <label><Switch label={`Enable stop-loss for ${item.symbol}`} checked={item.stoploss_enabled} disabled={busy} onChange={value => patch(index, { stoploss_enabled: value })} />Stop-loss</label>
                      {item.stoploss_enabled && <>
                        <label>SL trigger<input className="input num" type="number" min={0.01} step={0.01} placeholder="Enter price" disabled={busy}
                          aria-label={`Stop-loss trigger for ${item.symbol}`} value={item.stoploss_price || ""} onChange={event => patch(index, { stoploss_price: event.target.value === "" ? 0 : Number(event.target.value) })} /></label>
                        <label>SL limit<input className="input num" type="number" min={0.01} step={0.01} placeholder="Same as trigger" disabled={busy}
                          aria-label={`Stop-loss exit limit for ${item.symbol}`} value={item.stoploss_limit_price || ""} onChange={event => patch(index, { stoploss_limit_price: event.target.value === "" ? 0 : Number(event.target.value) })} /></label>
                      </>}
                    </div>
                  </li>
                ))}
              </ol>
            ) : <div className="empty" style={{ padding: 20 }}><strong>No orders selected</strong><span>Pick a contract from the search or the option chain, or use Add order.</span></div>}
            {selections.some(item => item.stoploss_enabled) && <p className="note">DAY stop-limit exits; fills only at the limit or better.</p>}
          </section>
        )}

        {(modify || !selections.length) && (
          <p className="note">{orderType === "LIMIT"
            ? "A buy limit fills at your limit price or lower; a sell limit fills at your limit price or higher."
            : "A market order executes at the available market price. Paper market orders use a current quote."}</p>
        )}
      </Overlay>
      {chainOpen && (
        <OptionChainDialog chain={chain} error={chainError} loading={chainLoading} selections={selections}
          onExpiry={value => openChain(value)} onPick={pickLeg} onClose={closeChain} onApply={applyChain} />
      )}
    </>
  );
}
