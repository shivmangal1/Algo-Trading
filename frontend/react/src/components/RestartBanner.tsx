import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { Alert } from "./ui";

interface Health { started?: string; code_changed?: string | null }

/** Warns when the dashboard's Python code changed after the server started: it still runs the old code. */
export function RestartBanner() {
  const [health, setHealth] = useState<Health | null>(null);
  useEffect(() => {
    let alive = true;
    const check = () => api<Health>("/api/health").then(value => alive && setHealth(value)).catch(() => undefined);
    check();
    const timer = window.setInterval(check, 60_000);
    return () => { alive = false; window.clearInterval(timer); };
  }, []);
  if (!health?.code_changed) return null;
  const at = (iso?: string) => (iso ? iso.slice(11, 16) : "?");
  return (
    <div className="restart-banner">
      <Alert tone="warn">
        <b>Restart needed.</b> The dashboard code changed at {at(health.code_changed)}, after the server started at {at(health.started)}.
        It keeps running the old code (new bots show as "Unknown paper bot") until you run <code>python run.py --restart</code> in the project folder. Active live strategies stop for a few seconds and resume with it.
      </Alert>
    </div>
  );
}
