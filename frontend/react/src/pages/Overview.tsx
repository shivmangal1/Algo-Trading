import { useEffect, useState, type ReactNode } from "react";
import { navigate } from "../App";
import { IconBolt, IconBook, IconChevron, IconShield } from "../components/icons";
import { ModeBadge, Segmented, Spinner } from "../components/ui";
import { api } from "../lib/api";
import { bookModeRows, positionRowKey } from "../lib/books";
import { dashboardUser, indexScripts, strategySlots } from "../lib/env";
import { marketNumber, marketSession, pnlTone, signedMoney } from "../lib/format";
import { marketMood, type IndexQuote } from "../lib/market";
import { BOTS, account, botStatus, isAlphaBot, signedPercent, type BotData, type BotId } from "../lib/paperbot";
import { stopLossSummary, strategyCardView } from "../lib/strategy";
import type { Mode, Scope } from "../lib/types";
import { useStore } from "../state/store";

const BOT_IDS = Object.keys(BOTS) as BotId[];
const INDEX_LABELS = ["NIFTY 50", "BANK NIFTY", "MIDCAP SELECT", "FIN NIFTY", "INDIA VIX"];

function greeting() {
  const hour = Number(new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", hourCycle: "h23" }).format(new Date()));
  return hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
}

/** Run `task` now and every `ms`, skipping a tick while the previous one is still running. */
function usePoll(task: () => Promise<void>, ms: number, key: unknown) {
  useEffect(() => {
    let busy = false;
    const run = async () => {
      if (busy) return;
      busy = true;
      try { await task(); } finally { busy = false; }
    };
    void run();
    const timer = setInterval(run, ms);
    return () => clearInterval(timer);
  }, [key, ms]);
}

/** An empty panel with the glowing bolt. */
function EmptyPanel({ title, children, action }: { title: string; children: ReactNode; action?: ReactNode }) {
  return (
    <div className="db-empty">
      <span className="db-orb" aria-hidden="true"><IconBolt size={30} fill="currentColor" /></span>
      <strong>{title}</strong>
      <p>{children}</p>
      {action}
    </div>
  );
}

// ---------------------------------------------------------------- indices + mood

function Market() {
  const { brokerId, data, openDialog } = useStore();
  const [quotes, setQuotes] = useState<IndexQuote[]>([]);
  const [error, setError] = useState("");
  usePoll(async () => {
    if (!brokerId) { setQuotes([]); return; }
    try {
      setQuotes((await api<{ indices: IndexQuote[] }>(`/api/market-overview?brokerId=${brokerId}`)).indices);
      setError("");
    } catch (failure) { setError((failure as Error).message); }
  }, 5000, brokerId);
  const mood = marketMood(quotes);
  const note = data && !brokerId ? "Connect Zerodha to see live index prices." : error ? `${error}${quotes.length ? " Showing the last prices received." : ""}` : "";
  return (
    <section aria-label="Market">
      <div className="db-market">
        <dl className="card db-indices">
          {INDEX_LABELS.map(label => {
            const quote = quotes.find(item => item.label === label);
            const sign = (quote?.change ?? 0) > 0 ? "+" : (quote?.change ?? 0) < 0 ? "−" : "";
            return (
              <div key={label}>
                <dt>{label}</dt>
                <dd>
                  <b className="num">{quote?.last == null ? "—" : marketNumber(quote.last)}</b>
                  {quote?.change != null && quote.changePct != null
                    ? <span className={`num ${pnlTone(quote.change)}`}>{sign}{marketNumber(Math.abs(quote.change))} ({sign}{Math.abs(quote.changePct).toFixed(2)}%)</span> : null}
                </dd>
              </div>
            );
          })}
        </dl>
        <div className={`card db-mood ${mood?.label.toLowerCase() || ""}`} title="From the average change of the four indices. Not a forecast.">
          <div><small>Market mood</small><strong>{mood?.label || "—"}</strong><small>{mood ? `${mood.up} of ${mood.count} indices up` : "Waiting for prices"}</small></div>
          <span className="db-gauge" aria-hidden="true">{mood ? <i style={{ left: `${mood.position}%` }} /> : null}</span>
        </div>
      </div>
      {note ? (
        <p className="note db-note">{note}{data && !brokerId ? <button type="button" className="btn ghost sm" onClick={() => openDialog({ kind: "broker", broker: "zerodha" })}>Connect</button> : null}</p>
      ) : null}
    </section>
  );
}

// ---------------------------------------------------------------- profit / loss + open positions

function ProfitLoss({ mode, onMode }: { mode: Mode; onMode: (mode: Mode) => void }) {
  const { data, books, booksLoaded, setBookMode, setBookTab } = useStore();
  const live = mode === "live";
  const booked = Number((live ? books.liveRealizedPnl : books.paperRealizedPnl) || 0);
  const open = Number((live ? books.liveUnrealizedPnl : books.paperUnrealizedPnl) || 0);
  const trades = bookModeRows(books.trades, mode).length;
  const orders = bookModeRows(books.orders, mode).length;
  const stop = stopLossSummary(data);
  const value = (amount: number) => booksLoaded ? signedMoney(amount) : "—";
  const goTrades = () => { setBookMode(mode); setBookTab("trades"); navigate("books"); };
  return (
    <div className="card db-pnl">
      <div className="db-title">
        <span className="db-icon" aria-hidden="true"><IconBolt size={18} fill="currentColor" /></span>
        <h2>Today's profit / loss</h2>
        <Segmented<Mode> label="Money" value={mode} onChange={onMode} className="mode"
          options={[{ value: "live", label: "Real money" }, { value: "paper", label: "Paper" }]} />
      </div>
      <p className="db-total">
        <b className={`num ${booksLoaded ? pnlTone(booked + open) : "neutral"}`}>{value(booked + open)}</b>
        <button type="button" className="db-link" onClick={goTrades}>in {trades} transaction{trades === 1 ? "" : "s"}</button>
      </p>
      <div className="db-chips">
        <span>Booked <b className={`num ${pnlTone(booked)}`}>{value(booked)}</b></span>
        <span>Open <b className={`num ${pnlTone(open)}`}>{value(open)}</b></span>
        <span>Orders <b className="num">{orders}</b></span>
        <span title={stop.detail}><IconShield size={14} />Stop-loss <b className={stop.alert ? "negative" : ""}>{stop.value}</b></span>
      </div>
      {live ? null : <p className="note">Paper strategies and orders. The paper bots keep their own accounts, listed under Algos.</p>}
    </div>
  );
}

function OpenPositions({ mode }: { mode: Mode }) {
  const { books, booksLoaded, booksError, setBookMode, setBookTab, openDialog } = useStore();
  const rows = bookModeRows(books.positions, mode).filter(row => Number(row.quantity) !== 0);
  const goBooks = () => { setBookMode(mode); setBookTab("positions"); navigate("books"); };
  return (
    <div className="card db-positions" role="region" aria-label="Open positions">
      {rows.length ? (
        <>
          <div className="db-title"><h2>Open positions <span className="muted">({rows.length})</span></h2><button type="button" className="btn sm" onClick={goBooks}><IconBook size={15} />Open books</button></div>
          <ul className="db-rows">
            {rows.slice(0, 6).map(row => (
              <li key={positionRowKey(row)}>
                <button type="button" onClick={() => { setBookMode(mode); openDialog({ kind: "bookDetails", tab: "positions", key: positionRowKey(row) }); }}>
                  <span className="db-name"><strong>{row.tradingsymbol}</strong><small>{Number(row.quantity).toLocaleString("en-IN")} qty · avg {marketNumber(row.average_price)} · now {marketNumber(row.last_price)}</small></span>
                  <b className={`num ${pnlTone(row.pnl)}`}>{signedMoney(row.pnl)}</b>
                </button>
              </li>
            ))}
          </ul>
          {rows.length > 6 ? <button type="button" className="btn sm ghost" onClick={goBooks}>View all {rows.length}</button> : null}
        </>
      ) : booksLoaded ? (
        <EmptyPanel title="No open positions">{mode === "live" ? "Real-money positions" : "Paper positions"} from your strategies and manual orders appear here.</EmptyPanel>
      ) : (
        <EmptyPanel title="Positions not loaded">{booksError || "Connect a broker to load your positions."}</EmptyPanel>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- algos: strategies + paper bots

type AlgoState = "running" | "attention" | "idle";
interface Algo {
  key: string; mark: string; name: string; detail: string; href: string; live: boolean; type: "fno" | "stocks";
  state: AlgoState; status: string; pnl: number | null; pct: number | null;
}
const STATE_ORDER: Record<AlgoState, number> = { running: 0, attention: 1, idle: 2 };

function Algos() {
  const { data } = useStore();
  const [bots, setBots] = useState<Partial<Record<BotId, BotData | null>>>({});
  const [status, setStatus] = useState<"all" | AlgoState>("all");
  const [type, setType] = useState<"all" | Algo["type"]>("all");
  const [mode, setMode] = useState<"all" | Mode>("all");
  usePoll(async () => {
    const results = await Promise.all(BOT_IDS.map(id => api<BotData>(`/api/paper-bot/${id}`, { cache: "no-store" }).catch(() => null)));
    setBots(Object.fromEntries(BOT_IDS.map((id, index) => [id, results[index]])));
  }, 15000, "bots");

  const strategies: Algo[] = Object.entries(strategySlots()).map(([key, slot]) => {
    const scope = (slot.scope || "FNO") as Scope;
    const view = strategyCardView(key, scope, data, indexScripts(), strategySlots());
    return {
      key, mark: scope === "EQUITY" ? "EQ" : "F&O", name: slot.label, detail: view.running ? `${view.scriptText} · ${view.riskText}` : view.scriptText,
      href: "#/strategies", live: view.isLive, type: scope === "EQUITY" ? "stocks" : "fno",
      state: view.orderError ? "attention" : view.running ? "running" : "idle", status: view.orderError ? view.summary : view.statusText, pnl: null, pct: null,
    };
  });
  const paper: Algo[] = BOT_IDS.map(id => {
    const bot = bots[id];                    // undefined: still loading, null: could not be read
    const state = bot ? botStatus(bot) : null;
    const acct = bot ? account(id, bot) : null;
    return {
      key: id, mark: BOTS[id].mark, name: BOTS[id].short, detail: BOTS[id].cadence, href: `#/paperbot/${id}/live`, live: false, type: isAlphaBot(id) ? "stocks" : "fno",
      state: !state ? (bot === null ? "attention" : "idle") : state.tone === "good" ? "running" : state.tone === "idle" ? "idle" : "attention",
      status: state?.label || (bot === null ? "Unavailable" : "Loading…"), pnl: acct?.change ?? null, pct: acct?.returnPct ?? null,
    };
  });
  const all = [...strategies, ...paper];
  const shown = all
    .filter(algo => (status === "all" || algo.state === status) && (type === "all" || algo.type === type) && (mode === "all" || algo.live === (mode === "live")))
    .sort((a, b) => STATE_ORDER[a.state] - STATE_ORDER[b.state]);
  const running = all.filter(algo => algo.state === "running").length;
  const reset = () => { setStatus("all"); setType("all"); setMode("all"); };
  return (
    <section className="card db-algos" aria-label="Algos">
      <div className="db-title">
        <span className="db-icon" aria-hidden="true"><IconBolt size={18} fill="currentColor" /></span>
        <h2>Algos</h2>
        <span className="muted">{data && Object.keys(bots).length ? `${running} running of ${all.length}` : <Spinner />}</span>
        <div className="db-filters">
          <select className="select" aria-label="Status" value={status} onChange={event => setStatus(event.target.value as typeof status)}>
            <option value="all">Any status</option><option value="running">Running</option><option value="attention">Needs attention</option><option value="idle">Idle</option>
          </select>
          <select className="select" aria-label="Type" value={type} onChange={event => setType(event.target.value as typeof type)}>
            <option value="all">Any type</option><option value="fno">F&amp;O</option><option value="stocks">Stocks</option>
          </select>
          <select className="select" aria-label="Mode" value={mode} onChange={event => setMode(event.target.value as typeof mode)}>
            <option value="all">Live and paper</option><option value="live">Live</option><option value="paper">Paper</option>
          </select>
        </div>
      </div>
      {shown.length ? (
        <ul className="db-rows">
          {shown.map(algo => (
            <li key={algo.key}>
              <a href={algo.href}>
                <span className="bc-mark" aria-hidden="true">{algo.mark}</span>
                <span className="db-name"><strong>{algo.name}</strong><small>{algo.detail}</small></span>
                <span className="db-tags">
                  <ModeBadge live={algo.live} />
                  <span className={`badge ${algo.state === "running" ? "good" : algo.state === "attention" ? "warn" : ""}`}>{algo.status}</span>
                </span>
                <span className="db-algo-pnl">
                  {algo.pnl == null
                    ? <small>{algo.href === "#/strategies" ? (algo.state === "running" ? "Manage" : "Set up") : ""}</small>
                    : <><b className={`num ${pnlTone(algo.pnl)}`}>{signedMoney(algo.pnl)}</b><small>{signedPercent(algo.pct, 2)} since start</small></>}
                </span>
                <IconChevron size={16} style={{ transform: "rotate(-90deg)" }} />
              </a>
            </li>
          ))}
        </ul>
      ) : (
        <EmptyPanel title="No algos match" action={<button type="button" className="btn primary" onClick={reset}>Show all algos</button>}>
          {mode === "live" ? "No algo set to live matches these filters." : "Try another status, type or mode."}
        </EmptyPanel>
      )}
    </section>
  );
}

export function OverviewPage() {
  const user = dashboardUser();
  const session = marketSession();
  const [mode, setMode] = useState<Mode>("live");
  return (
    <>
      <div className="db-hello">
        <h1><span aria-hidden="true">👋</span> {greeting()}{user ? <>, <span className="muted">{user}</span></> : null}</h1>
        <span className={`badge ${session.open ? "good" : "bad"}`}><span className={`dot ${session.open ? "good pulse" : "bad"}`} />{session.label}</span>
      </div>
      <Market />
      <div className="db-main">
        <section className="db-frame" aria-label="Today">
          <ProfitLoss mode={mode} onMode={setMode} />
          <OpenPositions mode={mode} />
        </section>
        <Algos />
      </div>
      <p className="note">P&amp;L is before brokerage, taxes and other charges, except on paper bots, where charges are included. All times are India Standard Time.</p>
    </>
  );
}
