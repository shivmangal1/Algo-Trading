import { StrategyCard } from "../components/StrategyCard";
import { Telemetry } from "../components/Telemetry";
import { IconTerminal } from "../components/icons";
import { strategySlots } from "../lib/env";
import type { Scope } from "../lib/types";

export function StrategiesPage() {
  const slots = strategySlots();
  return (
    <>
      <div className="page-head">
        <div>
          <p className="eyebrow">Automation</p>
          <h1>Strategies</h1>
          <p>Configure, start and supervise your EMA strategies. Stopping a strategy never closes positions; use Exit for that.</p>
        </div>
        <a href="#/console" className="btn"><IconTerminal size={16} />Live console</a>
      </div>
      <div className="cards">
        {Object.entries(slots).map(([key, slot]) => <StrategyCard key={key} strategyKey={key} scope={(slot.scope || "FNO") as Scope} />)}
      </div>
      <Telemetry />
    </>
  );
}
