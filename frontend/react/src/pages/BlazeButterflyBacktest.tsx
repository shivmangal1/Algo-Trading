// Blaze Butterfly backtest on the Backtest page: NSE end-of-day NIFTY option prices, any dates, capital and slippage.
import { useEffect, useState, type ReactNode } from "react";
import { IconHistory, IconPlay } from "../components/icons";
import { Alert, Field, Spinner } from "../components/ui";
import { api, postJson } from "../lib/api";
import { marketNumber, money, pnlTone, signedMoney } from "../lib/format";
import type { BacktestTrade } from "../lib/types";

interface Info { dataStart: string | null; dataEnd: string | null; capital: number; margin: number; slippage: number }
interface Trade {
  entry: string; exit: string; expiry: string; dte: number; spot: number; exit_spot: number; atm: number; shift: number;
  near: number; body: number; far: number; near_px: number; body_px: number; far_px: number; net_points: number;
  lots: number; reason: string; days_held: number; costs: number; trade_pnl: number;
}
interface Summary {
  start: string; end: string; capital: number; lots: number; deployed: number; slippage: number; target_rs: number; stop_rs: number;
  mondays: number; trades: number; skipped_weeks: number; wins: number; win_rate: number; avg_win: number; avg_loss: number;
  best: number; worst: number; targets: number; stops: number; time_exits: number; costs: number; net_pnl: number;
  return_pct: number; max_drawdown: number; open_at_end: boolean;
}
interface Result { summary: Summary; trades: Trade[]; weeks: { monday: string; traded: boolean; note: string }[] }
interface Form { startDate: string; endDate: string; capital: string; margin: string; slippage: string }

const REASONS: Record<string, string> = { TARGET: "Target +1%", STOP_LOSS: "Stop-loss −1%", TIME_EXIT: "Time exit" };
const day = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "2-digit" });

function Results({ result, curve }: { result: Result; curve: (trades: BacktestTrade[]) => ReactNode }) {
  const s = result.summary;
  const skipped = result.weeks.filter(week => !week.traded);
  const metrics: [string, string, string?][] = [
    ["Net P&L", `${signedMoney(s.net_pnl)} (${s.return_pct >= 0 ? "+" : ""}${s.return_pct.toFixed(2)}%)`, pnlTone(s.net_pnl)],
    ["Trades", `${s.trades} of ${s.mondays} Mondays`],
    ["Win rate", `${s.win_rate.toFixed(1)}% (${s.wins})`],
    ["Avg win / loss", `${signedMoney(s.avg_win)} / ${signedMoney(s.avg_loss)}`],
    ["Max drawdown", money(s.max_drawdown)],
    ["Costs", money(s.costs)],
  ];
  const asTrades = result.trades.map(t => ({ exit_time: t.exit, pnl: t.trade_pnl } as unknown as BacktestTrade));
  return (
    <section className="card" aria-live="polite" aria-label="Backtest results">
      <div className="card-head">
        <div>
          <h2>Results</h2>
          <p>
            {day(s.start)} – {day(s.end)} · {s.lots} butterflies, {money(s.deployed)} deployed · target {signedMoney(s.target_rs)}, stop {signedMoney(s.stop_rs)} ·
            {" "}exits: {s.targets} target, {s.stops} stop-loss, {s.time_exits} time{s.open_at_end ? " · last trade still open" : ""}
          </p>
        </div>
      </div>
      <div className="card-body" style={{ display: "flex", flexDirection: "column", gap: 16 }}>
        <div className="kpis">
          {metrics.map(([label, value, tone]) => (
            <div key={label} className="card kpi" style={{ background: "var(--surface-2)" }}>
              <span className="label">{label}</span>
              <span className={`value num ${tone || ""}`}>{value}</span>
            </div>
          ))}
        </div>
        {asTrades.length ? <><h3 className="section-title">Equity curve</h3>{curve(asTrades)}</> : null}
        <h3 className="section-title">Trades</h3>
        <div className="table-wrap" style={{ maxHeight: 480 }}>
          <table className="data" aria-label="Blaze Butterfly trades">
            <thead>
              <tr>
                <th>Entry</th><th>Exit</th><th>Expiry</th><th className="numeric">NIFTY</th><th>Puts: buy / sell ×2 / buy</th>
                <th className="numeric">Net premium</th><th>Exit reason</th><th className="numeric">P&amp;L</th>
              </tr>
            </thead>
            <tbody>
              {result.trades.length ? result.trades.map(t => (
                <tr key={t.entry}>
                  <td>{day(t.entry)}</td>
                  <td>{day(t.exit)} <small className="muted">{t.days_held}d</small></td>
                  <td>{day(t.expiry)} <small className="muted">{t.dte} DTE</small></td>
                  <td className="numeric">{marketNumber(t.spot)} → {marketNumber(t.exit_spot)}</td>
                  <td>
                    {t.near} / {t.body} / {t.far}
                    <small className="muted"> @ {t.near_px} / {t.body_px} / {t.far_px}{t.shift ? ` · moved ${t.shift} OTM` : ""}</small>
                  </td>
                  <td className="numeric">{t.net_points >= 0 ? "credit" : "debit"} {Math.abs(t.net_points).toFixed(2)}</td>
                  <td><span className={`badge ${t.reason === "TARGET" ? "buy" : t.reason === "STOP_LOSS" ? "sell" : ""}`}>{REASONS[t.reason] || t.reason}</span></td>
                  <td className={`numeric ${pnlTone(t.trade_pnl)}`}>{signedMoney(t.trade_pnl)}</td>
                </tr>
              )) : <tr><td colSpan={8}><div className="empty"><strong>No butterfly fitted the rules in this period.</strong></div></td></tr>}
            </tbody>
          </table>
        </div>
        {skipped.length ? (
          <details>
            <summary>{skipped.length} Monday{skipped.length > 1 ? "s" : ""} without a trade</summary>
            <ul className="pb-body">
              {skipped.map(week => <li key={week.monday}><b>{day(week.monday)}</b>: {week.note || "no data"}</li>)}
            </ul>
          </details>
        ) : null}
      </div>
    </section>
  );
}

export function BlazeButterflyBacktest({ tabs, curve }: { tabs: ReactNode; curve: (trades: BacktestTrade[]) => ReactNode }) {
  const [info, setInfo] = useState<Info | null>(null);
  const [form, setForm] = useState<Form>({ startDate: "", endDate: "", capital: "1000000", margin: "80000", slippage: "0.25" });
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<Result | null>(null);

  useEffect(() => {
    api<Info>("/api/backtest/blaze-butterfly").then(data => {
      setInfo(data);
      setForm(current => ({
        ...current, startDate: current.startDate || data.dataStart || "", endDate: current.endDate || data.dataEnd || "",
        margin: String(data.margin), slippage: String(data.slippage), capital: String(data.capital),
      }));
    }).catch(failure => setError((failure as Error).message));
  }, []);

  const set = (key: keyof Form, value: string) => setForm(current => ({ ...current, [key]: value }));
  const lots = Math.floor(Number(form.capital) / Number(form.margin)) || 0;

  const submit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!event.currentTarget.reportValidity()) return;
    setError("");
    setResult(null);
    setRunning(true);
    try {
      setResult(await postJson<Result>("/api/backtest/blaze-butterfly", {
        startDate: form.startDate, endDate: form.endDate,
        capital: Number(form.capital), margin: Number(form.margin), slippage: Number(form.slippage),
      }));
    } catch (failure) {
      setError((failure as Error).message);
    } finally { setRunning(false); }
  };

  return (
    <>
      <form className="card" onSubmit={submit} aria-label="Blaze Butterfly backtest settings">
        <div className="card-head">{tabs}</div>
        <div className="card-body" style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <div className="grid three">
            <Field label="From" hint={info?.dataStart ? `Data from ${day(info.dataStart)}` : undefined}>
              <input className="input" type="date" required min={info?.dataStart || undefined} max={info?.dataEnd || undefined}
                value={form.startDate} onChange={event => set("startDate", event.target.value)} />
            </Field>
            <Field label="To" hint={info?.dataEnd ? `Data until ${day(info.dataEnd)}` : undefined}>
              <input className="input" type="date" required min={info?.dataStart || undefined} max={info?.dataEnd || undefined}
                value={form.endDate} onChange={event => set("endDate", event.target.value)} />
            </Field>
            <Field label="Capital (₹)" hint={lots ? `${lots} butterflies of 1-2-1 lots` : "Below one butterfly's margin"}>
              <input className="input" type="number" min={1} step="any" required value={form.capital} onChange={event => set("capital", event.target.value)} />
            </Field>
            <Field label="Margin per butterfly (₹)" hint="Deployed capital per butterfly: 1% target / stop and the 0.6% / 0.7% limits use it">
              <input className="input" type="number" min={1} step="any" required value={form.margin} onChange={event => set("margin", event.target.value)} />
            </Field>
            <Field label="Slippage (points per option)" hint="Lost on every option bought or sold, entry and exit">
              <input className="input" type="number" min={0} max={20} step="any" required value={form.slippage} onChange={event => set("slippage", event.target.value)} />
            </Field>
          </div>
          <Alert tone="info">
            Every Monday at the day's last traded price: puts of the expiry 8 days out, BUY 1 at ATM−200, SELL 2 at ATM−400, BUY 1 at ATM−800.
            Net credit ≤ 0.6%, debit ≤ 0.7% of the margin, else strikes move 100 points further OTM (up to 400). Exits at +1% / −1% of deployed capital
            or the day before expiry. Exits are only checked at each day's close; charges ₹40 an order plus STT.
          </Alert>
          <Alert>{error}</Alert>
          <div className="actions" style={{ justifyContent: "flex-end" }}>
            <button type="submit" className="btn primary" disabled={running || !lots}>{running ? <><Spinner />Running…</> : <><IconPlay size={16} />Run backtest</>}</button>
          </div>
        </div>
      </form>
      {result ? <Results result={result} curve={curve} /> : !running && (
        <div className="card empty"><IconHistory size={22} /><strong>No results yet</strong><span>Choose a period and run the backtest to see every butterfly and an equity curve.</span></div>
      )}
    </>
  );
}
