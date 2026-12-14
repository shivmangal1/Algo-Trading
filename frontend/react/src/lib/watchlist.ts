// Watchlist: data shapes, the shared poll, and the alert-level arithmetic.
import { useCallback, useEffect, useRef, useState } from "react";
import { useStore } from "../state/store";
import { api } from "./api";
import { marketNumber } from "./format";

export type Freq = "every" | "once";
export type AlertSide = "above" | "below";
export interface WatchItem {
  id: string; symbol: string; exchange: string; name: string; added: string;
  above: number | null; below: number | null; freq: Freq; notes: string; status: "active" | "triggered"; hits: number;
  lastHit: { side: AlertSide; level: number; price: number; time: string } | null;
  price: number | null; change: number | null; changePct: number | null; volume: number | null;
}
export interface WatchAlert { id: number; symbol: string; side: AlertSide; level: number; price: number; time: string; notes: string }
export interface Watchlist { items: WatchItem[]; alerts: WatchAlert[]; lastAlertId: number; time: string; error: string | null }

// ---------------------------------------------------------------- alert levels

/** 1100 from a price of 1000 is "10"; used to fill the % box when the price box changes. */
export function levelToPercent(level: string, price: number | null, side: AlertSide): string {
  const value = Number(level);
  if (!level.trim() || !price || !Number.isFinite(value)) return "";
  return String(Number(((value / price - 1) * 100 * (side === "above" ? 1 : -1)).toFixed(2)));
}

/** 10% above a price of 1000 is "1100". The percentage is always typed as a positive number. */
export function percentToLevel(percent: string, price: number | null, side: AlertSide): string {
  const value = Number(percent);
  if (!percent.trim() || !price || !Number.isFinite(value)) return "";
  return (price * (1 + (value / 100) * (side === "above" ? 1 : -1))).toFixed(2);
}

/** The same checks the server makes, so mistakes show before saving. */
export function levelError(above: string, below: string, price: number | null): string {
  for (const [name, text] of [["Above", above], ["Below", below]]) {
    if (text.trim() && !(Number(text) > 0)) return `${name} price must be a number above zero.`;
  }
  if (above.trim() && below.trim() && Number(above) <= Number(below)) return "The above price must be higher than the below price.";
  if (price && above.trim() && Number(above) <= price) return `The above price must be higher than the current price, ${marketNumber(price)}.`;
  if (price && below.trim() && Number(below) >= price) return `The below price must be lower than the current price, ${marketNumber(price)}.`;
  return "";
}

/** A finished "only once" alert, or a price that is at or past one of its levels right now. */
export function isTriggered(item: Pick<WatchItem, "above" | "below" | "price" | "status">): boolean {
  return item.status === "triggered" || Boolean(item.price && ((item.above && item.price >= item.above) || (item.below && item.price <= item.below)));
}

export type WatchFilter = "all" | "up" | "down" | "alerts" | "triggered";
export function filterItems(items: WatchItem[], query: string, filter: WatchFilter): WatchItem[] {
  const text = query.trim().toUpperCase();
  return items.filter(item => (!text || `${item.symbol} ${item.name} ${item.notes}`.toUpperCase().includes(text))
    && (filter === "all" || (filter === "up" && (item.change ?? 0) > 0) || (filter === "down" && (item.change ?? 0) < 0)
      || (filter === "alerts" && !isTriggered(item) && Boolean(item.above || item.below)) || (filter === "triggered" && isTriggered(item))));
}

export function watchlistCsv(items: WatchItem[]): string {
  const cell = (value: unknown) => {
    let text = value == null ? "" : String(value);
    if (typeof value === "string" && /^[=+\-@]/.test(text)) text = `'${text}`;      // a note must not become a spreadsheet formula
    return /[",\n\r]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
  };
  const rows = items.map(item => [item.symbol, item.name, item.added.slice(0, 10), item.price, item.change, item.changePct, item.volume,
    item.above, item.below, item.freq === "once" ? "Once" : "Every time", item.status, item.hits, item.notes]);
  return [["Stock", "Name", "Added", "Price", "Change", "Change %", "Volume", "Alert above", "Alert below", "Repeat", "Status", "Times triggered", "Notes"], ...rows]
    .map(row => row.map(cell).join(",")).join("\r\n");
}

export const alertText = (alert: WatchAlert) =>
  `${alert.symbol} is ${alert.side} ${marketNumber(alert.level)} (now ${marketNumber(alert.price)})${alert.notes ? ` · ${alert.notes}` : ""}`;

// ---------------------------------------------------------------- shared poll

const SEEN_KEY = "shiv-watch-seen";
export interface WatchState { list: Watchlist | null; error: string; reload: () => Promise<void> }

/** Polled once for the whole app, so alerts arrive on every page: 5 s with stocks in the list, else every minute. */
export function useWatchlist(): WatchState {
  const { brokerId, toast } = useStore();
  const [list, setList] = useState<Watchlist | null>(null);
  const [error, setError] = useState("");
  const busy = useRef(false);

  const reload = useCallback(async () => {
    if (busy.current) return;
    busy.current = true;
    try {
      const next = await api<Watchlist>(`/api/watchlist${brokerId ? `?brokerId=${brokerId}` : ""}`);
      setList(next);
      setError("");
      const saved = localStorage.getItem(SEEN_KEY);
      const fresh = saved == null ? [] : next.alerts.filter(alert => alert.id > Number(saved)).reverse();
      if (saved !== String(next.lastAlertId)) localStorage.setItem(SEEN_KEY, String(next.lastAlertId));
      for (const alert of fresh.slice(-5)) {
        toast(alertText(alert), "info");
        if ("Notification" in window && Notification.permission === "granted") {
          new Notification(`${alert.symbol} price alert`, { body: alertText(alert), tag: `watch-${alert.id}` });
        }
      }
    } catch (failure) {
      const message = (failure as Error).message;
      // The page can be newer than the running server, which then answers with a plain 404.
      setError(message === "Request failed" ? "The watchlist is not available on the running server yet. Restart python run.py to switch it on." : message);
    } finally { busy.current = false; }
  }, [brokerId, toast]);

  const active = !error && Boolean(list?.items.length);
  useEffect(() => {
    void reload();
    const timer = setInterval(() => void reload(), active ? 5000 : 60000);
    return () => clearInterval(timer);
  }, [reload, active]);

  return { list, error, reload };
}
