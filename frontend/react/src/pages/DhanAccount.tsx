import { useCallback, useEffect, useMemo, useState } from "react";
import { IconRefresh } from "../components/icons";
import { Alert, Spinner } from "../components/ui";
import { api } from "../lib/api";
import { pnlTone } from "../lib/format";
import type { DhanFunds } from "../lib/types";
import { useStore } from "../state/store";

/** Dhan account, read-only: funds in full, demat holdings with P&L, today's positions and orders. */

interface DhanHolding {
  symbol: string; isin: string; exchange: string; quantity: number; dpQuantity: number; t1Quantity: number;
  availableQuantity: number; collateralQuantity: number; averagePrice: number; ltp: number; invested: number; value: number; pnl: number;
}
interface DhanPosition {
  symbol: string; segment: string; product: string; positionType: string; netQuantity: number; buyQuantity: number; sellQuantity: number;
  buyAverage: number; sellAverage: number; costPrice: number; carryForwardQuantity: number; realized: number; unrealized: number; pnl: number;
  expiry: string; optionType: string; strike: number;
}
interface DhanOrder {
  orderId: string; time: string; symbol: string; segment: string; product: string; side: string; orderType: string;
  quantity: number; filledQuantity: number; price: number; averagePrice: number; status: string; remark: string;
}
interface DhanProfile { clientId: string; tokenValidity: string; segments: string[]; ddpi: string; mtf: string; dataPlan: string }
interface DhanPage {
  connected: boolean; error?: string | null; brokerId: number | null; name?: string; clientId?: string | null; clientName?: string | null;
  funds?: DhanFunds | null; expiryTime?: string | null; checkedAt?: string;
  holdings?: DhanHolding[]; positions?: DhanPosition[]; orders?: DhanOrder[]; profile?: DhanProfile | null;
}

const REFRESH_MS = 60_000;
const SEGMENTS: Record<string, string> = { E: "Equity", D: "F&O", C: "Currency", M: "Commodity" };
const num = (value: number, digits = 2) => value.toLocaleString("en-IN", { maximumFractionDigits: digits, minimumFractionDigits: digits });
const rupees = (value: number) => `₹${num(value)}`;
const signed = (value: number) => `${value > 0 ? "+" : value < 0 ? "-" : ""}₹${num(Math.abs(value))}`;
const percent = (value: number) => `${value > 0 ? "+" : ""}${value.toFixed(2)}%`;
const pretty = (text: string) => text.replace(/_/g, " ");

function Figure({ label, value, tone, hint }: { label: string; value: string; tone?: string; hint?: string }) {
  return <div title={hint}><span>{label}</span><strong className={tone}>{value}</strong></div>;
}

export function DhanAccountPage() {
  const { openDialog } = useStore();
  const [page, setPage] = useState<DhanPage | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const load = useCallback(async (refresh = false) => {
    setLoading(true);
    try {
      setPage(await api<DhanPage>(`/api/dhan/account${refresh ? "?refresh=1" : ""}`));
      setError("");
    } catch (failure) { setError((failure as Error).message); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => {
    load();
    const timer = window.setInterval(() => load(), REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [load]);

  const holdings = useMemo(() => page?.holdings || [], [page]);
  const positions = useMemo(() => page?.positions || [], [page]);
  const open = positions.filter(row => row.netQuantity !== 0);
  const totals = useMemo(() => holdings.reduce((acc, row) => ({
    invested: acc.invested + row.invested, value: acc.value + row.value, pnl: acc.pnl + row.pnl,
  }), { invested: 0, value: 0, pnl: 0 }), [holdings]);
  const positionPnl = positions.reduce((sum, row) => sum + row.pnl, 0);
  const funds = page?.funds;

  return (
    <>
      <div className="page-head">
        <div>
          <p className="eyebrow">Dhan · read-only</p>
          <h1>Dhan account</h1>
          <p>Funds, demat holdings and today's positions and orders at Dhan. Nothing here places orders.</p>
        </div>
        <div className="right" style={{ gap: 8 }}>
          {page?.checkedAt ? <small className="muted">Updated {new Date(page.checkedAt).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "numeric", minute: "2-digit", second: "2-digit" })} IST · every minute</small> : null}
          <button type="button" className="btn sm ghost" onClick={() => load(true)} disabled={loading}>{loading ? <Spinner /> : <IconRefresh size={15} />}Refresh</button>
        </div>
      </div>

      <Alert>{error}</Alert>
      {!page ? <div className="empty"><Spinner /><strong>Loading Dhan…</strong></div> : !page.connected ? (
        <section className="card">
          <div className="card-body" style={{ display: "flex", flexDirection: "column", gap: 10, alignItems: "flex-start" }}>
            <Alert tone="warn">{page.error || "Dhan is not connected."}</Alert>
            {page.brokerId
              ? <button type="button" className="btn primary" onClick={() => openDialog({ kind: "dhanDetails", brokerId: page.brokerId! })}>Connect Dhan</button>
              : <button type="button" className="btn primary" onClick={() => openDialog({ kind: "broker", broker: "dhan" })}>Add Dhan account</button>}
          </div>
        </section>
      ) : (
        <>
          <section className="card icici-summary" aria-label="Dhan summary">
            <Figure label="Holdings value" value={rupees(totals.value)} hint="Last price × quantity" />
            <Figure label="Invested" value={rupees(totals.invested)} hint="Average cost × quantity" />
            <Figure label="Holdings P&L" tone={pnlTone(totals.pnl)}
              value={`${signed(totals.pnl)}${totals.invested ? `  ${percent(totals.pnl / totals.invested * 100)}` : ""}`} />
            <Figure label="Today's positions P&L" tone={pnlTone(positionPnl)} value={positions.length ? signed(positionPnl) : "—"} hint="Realised + unrealised, from Dhan" />
            <Figure label="Available margin" value={funds ? rupees(funds.available) : "—"} />
            <Figure label="Withdrawable" value={funds ? rupees(funds.withdrawable) : "—"} />
          </section>

          <section className="card" aria-label="Funds">
            <div className="card-head"><div><h2>Funds</h2><p>Dhan's fund limit for {page.clientName || page.clientId}.</p></div></div>
            <div className="card-body">
              <div className="icici-summary dhan-funds">
                <Figure label="Available balance" value={funds ? rupees(funds.available) : "—"} hint="What you can trade with now" />
                <Figure label="Opening limit (SOD)" value={funds ? rupees(funds.sodLimit) : "—"} hint="Start-of-day limit" />
                <Figure label="Collateral" value={funds ? rupees(funds.collateral) : "—"} hint="Margin from pledged shares" />
                <Figure label="Utilised" value={funds ? rupees(funds.utilized) : "—"} hint="Margin used by orders and positions" />
                <Figure label="Receivable" value={funds ? rupees(funds.receivable) : "—"} hint="Sale money still to settle" />
                <Figure label="Blocked payout" value={funds ? rupees(funds.blockedPayout) : "—"} hint="Withdrawal requests in progress" />
                <Figure label="Withdrawable" value={funds ? rupees(funds.withdrawable) : "—"} />
              </div>
            </div>
          </section>

          <section className="card" aria-label="Holdings">
            <div className="card-head"><div><h2>Holdings · {holdings.length}</h2><p>Shares in your Dhan demat account. P&amp;L is from your average cost to the last price.</p></div></div>
            {holdings.length ? (
              <div className="table-wrap">
                <table className="data" aria-label="Dhan holdings">
                  <thead>
                    <tr>
                      <th>Stock</th><th className="numeric">Qty</th><th className="numeric">Avg. cost</th><th className="numeric">LTP</th>
                      <th className="numeric">Invested</th><th className="numeric">Current value</th><th className="numeric">P&amp;L</th><th className="numeric">P&amp;L %</th>
                    </tr>
                  </thead>
                  <tbody>
                    {holdings.map(row => (
                      <tr key={row.isin || row.symbol}>
                        <td><strong>{row.symbol}</strong> <small className="muted">{row.isin}</small></td>
                        <td className="numeric" title={`In demat ${row.dpQuantity} · T1 ${row.t1Quantity} · free to sell ${row.availableQuantity} · pledged ${row.collateralQuantity}`}>
                          {row.quantity}{row.t1Quantity ? <small className="muted"> ({row.t1Quantity} T1)</small> : null}
                        </td>
                        <td className="numeric">{num(row.averagePrice)}</td>
                        <td className="numeric">{row.ltp ? num(row.ltp) : "—"}</td>
                        <td className="numeric">{num(row.invested)}</td>
                        <td className="numeric">{num(row.value)}</td>
                        <td className={`numeric ${pnlTone(row.pnl)}`}>{signed(row.pnl)}</td>
                        <td className={`numeric ${pnlTone(row.pnl)}`}>{row.invested ? percent(row.pnl / row.invested * 100) : "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                  {holdings.length > 1 ? (
                    <tfoot>
                      <tr>
                        <td><strong>Total</strong></td><td /><td /><td />
                        <td className="numeric"><strong>{num(totals.invested)}</strong></td>
                        <td className="numeric"><strong>{num(totals.value)}</strong></td>
                        <td className={`numeric ${pnlTone(totals.pnl)}`}><strong>{signed(totals.pnl)}</strong></td>
                        <td className={`numeric ${pnlTone(totals.pnl)}`}><strong>{totals.invested ? percent(totals.pnl / totals.invested * 100) : "—"}</strong></td>
                      </tr>
                    </tfoot>
                  ) : null}
                </table>
              </div>
            ) : <div className="card-body"><p className="muted">No holdings at Dhan.</p></div>}
          </section>

          <section className="card" aria-label="Positions">
            <div className="card-head"><div><h2>Today's positions · {open.length} open</h2><p>Intraday and carried positions in every segment, as Dhan reports them.</p></div></div>
            {positions.length ? (
              <div className="table-wrap">
                <table className="data" aria-label="Dhan positions">
                  <thead>
                    <tr>
                      <th>Instrument</th><th>Product</th><th className="numeric">Net qty</th><th className="numeric">Buy</th><th className="numeric">Sell</th>
                      <th className="numeric">Realised</th><th className="numeric">Unrealised</th><th className="numeric">P&amp;L</th>
                    </tr>
                  </thead>
                  <tbody>
                    {positions.map(row => (
                      <tr key={`${row.segment}|${row.symbol}|${row.product}`} className={row.netQuantity === 0 ? "muted" : undefined}>
                        <td>
                          {row.netQuantity !== 0 ? <span className={`icici-side ${row.netQuantity < 0 ? "sell" : "buy"}`}>{row.netQuantity < 0 ? "SHORT" : "LONG"}</span> : <span className="icici-side">CLOSED</span>}
                          <strong>{row.symbol}</strong> <small className="muted">{pretty(row.segment)}</small>
                        </td>
                        <td>{pretty(row.product)}</td>
                        <td className="numeric">{row.netQuantity}</td>
                        <td className="numeric">{row.buyQuantity ? `${row.buyQuantity} @ ${num(row.buyAverage)}` : "—"}</td>
                        <td className="numeric">{row.sellQuantity ? `${row.sellQuantity} @ ${num(row.sellAverage)}` : "—"}</td>
                        <td className={`numeric ${pnlTone(row.realized)}`}>{signed(row.realized)}</td>
                        <td className={`numeric ${pnlTone(row.unrealized)}`}>{signed(row.unrealized)}</td>
                        <td className={`numeric ${pnlTone(row.pnl)}`}><strong>{signed(row.pnl)}</strong></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : <div className="card-body"><p className="muted">No positions at Dhan today.</p></div>}
          </section>

          <section className="card" aria-label="Orders">
            <div className="card-head"><div><h2>Today's orders · {page.orders?.length || 0}</h2><p>Dhan keeps only today's order book. Newest first.</p></div></div>
            {page.orders?.length ? (
              <div className="table-wrap" style={{ maxHeight: 420 }}>
                <table className="data" aria-label="Dhan orders">
                  <thead><tr><th>Time</th><th>Instrument</th><th>Side</th><th>Type</th><th className="numeric">Qty</th><th className="numeric">Price</th><th className="numeric">Avg fill</th><th>Status</th></tr></thead>
                  <tbody>
                    {page.orders.map(order => (
                      <tr key={order.orderId} title={`Order ${order.orderId}${order.remark ? ` · ${order.remark}` : ""}`}>
                        <td className="muted">{order.time.slice(11, 19) || order.time}</td>
                        <td><strong>{order.symbol}</strong> <small className="muted">{pretty(order.product)}</small></td>
                        <td><span className={`badge ${order.side.toUpperCase() === "SELL" ? "bad" : "good"}`}>{order.side}</span></td>
                        <td>{pretty(order.orderType)}</td>
                        <td className="numeric">{order.filledQuantity}/{order.quantity}</td>
                        <td className="numeric">{order.price ? num(order.price) : "Market"}</td>
                        <td className="numeric">{order.averagePrice ? num(order.averagePrice) : "—"}</td>
                        <td><span className={`badge ${/traded|complete/i.test(order.status) ? "good" : /reject|cancel|expired/i.test(order.status) ? "bad" : ""}`}>{pretty(order.status)}</span></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : <div className="card-body"><p className="muted">No orders at Dhan today.</p></div>}
          </section>

          <p className="muted icici-note">
            Client {page.clientId}
            {page.profile ? <>
              {" · "}Segments {page.profile.segments.map(code => SEGMENTS[code] || code).join(", ") || "—"}
              {" · "}DDPI {page.profile.ddpi || "—"} · MTF {page.profile.mtf || "—"} · Data plan {page.profile.dataPlan || "—"}
              {page.profile.tokenValidity ? <> · Token valid until {page.profile.tokenValidity}</> : null}
            </> : null}
          </p>
        </>
      )}
    </>
  );
}
