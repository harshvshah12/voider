import React, { useState } from "react";
import {
  ArrowRight,
  CheckCircle,
  CheckSquare,
  LockKey,
  Play,
  ShieldCheck,
  ShieldWarning,
  Square,
  X,
} from "@phosphor-icons/react";
import type { ActionPlan, ActionPlanItem, ExecutionResult, VisibleDiffItem } from "../types/voider";
import { api } from "../lib/api";

interface ActionPreviewCardProps {
  plan: ActionPlan;
  onDismiss: () => void;
  onExecuted: (results: ExecutionResult[], diffs?: VisibleDiffItem[]) => void;
}

function getReversibilityLabel(item: ActionPlanItem): string {
  const rev = item.reversibility;
  if (rev === "read_only" || item.risk_level === "read_only") return "Read-Only";
  if (rev === "reversible") return "1-Click Undo";
  if (rev === "rebuildable") return "Rebuildable";
  if (rev === "irreversible") return "Irreversible";
  return item.reversible === false ? "Irreversible" : "1-Click Undo";
}

export const ActionPreviewCard: React.FC<ActionPreviewCardProps> = ({
  plan,
  onDismiss,
  onExecuted,
}) => {
  const [selected, setSelected] = useState<Set<number>>(
    () => new Set(plan.items.map((_, i) => i))
  );
  const [busy, setBusy] = useState(false);
  const [results, setResults] = useState<ExecutionResult[] | null>(null);
  const [executedItems, setExecutedItems] = useState<ActionPlanItem[]>([]);
  const [diffs, setDiffs] = useState<VisibleDiffItem[]>([]);
  const [error, setError] = useState<string | null>(null);

  const toggleItem = (idx: number) => {
    if (results || busy) return;
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(idx)) next.delete(idx);
      else next.add(idx);
      return next;
    });
  };

  const handleConfirm = async () => {
    const chosen = plan.items.filter((_, i) => selected.has(i));
    if (chosen.length === 0) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.executePlanWithDiff(chosen);
      setExecutedItems(chosen);
      setResults(res.results);
      setDiffs(res.diffs);
      onExecuted(res.results, res.diffs);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Execution failed.");
    } finally {
      setBusy(false);
    }
  };

  const handleElevation = async (actionId: string, params: Record<string, unknown> = {}) => {
    if (!window.voiderDesktop?.runElevatedAction) return;
    setBusy(true);
    try {
      const elev = await window.voiderDesktop.runElevatedAction(actionId, params);
      const elevRes: ExecutionResult = {
        ok: elev.ok,
        status: elev.ok ? "applied" : "failed",
        action_id: actionId,
        message: elev.ok
          ? `Elevated action '${actionId}' completed cleanly.`
          : "Administrator elevation was cancelled or denied.",
        reclaimed_ram_mb: 0,
        reclaimed_disk_mb: 0,
        requires_elevation: false,
        rollback_id: null,
        details: {},
      };
      setResults((prev) => (prev ? prev.map((r) => (r.action_id === actionId ? elevRes : r)) : [elevRes]));
      onExecuted([elevRes], []);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="rounded-2xl border border-[#313131] bg-[#181818] p-4 voider-ease transition-all duration-300">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <ShieldCheck size={15} className="text-[#4ADE80]" />
            <span className="caption-1 text-[#56A8C9]">
              Pre-Flight Safety Check · Nothing runs until you accept
            </span>
          </div>
          <h3 className="title-1 mt-1 text-[#F4F4F5]">{plan.title}</h3>
          <p className="body-2 mt-1 text-[#A1A1AA]">{plan.summary}</p>
        </div>
        <button
          type="button"
          onClick={onDismiss}
          aria-label="Close action preview"
          className="rounded-lg border border-[#272727] bg-[#1F1F1F] p-2 text-[#A1A1AA] transition-colors duration-200 hover:bg-[#272727] hover:text-white active:scale-[0.98]"
        >
          <X size={16} weight="regular" />
        </button>
      </div>

      <div className="mt-3 space-y-2">
        {plan.items.map((item, idx) => {
          const isChecked = selected.has(idx);
          return (
            <button
              key={`${item.action_id}-${idx}`}
              type="button"
              onClick={() => toggleItem(idx)}
              disabled={Boolean(results) || busy}
              className={`w-full text-left flex items-start justify-between gap-3 rounded-xl border p-3 transition-colors duration-200 ${
                isChecked
                  ? "border-[#56A8C9]/40 bg-[#1F1F1F]"
                  : "border-[#272727] bg-[#141414] opacity-65"
              }`}
            >
              <div className="flex items-start gap-2.5">
                <span className="mt-0.5 text-[#56A8C9] shrink-0">
                  {isChecked ? <CheckSquare size={17} weight="fill" /> : <Square size={17} />}
                </span>
                <div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="title-3 text-[#F4F4F5]">{item.label}</span>
                    <span className="rounded border border-[#313131] bg-[#272727] px-2 py-0.5 caption-2 text-[#A1A1AA]">
                      {getReversibilityLabel(item)}
                    </span>
                    {item.safety === "elevated" && (
                      <span className="rounded border border-[#EAB308]/40 bg-[#EAB308]/10 px-2 py-0.5 caption-2 text-[#EAB308]">
                        UAC Prompt
                      </span>
                    )}
                    {item.requires_restart && (
                      <span className="rounded border border-[#EAB308]/40 bg-[#EAB308]/10 px-2 py-0.5 caption-2 text-[#EAB308]">
                        Restart Required
                      </span>
                    )}
                    {item.requires_signout && (
                      <span className="rounded border border-[#EAB308]/40 bg-[#EAB308]/10 px-2 py-0.5 caption-2 text-[#EAB308]">
                        Sign-Out Required
                      </span>
                    )}
                  </div>
                  <p className="caption-2 mt-1 text-[#A1A1AA]">{item.description}</p>
                  {item.scope && (
                    <p className="caption-2 mt-1 font-mono text-[11px] text-[#71717A]">
                      Scope: {item.scope}
                    </p>
                  )}
                </div>
              </div>
              <span className="font-mono caption-2 tabular-nums text-[#56A8C9] shrink-0">
                {item.estimated_impact}
              </span>
            </button>
          );
        })}
      </div>

      {error && (
        <div className="mt-3 rounded-lg border border-[#F87171]/40 bg-[#1F1F1F] p-3 caption-2 text-[#F87171]">
          {error}
        </div>
      )}

      {diffs.length > 0 && (
        <div className="mt-3 rounded-xl border border-[#4ADE80]/30 bg-[#141A16] p-3">
          <div className="caption-1 text-[#4ADE80]">Visible Before / After Changes</div>
          <div className="mt-2 grid gap-2 sm:grid-cols-2">
            {diffs.map((d, idx) => (
              <div
                key={`${d.metric}-${idx}`}
                className="flex items-center justify-between gap-2 rounded-lg border border-[#272727] bg-[#181818] px-3 py-2"
              >
                <div>
                  <div className="caption-2 text-[#A1A1AA]">{d.metric}</div>
                  <div className="mt-0.5 flex items-center gap-1.5 font-mono caption-2 tabular-nums text-[#F4F4F5]">
                    <span className="text-[#71717A]">{d.before}</span>
                    <ArrowRight size={12} className="text-[#4ADE80]" />
                    <span className="text-[#4ADE80]">{d.after}</span>
                  </div>
                </div>
                <span className="font-mono caption-2 tabular-nums text-[#4ADE80] shrink-0">
                  {d.delta}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      {results && (
        <div className="mt-3 space-y-2">
          {results.map((r, i) => {
            const matchedItem = executedItems[i];
            return (
              <div
                key={`${r.action_id}-${i}`}
                className="flex items-center justify-between gap-3 rounded-lg border border-[#272727] bg-[#1F1F1F] p-3"
              >
                <div className="flex items-center gap-2">
                  {r.ok ? (
                    <CheckCircle size={18} className="text-[#4ADE80] shrink-0" />
                  ) : (
                    <ShieldWarning size={18} className="text-[#EAB308] shrink-0" />
                  )}
                  <span className="body-2 text-[#F4F4F5]">{r.message}</span>
                </div>
                {r.requires_elevation && window.voiderDesktop && (
                  <button
                    type="button"
                    onClick={() => handleElevation(r.action_id, matchedItem?.params || {})}
                    disabled={busy}
                    className="button-xs flex items-center gap-2 rounded-lg border border-[#56A8C9]/50 bg-[#272727] text-[#F4F4F5] hover:bg-[#313131] active:scale-[0.98]"
                  >
                    <LockKey size={14} />
                    <span>Elevate via UAC</span>
                  </button>
                )}
              </div>
            );
          })}
        </div>
      )}

      {!results && (
        <div className="mt-4 flex items-center justify-between gap-2">
          <span className="caption-2 text-[#71717A]">
            {selected.size} of {plan.items.length} selected
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onDismiss}
              className="button-sm rounded-lg border border-[#272727] bg-[#1F1F1F] text-[#A1A1AA] transition-colors duration-200 hover:bg-[#272727] hover:text-white active:scale-[0.98]"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={busy || selected.size === 0}
              onClick={handleConfirm}
              className="button-sm flex items-center gap-2 rounded-lg border border-[#56A8C9]/40 bg-[#56A8C9] text-[#000000] transition-all duration-200 hover:opacity-90 active:scale-[0.98] disabled:opacity-50"
            >
              <Play size={15} weight="fill" />
              <span>{busy ? "Applying..." : `Accept & Run (${selected.size})`}</span>
            </button>
          </div>
        </div>
      )}
    </section>
  );
};
