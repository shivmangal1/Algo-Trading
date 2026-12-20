import { useEffect, useRef, useState } from "react";
import { api, postJson } from "../lib/api";
import { dashboardUser } from "../lib/env";
import { DHAN_WEB } from "../dialogs/DhanDetails";
import { clockText, marketSession, money } from "../lib/format";
import type { Broker } from "../lib/types";
import { useStore } from "../state/store";
import { IconAlert, IconChevron, IconDots, IconExit, IconInfo, IconLink, IconLogout, IconMoon, IconPlus, IconRefresh, IconSun, IconTrash } from "./icons";
import { Spinner } from "./ui";

function useClock() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(timer);
  }, []);
  return now;
}

function useTheme(): [string, () => void] {
  const [theme, setTheme] = useState(() => document.documentElement.dataset.theme || "dark");
  const toggle = () => {
    const next = theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem("shiv-theme", next); } catch { /* private mode */ }
    setTheme(next);
  };
  return [theme, toggle];
}

/** Close a popover on outside click or Escape. */
function usePopover() {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const onDown = (event: MouseEvent) => { if (!ref.current?.contains(event.target as Node)) setOpen(false); };
    const onKey = (event: KeyboardEvent) => { if (event.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("mousedown", onDown); document.removeEventListener("keydown", onKey); };
  }, [open]);
  return { open, setOpen, ref };
}

function DataBrokerMenu() {
  const { data, brokerId, setBrokerId, openDialog, confirm, loadDashboard, toast } = useStore();
  const { open, setOpen, ref } = usePopover();
  const brokers = (data?.brokers || []).filter(item => item.broker === "zerodha");
  const selected = brokers.find(item => item.id === brokerId) || brokers.find(item => item.initialized);
  const remove = async (broker: Broker) => {
    setOpen(false);
    if (!await confirm({ title: `Delete ${broker.name}?`, message: "This removes the saved Zerodha profile and its credentials.", confirmLabel: "Delete broker", danger: true })) return;
    try {
      await api(`/api/brokers/${broker.id}`, { method: "DELETE" });
      await loadDashboard();
    } catch (error) { toast((error as Error).message); }
  };
  return (
    <div className="menu-anchor" ref={ref}>
      <button type="button" className="broker-pill" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(!open)} title="Market data broker">
        <span className={`dot ${selected?.initialized ? "good" : "bad"}`} />
        <span className="name">{selected?.name || brokers[0]?.name || "Add Zerodha"}</span>
        <small className="hide-sm">Data</small>
        <IconChevron size={14} />
      </button>
      {open && (
        <div className="menu" role="menu">
          <div className="menu-title">Market data · Zerodha</div>
          {!brokers.length && <div className="menu-empty">Add a Zerodha account to stream prices and load your books.</div>}
          {brokers.map(broker => (
            <div key={broker.id} className="menu-item">
              <span className={`dot ${broker.initialized ? "good" : "bad"}`} />
              <div className="who">
                <strong>{broker.name}</strong>
                <small>{broker.initialized ? "Market data connected" : "Initialization required"}</small>
              </div>
              {broker.initialized
                ? <button type="button" className={`btn sm ${brokerId === broker.id ? "" : "primary"}`} disabled={brokerId === broker.id}
                    onClick={() => { setBrokerId(broker.id); setOpen(false); }}>{brokerId === broker.id ? "Active" : "Use"}</button>
                : <a className="btn sm primary" href={`/brokers/${broker.id}/initialize`}><IconLink size={14} />Initialize</a>}
              <button type="button" className="btn sm ghost icon" aria-label={`Delete ${broker.name}`} onClick={() => remove(broker)}><IconTrash size={15} /></button>
            </div>
          ))}
          <button type="button" className="btn ghost menu-add" onClick={() => { setOpen(false); openDialog({ kind: "broker", broker: "zerodha" }); }}>
            <IconPlus size={16} />Add Zerodha
          </button>
        </div>
      )}
    </div>
  );
}

function OrderBrokerMenu() {
  const { data, openDialog, confirm, loadDashboard, toast } = useStore();
  const { open, setOpen, ref } = usePopover();
  const [busy, setBusy] = useState<number | null>(null);
  const brokers = (data?.brokers || []).filter(item => item.broker === "kotak");
  const ready = brokers.filter(item => item.initialized);
  const initialize = async (broker: Broker) => {
    setBusy(broker.id);
    try {
      const result = await postJson(`/api/brokers/${broker.id}/initialize`);
      toast(result.message || "Kotak initialized successfully.", "success");
      await loadDashboard();
    } catch (error) {
      toast((error as Error).message || "Kotak initialization failed.");
    } finally { setBusy(null); }
  };
  const remove = async (broker: Broker) => {
    setOpen(false);
    if (!await confirm({ title: `Delete ${broker.name}?`, message: "This removes the saved Kotak Neo profile and its credentials.", confirmLabel: "Delete broker", danger: true })) return;
    try {
      await api(`/api/brokers/${broker.id}`, { method: "DELETE" });
      await loadDashboard();
    } catch (error) { toast((error as Error).message); }
  };
  return (
    <div className="menu-anchor" ref={ref}>
      <button type="button" className="broker-pill" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(!open)} title="Order execution broker">
        <span className={`dot ${ready.length ? "good" : ""}`} />
        <span className="name">{ready[0]?.name || "Kotak Neo"}</span>
        <small className="hide-sm">Orders</small>
        <IconChevron size={14} />
      </button>
      {open && (
        <div className="menu" role="menu">
          <div className="menu-title">Order execution · Kotak Neo</div>
          {!brokers.length && <div className="menu-empty">No external live-order broker configured.</div>}
          {brokers.map(broker => (
            <div key={broker.id} className="menu-item">
              <span className={`dot ${broker.initialized ? "good" : "bad"}`} />
              <div className="who">
                <strong>{broker.name}</strong>
                <small>{broker.initialized ? "Initialized for live orders" : broker.health?.error || "Initialization required"}</small>
              </div>
              <button type="button" className={`btn sm ${broker.initialized ? "" : "primary"}`} disabled={busy === broker.id} onClick={() => initialize(broker)}>
                {busy === broker.id ? <Spinner /> : null}{broker.initialized ? "Reinitialize" : "Initialize"}
              </button>
              <button type="button" className="btn sm ghost icon" aria-label={`Delete ${broker.name}`} onClick={() => remove(broker)}><IconTrash size={15} /></button>
            </div>
          ))}
          <button type="button" className="btn ghost menu-add" onClick={() => { setOpen(false); openDialog({ kind: "broker", broker: "kotak" }); }}>
            <IconPlus size={16} />Connect Kotak Neo
          </button>
        </div>
      )}
    </div>
  );
}

/** Dhan account card: available margin, connection state and a menu, like Dhan's own account widget. */
function DhanCard() {
  const { data, openDialog, loadDashboard, toast, confirm } = useStore();
  const { open, setOpen, ref } = usePopover();
  const [busy, setBusy] = useState<"" | "renew" | "refresh" | "disconnect">("");
  const account = (data?.brokers || []).find(item => item.broker === "dhan");
  if (!account) {
    return (
      <button type="button" className="broker-pill" onClick={() => openDialog({ kind: "broker", broker: "dhan" })} title="Connect your Dhan account">
        <span className="dhan-logo small" aria-hidden="true">ध</span>
        <span className="name">Connect Dhan</span>
      </button>
    );
  }
  const connected = Boolean(account.initialized);
  const available = account.health?.funds?.available;
  const status = connected ? "Connected" : account.health?.error === "Disconnected" ? "Disconnected" : "Reconnect needed";

  const run = async (kind: typeof busy, action: () => Promise<{ message?: string } | void>, done?: string) => {
    setBusy(kind);
    try {
      const result = await action();
      toast((result && result.message) || done || "Done.", "success");
      await loadDashboard();
    } catch (error) { toast((error as Error).message); }
    finally { setBusy(""); }
  };
  const disconnect = async () => {
    setOpen(false);
    if (!await confirm({ title: "Disconnect Dhan?", message: "The dashboard forgets the access token and stops logging in automatically. Your client ID stays, so reconnecting is just pasting a new token.", confirmLabel: "Disconnect", danger: true })) return;
    run("disconnect", () => postJson(`/api/brokers/${account.id}/dhan/disconnect`));
  };

  return (
    <div className="menu-anchor" ref={ref}>
      <div className={`dhan-card${connected ? "" : " off"}`}>
        <button type="button" className="dhan-main" onClick={() => { setOpen(false); openDialog({ kind: "dhanDetails", brokerId: account.id }); }} title={`${account.name}: broker details`}>
          <span className="dhan-logo" aria-hidden="true">ध</span>
          <span className="dhan-text">
            <strong>Margin available</strong>
            <small className={connected ? "positive" : "negative"}>{status}{connected ? <IconLink size={12} /> : null}</small>
          </span>
          <span className="dhan-amount">{connected && available != null ? money(available).replace(/\.00$/, "") : "—"}</span>
        </button>
        <button type="button" className="dhan-more" aria-label="Dhan menu" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(!open)}>
          {busy ? <Spinner /> : <IconDots size={16} />}
        </button>
      </div>
      {open && (
        <div className="menu dhan-menu" role="menu">
          <button type="button" role="menuitem" onClick={() => { setOpen(false); openDialog({ kind: "dhanDetails", brokerId: account.id }); }}><IconInfo size={16} />Broker details</button>
          <a role="menuitem" href={DHAN_WEB} target="_blank" rel="noreferrer" onClick={() => setOpen(false)}><IconPlus size={16} />Add funds</a>
          <button type="button" role="menuitem" disabled={!!busy} onClick={() => { setOpen(false); run("renew", () => postJson(`/api/brokers/${account.id}/dhan/renew`)); }}>
            <IconRefresh size={16} />{busy === "renew" ? "Regenerating…" : "Regenerate token"}
          </button>
          <button type="button" role="menuitem" disabled={!!busy || !connected} onClick={() => { setOpen(false); run("refresh", () => api(`/api/brokers/${account.id}/dhan?refresh=1`), "Margin refreshed."); }}>
            <IconRefresh size={16} />Refresh margin
          </button>
          {connected
            ? <button type="button" role="menuitem" className="danger" disabled={!!busy} onClick={disconnect}><IconExit size={16} />Disconnect</button>
            : <button type="button" role="menuitem" onClick={() => { setOpen(false); openDialog({ kind: "dhanDetails", brokerId: account.id }); }}><IconLink size={16} />Reconnect</button>}
        </div>
      )}
    </div>
  );
}

/** ICICI Direct card: free funds and connection state; a click opens the details drawer (login, holdings, positions). */
function IciciCard() {
  const { data, openDialog } = useStore();
  const account = (data?.brokers || []).find(item => item.broker === "icici");
  if (!account) {
    return (
      <button type="button" className="broker-pill" onClick={() => openDialog({ kind: "broker", broker: "icici" })} title="Connect your ICICI Direct account">
        <span className="dhan-logo small icici-logo" aria-hidden="true">i</span>
        <span className="name">Connect ICICI</span>
      </button>
    );
  }
  const connected = Boolean(account.initialized);
  const free = account.health?.funds?.free;
  const status = connected ? "Connected" : account.health?.error === "Disconnected" ? "Disconnected" : "Login needed";
  return (
    <div className={`dhan-card${connected ? "" : " off"}`}>
      <button type="button" className="dhan-main" style={{ borderRadius: "var(--radius-sm)" }} onClick={() => openDialog({ kind: "iciciDetails", brokerId: account.id })} title={`${account.name}: broker details`}>
        <span className="dhan-logo icici-logo" aria-hidden="true">i</span>
        <span className="dhan-text">
          <strong>F&amp;O margin</strong>
          <small className={connected ? "positive" : "negative"}>{status}{connected ? <IconLink size={12} /> : null}</small>
        </span>
        <span className="dhan-amount">{connected && free != null ? money(free).replace(/\.00$/, "") : "—"}</span>
      </button>
    </div>
  );
}

export function Topbar() {
  const { confirm, toast, loadDashboard, openDialog } = useStore();
  const now = useClock();
  const [theme, toggleTheme] = useTheme();
  const [exiting, setExiting] = useState(false);
  const session = marketSession(now);

  const emergencyExit = async () => {
    const ok = await confirm({
      title: "Emergency exit all?",
      message: "This will exit every open live strategy trade. Strategies will remain running.",
      confirmLabel: "Exit all positions",
      danger: true,
    });
    if (!ok) return;
    setExiting(true);
    try {
      const result = await postJson("/api/emergency-exit");
      toast(result.results?.length ? `Emergency exit sent for ${result.results.length} position(s); strategies remain running.` : "No open positions found; strategies remain running.", "success");
      await loadDashboard();
    } catch (error) {
      toast((error as Error).message);
    } finally { setExiting(false); }
  };

  return (
    <header className="topbar">
      <div className="clock">
        <span className={`badge ${session.open ? "good" : ""}`}><span className={`dot ${session.open ? "good pulse" : ""}`} />{session.label}</span>
        <time dateTime={now.toISOString()}>{clockText(now)} IST</time>
      </div>
      <div className="spacer" />
      <DhanCard />
      <IciciCard />
      <DataBrokerMenu />
      <OrderBrokerMenu />
      <button type="button" className="btn primary" onClick={() => openDialog({ kind: "manualOrder", row: null })} title="Place a manual order">
        <IconPlus size={16} /><span className="hide-sm">Manual order</span>
      </button>
      <button type="button" className="btn danger" onClick={emergencyExit} disabled={exiting} title="Exit every open live strategy trade">
        {exiting ? <Spinner /> : <IconAlert size={16} />}<span className="hide-sm">Emergency exit</span>
      </button>
      <button type="button" className="btn ghost icon" onClick={toggleTheme} aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}>
        {theme === "dark" ? <IconSun /> : <IconMoon />}
      </button>
      <form method="post" action="/logout">
        <button type="submit" className="btn ghost" title={`Sign out ${dashboardUser() || "admin"}`} aria-label={`Sign out ${dashboardUser() || "admin"}`}>
          <IconLogout size={16} /><span className="hide-md">{dashboardUser() || "Sign out"}</span>
        </button>
      </form>
    </header>
  );
}
