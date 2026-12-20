import { useState } from "react";
import { Alert, Field, Overlay, Segmented, Spinner } from "../components/ui";
import { postJson } from "../lib/api";
import type { Broker, BrokerKind } from "../lib/types";
import { useStore } from "../state/store";

const EMPTY = {
  name: "", apiKey: "", secretKey: "", consumerKey: "", ucc: "", mobileNumber: "", mpin: "", totpSecret: "", baseUrl: "",
  clientId: "", accessToken: "", pin: "", apiSession: "", dhanApiKey: "", dhanApiSecret: "",
};
type Fields = typeof EMPTY;
const KOTAK_URL = "https://mis.kotaksecurities.com";

const REQUIRED: Record<BrokerKind, (keyof Fields)[]> = {
  zerodha: ["name", "apiKey", "secretKey"],
  kotak: ["name", "consumerKey", "ucc", "mobileNumber", "mpin", "totpSecret"],
  dhan: ["name", "clientId"],
  icici: ["name", "apiKey", "secretKey"],
};

const LABELS: Record<BrokerKind, string> = { zerodha: "Zerodha", kotak: "Kotak Neo", dhan: "Dhan", icici: "ICICI Direct" };
const PURPOSE: Record<BrokerKind, string> = {
  zerodha: "Zerodha streams market data and loads your books.",
  kotak: "Kotak Neo places live strategy and manual orders.",
  dhan: "Dhan shows your available margin and keeps its 24-hour token fresh.",
  icici: "ICICI Direct (Breeze API) shows your funds, demat holdings and positions. Read-only.",
};
const DEFAULT_NAME: Partial<Record<BrokerKind, string>> = { dhan: "Dhan", icici: "ICICI Direct" };

export function BrokerDialog({ initialBroker }: { initialBroker: BrokerKind }) {
  const { closeDialog, openDialog, loadDashboard, toast } = useStore();
  const [broker, setBroker] = useState<BrokerKind>(initialBroker);
  const [fields, setFields] = useState<Fields>({ ...EMPTY, baseUrl: initialBroker === "kotak" ? KOTAK_URL : "", name: DEFAULT_NAME[initialBroker] || "" });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const switchBroker = (next: BrokerKind) => {
    setBroker(next);
    setError("");
    setFields(current => ({ ...current, baseUrl: next === "kotak" ? KOTAK_URL : "", totpSecret: "" }));
  };
  const set = (key: keyof Fields) => (event: React.ChangeEvent<HTMLInputElement>) => setFields(current => ({ ...current, [key]: event.target.value }));

  const submit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const missing = REQUIRED[broker].find(key => !fields[key].trim());
    if (missing) {
      setError("Fill in every required field.");
      event.currentTarget.querySelector<HTMLInputElement>(`[name="${missing}"]`)?.focus();
      return;
    }
    if (broker === "dhan" && !fields.accessToken.trim() && !(fields.pin.trim() && fields.totpSecret.trim())
        && !(fields.dhanApiKey.trim() && fields.dhanApiSecret.trim())) {
      setError("Give your API key and secret (then log in at Dhan), or paste an access token.");
      return;
    }
    setSaving(true);
    setError("");
    try {
      // Same body the original form posted: every field, with the other brokers' left empty.
      const result = await postJson<{ broker: Broker; requiresInitialization?: boolean }>("/api/brokers", { broker, ...fields });
      if (result.requiresInitialization) {
        location.href = `/brokers/${result.broker.id}/initialize`;
        return;
      }
      await loadDashboard();
      if (broker === "icici" || (broker === "dhan" && !result.broker.initialized)) {
        // Saved but not logged in yet: the details drawer has the login steps.
        if (broker === "dhan") {
          openDialog({ kind: "dhanDetails", brokerId: result.broker.id });
          toast(`${result.broker.name} saved. Click Log in at Dhan to connect it.`, "success");
          return;
        }
        // Without a pasted session the profile is saved but not logged in: the details drawer has the login steps.
        openDialog({ kind: "iciciDetails", brokerId: result.broker.id });
        toast(result.broker.initialized ? `${result.broker.name} is connected.` : `${result.broker.name} saved. Log in at ICICI to connect it.`, "success");
        return;
      }
      closeDialog();
      toast(broker === "dhan" ? `${result.broker.name} is connected.` : `${result.broker.name} is initialized and active for live orders.`, "success");
    } catch (failure) {
      const message = (failure as Error).message;
      setError(`${broker === "kotak" ? "Kotak initialization failed" : broker === "dhan" ? "Dhan connection failed" : broker === "icici" ? "ICICI Direct connection failed" : "Broker save failed"}: ${message}`);
      toast(message);
    } finally { setSaving(false); }
  };

  const input = (key: keyof Fields, props: React.InputHTMLAttributes<HTMLInputElement> = {}) => (
    <input className="input" name={key} value={fields[key]} onChange={set(key)} required={REQUIRED[broker].includes(key)} {...props} />
  );

  return (
    <Overlay
      title={broker === "dhan" || broker === "icici" ? `Connect ${LABELS[broker]}` : `Add ${LABELS[broker]} broker`}
      subtitle={PURPOSE[broker]}
      onClose={closeDialog}
      closable={!saving}
      onSubmit={submit}
      footer={<>
        <button type="button" className="btn" onClick={closeDialog} disabled={saving}>Cancel</button>
        <button type="submit" className="btn primary" disabled={saving}>{saving ? <><Spinner />{broker === "dhan" || broker === "icici" ? "Connecting…" : "Saving…"}</> : broker === "dhan" || broker === "icici" ? `Connect ${LABELS[broker]}` : "Save broker"}</button>
      </>}
    >
      <Segmented<BrokerKind> label="Broker" value={broker} onChange={switchBroker} disabled={saving}
        options={[{ value: "zerodha", label: "Zerodha" }, { value: "kotak", label: "Kotak Neo" }, { value: "dhan", label: "Dhan" }, { value: "icici", label: "ICICI Direct" }]} />
      <Alert tone="info">
        {broker === "zerodha"
          ? <>Credentials are encrypted. Redirect URL: <code className="mono">{`${location.origin}/broker/callback`}</code></>
          : broker === "icici"
            ? <>Create an app at <a href="https://api.icicidirect.com/apiuser/home" target="_blank" rel="noreferrer">api.icicidirect.com</a> and copy its <b>API key</b> and <b>Secret key</b>. Set its redirect URL to <code className="mono">{`${location.origin}/broker/icici/callback`}</code> so the daily login finishes by itself. Already logged in today? Paste the <b>apisession</b> value too. Everything is encrypted before it is saved.</>
          : broker === "dhan"
            ? <>Easiest: on <a href="https://web.dhan.co" target="_blank" rel="noreferrer">web.dhan.co</a> open <b>Profile → Trading &amp; Data APIs</b>, choose <b>API key</b>, set the Redirect URL to <code className="mono">{`${location.origin}/broker/dhan/callback`}</code>, and copy the API key and secret here. You then connect each day by logging in at Dhan with your PIN. Or paste a 24-hour access token. Everything is encrypted before it is saved.</>
            : "Credentials are encrypted before being stored."}
      </Alert>
      <Alert>{error}</Alert>
      <div className="grid two">
        <Field label="Profile name" wide>{input("name", { placeholder: "Main account", "data-autofocus": true } as React.InputHTMLAttributes<HTMLInputElement>)}</Field>
        {broker === "zerodha" ? (
          <>
            <Field label="API key">{input("apiKey", { autoComplete: "off" })}</Field>
            <Field label="Secret key">{input("secretKey", { type: "password", autoComplete: "new-password" })}</Field>
          </>
        ) : broker === "icici" ? (
          <>
            <Field label="API key">{input("apiKey", { autoComplete: "off" })}</Field>
            <Field label="Secret key">{input("secretKey", { type: "password", autoComplete: "new-password" })}</Field>
            <Field label="API session" hint="Optional: the apisession value after today's login" wide>{input("apiSession", { type: "password", autoComplete: "new-password" })}</Field>
          </>
        ) : broker === "dhan" ? (
          <>
            <Field label="Dhan client ID" hint="The number shown under your name on Dhan">{input("clientId", { autoComplete: "off", inputMode: "numeric", placeholder: "1100XXXXXX" })}</Field>
            <Field label="API key" hint="Easiest: then 'Log in at Dhan'">{input("dhanApiKey", { autoComplete: "off" })}</Field>
            <Field label="API secret" hint="Valid 12 months">{input("dhanApiSecret", { type: "password", autoComplete: "new-password" })}</Field>
            <Field label="Access token" hint="Or: paste one (24 hours)">{input("accessToken", { type: "password", autoComplete: "new-password" })}</Field>
            <Field label="PIN" hint="Optional: automatic daily login">{input("pin", { type: "password", inputMode: "numeric", autoComplete: "new-password" })}</Field>
            <Field label="TOTP secret" hint="The long code from 'Setup TOTP', not the 6 digits" wide>{input("totpSecret", { type: "password", autoComplete: "new-password" })}</Field>
          </>
        ) : (
          <>
            <Field label="Consumer key">{input("consumerKey", { type: "password", autoComplete: "new-password" })}</Field>
            <Field label="UCC">{input("ucc", { autoComplete: "off" })}</Field>
            <Field label="Mobile number">{input("mobileNumber", { inputMode: "tel", autoComplete: "tel" })}</Field>
            <Field label="MPIN">{input("mpin", { type: "password", inputMode: "numeric", autoComplete: "new-password" })}</Field>
            <Field label="TOTP secret" wide>{input("totpSecret", { type: "password", autoComplete: "new-password" })}</Field>
            <Field label="API base URL" hint="Optional" wide>{input("baseUrl", { autoComplete: "url" })}</Field>
          </>
        )}
      </div>
    </Overlay>
  );
}
