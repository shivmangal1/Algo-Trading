import { useState } from "react";
import { Alert, Field, Overlay, Segmented, Spinner } from "../components/ui";
import { postJson } from "../lib/api";
import type { Broker, BrokerKind } from "../lib/types";
import { useStore } from "../state/store";

const EMPTY = {
  name: "", apiKey: "", secretKey: "", consumerKey: "", ucc: "", mobileNumber: "", mpin: "", totpSecret: "", baseUrl: "",
  clientId: "", accessToken: "", pin: "",
};
type Fields = typeof EMPTY;
const KOTAK_URL = "https://mis.kotaksecurities.com";

const REQUIRED: Record<BrokerKind, (keyof Fields)[]> = {
  zerodha: ["name", "apiKey", "secretKey"],
  kotak: ["name", "consumerKey", "ucc", "mobileNumber", "mpin", "totpSecret"],
  dhan: ["name", "clientId"],
};

const LABELS: Record<BrokerKind, string> = { zerodha: "Zerodha", kotak: "Kotak Neo", dhan: "Dhan" };
const PURPOSE: Record<BrokerKind, string> = {
  zerodha: "Zerodha streams market data and loads your books.",
  kotak: "Kotak Neo places live strategy and manual orders.",
  dhan: "Dhan shows your available margin and keeps its 24-hour token fresh.",
};

export function BrokerDialog({ initialBroker }: { initialBroker: BrokerKind }) {
  const { closeDialog, loadDashboard, toast } = useStore();
  const [broker, setBroker] = useState<BrokerKind>(initialBroker);
  const [fields, setFields] = useState<Fields>({ ...EMPTY, baseUrl: initialBroker === "kotak" ? KOTAK_URL : "", name: initialBroker === "dhan" ? "Dhan" : "" });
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
    if (broker === "dhan" && !fields.accessToken.trim() && !(fields.pin.trim() && fields.totpSecret.trim())) {
      setError("Paste an access token, or fill in both PIN and TOTP secret.");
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
      closeDialog();
      await loadDashboard();
      toast(broker === "dhan" ? `${result.broker.name} is connected.` : `${result.broker.name} is initialized and active for live orders.`, "success");
    } catch (failure) {
      const message = (failure as Error).message;
      setError(`${broker === "kotak" ? "Kotak initialization failed" : broker === "dhan" ? "Dhan connection failed" : "Broker save failed"}: ${message}`);
      toast(message);
    } finally { setSaving(false); }
  };

  const input = (key: keyof Fields, props: React.InputHTMLAttributes<HTMLInputElement> = {}) => (
    <input className="input" name={key} value={fields[key]} onChange={set(key)} required={REQUIRED[broker].includes(key)} {...props} />
  );

  return (
    <Overlay
      title={broker === "dhan" ? "Connect Dhan" : `Add ${LABELS[broker]} broker`}
      subtitle={PURPOSE[broker]}
      onClose={closeDialog}
      closable={!saving}
      onSubmit={submit}
      footer={<>
        <button type="button" className="btn" onClick={closeDialog} disabled={saving}>Cancel</button>
        <button type="submit" className="btn primary" disabled={saving}>{saving ? <><Spinner />{broker === "dhan" ? "Connecting…" : "Saving…"}</> : broker === "dhan" ? "Connect Dhan" : "Save broker"}</button>
      </>}
    >
      <Segmented<BrokerKind> label="Broker" value={broker} onChange={switchBroker} disabled={saving}
        options={[{ value: "zerodha", label: "Zerodha" }, { value: "kotak", label: "Kotak Neo" }, { value: "dhan", label: "Dhan" }]} />
      <Alert tone="info">
        {broker === "zerodha"
          ? <>Credentials are encrypted. Redirect URL: <code className="mono">{`${location.origin}/broker/callback`}</code></>
          : broker === "dhan"
            ? <>On <a href="https://web.dhan.co" target="_blank" rel="noreferrer">web.dhan.co</a> open <b>Profile → Access DhanHQ APIs</b>, generate an <b>Access Token</b> and paste it here. It lasts 24 hours. Add your PIN and TOTP secret too if you want the dashboard to log in again by itself every day. Everything is encrypted before it is saved.</>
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
        ) : broker === "dhan" ? (
          <>
            <Field label="Dhan client ID" hint="The number shown under your name on Dhan">{input("clientId", { autoComplete: "off", inputMode: "numeric", placeholder: "1100XXXXXX" })}</Field>
            <Field label="Access token" hint="Valid for 24 hours">{input("accessToken", { type: "password", autoComplete: "new-password" })}</Field>
            <Field label="PIN" hint="Optional: automatic daily login">{input("pin", { type: "password", inputMode: "numeric", autoComplete: "new-password" })}</Field>
            <Field label="TOTP secret" hint="Optional: from Dhan's 'Setup TOTP' page">{input("totpSecret", { type: "password", autoComplete: "new-password" })}</Field>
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
