import type { ReactNode } from "react";
import { IconShield } from "../components/icons";
import { Alert, ModeBadge, Overlay } from "../components/ui";
import { bookDateParts, bookDateText, orderRowKey, positionRowKey, rowMode } from "../lib/books";
import { marketNumber, pnlTone, signedMoney } from "../lib/format";
import type { BookRow } from "../lib/types";
import { useStore } from "../state/store";

const price = (value: unknown) => (value == null || value === "" ? "—" : marketNumber(value));
const display = (value: unknown) => (value == null || value === "" ? "—" : String(value));

function Section({ title, values, extra }: { title: ReactNode; values: [string, unknown][]; extra?: ReactNode }) {
  return (
    <section style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <h3 className="section-title">{title}</h3>
      <dl className="kv">
        {values.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{display(value)}</dd></div>)}
      </dl>
      {extra}
    </section>
  );
}

function PositionContent({ row, account }: { row: BookRow; account: string }) {
  const realized = Number(row.realised ?? row.realized ?? 0);
  const stop = row.stoploss || row.trigger_price;
  const fills = row.fills || [];
  return (
    <>
      <div className="detail-metrics">
        <div><span>Position P&amp;L</span><strong className={`num ${pnlTone(row.pnl)}`}>{signedMoney(row.pnl)}</strong></div>
        <div><span>Net quantity</span><strong className="num">{Number(row.quantity || 0).toLocaleString("en-IN")}</strong></div>
        <div><span>Last traded price</span><strong className="num">{price(row.last_price)}</strong></div>
      </div>
      <Section title="Position" values={[
        ["Average entry price", price(row.average_price)], ["Realized P&L", signedMoney(realized)],
        ["Unrealized P&L", signedMoney(Number(row.pnl || 0) - realized)], ["Stop loss", Number(stop) > 0 ? price(stop) : "—"],
        ["Stop loss basis", row.stoploss_basis], ["Product", row.product],
      ]} />
      <Section title="Timing & account" values={[
        ["Opened", bookDateText(row.opened_at)], ["Closed", bookDateText(row.closed_at)], ["Broker account", account],
        ["Source", row.source || "Zerodha Live"], ["Position origin", row.position_origin], ["Trade ID", row.trade_id],
      ]} />
      <section style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <h3 className="section-title">Recorded fills <span className="nav-count">{fills.length}</span></h3>
        {fills.length ? (
          <div className="table-wrap" style={{ border: "1px solid var(--line)", borderRadius: "var(--radius-sm)" }}>
            <table className="data">
              <thead><tr><th>Date / Time</th><th>Side</th><th className="numeric">Qty.</th><th className="numeric">Price</th></tr></thead>
              <tbody>
                {fills.map((fill, index) => {
                  const parts = bookDateParts(fill.fill_timestamp);
                  return (
                    <tr key={index}>
                      <td>{parts ? <span className="cell-time"><span>{parts.date}</span><small>{parts.time}</small></span> : "—"}</td>
                      <td><span className={`badge ${fill.transaction_type === "BUY" ? "buy" : "sell"}`}>{fill.transaction_type || "—"}</span></td>
                      <td className="numeric">{display(fill.quantity)}</td>
                      <td className="numeric">{price(fill.average_price)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : <p className="note">No fill records are available for this position.</p>}
        <p className="note">Opening time comes from recorded fills. Earlier fills may be unavailable for carried positions. P&amp;L is before charges.</p>
      </section>
    </>
  );
}

function OrderContent({ row, account }: { row: BookRow; account: string }) {
  const { openDialog } = useStore();
  const message = row.status_message || row.status_message_raw || row.rejection_reason || row.reject_reason;
  return (
    <>
      <div className="detail-metrics">
        <div><span>Transaction</span><strong className={row.transaction_type === "BUY" ? "positive" : "negative"}>{row.transaction_type || "—"}</strong></div>
        <div><span>Order quantity</span><strong className="num">{display(row.quantity)}</strong></div>
        <div><span>Average fill price</span><strong className="num">{price(row.average_price)}</strong></div>
      </div>
      {message ? <Alert tone={String(row.status || "").includes("REJECT") ? "error" : "info"}>
        <strong>{String(row.status || "").includes("REJECT") ? "Rejection reason" : "Broker message"}:</strong> {String(message)}
      </Alert> : null}
      <Section title="Order" values={[
        ["Order ID", row.order_id], ["Order type", row.order_type], ["Product", row.product],
        ["Validity", row.validity], ["Variety", row.variety], ["Status", row.status],
      ]} />
      <Section title="Quantity & prices" values={[
        ["Filled quantity", row.filled_quantity], ["Pending quantity", row.pending_quantity], ["Cancelled quantity", row.cancelled_quantity],
        ["Limit price", Number(row.price) > 0 ? price(row.price) : "—"], ["Trigger price", Number(row.trigger_price) > 0 ? price(row.trigger_price) : "—"],
        ["Stop loss", Number(row.stoploss) > 0 ? price(row.stoploss) : "—"],
      ]} />
      <Section title="Timing & account" values={[
        ["Placed", bookDateText(row.order_timestamp)], ["Exchange time", bookDateText(row.exchange_timestamp)],
        ["Last updated", bookDateText(row.exchange_update_timestamp || row.updated_at)], ["Filled", bookDateText(row.fill_timestamp)],
        ["Broker account", account], ["Source", row.source || "Zerodha Live"],
      ]} />
      {row.manual_entry ? (
        <div className="panel">
          <Section title={<><IconShield size={14} style={{ verticalAlign: -2, marginRight: 6 }} />Stop-loss protection</>} values={[
            ["Status", row.protection?.status || "Not set"], ["Protected quantity", row.protection?.quantity ?? 0],
            ["Trigger", row.stoploss_config?.trigger ? price(row.stoploss_config.trigger) : "—"],
            ["Exit limit", row.stoploss_config?.limit ? price(row.stoploss_config.limit) : "—"],
          ]} />
          {row.protection?.error ? <Alert>{row.protection.error}</Alert> : null}
          <div><button type="button" className="btn" onClick={() => openDialog({ kind: "stoploss", row })}>Set / edit stop-loss</button></div>
        </div>
      ) : null}
      <p className="note">All timestamps are shown in India Standard Time (IST).</p>
    </>
  );
}

export function BookDetails({ tab, rowKey }: { tab: "positions" | "orders"; rowKey: string }) {
  const { books, data, closeDialog } = useStore();
  const isPosition = tab === "positions";
  const row = (books[tab] || []).find(item => (isPosition ? positionRowKey(item) : orderRowKey(item)) === rowKey);
  const broker = row ? data?.brokers?.find(item => String(item.id) === String(row.broker_id)) : undefined;
  const account = broker?.name || (row?.broker_id ? `Account #${row.broker_id}` : "—");
  const status = row ? (isPosition ? (Number(row.quantity) === 0 ? "Closed" : Number(row.quantity) > 0 ? "Long · Open" : "Short · Open") : row.status || "Unknown") : "";

  return (
    <Overlay
      as="drawer"
      title={row?.tradingsymbol || "Instrument details"}
      subtitle={isPosition ? "Position details" : "Order details"}
      onClose={closeDialog}
      footer={<button type="button" className="btn" onClick={closeDialog} data-autofocus>Close</button>}
    >
      {row ? (
        <>
          <div className="chips">
            <ModeBadge live={rowMode(row) === "live"} />
            {[row.exchange, row.product, row.source || "Zerodha Live", status].filter(Boolean).map(value => <span key={String(value)} className="badge">{String(value)}</span>)}
          </div>
          {isPosition ? <PositionContent row={row} account={account} /> : <OrderContent row={row} account={account} />}
        </>
      ) : (
        <div className="empty"><strong>This entry is no longer in the latest books.</strong><span>Close this view and refresh.</span></div>
      )}
    </Overlay>
  );
}
