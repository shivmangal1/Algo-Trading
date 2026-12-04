import { useState } from "react";
import { Alert, Field, ModeBadge, Overlay, Spinner } from "../components/ui";
import { api } from "../lib/api";
import { orderRowKey, rowMode } from "../lib/books";
import type { BookRow } from "../lib/types";
import { useStore } from "../state/store";

export function StoplossDialog({ row }: { row: BookRow }) {
  const { openDialog, confirm, toast, loadBooks } = useStore();
  const [trigger, setTrigger] = useState(row.stoploss_config?.trigger ? String(row.stoploss_config.trigger) : "");
  const [limit, setLimit] = useState(row.stoploss_config?.limit ? String(row.stoploss_config.limit) : "");
  const [busy, setBusy] = useState<"" | "save" | "cancel">("");
  const [error, setError] = useState("");
  const mode = rowMode(row);
  const back = () => openDialog({ kind: "bookDetails", tab: "orders", key: orderRowKey(row) });

  const change = async (cancel: boolean) => {
    if (busy) return;
    if (!cancel && !(Number(trigger) > 0)) { setError("Enter a trigger price above zero."); return; }
    if (!cancel && limit !== "" && !(Number(limit) > 0)) { setError("The exit limit must be above zero, or left empty."); return; }
    if (mode === "live" && !await confirm({
      title: `${cancel ? "Cancel" : "Update"} LIVE stop-loss?`,
      message: `${cancel ? "Cancel" : "Update"} LIVE stop-loss for ${row.tradingsymbol}?`,
      confirmLabel: cancel ? "Cancel stop-loss" : "Update stop-loss", danger: true,
    })) return;
    setBusy(cancel ? "cancel" : "save");
    setError("");
    try {
      const result = await api(`/api/manual-orders/${encodeURIComponent(String(row.order_id))}/stoploss`, {
        method: cancel ? "DELETE" : "PUT",
        body: JSON.stringify({ mode, brokerId: row.broker_id, stoploss_price: Number(trigger), stoploss_limit_price: Number(limit || 0) }),
      });
      if (result.ok === false) throw new Error(result.error || "Stop-loss update failed");
      toast(cancel ? "Stop-loss cancellation submitted." : `Stop-loss: ${result.protection?.status || "update submitted"}.`, "success");
      back();
      await loadBooks();
    } catch (failure) {
      setError((failure as Error).message);
    } finally { setBusy(""); }
  };

  return (
    <Overlay
      title="Stop-loss"
      subtitle={<>{row.transaction_type} {row.tradingsymbol} · {row.source} <ModeBadge live={mode === "live"} /></>}
      onClose={back}
      closable={!busy}
      onSubmit={event => { event.preventDefault(); void change(false); }}
      footer={<>
        <button type="button" className="btn danger-ghost" style={{ marginRight: "auto" }} disabled={Boolean(busy) || !row.stoploss_config?.enabled} onClick={() => change(true)}>
          {busy === "cancel" ? <Spinner /> : null}Cancel stop-loss
        </button>
        <button type="button" className="btn" onClick={back} disabled={Boolean(busy)}>Back</button>
        <button type="submit" className="btn primary" disabled={Boolean(busy)}>{busy === "save" ? <Spinner /> : null}Save stop-loss</button>
      </>}
    >
      <Alert>{error}</Alert>
      <div className="grid two">
        <Field label="Trigger price (₹)">
          <input className="input num" type="number" min={0.01} step={0.01} required value={trigger} onChange={event => setTrigger(event.target.value)} data-autofocus disabled={Boolean(busy)} />
        </Field>
        <Field label="Exit limit price (₹)">
          <input className="input num" type="number" min={0.01} step={0.01} placeholder="Same as trigger" value={limit} onChange={event => setLimit(event.target.value)} disabled={Boolean(busy)} />
        </Field>
      </div>
      <p className="note">DAY stop-limit exit. Fills only at the exit limit or better. Protection starts after the entry fills.</p>
    </Overlay>
  );
}
