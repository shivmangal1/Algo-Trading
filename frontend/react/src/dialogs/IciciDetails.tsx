import { Fragment, useCallback, useEffect, useState } from "react";
import { Alert, Field, Overlay, Spinner } from "../components/ui";
import { api, postJson } from "../lib/api";
import { money } from "../lib/format";
import type { IciciAccount, IciciFunds } from "../lib/types";
import { useStore } from "../state/store";

export const ICICI_WEB = "https://secure.icicidirect.com";

const FUND_ROWS: { key: keyof IciciFunds; label: string; hint: string }[] = [
  { key: "free", label: "F&O margin available", hint: "F&O limit minus what open trades block" },
  { key: "fnoLimit", label: "F&O limit", hint: "ICICI's F&O trading limit, including margin from pledged shares" },
  { key: "fnoBlocked", label: "Used by F&O positions", hint: "Margin blocked by open F&O orders and positions" },
  { key: "bankBalance", label: "Bank balance", hint: "Cash in the linked bank account" },
  { key: "allocatedEquity", label: "Allocated to equity", hint: "Funds set aside for the equity segment" },
  { key: "blockedEquity", label: "Blocked by equity trades", hint: "Used by equity orders and positions" },
  { key: "allocatedFno", label: "Allocated to F&O", hint: "Funds set aside for futures and options" },
  { key: "unallocated", label: "Unallocated", hint: "Not yet given to any segment" },
];

const qty = (value: number) => value.toLocaleString("en-IN", { maximumFractionDigits: 0 });

export function IciciDetails({ brokerId }: { brokerId: number }) {
  const { closeDialog, loadDashboard, toast, confirm } = useStore();
  const [account, setAccount] = useState<IciciAccount | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<"" | "refresh" | "session" | "disconnect" | "remove">("");
  const [apiSession, setApiSession] = useState("");

  const url = (refresh = false) => `/api/brokers/${brokerId}/icici?holdings=1${refresh ? "&refresh=1" : ""}`;
  const load = useCallback(async () => {
    try {
      setAccount(await api<IciciAccount>(url()));
      setError("");
    } catch (failure) { setError((failure as Error).message); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [brokerId]);
  useEffect(() => { load(); }, [load]);

  const act = async (kind: typeof busy, run: () => Promise<IciciAccount | void>) => {
    setBusy(kind);
    try {
      const result = await run();
      if (result) {
        // session / disconnect replies carry no holdings: reload them when connected
        setAccount(result.connected && !result.holdings ? await api<IciciAccount>(url()) : result);
        if (result.message) toast(result.message, "success");
      }
      setError("");
      await loadDashboard();
    } catch (failure) { setError((failure as Error).message); }
    finally { setBusy(""); }
  };

  const remove = async () => {
    if (!await confirm({ title: "Remove this ICICI Direct account?", message: "The saved API key, secret key and session are deleted from this dashboard. Nothing changes in your ICICI account.", confirmLabel: "Remove account", danger: true })) return;
    await act("remove", async () => { await api(`/api/brokers/${brokerId}`, { method: "DELETE" }); closeDialog(); });
  };
  const disconnect = async () => {
    if (!await confirm({ title: "Disconnect ICICI Direct?", message: "The dashboard forgets today's session. The API key and secret stay, so reconnecting is one login.", confirmLabel: "Disconnect", danger: true })) return;
    await act("disconnect", () => postJson<IciciAccount>(`/api/brokers/${brokerId}/icici/disconnect`));
  };

  const funds = account?.funds;
  const status = !account ? "" : account.connected ? "Connected" : account.error === "Disconnected" ? "Disconnected" : "Login needed";

  return (
    <Overlay as="drawer" title={account?.broker.name || "ICICI Direct"} subtitle="ICICI Direct broker details (Breeze API, read-only)" onClose={closeDialog}
      footer={<>
        <button type="button" className="btn danger-ghost" style={{ marginRight: "auto" }} onClick={remove} disabled={!!busy}>{busy === "remove" ? <Spinner /> : null}Remove account</button>
        <button type="button" className="btn" onClick={closeDialog} data-autofocus>Close</button>
      </>}>
      <Alert>{error}</Alert>
      {!account ? <div className="empty"><Spinner /><strong>Loading ICICI Direct account…</strong></div> : (
        <>
          <div className="chips">
            <span className={`badge ${account.connected ? "good" : "bad"}`}><span className={`dot ${account.connected ? "good" : "bad"}`} />{status}</span>
            {account.segments.map(name => <span key={name} className="badge">{name}</span>)}
          </div>
          {!account.connected && account.error && !["Disconnected", "Log in at ICICI Direct"].includes(account.error) ? <Alert tone="warn">{account.error}</Alert> : null}

          <section className="panel">
            <div className="section-title">Daily login</div>
            <p className="muted" style={{ fontSize: 13 }}>
              ICICI asks for a fresh login (with OTP) every day; there is no token to renew.
              If your ICICI app's redirect URL is <code className="mono">{account.redirectUrl}</code>, the login finishes by itself.
              Otherwise copy the <b>apisession</b> value (or the whole address) from the page ICICI opens after login and paste it below.
            </p>
            <div className="right" style={{ gap: 8, justifyContent: "flex-start" }}>
              <a className="btn sm primary" href={account.loginUrl}>{account.connected ? "Log in again" : "Log in at ICICI"}</a>
              {account.connected ? <button type="button" className="btn sm ghost" disabled={!!busy} onClick={disconnect}>{busy === "disconnect" ? <Spinner /> : null}Disconnect</button> : null}
            </div>
            <Field label="Paste the API session">
              <div className="right" style={{ gap: 8 }}>
                <input className="input" type="password" autoComplete="new-password" value={apiSession} onChange={event => setApiSession(event.target.value)} placeholder="apisession value or the full address" />
                <button type="button" className="btn sm" disabled={!apiSession.trim() || !!busy}
                  onClick={() => act("session", async () => { const result = await postJson<IciciAccount>(`/api/brokers/${brokerId}/icici/session`, { apiSession: apiSession.trim() }); setApiSession(""); return result; })}>
                  {busy === "session" ? <Spinner /> : null}Connect
                </button>
              </div>
            </Field>
          </section>

          <section className="panel">
            <div className="section-title">Account</div>
            <dl className="dhan-dl">
              <dt>User ID</dt><dd className="mono">{account.userId || "—"}</dd>
              <dt>Name</dt><dd>{account.userName || "—"}</dd>
              <dt>Logged in</dt><dd>{account.loggedInAt ? new Date(account.loggedInAt).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short", hour: "numeric", minute: "2-digit" }) + " IST" : "—"}</dd>
            </dl>
          </section>

          <section className="panel">
            <div className="section-title" style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              Funds
              <button type="button" className="btn sm ghost" disabled={!!busy || !account.connected} onClick={() => act("refresh", () => api<IciciAccount>(url(true)))}>
                {busy === "refresh" ? <Spinner /> : null}Refresh
              </button>
            </div>
            {funds ? (
              <dl className="dhan-dl">
                {FUND_ROWS.map(row => (
                  <Fragment key={row.key}><dt title={row.hint}>{row.label}</dt><dd className={row.key === "free" ? "strong" : undefined}>{money(funds[row.key])}</dd></Fragment>
                ))}
              </dl>
            ) : <p className="muted" style={{ fontSize: 13 }}>Log in to see your funds.</p>}
            {account.checkedAt ? <small className="muted">Checked {new Date(account.checkedAt).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit", second: "2-digit" })}</small> : null}
          </section>

          {account.connected ? (
            <section className="panel">
              <div className="section-title">Demat holdings{account.holdings ? ` (${account.holdings.length})` : ""}</div>
              {account.holdingsError ? <Alert tone="warn">{account.holdingsError}</Alert> : null}
              {account.holdings?.length ? (
                <div className="table-wrap" style={{ border: "1px solid var(--line)", borderRadius: "var(--radius-sm)", maxHeight: 300 }}><table className="data">
                  <thead><tr><th>Stock</th><th className="numeric">Qty</th><th className="numeric">Free</th><th className="numeric">Blocked</th></tr></thead>
                  <tbody>
                    {account.holdings.map(row => (
                      <tr key={row.isin || row.symbol}><td title={row.isin}>{row.symbol}</td><td className="numeric">{qty(row.quantity)}</td><td className="numeric">{qty(row.available)}</td><td className="numeric">{qty(row.blocked)}</td></tr>
                    ))}
                  </tbody>
                </table></div>
              ) : account.holdings ? <p className="muted" style={{ fontSize: 13 }}>No shares in the demat account.</p> : null}
              <div className="section-title" style={{ marginTop: 12 }}>Open positions{account.positions ? ` (${account.positions.length})` : ""}</div>
              {account.positions?.length ? (
                <div className="table-wrap" style={{ border: "1px solid var(--line)", borderRadius: "var(--radius-sm)", maxHeight: 300 }}><table className="data">
                  <thead><tr><th>Instrument</th><th>Side</th><th className="numeric">Qty</th><th className="numeric">Avg</th><th className="numeric">LTP</th><th className="numeric">P&amp;L</th></tr></thead>
                  <tbody>
                    {account.positions.map((row, index) => (
                      <tr key={index}>
                        <td>{row.symbol}{row.right && row.right.toLowerCase() !== "others" ? ` ${row.strike} ${row.right}` : ""}{row.expiry ? <small className="muted"> {row.expiry.slice(0, 11)}</small> : null}</td>
                        <td>{row.action}</td><td className="numeric">{qty(row.quantity)}</td>
                        <td className="numeric">{row.averagePrice.toFixed(2)}</td><td className="numeric">{row.ltp.toFixed(2)}</td>
                        <td className={`numeric ${row.pnl >= 0 ? "positive" : "negative"}`}>{money(row.pnl)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table></div>
              ) : account.positions ? <p className="muted" style={{ fontSize: 13 }}>No open positions.</p> : null}
            </section>
          ) : null}
        </>
      )}
    </Overlay>
  );
}
