import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { IconLayers, IconUpload } from "../components/icons";
import { Alert, Field, ModeBadge, Overlay, Segmented, Spinner, Switch } from "../components/ui";
import { api, postJson } from "../lib/api";
import { csvLooksLikeEquityScreener, instrumentsToCsv, parseInstrumentCsv, type InstrumentRow } from "../lib/csv";
import { indexScripts, maxEquityInstruments, strategySlots } from "../lib/env";
import { marketNumber, strikeLabel, tickTime } from "../lib/format";
import {
  ExpiryCache, TIMEFRAMES, buildStrategyPayload, genericStrikeChoices, initialStrategyForm, timeframeOptionLabel, type StrategyForm,
} from "../lib/strategy";
import type { Scope, StrikeData } from "../lib/types";
import { useStore } from "../state/store";

const expiryCache = new ExpiryCache((symbol, brokerId) => {
  const query = new URLSearchParams();
  if (brokerId) query.set("brokerId", String(brokerId));
  return api(`/api/strategies/${encodeURIComponent(symbol)}/expiries?${query}`);
});

function strikeQuery(expiry: string, brokerId: number | null) {
  const query = new URLSearchParams({ expiry });
  if (brokerId) query.set("brokerId", String(brokerId));
  return query;
}

// ------------------------------------------------------------ strike picker

interface PickerResult { strike: string; optionType: string; action: string; data: StrikeData }

function SoldStrikePicker({ symbol, brokerId, initialExpiry, initialStrike, initialData, onClose, onApply }: {
  symbol: string; brokerId: number | null; initialExpiry: string; initialStrike: string; initialData: StrikeData | null;
  onClose: () => void; onApply: (result: PickerResult) => void;
}) {
  const [requested, setRequested] = useState(initialExpiry);
  const [expiries, setExpiries] = useState<string[]>(() => expiryCache.cached(symbol, brokerId) || []);
  const [expiryError, setExpiryError] = useState("");
  const [data, setData] = useState<StrikeData | null>(initialData && initialData.expiry === (initialExpiry || initialData.expiries?.[0]) ? initialData : null);
  const [draft, setDraft] = useState<{ strike: string; optionType: string; action: string } | null>(initialStrike ? { strike: initialStrike, optionType: "", action: "" } : null);
  const [status, setStatus] = useState("Loading live prices…");
  const chainRef = useRef<HTMLDivElement>(null);
  const centered = useRef(false);

  useEffect(() => {
    let alive = true;
    expiryCache.load(symbol, brokerId).then(values => { if (alive) setExpiries(values); }).catch(error => {
      if (alive) { setExpiryError(`Expiry dates unavailable: ${(error as Error).message}`); }
    });
    return () => { alive = false; };
  }, [symbol, brokerId]);

  // Live LTPs every 2 seconds, each request abandoned after 15 seconds.
  useEffect(() => {
    let alive = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let controller: AbortController | null = null;
    const refresh = async () => {
      controller = new AbortController();
      const timeout = setTimeout(() => controller?.abort(), 15000);
      try {
        const result = await api<StrikeData>(`/api/strategies/${encodeURIComponent(symbol)}/strikes?${strikeQuery(requested, brokerId)}`, { signal: controller.signal, cache: "no-store" });
        if (!alive) return;
        setData(result);
        if (result.expiries?.length) setExpiries(result.expiries);
        setDraft(current => (current && !(result.rows || []).some(row => String(row.strike) === current.strike) ? null : current));
        setStatus(`Live LTP · Updated ${tickTime(new Date().toISOString())} · Refreshing every 2 seconds`);
      } catch (error) {
        if (alive) setStatus(`Prices could not refresh: ${(error as Error).name === "AbortError" ? "Request timed out" : (error as Error).message}. Retrying…`);
      } finally {
        clearTimeout(timeout);
        if (alive) timer = setTimeout(refresh, 2000);
      }
    };
    void refresh();
    return () => { alive = false; clearTimeout(timer); controller?.abort(); };
  }, [symbol, brokerId, requested]);

  const allRows = data?.rows || [];
  const atmIndex = allRows.findIndex(row => row.atm);
  const center = atmIndex >= 0 ? atmIndex : Math.floor(allRows.length / 2);
  const rows = allRows.slice(Math.max(0, center - 10), center + 11);
  const shownExpiry = requested || data?.expiry || "";
  const expiryOptions = expiries.length ? expiries : shownExpiry ? [shownExpiry] : [];

  useLayoutEffect(() => {
    if (centered.current || !rows.length) return;
    centered.current = true;
    chainRef.current?.querySelector(".chain-row.atm")?.scrollIntoView({ block: "center" });
  }, [rows.length]);

  const changeExpiry = (value: string) => {
    setRequested(value);
    setData(null);
    setDraft(null);
    centered.current = false;
    setStatus("Loading live prices…");
  };
  const pick = (strike: string) => setDraft({ strike, optionType: "CE", action: "SELL" });
  const canApply = Boolean(draft && data?.rows.some(row => String(row.strike) === draft.strike));

  return (
    <Overlay
      size="lg"
      title="Select sold option strike"
      subtitle={data ? `${data.instrument || "Index"} · ${data.expiry || "Current expiry"} · Reference ${marketNumber(data.referencePrice)}` : "Live option chain"}
      onClose={onClose}
      footer={<>
        <span className="status">{draft ? `Selected strike: ${strikeLabel(draft.strike)}` : "No strike selected"}</span>
        <button type="button" className="btn" onClick={onClose}>Cancel</button>
        <button type="button" className="btn primary" disabled={!canApply} onClick={() => draft && data && onApply({ ...draft, data })}>Use sold strike</button>
      </>}
    >
      <div className="grid two">
        <Field label="Option expiry date">
          <select className="select" value={shownExpiry} disabled={!expiryOptions.length} onChange={event => changeExpiry(event.target.value)}>
            {expiryOptions.length ? expiryOptions.map(value => <option key={value} value={value}>{value}</option>)
              : <option value="">{expiryError ? "Could not load expiries — reopen to retry" : "Loading expiries…"}</option>}
          </select>
        </Field>
        <div className="field" style={{ justifyContent: "flex-end" }}>
          <small role="status">{expiryError && !expiryOptions.length ? expiryError : status}</small>
        </div>
      </div>
      <p className="note">Select one strike. The strategy trades CE or PE at this strike based on its signal direction.</p>
      <div className="chain" ref={chainRef} role="group" aria-label="Available option strikes">
        <div className="chain-row head"><div className="call-head" style={{ textAlign: "right" }}>Calls · LTP</div><div style={{ textAlign: "center" }}>Strike</div><div className="put-head">Puts · LTP</div></div>
        {rows.length ? rows.map(row => {
          const value = String(row.strike);
          const selected = draft?.strike === value;
          return (
            <div key={value} className={`chain-row selectable${row.atm ? " atm" : ""}${selected ? " selected" : ""}`} role="button" tabIndex={0}
              aria-pressed={selected} aria-label={`Select strike ${strikeLabel(row.strike)}`}
              onClick={() => pick(value)} onKeyDown={event => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); pick(value); } }}>
              <div className="call"><span className="ltp">{row.call?.ltp == null ? "--" : marketNumber(row.call.ltp)}</span></div>
              <div className="strike">{selected ? <b>SELECTED</b> : row.atm ? <b>ATM</b> : null}{strikeLabel(row.strike)}</div>
              <div className="put"><span className="ltp">{row.put?.ltp == null ? "--" : marketNumber(row.put.ltp)}</span></div>
            </div>
          );
        }) : <div className="empty"><Spinner /><span>Loading live option prices…</span></div>}
      </div>
    </Overlay>
  );
}

// ------------------------------------------------------------ dialog

export function StrategyDialog({ strategyKey, scope }: { strategyKey: string; scope: Scope }) {
  const { data, brokerId, closeDialog, toast, loadDashboard, setMarketKey } = useStore();
  const scripts = indexScripts();
  const saved = data?.strategies?.[strategyKey]?.config;
  const [form, setForm] = useState<StrategyForm>(() => initialStrategyForm(strategyKey, scope, saved, config => instrumentsToCsv(config.instruments, scope)));
  const [choices, setChoices] = useState(genericStrikeChoices());
  const [strikeData, setStrikeData] = useState<StrikeData | null>(null);
  const [strikesLoading, setStrikesLoading] = useState(false);
  const [strikeHelp, setStrikeHelp] = useState("Strike prices are loaded from the selected index's live option chain.");
  const [picker, setPicker] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [csvNotice, setCsvNotice] = useState("");
  const strikeRequest = useRef(0);
  const fileRef = useRef<HTMLInputElement>(null);
  const isFno = scope === "FNO";

  const set = <K extends keyof StrategyForm>(key: K, value: StrategyForm[K]) => setForm(current => ({ ...current, [key]: value }));

  // Strike choices for the selected index (and expiry, when one is saved).
  const expiryRef = useRef(form.expiry);
  expiryRef.current = form.expiry;
  useEffect(() => {
    if (!isFno) return;
    void expiryCache.load(form.selectedScript, brokerId).catch(() => {});
    const request = ++strikeRequest.current;
    setStrikeData(null);
    setStrikesLoading(true);
    setStrikeHelp("Loading strikes for the selected index…");
    api<StrikeData>(`/api/strategies/${encodeURIComponent(form.selectedScript)}/strikes?${strikeQuery(expiryRef.current || "", brokerId)}`)
      .then(result => {
        if (request !== strikeRequest.current) return;
        setChoices(result.choices?.length ? result.choices : genericStrikeChoices());
        setStrikeData(result);
        setStrikeHelp(`${result.instrument} · ${result.expiry} expiry · reference ${marketNumber(result.referencePrice)}. CE and PE strikes are shown because the traded option side follows the signal direction.`);
      })
      .catch(error => {
        if (request !== strikeRequest.current) return;
        setChoices(genericStrikeChoices());
        setStrikeHelp(`Live strike prices unavailable: ${(error as Error).message}`);
      })
      .finally(() => { if (request === strikeRequest.current) setStrikesLoading(false); });
  }, [isFno, form.selectedScript, brokerId]);

  const changeScript = (value: string) => setForm(current => ({
    ...current, selectedScript: value, expiry: "", strikePrice: "", strikeSelection: "ATM", sellOptionSelection: "ATM",
  }));

  const chooseStrike = (value: string) => setForm(current => ({
    ...current, sellOptionSelection: value,
    ...(value === "SPECIFIC" ? {} : { strikeSelection: value === "ATM" ? "ATM" : value.slice(-3), strikePrice: "" }),
  }));

  const applyPicker = (result: PickerResult) => {
    setForm(current => ({
      ...current, sellOptionSelection: "SPECIFIC", strikeSelection: "SPECIFIC", strikePrice: result.strike,
      expiry: result.data.expiry || "",
      soldOptionType: result.optionType || current.soldOptionType,
      soldOptionAction: result.action || current.soldOptionAction,
      strategyType: (result.action || current.soldOptionAction).toLowerCase(),
    }));
    setStrikeData(result.data);
    if (result.data.choices?.length) setChoices(result.data.choices);
    setStrikeHelp(`${result.data.instrument} · ${result.data.expiry} expiry · reference ${marketNumber(result.data.referencePrice)}.`);
    setPicker(false);
  };

  const preview = useMemo((): { rows: InstrumentRow[]; error: string } => {
    if (!form.instrumentCsv.trim()) return { rows: [], error: "" };
    try {
      const limit = scope === "EQUITY" ? maxEquityInstruments() : Object.keys(scripts).length;
      return { rows: parseInstrumentCsv(form.instrumentCsv, scope, Number(form.quantity || 1), form.product, limit), error: "" };
    } catch (error) {
      return { rows: [], error: (error as Error).message };
    }
  }, [form.instrumentCsv, form.quantity, form.product, scope, scripts]);

  const upload = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    const text = await file.text();
    set("instrumentCsv", text);
    setCsvNotice(isFno && csvLooksLikeEquityScreener(text) ? "This looks like an equity screener export. Use the Equity strategy card to trade it." : "");
  };

  const submit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!event.currentTarget.reportValidity()) return;
    if (preview.error) return;
    if (scope === "EQUITY" && !preview.rows.length) {
      toast("Upload or paste at least one equity symbol in the CSV list.");
      return;
    }
    setSubmitting(true);
    try {
      const result = await postJson<{ skippedInstruments?: { symbol: string }[] }>(`/api/strategies/${strategyKey}/start`, buildStrategyPayload(form, preview.rows, brokerId));
      closeDialog();
      setMarketKey(strategyKey);
      const skipped = result.skippedInstruments || [];
      const skippedMessage = skipped.length ? ` ${skipped.length} unavailable symbol(s) skipped: ${skipped.map(item => item.symbol).join(", ")}.` : "";
      toast(`${strategySlots()[strategyKey]?.label || strategyKey} strategy started.${skippedMessage}`, "success");
      await loadDashboard();
    } catch (error) {
      toast((error as Error).message);
    } finally { setSubmitting(false); }
  };

  const script = scripts[form.selectedScript];
  const title = isFno ? `Start ${script?.label || strategyKey} · ${script?.exchange || ""}` : "Start Equity EMA Strategy";
  const specific = form.strikeSelection === "SPECIFIC" ? form.strikePrice : "";
  const strikeOptions = form.sellOptionSelection === "SPECIFIC" ? [{ value: "SPECIFIC", label: `Specific strike${specific ? ` · ${strikeLabel(specific)}` : ""}` }, ...choices] : choices;
  const products = isFno ? [["NRML", "NRML · Carry forward"], ["MIS", "MIS · Intraday"]] : [["CNC", "CNC · Delivery"], ["MIS", "MIS · Intraday"]];

  return (
    <>
      <Overlay
        size="xl"
        title={title}
        subtitle="Strategy settings · saved and reused the next time you start this slot"
        onClose={closeDialog}
        closable={!submitting}
        onSubmit={submit}
        headExtra={form.mode === "live" ? <ModeBadge live /> : <ModeBadge live={false} />}
        footer={<>
          <span className="status">{form.mode === "live" ? "Live mode places real orders with your broker." : "Paper mode simulates orders from live quotes."}</span>
          <button type="button" className="btn" onClick={closeDialog} disabled={submitting}>Cancel</button>
          <button type="submit" className={`btn ${form.mode === "live" ? "danger" : "primary"}`} disabled={submitting || Boolean(preview.error)}>
            {submitting ? <><Spinner />Starting…</> : form.mode === "live" ? "Save & start live" : "Save & start strategy"}
          </button>
        </>}
      >
        <Segmented<Scope> label="Trading segment" value={scope} onChange={() => {}}
          options={[{ value: "FNO", label: "F&O", disabled: scope !== "FNO" }, { value: "EQUITY", label: "Equity", disabled: scope !== "EQUITY" }]} />

        <div className="grid three">
          {isFno && (
            <Field label="Index instrument">
              <select className="select" value={form.selectedScript} onChange={event => changeScript(event.target.value)} data-autofocus>
                {Object.entries(scripts).map(([key, item]) => <option key={key} value={key}>{item.label} — {item.exchange}</option>)}
              </select>
            </Field>
          )}
          <Field label="Timeframe">
            <select className="select" value={form.timeframe} onChange={event => set("timeframe", event.target.value)}>
              {TIMEFRAMES.map(value => <option key={value} value={value}>{timeframeOptionLabel(value)}</option>)}
            </select>
          </Field>
          <Field label="EMA length"><input className="input" type="number" min={2} max={500} step={1} required value={form.emaLength} onChange={event => set("emaLength", event.target.value)} /></Field>
          <Field label={isFno ? "Default lot size" : "Default share quantity"}><input className="input" type="number" min={1} step={1} required value={form.quantity} onChange={event => set("quantity", event.target.value)} /></Field>
          <Field label="Product">
            <select className="select" value={form.product} onChange={event => set("product", event.target.value)}>
              {products.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          </Field>
          <Field label="Strategy start time"><input className="input" type="time" required value={form.startTime} onChange={event => set("startTime", event.target.value)} /></Field>
          <Field label="Entry cut-off time"><input className="input" type="time" required value={form.entryCutoffTime} onChange={event => set("entryCutoffTime", event.target.value)} /></Field>
          <div className="field">
            <span>Trading mode</span>
            <Segmented<"paper" | "live"> label="Trading mode" className="mode" value={form.mode} onChange={value => set("mode", value)}
              options={[{ value: "paper", label: "Paper" }, { value: "live", label: "Live" }]} />
          </div>
        </div>

        {isFno && (
          <div className="panel">
            <div className="section-title">Options</div>
            <div className="grid three">
              <Field label="Sold option strike" hint={strikeHelp}>
                <div style={{ display: "flex", gap: 8 }}>
                  <select className="select" value={form.sellOptionSelection} disabled={strikesLoading} onChange={event => chooseStrike(event.target.value)} aria-label="Sold option strike">
                    {strikeOptions.map(choice => <option key={choice.value} value={choice.value}>{choice.label}</option>)}
                  </select>
                  <button type="button" className="btn" onClick={() => setPicker(true)} aria-haspopup="dialog" title="Pick an exact strike from the live option chain">
                    <IconLayers size={16} /><span className="hide-sm">Chain</span>
                  </button>
                </div>
                {form.expiry ? <span className="chips" style={{ marginTop: 4 }}><span className="badge">Expiry {form.expiry}</span>
                  {form.sellOptionSelection === "SPECIFIC" && <button type="button" className="btn sm ghost" onClick={() => chooseStrike("ATM")}>Use ATM</button>}</span> : null}
              </Field>
              <Field label="Buy hedging strike (%)" hint={`Target premium: ${form.hedgePremiumPercent || 10}% of the sold call/put premium.`}>
                <input className="input" type="number" min={0.01} max={100} step={0.01} required value={form.hedgePremiumPercent} onChange={event => set("hedgePremiumPercent", event.target.value)} />
              </Field>
              <Field label="Hedge budget after futures exit (%)" hint="Combined cost of the new hedges, as a percentage of the new ATM call + put premiums.">
                <input className="input" type="number" min={0.01} max={100} step={0.01} required value={form.stoplossHedgePremiumPercent} onChange={event => set("stoplossHedgePremiumPercent", event.target.value)} />
              </Field>
            </div>
            <div className="grid two">
              <div className="field">
                <span style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                  <label htmlFor="stopLossAmount">Fixed amount stop loss</label>
                  <Switch label="Enable fixed amount stop loss" checked={form.stopLossAmountEnabled} onChange={value => set("stopLossAmountEnabled", value)} />
                </span>
                <input id="stopLossAmount" className="input" type="number" min={0.01} step={0.01} placeholder="Futures price points"
                  disabled={!form.stopLossAmountEnabled} required={form.stopLossAmountEnabled} value={form.stopLossAmount} onChange={event => set("stopLossAmount", event.target.value)} />
                <small>{form.stopLossAmountEnabled
                  ? "Futures stop distance in price points from entry. The existing futures exit and option conversion apply when hit."
                  : "Uses the sold option premium as the futures stop distance."}</small>
              </div>
            </div>
          </div>
        )}

        {!isFno && (
          <Alert tone="info">
            <strong>How Equity mode works.</strong> Each CSV symbol is monitored separately. The strategy buys the equity using the selected CNC or MIS product when price crosses above its selected EMA after the start time. It exits when price crosses below the EMA. It takes no short equity entries and allows one new entry per symbol per trading day.
          </Alert>
        )}

        <div className="panel">
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12 }}>
            <div>
              <div className="section-title">Symbols CSV</div>
              <small className="muted">{isFno ? "Optional — leave blank to use the selected index above." : "Required — symbol, exchange, quantity and CNC or MIS product."}</small>
            </div>
            <button type="button" className="btn sm" onClick={() => fileRef.current?.click()}><IconUpload size={15} />Upload CSV</button>
            <input ref={fileRef} type="file" accept=".csv,text/csv" hidden onChange={upload} />
          </div>
          <textarea className="textarea" rows={6} aria-label="Symbols CSV" value={form.instrumentCsv}
            placeholder={isFno ? "symbol,lots,product,expiry\nNIFTY,1,NRML,\nBANKNIFTY,1,NRML," : "symbol,exchange,quantity,product\nRELIANCE,NSE,10,CNC\nTCS,NSE,5,CNC"}
            onChange={event => { set("instrumentCsv", event.target.value); setCsvNotice(""); }} />
          {csvNotice ? <Alert tone="warn">{csvNotice}</Alert> : null}
          <Alert>{preview.error}</Alert>
          {preview.rows.length ? (
            <div className="table-wrap" style={{ maxHeight: 220 }}>
              <table className="data">
                <thead><tr><th>Symbol</th><th className="numeric">{isFno ? "Lots" : "Quantity"}</th><th>Product</th><th>{isFno ? "Expiry" : "Exchange"}</th><th>Status</th></tr></thead>
                <tbody>
                  {preview.rows.map((row, index) => (
                    <tr key={index}><td>{row.symbol}</td><td className="numeric">{row.lots}</td><td>{row.product}</td><td>{isFno ? row.expiry || "Auto" : row.exchange}</td><td><span className="badge good">Ready</span></td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : !preview.error ? <small className="muted">{isFno ? "Selected index will be traded as one instrument." : "Upload or paste at least one equity symbol."}</small> : null}
        </div>
      </Overlay>
      {picker && (
        <SoldStrikePicker symbol={form.selectedScript} brokerId={brokerId} initialExpiry={form.expiry}
          initialStrike={form.strikeSelection === "SPECIFIC" ? form.strikePrice : ""} initialData={strikeData}
          onClose={() => setPicker(false)} onApply={applyPicker} />
      )}
    </>
  );
}
