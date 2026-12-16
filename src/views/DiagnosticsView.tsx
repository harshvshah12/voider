import React, { useEffect, useState } from "react";
import { ArrowsClockwise, CheckCircle, Power, ShieldCheck, WarningCircle } from "@phosphor-icons/react";
import type { DefenderStatusResponse, ExecutionResult, LogsAuditResponse, SettingsAuditResponse } from "../types/voider";
import { api } from "../lib/api";

interface DiagnosticsViewProps {
  logs: LogsAuditResponse | null;
  settings: SettingsAuditResponse | null;
  onRefresh: () => Promise<void>;
  onActionResult: (res: ExecutionResult) => void;
}

export const DiagnosticsView: React.FC<DiagnosticsViewProps> = ({
  logs,
  settings,
  onRefresh,
  onActionResult,
}) => {
  const [busyId, setBusyId] = useState<string | null>(null);
  const [defender, setDefender] = useState<DefenderStatusResponse | null>(null);

  const loadDefender = async () => {
    try {
      setDefender(await api.defenderStatus());
    } catch {
      // Ignore if backend initializing
    }
  };

  useEffect(() => {
    loadDefender();
  }, []);

  const handleSettingFix = async (actionId: string, params: Record<string, unknown>, id: string) => {
    setBusyId(id);
    try {
      const res = await api.executeAction(actionId, params);
      onActionResult(res);
      await onRefresh();
    } finally {
      setBusyId(null);
    }
  };

  const handleToggleStartup = async (name: string, location: string, currentlyEnabled: boolean) => {
    setBusyId(`startup_${location}_${name}`);
    try {
      const res = await api.toggleStartup(name, location, !currentlyEnabled);
      if (res.requires_elevation && window.voiderDesktop?.runElevatedAction) {
        const elev = await window.voiderDesktop.runElevatedAction("toggle_startup_item", {
          name,
          location,
          enable: !currentlyEnabled,
        });
        onActionResult({
          ok: elev.ok,
          status: elev.ok ? "applied" : "failed",
          action_id: "toggle_startup_item",
          message: elev.ok
            ? `${!currentlyEnabled ? "Enabled" : "Disabled"} startup entry '${name}' (${location}) via UAC.`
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
      setBusyId(null);
    }
  };

  return (
    <div className="space-y-6">
      {/* Windows Defender Security Strip */}
      <div className="flex flex-col justify-between gap-3 rounded-2xl border border-[#272727] bg-[#181818] p-4 sm:flex-row sm:items-center">
        <div className="flex items-start gap-3">
          <ShieldCheck
            size={22}
            className={defender?.realtime_protection ? "text-[#4ADE80] mt-0.5 shrink-0" : "text-[#EAB308] mt-0.5 shrink-0"}
          />
          <div>
            <span className="caption-1 text-[#56A8C9]">Windows Defender security</span>
            <h2 className="title-2 mt-0.5 text-[#F4F4F5]">
              {defender
                ? defender.realtime_protection
                  ? `Real time protection active · Definitions ${defender.signature_version || "Current"}`
                  : "Real time protection unavailable or managed externally"
                : "Checking Windows Defender status..."}
            </h2>
            {defender?.last_scan_result && (
              <p className="caption-2 mt-1 text-[#A1A1AA]">{defender.last_scan_result}</p>
            )}
          </div>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <button
            type="button"
            disabled={busyId === "defender_quick"}
            onClick={async () => {
              setBusyId("defender_quick");
              try {
                const res = await api.executeAction("defender_quick_scan");
                onActionResult(res);
                await loadDefender();
              } finally {
                setBusyId(null);
              }
            }}
            className="button-xs rounded-lg border border-[#56A8C9]/40 bg-[#56A8C9] text-[#000000] hover:opacity-90 active:scale-[0.98] disabled:opacity-50"
          >
            {busyId === "defender_quick" ? "Starting scan..." : "Quick scan"}
          </button>
        </div>
      </div>

      {/* PC Settings & Startup Audit */}
      <div className="rounded-2xl border border-[#272727] bg-[#181818] p-4">
        <div className="flex items-center justify-between gap-2">
          <div>
            <span className="caption-1 text-[#56A8C9]">Configuration audit</span>
            <h2 className="title-1 mt-1 text-[#F4F4F5]">
              Windows settings and power posture
            </h2>
          </div>
          <button
            type="button"
            onClick={onRefresh}
            className="button-xs flex items-center gap-2 rounded-lg border border-[#272727] bg-[#1F1F1F] text-[#A1A1AA] hover:bg-[#272727] hover:text-white active:scale-[0.98]"
          >
            <ArrowsClockwise size={14} />
            <span>Rescan</span>
          </button>
        </div>

        {!settings ? (
          <div className="mt-4 h-36 rounded-lg border border-[#272727] bg-[#1F1F1F] animate-pulse" />
        ) : (
          <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-2">
            {settings.settings.map((item) => (
              <div
                key={item.id}
                className="flex flex-col justify-between gap-3 rounded-lg border border-[#272727] bg-[#1F1F1F] p-3"
              >
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="title-3 text-[#F4F4F5]">{item.title}</span>
                    <span
                      className={`caption-2 font-medium ${
                        item.status === "optimal"
                          ? "text-[#4ADE80]"
                          : item.status === "suboptimal"
                            ? "text-[#EAB308]"
                            : "text-[#A1A1AA]"
                      }`}
                    >
                      {item.current_value}
                    </span>
                  </div>
                  <p className="caption-2 mt-1 text-[#A1A1AA]">{item.explanation}</p>
                </div>

                <div className="flex items-center justify-between gap-2">
                  <span className="caption-2 text-[#71717A]">
                    Target: {item.recommended_value}
                  </span>
                  {item.can_auto_fix && item.action_id && (
                    <button
                      type="button"
                      disabled={busyId === item.id}
                      onClick={() => handleSettingFix(item.action_id!, item.action_params, item.id)}
                      className="button-xs rounded-lg border border-[#56A8C9]/40 bg-[#272727] text-[#F4F4F5] hover:bg-[#313131] active:scale-[0.98]"
                    >
                      {busyId === item.id ? "Applying..." : "Apply fix"}
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Startup Apps */}
      {settings && (
        <div className="rounded-2xl border border-[#272727] bg-[#181818] p-4">
          <div className="flex items-center justify-between">
            <div>
              <span className="caption-1 text-[#56A8C9]">Boot sequence</span>
              <h2 className="title-1 mt-1 text-[#F4F4F5]">
                Startup entries ({settings.startup_items.length})
              </h2>
            </div>
            <Power size={18} className="text-[#56A8C9]" />
          </div>

          {settings.startup_items.length === 0 ? (
            <p className="body-2 mt-3 text-[#A1A1AA]">No registry Run startup items detected.</p>
          ) : (
            <div className="mt-3 grid grid-cols-1 gap-2 md:grid-cols-2">
              {settings.startup_items.map((st) => (
                <div
                  key={`${st.location}-${st.name}`}
                  className="flex items-center justify-between gap-3 rounded-lg border border-[#272727] bg-[#1F1F1F] p-3"
                >
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="title-3 truncate text-[#F4F4F5]">{st.name}</span>
                      <span className="rounded border border-[#313131] bg-[#272727] px-2 py-0.5 font-mono caption-2 text-[#A1A1AA]">
                        {st.location}
                      </span>
                      <span className="rounded border border-[#313131] bg-[#272727] px-2 py-0.5 caption-2 text-[#A1A1AA]">
                        {st.impact_estimate} impact
                      </span>
                    </div>
                    <p className="font-mono caption-2 mt-1 truncate text-[#71717A]">{st.command}</p>
                  </div>
                  <button
                    type="button"
                    disabled={busyId === `startup_${st.location}_${st.name}` || st.can_toggle === false}
                    onClick={() => handleToggleStartup(st.name, st.location, st.enabled)}
                    className={`button-xs rounded-lg border shrink-0 transition-colors duration-300 active:scale-[0.98] ${
                      st.enabled
                        ? "border-[#313131] bg-[#272727] text-[#F4F4F5] hover:border-[#EAB308]"
                        : "border-[#272727] bg-[#181818] text-[#71717A] hover:text-[#F4F4F5]"
                    }`}
                  >
                    {st.enabled ? "Disable" : "Enable"}
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Windows Event Viewer Plain-English Translator */}
      <div className="rounded-2xl border border-[#272727] bg-[#181818] p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <span className="caption-1 text-[#56A8C9]">Windows event forensics</span>
            <h2 className="title-1 mt-1 text-[#F4F4F5]">
              Translated crash and error log digest
            </h2>
          </div>
          {logs && (
            <div className="font-mono caption-2 tabular-nums text-[#A1A1AA]">
              Critical {logs.critical_count} · Errors {logs.error_count} · Warnings {logs.warning_count} · Minidumps{" "}
              {logs.minidump_count}
            </div>
          )}
        </div>

        {!logs ? (
          <div className="mt-4 h-40 rounded-lg border border-[#272727] bg-[#1F1F1F] animate-pulse" />
        ) : logs.entries.length === 0 ? (
          <div className="mt-4 flex items-center gap-2 rounded-lg border border-[#272727] bg-[#1F1F1F] p-4 body-2 text-[#4ADE80]">
            <CheckCircle size={18} />
            <span>No critical errors or driver crashes recorded over the last {logs.scanned_hours} hours.</span>
          </div>
        ) : (
          <div className="mt-4 space-y-2">
            {logs.entries.map((ev) => (
              <div
                key={ev.id}
                className="rounded-lg border border-[#272727] bg-[#1F1F1F] p-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <WarningCircle
                      size={18}
                      className={
                        ev.level === "Critical"
                          ? "text-[#F87171]"
                          : ev.level === "Error"
                            ? "text-[#EAB308]"
                            : "text-[#A1A1AA]"
                      }
                    />
                    <span className="title-3 text-[#F4F4F5]">{ev.plain_title}</span>
                  </div>
                  <div className="font-mono caption-2 tabular-nums text-[#71717A]">
                    {ev.channel} · Event {ev.event_id} · {ev.count}x
                  </div>
                </div>
                <p className="body-2 mt-1 text-[#A1A1AA]">{ev.diagnosis}</p>
                <p className="caption-2 mt-2 text-[#56A8C9]">Recommended step: {ev.fix_hint}</p>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};
