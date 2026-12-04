import { useState } from "react";
import { navigate } from "../App";
import { postJson } from "../lib/api";
import { indexScripts, strategySlots } from "../lib/env";
import { strategyCardView } from "../lib/strategy";
import type { Scope } from "../lib/types";
import { useStore } from "../state/store";
import { IconExit, IconHistory, IconPlay, IconStop } from "./icons";
import { ModeBadge, Spinner } from "./ui";

export function StrategyCard({ strategyKey, scope }: { strategyKey: string; scope: Scope }) {
  const { data, openDialog, confirm, toast, loadDashboard, setBacktestPrefill } = useStore();
  const [busy, setBusy] = useState<"" | "exit" | "stop">("");
  const slot = strategySlots()[strategyKey];
  const view = strategyCardView(strategyKey, scope, data, indexScripts(), strategySlots());

  const stop = async () => {
    if (!await confirm({ title: "Stop this strategy?", message: "The strategy stops watching for new signals. Open positions are not closed.", confirmLabel: "Stop strategy", danger: true })) return;
    setBusy("stop");
    try {
      await postJson(`/api/strategies/${strategyKey}/stop`);
      await loadDashboard();
    } catch (error) { toast((error as Error).message); } finally { setBusy(""); }
  };

  const exit = async () => {
    if (!await confirm({ title: "Square off positions?", message: "Square off this strategy's open positions? The strategy will keep running.", confirmLabel: "Square off", danger: true })) return;
    setBusy("exit");
    try {
      const result = await postJson<{ ok: boolean; results: { ok: boolean; symbol?: string; error?: string }[] }>(`/api/strategies/${strategyKey}/exit`);
      if (!result.ok) {
        const failures = (result.results || []).filter(item => !item.ok).map(item => `${item.symbol || "Position"}: ${item.error || "exit rejected"}`);
        throw new Error(failures.join("; ") || "One or more exit orders failed");
      }
      toast(result.results.length ? `Exit orders sent for ${result.results.length} position(s); strategy is still running.` : "No open positions found; strategy is still running.", "success");
      await loadDashboard();
    } catch (error) { toast((error as Error).message); } finally { setBusy(""); }
  };

  const backtest = () => {
    setBacktestPrefill({ scope, key: strategyKey });
    navigate("backtest");
  };

  return (
    <article className={`card strategy${view.running ? " running" : ""}`}>
      <div className="head">
        <div className="title">
          <span className="glyph" aria-hidden="true">{scope === "EQUITY" ? "EQ" : "F&O"}</span>
          <div>
            <h3>{slot?.label || strategyKey}</h3>
            <small>{view.scriptText}</small>
          </div>
        </div>
        <span className={`badge ${view.running ? "good" : ""}`}>
          {view.running ? <span className="dot good pulse" /> : null}{view.statusText}
        </span>
      </div>

      <div className="facts">
        <div><span>Mode</span><strong>{view.isLive ? <ModeBadge live>{view.modeText}</ModeBadge> : view.modeText}</strong></div>
        <div><span>Signal</span><strong title={view.riskText}>{view.riskText}</strong></div>
        {scope === "FNO"
          ? <div><span>{view.emaLabel}</span><strong className="num">{view.emaValue}</strong></div>
          : <div><span>Direction</span><strong>Long only</strong></div>}
      </div>

      <div className={`summary${view.orderError ? " error" : ""}`} role={view.orderError ? "alert" : undefined}>
        <strong>{view.summary}</strong>
        <span>{view.detail}</span>
      </div>

      <div className="actions">
        <button type="button" className="btn primary grow" disabled={!view.canStart} onClick={() => openDialog({ kind: "strategy", key: strategyKey, scope })}
          title={view.canStart ? undefined : "Stop the running strategy before starting it again"}>
          <IconPlay size={16} />Configure &amp; start
        </button>
        <button type="button" className="btn" onClick={backtest}><IconHistory size={16} />Backtest</button>
        <button type="button" className="btn danger-ghost" disabled={!view.canExit || busy !== ""} onClick={exit}>
          {busy === "exit" ? <Spinner /> : <IconExit size={16} />}Exit
        </button>
        <button type="button" className="btn danger-ghost" disabled={!view.canStop || busy !== ""} onClick={stop}>
          {busy === "stop" ? <Spinner /> : <IconStop size={16} />}Stop
        </button>
      </div>
    </article>
  );
}
