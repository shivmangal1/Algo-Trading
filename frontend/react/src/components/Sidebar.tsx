import type { Route } from "../App";
import { bookModeRows, venueRows } from "../lib/books";
import { useStore } from "../state/store";
import { IconBolt, IconBook, IconChevronLeft, IconGrid, IconHeart, IconHistory, IconLayers, IconPulse, IconSearch, IconTerminal, IconTrend, KotakLogo } from "./icons";

export function Sidebar({ route, collapsed, onToggle }: { route: Route; collapsed: boolean; onToggle: () => void }) {
  const { data, books } = useStore();
  const active = Object.values(data?.strategies || {}).filter(run => run?.active).length;
  const open = (rows: typeof books.positions) => rows.filter(row => Number(row.quantity) !== 0).length;
  const openPositions = open(venueRows([...bookModeRows(books.positions, "live"), ...bookModeRows(books.positions, "paper")], "main"));
  const openKotak = open(venueRows(books.positions, "kotak"));
  const items: { route: Route; label: string; icon: React.ReactNode; count?: number }[] = [
    { route: "overview", label: "Dashboard", icon: <IconGrid /> },
    { route: "strategies", label: "Strategies", icon: <IconBolt />, count: active || undefined },
    { route: "console", label: "Live console", icon: <IconTerminal /> },
    { route: "books", label: "Trading books", icon: <IconBook />, count: openPositions || undefined },
    { route: "kotak", label: "Kotak Neo", icon: <KotakLogo />, count: openKotak || undefined },
    { route: "icici", label: "ICICI F&O", icon: <span className="dhan-logo icici-logo nav-logo" aria-hidden="true">i</span> },
    { route: "dhan", label: "Dhan account", icon: <span className="dhan-logo nav-logo" aria-hidden="true">ध</span> },
    { route: "chain", label: "Option chain", icon: <IconLayers /> },
    { route: "investment", label: "Option investment", icon: <IconTrend /> },
    { route: "watchlist", label: "Watchlist", icon: <IconHeart /> },
    { route: "scanner", label: "Scanner", icon: <IconSearch /> },
    { route: "advisory", label: "Advisory", icon: <IconTrend /> },
    { route: "backtest", label: "Backtest", icon: <IconHistory /> },
    { route: "paperbot", label: "Paper bots", icon: <IconPulse /> },
  ];
  return (
    <aside className="sidebar">
      <div className="brand">
        <span className="brand-mark">S</span>
        <div><strong>AlphaX</strong><small>EMA trading console</small></div>
      </div>
      <nav className="nav" aria-label="Main">
        {items.map(item => (
          <a key={item.route} href={`#/${item.route}`} className={route === item.route ? "active" : ""}
            aria-current={route === item.route ? "page" : undefined} title={collapsed ? item.label : undefined}>
            {item.icon}
            <span className="label">{item.label}</span>
            {item.count ? <span className="nav-count" aria-label={`${item.count} active`}>{item.count}</span> : null}
          </a>
        ))}
      </nav>
      <div className="sidebar-foot">
        <div className="engine" title="Strategy engine">
          <span className={`dot ${active ? "good pulse" : ""}`} />
          <div>
            <strong>{active ? `${active} strateg${active === 1 ? "y" : "ies"} running` : "Engine idle"}</strong>
            <small>Live monitoring enabled</small>
          </div>
        </div>
        <button type="button" className="collapse-btn" onClick={onToggle} aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}>
          <IconChevronLeft style={{ transform: collapsed ? "rotate(180deg)" : undefined }} />
          <span className="label">Collapse</span>
        </button>
      </div>
    </aside>
  );
}
