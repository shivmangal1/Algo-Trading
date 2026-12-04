import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { StrategyCard } from "../components/StrategyCard";
import { IconTerminal } from "../components/icons";
import { strategySlots } from "../lib/env";
import type { Scope } from "../lib/types";
import { useStore } from "../state/store";

function lineClass(line: string) {
  if (/error|failed|reject|exception|traceback/i.test(line)) return "ln-err";
  if (/ORDER PLACED|started|filled|entry|exit/i.test(line)) return "ln-ok";
  return undefined;
}

function Console() {
  const { data } = useStore();
  const slots = strategySlots();
  const keys = Object.keys(slots);
  const [key, setKey] = useState(keys[0] || "NIFTY50");
  const ref = useRef<HTMLPreElement>(null);
  const stick = useRef(true);
  const logs = (data?.strategies?.[key]?.logs || []).slice(-100);

  // Follow new lines only while the reader is already at the bottom.
  useLayoutEffect(() => {
    const node = ref.current;
    if (node && stick.current) node.scrollTop = node.scrollHeight;
  }, [logs.length, key]);
  useEffect(() => { stick.current = true; }, [key]);

  return (
    <section className="card" aria-label="Strategy console">
      <div className="card-head">
        <div>
          <h2><IconTerminal size={16} style={{ verticalAlign: -3, marginRight: 6 }} />Strategy console</h2>
          <p>Last 100 lines, refreshed every 5 seconds</p>
        </div>
      </div>
      <div className="tabs" role="tablist" aria-label="Console strategy" style={{ marginTop: 10 }}>
        {keys.map(item => (
          <button key={item} type="button" role="tab" aria-selected={key === item} onClick={() => setKey(item)}>
            {data?.strategies?.[item]?.active ? <span className="dot good" /> : null}{slots[item].label}
          </button>
        ))}
      </div>
      <pre ref={ref} className="console" role="log" aria-live="off" tabIndex={0}
        onScroll={event => { const node = event.currentTarget; stick.current = node.scrollHeight - node.scrollTop - node.clientHeight < 24; }}>
        {logs.length ? logs.map((line, index) => <div key={index} className={lineClass(line)}>{line}</div>) : <span className="ln-ts">No strategy activity yet.</span>}
      </pre>
    </section>
  );
}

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
      </div>
      <div className="cards">
        {Object.entries(slots).map(([key, slot]) => <StrategyCard key={key} strategyKey={key} scope={(slot.scope || "FNO") as Scope} />)}
      </div>
      <Console />
    </>
  );
}
