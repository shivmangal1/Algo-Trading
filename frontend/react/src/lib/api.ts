import { dashboardUser } from "./env";

/**
 * JSON request to the Flask API. Mirrors the original dashboard: the account
 * header stops an old tab acting on a different signed-in account, 401 returns
 * to the login page, and a 409 account change reloads the page.
 */
export async function api<T = any>(url: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(url, {
    ...options,
    headers: { "Content-Type": "application/json", "X-Dashboard-User": dashboardUser(), ...(options.headers || {}) },
  }).catch(failure => {
    // The browser only says "Failed to fetch" when nothing answers, e.g. during a restart.
    throw failure instanceof TypeError ? new Error("The dashboard server is not answering. If you just restarted it, wait a few seconds; otherwise check that python run.py is running.") : failure;
  });
  let payload: any = {};
  try {
    payload = await response.json();
  } catch {
    // Non-JSON body: keep the empty payload.
  }
  if (response.status === 401) {
    location.href = "/login";
    throw new Error("Session expired");
  }
  if (response.status === 409 && payload.error === "Account changed. Reload this dashboard.") {
    location.reload();
    throw new Error(payload.error);
  }
  if (!response.ok) throw new Error(payload.error || "Request failed");
  return payload as T;
}

export const postJson = <T = any>(url: string, body: unknown = {}, method = "POST") =>
  api<T>(url, { method, body: JSON.stringify(body) });

export function downloadBlob(blob: Blob, filename: string): void {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 0);
}

export function newRequestId(): string {
  if (window.crypto?.randomUUID) return window.crypto.randomUUID();
  if (window.crypto?.getRandomValues) {
    return Array.from(window.crypto.getRandomValues(new Uint32Array(4)), value => value.toString(16).padStart(8, "0")).join("");
  }
  return `${Date.now()}-${Math.random().toString(36).slice(2)}-${Math.random().toString(36).slice(2)}`;
}
