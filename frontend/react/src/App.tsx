import { useEffect, useState } from "react";
import { Sidebar } from "./components/Sidebar";
import { RestartBanner } from "./components/RestartBanner";
import { Topbar } from "./components/Topbar";
import { BookDetails } from "./dialogs/BookDetails";
import { BrokerDialog } from "./dialogs/BrokerDialog";
import { DhanDetails } from "./dialogs/DhanDetails";
import { IciciDetails } from "./dialogs/IciciDetails";
import { ManualOrder } from "./dialogs/ManualOrder";
import { PositionAnalyzer } from "./dialogs/PositionAnalyzer";
import { StoplossDialog } from "./dialogs/StoplossDialog";
import { StrategyDialog } from "./dialogs/StrategyDialog";
import { AdvisoryPage } from "./pages/Advisory";
import { BacktestPage } from "./pages/Backtest";
import { BooksPage } from "./pages/Books";
import { ConsolePage } from "./pages/Console";
import { DhanAccountPage } from "./pages/DhanAccount";
import { IciciFnoPage } from "./pages/IciciFno";
import { OptionChainPage } from "./pages/OptionChain";
import { OptionInvestmentPage } from "./pages/OptionInvestment";
import { OverviewPage } from "./pages/Overview";
import { PaperBotPage } from "./pages/PaperBot";
import { ScannerPage } from "./pages/Scanner";
import { StrategiesPage } from "./pages/Strategies";
import { WatchlistPage } from "./pages/Watchlist";
import { useWatchlist } from "./lib/watchlist";
import { useStore } from "./state/store";

export type Route = "overview" | "strategies" | "console" | "books" | "kotak" | "icici" | "dhan" | "chain" | "investment" | "scanner" | "advisory" | "backtest" | "paperbot" | "watchlist";
const ROUTES: Route[] = ["overview", "strategies", "console", "books", "kotak", "icici", "dhan", "chain", "investment", "scanner", "advisory", "backtest", "paperbot", "watchlist"];

function currentRoute(): Route {
  const name = location.hash.replace(/^#\/?/, "").split("/")[0] as Route;  // "#/paperbot/<bot>" -> paperbot
  return ROUTES.includes(name) ? name : "overview";
}

export function navigate(route: Route) {
  location.hash = `/${route}`;
}

export function App() {
  const [route, setRoute] = useState<Route>(currentRoute);
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem("shiv-sidebar") === "collapsed");
  const { dialog } = useStore();
  const watch = useWatchlist();      // here, so price alerts arrive on every page

  useEffect(() => {
    const onHash = () => {
      setRoute(currentRoute());
      window.scrollTo({ top: 0 });
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    const titles: Record<Route, string> = { overview: "Dashboard", strategies: "Strategies", console: "Live console", books: "Trading books", kotak: "Kotak Neo", icici: "ICICI F&O", dhan: "Dhan account", chain: "Option chain", investment: "Option investment", scanner: "Scanner", advisory: "Advisory", backtest: "Backtest", paperbot: "Paper bots", watchlist: "Watchlist" };
    document.title = `${titles[route]} · AlphaX`;
  }, [route]);

  const toggle = () => {
    setCollapsed(value => {
      localStorage.setItem("shiv-sidebar", value ? "expanded" : "collapsed");
      return !value;
    });
  };

  return (
    <div className={`shell${collapsed ? " collapsed" : ""}`}>
      <Sidebar route={route} collapsed={collapsed} onToggle={toggle} />
      <div className="main">
        <Topbar />
        <main className="content" id="main">
          <RestartBanner />
          {route === "overview" && <OverviewPage />}
          {route === "strategies" && <StrategiesPage />}
          {route === "console" && <ConsolePage />}
          {route === "books" && <BooksPage />}
          {route === "kotak" && <BooksPage key="kotak" venue="kotak" />}
          {route === "icici" && <IciciFnoPage />}
          {route === "dhan" && <DhanAccountPage />}
          {route === "chain" && <OptionChainPage />}
          {route === "investment" && <OptionInvestmentPage />}
          {route === "scanner" && <ScannerPage />}
          {route === "advisory" && <AdvisoryPage />}
          {route === "backtest" && <BacktestPage />}
          {route === "paperbot" && <PaperBotPage />}
          {route === "watchlist" && <WatchlistPage watch={watch} />}
        </main>
      </div>
      {dialog?.kind === "manualOrder" && <ManualOrder row={dialog.row} />}
      {dialog?.kind === "strategy" && <StrategyDialog strategyKey={dialog.key} scope={dialog.scope} />}
      {dialog?.kind === "broker" && <BrokerDialog initialBroker={dialog.broker} />}
      {dialog?.kind === "bookDetails" && <BookDetails tab={dialog.tab} rowKey={dialog.key} />}
      {dialog?.kind === "stoploss" && <StoplossDialog row={dialog.row} />}
      {dialog?.kind === "analyzer" && <PositionAnalyzer groupKey={dialog.groupKey} paper={dialog.paper} venue={dialog.venue} />}
      {dialog?.kind === "dhanDetails" && <DhanDetails brokerId={dialog.brokerId} />}
      {dialog?.kind === "iciciDetails" && <IciciDetails brokerId={dialog.brokerId} />}
    </div>
  );
}
