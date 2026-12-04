import type { IndexInfo } from "./types";

// Values Flask injects into the page. The fallbacks only apply to `npm run dev`
// and mirror INDEX_DEFAULTS / STRATEGY_SLOTS in backend/dashboard_backend/app.py.
const DEV_SCRIPTS: Record<string, IndexInfo> = {
  NIFTY50: { label: "Nifty 50", underlying: "NIFTY", token: "256265", exchange: "NFO" },
  BANKNIFTY: { label: "Bank Nifty", underlying: "BANKNIFTY", token: "260105", exchange: "NFO" },
  FINNIFTY: { label: "Fin Nifty", underlying: "FINNIFTY", token: "257801", exchange: "NFO" },
  MIDCPNIFTY: { label: "Midcap Nifty", underlying: "MIDCPNIFTY", token: "288009", exchange: "NFO" },
  BANKEX: { label: "Bankex", underlying: "BANKEX", token: "274441", exchange: "BFO" },
  NIFTYNXT50: { label: "Nifty Next 50", underlying: "NIFTYNXT50", token: "270857", exchange: "NFO" },
  SENSEX: { label: "Sensex", underlying: "SENSEX", token: "265", exchange: "BFO" },
};
const DEV_INDEXES: Record<string, IndexInfo> = {
  NIFTY50: { ...DEV_SCRIPTS.NIFTY50, label: "F&O EMA 50", scope: "FNO" },
  EQUITY: { ...DEV_SCRIPTS.NIFTY50, label: "Equity EMA 50", scope: "EQUITY" },
};

export const dashboardUser = (): string => window.DASHBOARD_USER || "";
export const strategySlots = (): Record<string, IndexInfo> => window.INDEXES || DEV_INDEXES;
export const indexScripts = (): Record<string, IndexInfo> => window.SCRIPTS || DEV_SCRIPTS;
export const maxEquityInstruments = (): number => Number(window.MAX_EQUITY_INSTRUMENTS || 200);
