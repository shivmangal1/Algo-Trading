import { Fragment, useCallback, useEffect, useState } from "react";
import { Alert, Field, Overlay, Spinner } from "../components/ui";
import { api, postJson } from "../lib/api";
import { money } from "../lib/format";
import type { DhanAccount } from "../lib/types";
import { useStore } from "../state/store";

export const DHAN_WEB = "https://web.dhan.co";

/** "in 19 h 40 min", "in 12 min", "expired". */
export function expiresText(seconds: number | null | undefined): string {
  if (seconds == null) return "unknown";
  if (seconds <= 0) return "expired";
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  return hours ? `in ${hours} h ${minutes} min` : `in ${Math.max(minutes, 1)} min`;
}

const FUND_ROWS: { key: keyof NonNullable<DhanAccount["funds"]>; label: string; hint: string }[] = [
  { key: "available", label: "Available margin", hint: "What you can use for new trades now" },
  { key: "sodLimit", label: "Opening balance", hint: "Start-of-day limit" },
  { key: "utilized", label: "Used margin", hint: "Blocked by open positions and orders" },
  { key: "collateral", label: "Collateral", hint: "Margin from pledged holdings" },
  { key: "receivable", label: "Receivable", hint: "Sale proceeds not yet credited" },
  { key: "blockedPayout", label: "Blocked for payout", hint: "Withdrawal requests in progress" },
  { key: "withdrawable", label: "Withdrawable", hint: "What you can withdraw to your bank" },
];

export function DhanDetails({ brokerId }: { brokerId: number }) {
  const { closeDialog, loadDashboard, toast, confirm } = useStore();
  const [account, setAccount] = useState<DhanAccount | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<"" | "refresh" | "renew" | "token" | "remove" | "consent" | "apikey" | "code">("");
  const [token, setToken] = useState("");
  const [tokenId, setTokenId] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [apiSecret, setApiSecret] = useState("");
  const [pin, setPin] = useState("");
  const [code, setCode] = useState("");

  const load = useCallback(async (refresh = false) => {
    try {
      setAccount(await api<DhanAccount>(`/api/brokers/${brokerId}/dhan${refresh ? "?refresh=1" : ""}`));
      setError("");
    } catch (failure) { setError((failure as Error).message); }
  }, [brokerId]);
  useEffect(() => { load(); }, [load]);

  const act = async (kind: typeof busy, run: () => Promise<DhanAccount | void>) => {
    setBusy(kind);
    try {
      const result = await run();
      if (result) { setAccount(result); if (result.message) toast(result.message, "success"); }
      setError("");
      await loadDashboard();
    } catch (failure) { setError((failure as Error).message); }
    finally { setBusy(""); }
  };

  const remove = async () => {
    if (!await confirm({ title: "Remove this Dhan account?", message: "The saved client ID, token, PIN and TOTP secret are deleted from this dashboard. Nothing changes in your Dhan account.", confirmLabel: "Remove account", danger: true })) return;
    await act("remove", async () => { await api(`/api/brokers/${brokerId}`, { method: "DELETE" }); closeDialog(); });
  };

  const funds = account?.funds;
  const status = !account ? "" : account.connected ? "Connected" : account.error === "Disconnected" ? "Disconnected" : "Not connected";

  return (
    <Overlay as="drawer" title={account?.broker.name || "Dhan"} subtitle="Dhan broker details" onClose={closeDialog}
      footer={<>
        <button type="button" className="btn danger-ghost" style={{ marginRight: "auto" }} onClick={remove} disabled={!!busy}>{busy === "remove" ? <Spinner /> : null}Remove account</button>
        <button type="button" className="btn" onClick={closeDialog} data-autofocus>Close</button>
      </>}>
      <Alert>{error}</Alert>
      {!account ? <div className="empty"><Spinner /><strong>Loading Dhan account…</strong></div> : (
        <>
          <div className="chips">
            <span className={`badge ${account.connected ? "good" : "bad"}`}><span className={`dot ${account.connected ? "good" : "bad"}`} />{status}</span>
            {account.autoLogin ? <span className="badge">Automatic daily login</span> : null}
            {account.ddpi ? <span className="badge">DDPI active</span> : null}
          </div>
          {!account.connected && account.error && account.error !== "Disconnected" && !account.badTotpSecret ? <Alert tone="warn">{account.error}</Alert> : null}

          <section className="panel">
            <div className="section-title">Account</div>
            <dl className="dhan-dl">
              <dt>Client ID</dt><dd className="mono">{account.clientId || "—"}</dd>
              <dt>Name</dt><dd>{account.clientName || "—"}</dd>
              <dt>UCC</dt><dd className="mono">{account.ucc || "—"}</dd>
              <dt>Access token</dt>
              <dd>{account.connected || account.expiresInSeconds ? `Expires ${expiresText(account.expiresInSeconds)}` : "None"}
                {account.expiryTime ? <small className="muted"> · {new Date(account.expiryTime).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short", hour: "numeric", minute: "2-digit" })} IST</small> : null}</dd>
            </dl>
          </section>

          <section className="panel">
            <div className="section-title" style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              Funds &amp; margin
              <button type="button" className="btn sm ghost" disabled={!!busy || !account.connected} onClick={() => act("refresh", () => api<DhanAccount>(`/api/brokers/${brokerId}/dhan?refresh=1`))}>
                {busy === "refresh" ? <Spinner /> : null}Refresh margin
              </button>
            </div>
            {funds ? (
              <dl className="dhan-dl">
                {FUND_ROWS.map(row => (
                  <Fragment key={row.key}><dt title={row.hint}>{row.label}</dt><dd className={row.key === "available" ? "strong" : undefined}>{money(funds[row.key])}</dd></Fragment>
                ))}
              </dl>
            ) : <p className="muted" style={{ fontSize: 13 }}>Connect to see your margin.</p>}
            {account.checkedAt ? <small className="muted">Checked {new Date(account.checkedAt).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit", second: "2-digit" })}</small> : null}
          </section>

          {account.connected ? (
            <section className="panel">
              <div className="section-title">Token</div>
              <p className="muted" style={{ fontSize: 13 }}>
                Connected. Dhan tokens last 24 hours; the dashboard renews this one by itself when less than 2 hours are left.
                {" "}<b>Regenerate</b> extends it by another 24 hours now.
              </p>
              <div className="right" style={{ gap: 8, justifyContent: "flex-start" }}>
                <button type="button" className="btn sm primary" disabled={!!busy} onClick={() => act("renew", () => postJson<DhanAccount>(`/api/brokers/${brokerId}/dhan/renew`))}>
                  {busy === "renew" ? <><Spinner />Regenerating…</> : "Regenerate token"}
                </button>
              </div>
            </section>
          ) : null}

          <section className="panel dhan-connect">
            <div className="section-title">{account.connected ? "Connect again" : "Connect"}</div>
            {account.badTotpSecret ? (
              <Alert tone="warn">The saved "TOTP secret" is not one: it should be the long letters-and-digits code from Dhan's <b>Setup TOTP</b> page, not the 6-digit number. Automatic daily login is off until it is fixed; use one of the ways below.</Alert>
            ) : null}

            <div className="dhan-way">
              <strong>1. Log in at Dhan <span className="badge good">easiest</span></strong>
              {account.apiKeySaved ? (
                <>
                  <p className="muted">Opens Dhan's login page. Enter your PIN / OTP there and you come straight back here, connected.</p>
                  <div className="right" style={{ gap: 8, justifyContent: "flex-start" }}>
                    <a className="btn primary" href={account.loginUrl}>Log in at Dhan</a>
                  </div>
                  <details>
                    <summary className="muted">Landed on a page that would not open?</summary>
                    <p className="muted">Paste its whole address (it contains <code className="mono">tokenId=</code>). To skip this step, set your Dhan app's Redirect URL to <code className="mono">{account.redirectUrl}</code>.</p>
                    <div className="right" style={{ gap: 8 }}>
                      <input className="input" value={tokenId} onChange={event => setTokenId(event.target.value)} placeholder="…?tokenId=…" aria-label="Address after Dhan login" />
                      <button type="button" className="btn sm" disabled={!tokenId.trim() || !!busy}
                        onClick={() => act("consent", async () => { const result = await postJson<DhanAccount>(`/api/brokers/${brokerId}/dhan/consent`, { tokenId: tokenId.trim() }); setTokenId(""); return result; })}>
                        {busy === "consent" ? <Spinner /> : null}Connect
                      </button>
                    </div>
                  </details>
                </>
              ) : (
                <>
                  <p className="muted">
                    One-time setup (valid 12 months): on <a href={DHAN_WEB} target="_blank" rel="noreferrer">web.dhan.co</a> open <b>Profile → Trading &amp; Data APIs</b>,
                    choose <b>API key</b>, enter any app name and this Redirect URL: <code className="mono">{account.redirectUrl}</code>. Copy the API key and secret here.
                  </p>
                  <div className="grid two">
                    <Field label="API key"><input className="input" autoComplete="off" value={apiKey} onChange={event => setApiKey(event.target.value)} /></Field>
                    <Field label="API secret"><input className="input" type="password" autoComplete="new-password" value={apiSecret} onChange={event => setApiSecret(event.target.value)} /></Field>
                  </div>
                  <div className="right" style={{ gap: 8, justifyContent: "flex-start" }}>
                    <button type="button" className="btn sm primary" disabled={!apiKey.trim() || !apiSecret.trim() || !!busy}
                      onClick={() => act("apikey", async () => { const result = await postJson<DhanAccount>(`/api/brokers/${brokerId}/dhan/apikey`, { apiKey: apiKey.trim(), apiSecret: apiSecret.trim() }); setApiKey(""); setApiSecret(""); return result; })}>
                      {busy === "apikey" ? <Spinner /> : null}Save API key
                    </button>
                  </div>
                </>
              )}
            </div>

            <div className="dhan-way">
              <strong>2. PIN + code from your authenticator app</strong>
              <p className="muted">Connects for 24 hours right now. Needs TOTP set up on Dhan (web.dhan.co → Trading APIs → Setup TOTP). Nothing is saved.</p>
              <div className="right" style={{ gap: 8, justifyContent: "flex-start" }}>
                <input className="input" style={{ maxWidth: 130 }} type="password" inputMode="numeric" autoComplete="new-password" placeholder="Dhan PIN" aria-label="Dhan PIN" value={pin} onChange={event => setPin(event.target.value)} />
                <input className="input mono" style={{ maxWidth: 130 }} inputMode="numeric" autoComplete="one-time-code" maxLength={6} placeholder="6-digit code" aria-label="Authenticator code" value={code} onChange={event => setCode(event.target.value.replace(/\D/g, ""))} />
                <button type="button" className="btn sm" disabled={!pin.trim() || code.length !== 6 || !!busy}
                  onClick={() => act("code", async () => { const result = await postJson<DhanAccount>(`/api/brokers/${brokerId}/dhan/code`, { pin: pin.trim(), code }); setPin(""); setCode(""); return result; })}>
                  {busy === "code" ? <Spinner /> : null}Connect
                </button>
              </div>
            </div>

            <details className="dhan-way">
              <summary><strong>3. Paste an access token</strong></summary>
              <p className="muted">From <a href={DHAN_WEB} target="_blank" rel="noreferrer">web.dhan.co</a> → Profile → Trading &amp; Data APIs → Generate access token (24 hours).</p>
              <div className="right" style={{ gap: 8 }}>
                <input className="input" type="password" autoComplete="new-password" value={token} onChange={event => setToken(event.target.value)} placeholder="eyJ…" aria-label="Dhan access token" />
                <button type="button" className="btn sm" disabled={!token.trim() || !!busy}
                  onClick={() => act("token", async () => { const result = await postJson<DhanAccount>(`/api/brokers/${brokerId}/dhan/token`, { accessToken: token.trim() }); setToken(""); return result; })}>
                  {busy === "token" ? <Spinner /> : null}Save token
                </button>
              </div>
            </details>
          </section>
        </>
      )}
    </Overlay>
  );
}
