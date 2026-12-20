import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api } from "../lib/api";
import { applyPositionLtps, EMPTY_BOOKS, stabilizeBooks, type BookTab, type BookVenue } from "../lib/books";
import type { AnalyzerData } from "../lib/analyzer";
import { strategySlots } from "../lib/env";
import { liveOrderMessages } from "../lib/strategy";
import type { BookRow, Books, BrokerKind, DashboardData, MarketFeed, Mode, Scope } from "../lib/types";
import { IconAlert, IconCheck, IconX } from "../components/icons";
import { Overlay } from "../components/ui";

// ---------------------------------------------------------------- toasts

type ToastTone = "success" | "error" | "info";
interface Toast { id: number; message: string; tone: ToastTone }

// ---------------------------------------------------------------- confirm

export interface ConfirmOptions {
  title: string;
  message?: ReactNode;
  lines?: string[];
  confirmLabel: string;
  danger?: boolean;
}

// ---------------------------------------------------------------- dialogs

export type DialogState =
  | { kind: "manualOrder"; row: BookRow | null }
  | { kind: "strategy"; key: string; scope: Scope }
  | { kind: "broker"; broker: BrokerKind }
  | { kind: "dhanDetails"; brokerId: number }
  | { kind: "iciciDetails"; brokerId: number }
  | { kind: "bookDetails"; tab: "positions" | "orders"; key: string }
  | { kind: "stoploss"; row: BookRow }
  // paper: other legs than the broker book (a paper bot, ICICI); data: their prices, so nothing is fetched from Zerodha
  | { kind: "analyzer"; groupKey: string; venue?: BookVenue; paper?: { title: string; rows: BookRow[]; data?: AnalyzerData; source?: string } }
  | null;

interface Store {
  data: DashboardData | null;
  books: Books;
  booksLoaded: boolean;
  booksError: string;
  brokerId: number | null;
  setBrokerId: (id: number) => void;
  marketKey: string;
  setMarketKey: (key: string) => void;
  marketFeed: MarketFeed | null;
  bookMode: Mode;
  setBookMode: (mode: Mode) => void;
  bookTab: BookTab;
  setBookTab: (tab: BookTab) => void;
  loadDashboard: () => Promise<void>;
  loadBooks: (showError?: boolean) => Promise<void>;
  toast: (message: string, tone?: ToastTone) => void;
  confirm: (options: ConfirmOptions) => Promise<boolean>;
  dialog: DialogState;
  openDialog: (dialog: DialogState) => void;
  closeDialog: () => void;
  backtestPrefill: { scope: Scope; key: string } | null;
  setBacktestPrefill: (value: { scope: Scope; key: string } | null) => void;
}

const StoreContext = createContext<Store | null>(null);
export function useStore(): Store {
  const store = useContext(StoreContext);
  if (!store) throw new Error("useStore outside provider");
  return store;
}

export function StoreProvider({ children }: { children: ReactNode }) {
  const [data, setData] = useState<DashboardData | null>(null);
  const [books, setBooks] = useState<Books>(EMPTY_BOOKS);
  const [booksLoaded, setBooksLoaded] = useState(false);
  const [booksError, setBooksError] = useState("");
  const [brokerId, setBrokerIdState] = useState<number | null>(null);
  const [marketKey, setMarketKey] = useState("NIFTY50");
  const [marketFeed, setMarketFeed] = useState<MarketFeed | null>(null);
  const [bookMode, setBookMode] = useState<Mode>("live");
  const [bookTab, setBookTab] = useState<BookTab>("positions");
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [confirmState, setConfirmState] = useState<(ConfirmOptions & { resolve: (ok: boolean) => void }) | null>(null);
  const [dialog, setDialog] = useState<DialogState>(null);
  const [backtestPrefill, setBacktestPrefill] = useState<{ scope: Scope; key: string } | null>(null);

  // Refs let the interval callbacks read the latest values without re-subscribing.
  const brokerRef = useRef<number | null>(null);
  const dataRef = useRef<DashboardData | null>(null);
  const booksRef = useRef<Books>(EMPTY_BOOKS);
  const marketKeyRef = useRef("NIFTY50");
  const seenLiveOrders = useRef<Set<string> | null>(null);
  booksRef.current = books;
  marketKeyRef.current = marketKey;

  const toast = useCallback((message: string, tone: ToastTone = "error") => {
    if (!message) return;
    const id = Date.now() + Math.random();
    setToasts(current => (current.some(item => item.message === message) ? current : [...current.slice(-4), { id, message, tone }]));
    if (tone !== "error") setTimeout(() => setToasts(current => current.filter(item => item.id !== id)), 6000);
  }, []);

  const confirm = useCallback((options: ConfirmOptions) => new Promise<boolean>(resolve => setConfirmState({ ...options, resolve })), []);

  const loadBooks = useCallback(async (showError = true) => {
    const id = brokerRef.current;
    if (!id) {
      setBooks(EMPTY_BOOKS);
      setBooksLoaded(false);
      setBooksError("");
      return;
    }
    try {
      const result = await api<Books>(`/api/books?brokerId=${id}`);
      if (brokerRef.current !== id) return;
      setBooks(stabilizeBooks(result));
      setBooksLoaded(true);
      setBooksError(result.error ? "Some broker data is unavailable. Showing available activity." : "");
    } catch (error) {
      if (showError) toast((error as Error).message);
      setBooks(EMPTY_BOOKS);
      setBooksLoaded(false);
      setBooksError("Books could not be loaded. Use Refresh to try again.");
    }
  }, [toast]);

  const loadMarketFeed = useCallback(async () => {
    const key = marketKeyRef.current;
    const config = dataRef.current?.strategies?.[key]?.config;
    const selected = config
      ? { token: config.token, underlying: config.underlying, label: config.symbol, exchange: config.optionExchange }
      : strategySlots()[key];
    const id = brokerRef.current;
    if (!id || !selected?.token) {
      setMarketFeed(null);
      return;
    }
    const query = new URLSearchParams({
      brokerId: String(id), key, token: String(selected.token), underlying: String(selected.underlying),
      label: String(selected.label), exchange: String(selected.exchange || ""),
    });
    try {
      setMarketFeed(await api<MarketFeed>(`/api/market-feed?${query}`));
    } catch (error) {
      setMarketFeed({ connected: false, lastError: (error as Error).message, latestTick: null });
    }
  }, []);

  const pickBroker = useCallback((next: DashboardData) => {
    const ready = (next.brokers || []).filter(item => item.initialized && item.broker === "zerodha");
    let id = brokerRef.current;
    if (!id && ready.length) id = ready[0].id;
    if (id && !ready.some(item => item.id === id)) id = ready[0]?.id || null;
    brokerRef.current = id;
    setBrokerIdState(id);
  }, []);

  const notifyLiveOrders = useCallback((next: DashboardData) => {
    const messages = liveOrderMessages(next);
    if (!seenLiveOrders.current) {
      seenLiveOrders.current = new Set(messages);
      return;
    }
    for (const message of messages) {
      if (seenLiveOrders.current.has(message)) continue;
      seenLiveOrders.current.add(message);
      toast(`Kotak live order placed: ${String(message).split("broker=KOTAK", 2)[1]?.trim() || "Order accepted"}`, "success");
    }
  }, [toast]);

  const loadDashboard = useCallback(async () => {
    try {
      const next = await api<DashboardData>("/api/dashboard");
      dataRef.current = next;
      setData(next);
      notifyLiveOrders(next);
      pickBroker(next);
      await loadBooks(false);
      await loadMarketFeed();
    } catch (error) {
      toast((error as Error).message);
    }
  }, [loadBooks, loadMarketFeed, notifyLiveOrders, pickBroker, toast]);

  const setBrokerId = useCallback((id: number) => {
    brokerRef.current = id;
    setBrokerIdState(id);
    void loadBooks().then(loadMarketFeed);
  }, [loadBooks, loadMarketFeed]);

  const loadPositionLtps = useCallback(async () => {
    const id = brokerRef.current;
    if (!id || !booksRef.current.positions.length) return;
    try {
      const result = await api<{ prices?: Record<string, { last_price?: number }> }>(`/api/position-ltps?brokerId=${id}`);
      if (brokerRef.current !== id) return;
      setBooks(current => applyPositionLtps(current, result.prices || {}));
    } catch {
      // The five-second books refresh remains the fallback.
    }
  }, []);

  // Polling: dashboard every 5 s, market feed and position prices every 1 s.
  // Each loop skips a tick while its previous request is still running.
  useEffect(() => {
    const busy = { dashboard: false, feed: false, ltp: false };
    const guard = (name: keyof typeof busy, task: () => Promise<void>) => async () => {
      if (busy[name]) return;
      busy[name] = true;
      try { await task(); } finally { busy[name] = false; }
    };
    const dashboard = guard("dashboard", loadDashboard);
    void dashboard();
    const timers = [
      setInterval(dashboard, 5000),
      setInterval(guard("feed", loadMarketFeed), 1000),
      setInterval(guard("ltp", loadPositionLtps), 1000),
    ];
    return () => timers.forEach(clearInterval);
  }, [loadDashboard, loadMarketFeed, loadPositionLtps]);

  // Messages from the Zerodha login redirect.
  useEffect(() => {
    const params = new URLSearchParams(location.search);
    if (params.get("broker_ready")) toast("Zerodha account initialized successfully.", "success");
    if (params.get("broker_error")) toast(params.get("broker_error") || "");
    if (params.has("broker_ready") || params.has("broker_error")) history.replaceState(null, "", location.pathname + location.hash);
  }, [toast]);

  const changeMarketKey = useCallback((key: string) => {
    marketKeyRef.current = key;
    setMarketKey(key);
    void loadMarketFeed();
  }, [loadMarketFeed]);

  const store = useMemo<Store>(() => ({
    data, books, booksLoaded, booksError, brokerId, setBrokerId, marketKey, setMarketKey: changeMarketKey, marketFeed,
    bookMode, setBookMode, bookTab, setBookTab, loadDashboard, loadBooks, toast, confirm,
    dialog, openDialog: setDialog, closeDialog: () => setDialog(null), backtestPrefill, setBacktestPrefill,
  }), [data, books, booksLoaded, booksError, brokerId, setBrokerId, marketKey, changeMarketKey, marketFeed, bookMode, bookTab,
    loadDashboard, loadBooks, toast, confirm, dialog, backtestPrefill]);

  return (
    <StoreContext.Provider value={store}>
      {children}
      <div className="toasts" aria-live="polite">
        {toasts.map(item => (
          <div key={item.id} className={`toast ${item.tone}`} role={item.tone === "error" ? "alert" : "status"}>
            <span className="icon">{item.tone === "error" ? <IconAlert size={16} /> : <IconCheck size={16} />}</span>
            <p>{item.message}</p>
            <button type="button" aria-label="Dismiss" onClick={() => setToasts(current => current.filter(toastItem => toastItem.id !== item.id))}><IconX size={14} /></button>
          </div>
        ))}
      </div>
      {confirmState ? (
        <Overlay
          title={confirmState.title}
          onClose={() => { confirmState.resolve(false); setConfirmState(null); }}
          footer={<>
            <button type="button" className="btn" data-autofocus={confirmState.danger ? true : undefined}
              onClick={() => { confirmState.resolve(false); setConfirmState(null); }}>Cancel</button>
            <button type="button" data-autofocus={confirmState.danger ? undefined : true} className={`btn ${confirmState.danger ? "danger" : "primary"}`}
              onClick={() => { confirmState.resolve(true); setConfirmState(null); }}>{confirmState.confirmLabel}</button>
          </>}
        >
          {confirmState.message ? <div>{confirmState.message}</div> : null}
          {confirmState.lines?.length ? <ul className="confirm-list">{confirmState.lines.map((line, index) => <li key={index}>{line}</li>)}</ul> : null}
        </Overlay>
      ) : null}
    </StoreContext.Provider>
  );
}
