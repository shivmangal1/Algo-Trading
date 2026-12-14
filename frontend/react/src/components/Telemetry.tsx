import { strategySlots } from "../lib/env";
import { marketNumber, tickTime } from "../lib/format";
import { useStore } from "../state/store";
import { Segmented } from "./ui";

/** Live price and EMA of the selected strategy slot. */
export function Telemetry() {
  const { data, marketFeed, marketKey, setMarketKey } = useStore();
  const slots = strategySlots();
  const run = data?.strategies?.[marketKey];
  const config = run?.config;
  const selected = config ? { label: config.symbol, token: config.token } : slots[marketKey];
  const latest = marketFeed?.latestTick || null;
  const ema = marketFeed?.liveEma || null;
  const position = ema?.position;
  return (
    <section className="card" aria-label="Market telemetry">
      <div className="card-head">
        <div>
          <h2>Market telemetry</h2>
          <p>Live price and EMA for the selected strategy slot</p>
        </div>
        {Object.keys(slots).length > 1 && (
          <Segmented label="Strategy slot" value={marketKey} onChange={setMarketKey}
            options={Object.entries(slots).map(([key, slot]) => ({ value: key, label: slot.label }))} />
        )}
      </div>
      <div className="telemetry">
        <div>
          <span className="eyebrow">Last traded price</span>
          <span className="muted">{selected ? `${selected.label} · Token ${selected.token || "N/A"}` : "Waiting for broker"}</span>
          <span className="big">{marketNumber(latest?.last_price)}</span>
          <div className="meta">
            <span className={`badge ${marketFeed?.connected ? "good" : "bad"}`}><span className={`dot ${marketFeed?.connected ? "good pulse" : "bad"}`} />{marketFeed?.connected ? "Connected" : "Disconnected"}</span>
            <span>{latest ? `Last tick ${tickTime(latest.received_at || latest.exchange_timestamp)}` : marketFeed?.lastError || "No ticks yet"}</span>
          </div>
        </div>
        <div>
          <span className="eyebrow">Live EMA</span>
          <span className="muted">{`EMA ${ema?.length || config?.emaLength || 50} · ${ema?.timeframe || "Selected timeframe"}`}</span>
          <span className="big">{marketNumber(ema?.currentEma)}</span>
          <div className="meta">
            <span className={`badge ${position === "ABOVE" ? "good" : position === "BELOW" ? "bad" : ""}`}>
              {position ? `Price ${position === "ABOVE" ? "▲ above" : position === "BELOW" ? "▼ below" : position.toLowerCase()} EMA` : "Waiting for EMA baseline"}
            </span>
            <span>{ema?.relation == null ? (run?.status === "scheduled" ? `Appears when the strategy starts at ${config?.startTime || "09:15"}` : run?.active ? "Waiting for the strategy's first EMA value" : "Start the strategy to see its EMA") : `Distance ${ema.relation >= 0 ? "+" : ""}${marketNumber(ema.relation)} · Tick ${tickTime(ema.updatedAt)}`}</span>
          </div>
        </div>
      </div>
    </section>
  );
}
