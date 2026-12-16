import React, { useState } from "react";
import {
  ArrowCounterClockwise,
  ArrowsClockwise,
  Broom,
  LockKey,
  Memory,
  Plus,
  ShieldCheck,
  Trash,
} from "@phosphor-icons/react";
import type {
  CacheScanResponse,
  ExecutionResult,
  RollbackEntry,
  TelemetrySnapshot,
} from "../types/voider";
import { api } from "../lib/api";

interface OptimizerViewProps {
  telemetry: TelemetrySnapshot | null;
  caches: CacheScanResponse | null;
  rollbacks: RollbackEntry[];
  whitelist: string[];
  onRefresh: () => Promise<void>;
  onActionResult: (res: ExecutionResult) => void;
}

export const OptimizerView: React.FC<OptimizerViewProps> = ({
  telemetry,
  caches,
  rollbacks,
  whitelist,
  onRefresh,
  onActionResult,
}) => {
  const [selectedIds, setSelectedIds] = useState<string[]>([
    "user_temp",
    "windows_temp",
    "wer_dumps",
    "chrome_cache",
    "edge_cache",
    "brave_cache",
    "dx_shader",
    "nvidia_dxcache",
    "nvidia_glcache",
    "pip_cache",
    "uv_cache",
    "npm_cache",
  ]);
  const [newWhitelist, setNewWhitelist] = useState("");
  const [busy, setBusy] = useState<string | null>(null);

  const toggleTarget = (id: string) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const handleTrimRam = async () => {
    setBusy("trim");
    try {
      const res = await api.executeAction("trim_working_sets");
      onActionResult(res);
      await onRefresh();
    } finally {
      setBusy(null);
    }
  };

  const handleStandbyFlush = async () => {
    setBusy("standby");
    try {
      const res = await api.executeAction("flush_standby_list");
      if (res.requires_elevation && window.voiderDesktop?.runElevatedAction) {
        const elev = await window.voiderDesktop.runElevatedAction("flush_standby_list", {});
        onActionResult({
          ok: elev.ok,
          status: elev.ok ? "applied" : "failed",
          action_id: "flush_standby_list",
          message: elev.ok
            ? "Elevated Standby List flush completed cleanly."
            : "Administrator elevation was cancelled or failed.",
          reclaimed_ram_mb: 0,
          reclaimed_disk_mb: 0,
          requires_elevation: false,
          rollback_id: null,
          details: {},
        });
      } else {
        onActionResult(res);
      }
      await onRefresh();
    } finally {
      setBusy(null);
    }
  };

  const handleCleanCaches = async () => {
    setBusy("clean");
    try {
      const res = await api.cleanCaches(selectedIds);
      onActionResult(res);
      await onRefresh();
    } finally {
      setBusy(null);
    }
  };

  const handleUndo = async (id: number) => {
    setBusy(`undo_${id}`);
    try {
      const res = await api.undoRollback(id);
      onActionResult(res);
      await onRefresh();
    } finally {
      setBusy(null);
    }
  };

  const handleAddWhitelist = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newWhitelist.trim()) return;
    await api.addWhitelist(newWhitelist.trim());
    setNewWhitelist("");
    await onRefresh();
  };

  const selectedMb =
    caches?.targets
      .filter((t) => t.safe_auto_clean && selectedIds.includes(t.id))
      .reduce((acc, t) => acc + t.size_mb, 0) ?? 0;

  return (
    <div className="space-y-6">
      {/* RAM & Memory Lab */}
      <div className="rounded-2xl border border-[#272727] bg-[#181818] p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <span className="caption-1 text-[#56A8C9]">Memory laboratory</span>
            <h2 className="title-1 mt-1 text-[#F4F4F5]">
              Safe RAM reclamation without breaking running apps
            </h2>
          </div>
          {telemetry && (
            <div className="font-mono caption-2 tabular-nums text-[#A1A1AA]">
              Available {telemetry.memory.available_gb.toFixed(2)} GB · Standby{" "}
              {telemetry.memory.standby_gb.toFixed(2)} GB · Commit {telemetry.memory.commit_percent.toFixed(1)}%
            </div>
          )}
        </div>

        <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-2">
          <div className="flex flex-col justify-between gap-3 rounded-lg border border-[#272727] bg-[#1F1F1F] p-4">
            <div>
              <div className="flex items-center gap-2">
                <Memory size={18} className="text-[#56A8C9]" />
                <span className="title-2 text-[#F4F4F5]">Trim background working sets</span>
              </div>
              <p className="body-2 mt-1 text-[#A1A1AA]">
                Calls Win32 EmptyWorkingSet across non critical background apps while skipping your OS and protected whitelist.
              </p>
            </div>
            <button
              type="button"
              disabled={busy === "trim"}
              onClick={handleTrimRam}
              className="button-sm w-fit rounded-lg border border-[#56A8C9]/40 bg-[#56A8C9] text-[#000000] transition-all duration-300 hover:opacity-90 active:scale-[0.98] disabled:opacity-50"
            >
              {busy === "trim" ? "Trimming working sets..." : "Trim idle RAM"}
            </button>
          </div>

          <div className="flex flex-col justify-between gap-3 rounded-lg border border-[#272727] bg-[#1F1F1F] p-4">
            <div>
              <div className="flex items-center gap-2">
                <LockKey size={18} className="text-[#EAB308]" />
                <span className="title-2 text-[#F4F4F5]">Purge Standby and Modified lists</span>
              </div>
              <p className="body-2 mt-1 text-[#A1A1AA]">
                Flushes cached Windows file standby pages via NtSetSystemInformation before launching heavy AI models or games. Prompts UAC if unprivileged.
              </p>
            </div>
            <button
              type="button"
              disabled={busy === "standby"}
              onClick={handleStandbyFlush}
              className="button-sm w-fit rounded-lg border border-[#313131] bg-[#272727] text-[#F4F4F5] transition-colors duration-300 hover:border-[#56A8C9]/50 hover:bg-[#313131] active:scale-[0.98] disabled:opacity-50"
            >
              {busy === "standby" ? "Purging standby..." : "Flush standby RAM"}
            </button>
          </div>
        </div>
      </div>

      {/* 3-Tier Dev-Safe Cache Radar */}
      <div className="rounded-2xl border border-[#272727] bg-[#181818] p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <span className="caption-1 text-[#56A8C9]">Storage and cache radar</span>
            <h2 className="title-1 mt-1 text-[#F4F4F5]">
              Three tier cleanable targets ({caches ? `${caches.total_reclaimable_mb.toFixed(0)} MB scanned` : "Scanning"})
            </h2>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onRefresh}
              className="button-xs flex items-center gap-2 rounded-lg border border-[#272727] bg-[#1F1F1F] text-[#A1A1AA] hover:bg-[#272727] hover:text-white active:scale-[0.98]"
            >
              <ArrowsClockwise size={14} />
              <span>Rescan</span>
            </button>

            <button
              type="button"
              disabled={busy === "clean" || selectedMb <= 0}
              onClick={handleCleanCaches}
              className="button-sm flex items-center gap-2 rounded-lg border border-[#56A8C9]/40 bg-[#56A8C9] text-[#000000] transition-all duration-300 hover:opacity-90 active:scale-[0.98] disabled:opacity-40"
            >
              <Broom size={16} />
              <span className="tabular-nums">
                {busy === "clean" ? "Cleaning..." : `Clean ${selectedMb.toFixed(0)} MB`}
              </span>
            </button>
          </div>
        </div>

        {!caches ? (
          <div className="mt-4 h-44 rounded-lg border border-[#272727] bg-[#1F1F1F] animate-pulse" />
        ) : (
          <div className="mt-4 space-y-2">
            {caches.targets.map((target) => {
              const checked = target.safe_auto_clean && selectedIds.includes(target.id);
              return (
                <div
                  key={target.id}
                  onClick={() => target.safe_auto_clean && toggleTarget(target.id)}
                  className={`flex items-center justify-between gap-3 rounded-lg border p-3 transition-colors duration-200 ${
                    target.safe_auto_clean ? "cursor-pointer" : "opacity-80"
                  } ${
                    checked
                      ? "border-[#56A8C9]/40 bg-[#1F1F1F]"
                      : "border-[#272727] bg-[#181818] hover:bg-[#1F1F1F]"
                  }`}
                >
                  <div className="flex items-start gap-3 min-w-0">
                    <input
                      type="checkbox"
                      checked={checked}
                      disabled={!target.safe_auto_clean}
                      onChange={() => toggleTarget(target.id)}
                      onClick={(e) => e.stopPropagation()}
                      className="mt-1 h-4 w-4 accent-[#56A8C9]"
                    />
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="title-3 text-[#F4F4F5]">{target.name}</span>
                        <span className="rounded border border-[#313131] bg-[#272727] px-2 py-0.5 caption-2 text-[#A1A1AA]">
                          {target.tier_label}
                        </span>
                      </div>
                      <p className="caption-2 mt-1 text-[#A1A1AA]">{target.description}</p>
                      <p className="font-mono caption-2 mt-1 truncate text-[#71717A]">{target.path}</p>
                    </div>
                  </div>

                  <div className="text-right shrink-0">
                    <div className="font-mono title-2 tabular-nums text-[#F4F4F5]">
                      {target.size_mb.toFixed(1)} MB
                    </div>
                    <div className="font-mono caption-2 tabular-nums text-[#71717A]">
                      {target.file_count} files
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Protected Whitelist + Rollback Ledger */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-2xl border border-[#272727] bg-[#181818] p-4">
          <div className="flex items-center justify-between">
            <div>
              <span className="caption-1 text-[#56A8C9]">Safety guardrails</span>
              <h2 className="title-1 mt-1 text-[#F4F4F5]">Protected app whitelist</h2>
            </div>
            <ShieldCheck size={18} className="text-[#4ADE80]" />
          </div>

          <form onSubmit={handleAddWhitelist} className="mt-3 flex gap-2">
            <input
              type="text"
              value={newWhitelist}
              onChange={(e) => setNewWhitelist(e.target.value)}
              placeholder="Process name, e.g. blender.exe"
              className="body-2 w-full rounded-lg border border-[#272727] bg-[#1F1F1F] px-3 py-2 text-[#F4F4F5] placeholder-[#71717A] focus:border-[#56A8C9] focus:outline-none"
            />
            <button
              type="submit"
              className="button-sm flex items-center gap-1 rounded-lg border border-[#313131] bg-[#272727] text-[#F4F4F5] hover:bg-[#313131]"
            >
              <Plus size={14} />
              <span>Add</span>
            </button>
          </form>

          <div className="mt-3 flex flex-wrap gap-2">
            {whitelist.map((proc) => (
              <span
                key={proc}
                className="inline-flex items-center gap-2 rounded-lg border border-[#272727] bg-[#1F1F1F] px-2.5 py-1 font-mono caption-2 text-[#F4F4F5]"
              >
                {proc}
                <button
                  type="button"
                  onClick={async () => {
                    await api.removeWhitelist(proc);
                    await onRefresh();
                  }}
                  aria-label={`Remove ${proc} from whitelist`}
                  className="text-[#71717A] hover:text-[#F87171]"
                >
                  <Trash size={12} />
                </button>
              </span>
            ))}
          </div>
        </div>

        <div className="rounded-2xl border border-[#272727] bg-[#181818] p-4">
          <div className="flex items-center justify-between">
            <div>
              <span className="caption-1 text-[#56A8C9]">Reversibility</span>
              <h2 className="title-1 mt-1 text-[#F4F4F5]">Rollback ledger</h2>
            </div>
            <ArrowCounterClockwise size={18} className="text-[#56A8C9]" />
          </div>

          {rollbacks.length === 0 ? (
            <p className="body-2 mt-3 text-[#A1A1AA]">
              No reversible configuration changes recorded yet.
            </p>
          ) : (
            <div className="mt-3 space-y-2 max-h-60 overflow-y-auto pr-1">
              {rollbacks.map((r) => (
                <div
                  key={r.id}
                  className="flex items-center justify-between gap-2 rounded-lg border border-[#272727] bg-[#1F1F1F] p-3"
                >
                  <div className="min-w-0">
                    <div className="title-3 truncate text-[#F4F4F5]">{r.summary}</div>
                    <div className="font-mono caption-2 text-[#71717A]">
                      {new Date(r.created_at).toLocaleString()}
                    </div>
                  </div>
                  {r.undone ? (
                    <span className="caption-2 text-[#4ADE80] shrink-0">Reverted</span>
                  ) : r.can_undo ? (
                    <button
                      type="button"
                      disabled={busy === `undo_${r.id}`}
                      onClick={() => handleUndo(r.id)}
                      className="button-xs rounded-lg border border-[#313131] bg-[#272727] text-[#F4F4F5] hover:border-[#56A8C9] active:scale-[0.98] shrink-0"
                    >
                      Undo
                    </button>
                  ) : null}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
