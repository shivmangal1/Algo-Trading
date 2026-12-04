import { navigate } from "../App";
import { StrategyCard } from "../components/StrategyCard";
import { IconBook, IconPulse, IconShield } from "../components/icons";
import { ModeBadge, Segmented } from "../components/ui";
import { bookModeRows, positionRowKey, rowMode } from "../lib/books";
import { dashboardUser, strategySlots } from "../lib/env";
import { marketNumber, pnlTone, signedMoney, tickTime } from "../lib/format";
import { stopLossSummary } from "../lib/strategy";
import type { Scope } from "../lib/types";
import { useStore } from "../state/store";

function greeting() {
  const hour = Number(new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", hourCycle: "h23" }).format(new Date()));
  return hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
}

function Kpis() {
  const { data, books, booksLoaded, brokerId } = useStore();
  const broker = data?.brokers?.find(item => item.id === brokerId);
  const active = Object.values(data?.strategies || {}).filter(run => run?.active).length;
  const stop = stopLossSummary(data);
  const total = Number(books.totalPnl || 0);
  return (
    <section className="kpis overview" aria-label="Today at a glance">
      <article className="card kpi hero">
        <span className="label">Today's P&amp;L</span>
        <span className={`value num ${booksLoaded ? pnlTone(total) : "neutral"}`}>{booksLoaded ? signedMoney(total) : "—"}</span>
        <div className="split">
          <span><ModeBadge live /> Closed <b className={pnlTone(books.liveRealizedPnl)}>{signedMoney(books.liveRealizedPnl)}</b> · Open <b className={pnlTone(books.liveUnrealizedPnl)}>{signedMoney(books.liveUnrealizedPnl)}</b></span>
          <span><ModeBadge live={false} /> Closed <b className={pnlTone(books.paperRealizedPnl)}>{signedMoney(books.paperRealizedPnl)}</b> · Open <b className={pnlTone(books.paperUnrealizedPnl)}>{signedMoney(books.paperUnrealizedPnl)}</b></span>
        </div>
      </article>
      <article className="card kpi">
        <span className="label"><span className={`dot ${broker?.initialized ? "good" : "bad"}`} />Market data broker</span>
        <span className="value" style={{ fontSize: 19 }} title={broker?.name}>{broker?.initialized ? broker.name : "Not connected"}</span>
        <span className="sub">{broker?.initialized ? "Zerodha session verified" : data?.brokers?.some(item => item.broker === "zerodha") ? "Initialize broker to continue" : "Add Zerodha account"}</span>
      </article>
      <article className="card kpi">
        <span className="label">Active strategies</span>
        <span className="value num">{active}</span>
        <span className="sub">{active ? "Watching for EMA signals" : "No strategy running"}</span>
      </article>
      <article className="card kpi">
        <span className="label">Orders today</span>
        <span className="value num">{books.orders.length}</span>
        <span className="sub">All order statuses</span>
      </article>
      <article className="card kpi">
        <span className="label"><IconShield size={14} />Stop loss</span>
        <span className={`value num ${stop.alert ? "negative" : ""}`}>{stop.value}</span>
        <span className="sub" title={stop.detail}>{stop.detail}</span>
      </article>
    </section>
  );
}

function Telemetry() {
  const { data, marketFeed, marketKey, setMarketKey } = useStore();
  const slots = strategySlots();
  const config = data?.strategies?.[marketKey]?.config;
  const selected = config ? { label: config.symbol, token: config.token } : slots[marketKey];
  const latest = marketFeed?.latestTick || null;
  const ema = marketFeed?.liveEma || null;
  const position = ema?.position;
  return (
    <section className="card" aria-label="Market telemetry">
      <div className="card-head">
        <div>
          <h2>Market telemetry</h2>
          <p>Live price and EMA for the selected strategy slot</p>
        </div>
        {Object.keys(slots).length > 1 && (
          <Segmented label="Strategy slot" value={marketKey} onChange={setMarketKey}
            options={Object.entries(slots).map(([key, slot]) => ({ value: key, label: slot.label }))} />
        )}
      </div>
      <div className="telemetry">
        <div>
          <span className="eyebrow">Last traded price</span>
          <span className="muted">{selected ? `${selected.label} · Token ${selected.token || "N/A"}` : "Waiting for broker"}</span>
          <span className="big">{marketNumber(latest?.last_price)}</span>
          <div className="meta">
            <span className={`badge ${marketFeed?.connected ? "good" : "bad"}`}><span className={`dot ${marketFeed?.connected ? "good pulse" : "bad"}`} />{marketFeed?.connected ? "Connected" : "Disconnected"}</span>
            <span>{latest ? `Last tick ${tickTime(latest.received_at || latest.exchange_timestamp)}` : marketFeed?.lastError || "No ticks yet"}</span>
          </div>
        </div>
        <div>
          <span className="eyebrow">Live EMA</span>
          <span className="muted">{`EMA ${ema?.length || config?.emaLength || 50} · ${ema?.timeframe || "Selected timeframe"}`}</span>
          <span className="big">{marketNumber(ema?.currentEma)}</span>
          <div className="meta">
            <span className={`badge ${position === "ABOVE" ? "good" : position === "BELOW" ? "bad" : ""}`}>
              {position ? `Price ${position === "ABOVE" ? "▲ above" : position === "BELOW" ? "▼ below" : position.toLowerCase()} EMA` : "Waiting for EMA baseline"}
            </span>
            <span>{ema?.relation == null ? "Start the strategy to initialize EMA 50" : `Distance ${ema.relation >= 0 ? "+" : ""}${marketNumber(ema.relation)} · Tick ${tickTime(ema.updatedAt)}`}</span>
          </div>
        </div>
      </div>
    </section>
  );
}

function OpenPositions() {
  const { books, booksLoaded, setBookMode, setBookTab, openDialog } = useStore();
  const rows = [...bookModeRows(books.positions, "live"), ...bookModeRows(books.positions, "paper")].filter(row => Number(row.quantity) !== 0);
  const goBooks = () => { setBookTab("positions"); navigate("books"); };
  return (
    <section className="card" aria-label="Open positions">
      <div className="card-head">
        <div>
          <h2>Open positions</h2>
          <p>{booksLoaded ? `${rows.length} open across live and paper` : "Connect a broker to load positions"}</p>
        </div>
        <button type="button" className="btn sm" onClick={goBooks}><IconBook size={15} />Open books</button>
      </div>
      <div className="card-body" style={{ paddingTop: 10 }}>
        {rows.length ? (
          <div className="table-wrap">
            <table className="data">
              <thead>
                <tr><th>Instrument</th><th>Mode</th><th className="numeric">Qty.</th><th className="numeric">Avg.</th><th className="numeric">LTP</th><th className="numeric">P&amp;L</th></tr>
              </thead>
              <tbody>
                {rows.slice(0, 8).map(row => (
                  <tr key={positionRowKey(row)} className="clickable" onClick={() => { setBookMode(rowMode(row)); openDialog({ kind: "bookDetails", tab: "positions", key: positionRowKey(row) }); }}>
                    <td><div className="cell-sym"><strong>{row.tradingsymbol}</strong><small>{row.exchange} · {row.product}</small></div></td>
                    <td><ModeBadge live={rowMode(row) === "live"} /></td>
                    <td className={`numeric ${Number(row.quantity) < 0 ? "negative" : ""}`}>{Number(row.quantity || 0).toLocaleString("en-IN")}</td>
                    <td className="numeric">{marketNumber(row.average_price)}</td>
                    <td className="numeric">{marketNumber(row.last_price)}</td>
                    <td className={`numeric ${pnlTone(row.pnl)}`}>{signedMoney(row.pnl)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {rows.length > 8 && <p className="foot-note">Showing 8 of {rows.length}. <button type="button" className="btn sm ghost" onClick={goBooks}>View all</button></p>}
          </div>
        ) : (
          <div className="empty">
            <IconPulse size={22} />
            <strong>No open positions</strong>
            <span>Positions opened by strategies or manual orders appear here with live P&amp;L.</span>
          </div>
        )}
      </div>
    </section>
  );
}

export function OverviewPage() {
  const { data } = useStore();
  const slots = strategySlots();
  const user = dashboardUser();
  return (
    <>
      <div className="page-head">
        <div>
          <p className="eyebrow">Overview</p>
          <h1>{greeting()}{user ? `, ${user}` : ""}</h1>
          <p>{data ? "Everything you need for today's session, refreshed every few seconds." : "Loading your dashboard…"}</p>
        </div>
      </div>
      <Kpis />
      <Telemetry />
      <section aria-label="Strategies">
        <div className="page-head" style={{ marginBottom: 12 }}>
          <h2 style={{ fontSize: 17, fontWeight: 650 }}>Strategies</h2>
          <a href="#/strategies" className="btn sm ghost">Logs &amp; controls</a>
        </div>
        <div className="cards">
          {Object.entries(slots).map(([key, slot]) => <StrategyCard key={key} strategyKey={key} scope={(slot.scope || "FNO") as Scope} />)}
        </div>
      </section>
      <OpenPositions />
      <p className="note">P&amp;L is before brokerage, taxes and other charges. All times are India Standard Time.</p>
    </>
  );
}
