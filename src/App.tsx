import React, { useCallback, useEffect, useState } from "react";
import {
  Broom,
  ChartPieSlice,
  CheckCircle,
  ClockCounterClockwise,
  CornersOut,
  Copy,
  Cpu,
  FileText,
  Gauge,
  GearSix,
  Microphone,
  Minus,
  Power,
  RocketLaunch,
  ShieldCheck,
  Sliders,
  Speedometer,
  WarningCircle,
  X,
} from "@phosphor-icons/react";
import { api } from "./lib/api";
import type {
  CacheScanResponse,
  ExecutionResult,
  FlightRecorderPoint,
  HardwareHealthSnapshot,
  LogsAuditResponse,
  ModeProfile,
  PerformanceIntelligenceResponse,
  RollbackEntry,
  SettingsAuditResponse,
  SystemReport,
  TelemetrySnapshot,
} from "./types/voider";
import { OverviewView } from "./views/OverviewView";
import { TelemetryView } from "./views/TelemetryView";
import { DiagnosticsView } from "./views/DiagnosticsView";
import { OptimizerView } from "./views/OptimizerView";
import { ReportsView } from "./views/ReportsView";
import { DiskAnalysisView } from "./views/DiskAnalysisView";
import { LargeDuplicatesView } from "./views/LargeDuplicatesView";
import { PrivacyCleanupView } from "./views/PrivacyCleanupView";
import { SystemOptimizationView } from "./views/SystemOptimizationView";
import { StartupAppsView } from "./views/StartupAppsView";
import { OperationHistoryView } from "./views/OperationHistoryView";
import { BenchmarkView } from "./views/BenchmarkView";

type TabKey =
  | "overview"
  | "telemetry"
  | "benchmarks"
  | "optimizer"
  | "large_duplicates"
  | "disk_analysis"
  | "privacy"
  | "startup_apps"
  | "system_opt"
  | "diagnostics"
  | "reports"
  | "history";

interface NavGroup {
  label: string;
  items: { key: TabKey; label: string; icon: React.ReactNode }[];
}

const NAV_GROUPS: NavGroup[] = [
  {
    label: "Core & Telemetry",
    items: [
      { key: "overview", label: "Overview", icon: <Gauge size={16} /> },
      { key: "telemetry", label: "Live Telemetry", icon: <Cpu size={16} /> },
      { key: "benchmarks", label: "Benchmarks", icon: <Speedometer size={16} /> },
      { key: "reports", label: "Health Reports", icon: <FileText size={16} /> },
    ],
  },
  {
    label: "Storage",
    items: [
      { key: "optimizer", label: "Deep & RAM Cleanup", icon: <Broom size={16} /> },
      { key: "large_duplicates", label: "Large, Dup & Dev", icon: <Copy size={16} /> },
      { key: "disk_analysis", label: "Disk Space Analysis", icon: <ChartPieSlice size={16} /> },
    ],
  },
  {
    label: "Privacy & Security",
    items: [{ key: "privacy", label: "Privacy Cleanup", icon: <ShieldCheck size={16} /> }],
  },
  {
    label: "System Tools",
    items: [
      { key: "startup_apps", label: "Startup & Apps", icon: <Power size={16} /> },
      { key: "system_opt", label: "System Optimization", icon: <RocketLaunch size={16} /> },
      { key: "diagnostics", label: "Logs & Settings", icon: <Sliders size={16} /> },
    ],
  },
];

export const App: React.FC = () => {
  const [tab, setTab] = useState<TabKey>("overview");
  const [backendReady, setBackendReady] = useState<boolean>(false);
  const [backendError, setBackendError] = useState<string | null>(null);
  const [geminiConfigured, setGeminiConfigured] = useState<boolean>(false);

  const [telemetry, setTelemetry] = useState<TelemetrySnapshot | null>(null);
  const [ring, setRing] = useState<FlightRecorderPoint[]>([]);
  const [hardwareHealth, setHardwareHealth] = useState<HardwareHealthSnapshot | null>(null);
  const [intelligence, setIntelligence] = useState<PerformanceIntelligenceResponse | null>(null);
  const [logs, setLogs] = useState<LogsAuditResponse | null>(null);
  const [settings, setSettings] = useState<SettingsAuditResponse | null>(null);
  const [caches, setCaches] = useState<CacheScanResponse | null>(null);
  const [profiles, setProfiles] = useState<ModeProfile[]>([]);
  const [reports, setReports] = useState<SystemReport[]>([]);
  const [latestReport, setLatestReport] = useState<SystemReport | null>(null);
  const [rollbacks, setRollbacks] = useState<RollbackEntry[]>([]);
  const [whitelist, setWhitelist] = useState<string[]>([]);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [toast, setToast] = useState<{ ok: boolean; message: string } | null>(null);

  // Settings Modal state
  const [showSettings, setShowSettings] = useState(false);
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [openAtLogin, setOpenAtLogin] = useState(false);
  const [savingSettings, setSavingSettings] = useState(false);

  const showToast = useCallback((ok: boolean, message: string) => {
    setToast({ ok, message });
    setTimeout(() => {
      setToast((prev) => (prev?.message === message ? null : prev));
    }, 5500);
  }, []);

  const refreshLiveTelemetry = useCallback(async () => {
    try {
      const [snap, pts] = await Promise.all([api.telemetry(), api.flightRecorder(15)]);
      setTelemetry(snap);
      setRing(pts);
      setBackendReady(true);
      setBackendError(null);
    } catch (err) {
      setBackendError(
        err instanceof Error ? err.message : "Connecting to Voider telemetry core..."
      );
    }
  }, []);

  const refreshAudits = useCallback(async () => {
    try {
      const [l, s, c, p, rpts, rb, wl, hh, intel] = await Promise.all([
        api.logs(48),
        api.settings(),
        api.scanCaches(),
        api.profiles(),
        api.reports(),
        api.rollbacks(),
        api.whitelist(),
        api.hardwareHealth(),
        api.intelligence(15),
      ]);
      setLogs(l);
      setSettings(s);
      setCaches(c);
      setProfiles(p);
      setReports(rpts);
      if (rpts.length > 0 && !latestReport) {
        setLatestReport(rpts[0]);
      }
      setRollbacks(rb);
      setWhitelist(wl);
      setHardwareHealth(hh);
      setIntelligence(intel);
      setBackendError(null);
    } catch (err) {
      setBackendError(err instanceof Error ? err.message : "Initial system audit failed.");
    }
  }, [latestReport]);

  useEffect(() => {
    let cancelled = false;
    const boot = async () => {
      for (let attempt = 0; attempt < 25; attempt++) {
        if (cancelled) return;
        try {
          const h = await api.health();
          if (h.status === "ok") {
            setGeminiConfigured(h.gemini_configured);
            setBackendReady(true);
            setBackendError(null);
            await Promise.all([refreshLiveTelemetry(), refreshAudits()]);
            return;
          }
        } catch {
          await new Promise((r) => setTimeout(r, 400));
        }
      }
      if (!cancelled) {
        setBackendError("Voider backend core did not respond on port 18420.");
      }
    };
    boot();

    if (window.voiderDesktop?.getLoginPreference) {
      window.voiderDesktop.getLoginPreference().then(setOpenAtLogin).catch(() => {});
    }

    const timer = setInterval(() => {
      refreshLiveTelemetry();
    }, 1000);
    const intelTimer = setInterval(() => {
      api.intelligence(15).then(setIntelligence).catch(() => {});
    }, 15000);

    return () => {
      cancelled = true;
      clearInterval(timer);
      clearInterval(intelTimer);
    };
  }, [refreshLiveTelemetry, refreshAudits]);

  const handleActionResult = useCallback(
    (res: ExecutionResult) => {
      showToast(res.ok, res.message);
      refreshLiveTelemetry();
      refreshAudits();
    },
    [showToast, refreshLiveTelemetry, refreshAudits]
  );

  const handlePlanResults = useCallback(
    (results: ExecutionResult[]) => {
      if (results.length > 0) {
        const last = results[results.length - 1];
        showToast(last.ok, results.map((r) => r.message).join(" "));
      }
      refreshLiveTelemetry();
      refreshAudits();
    },
    [showToast, refreshLiveTelemetry, refreshAudits]
  );

  const handleGenerateReport = async () => {
    setBusyAction("report");
    try {
      const rpt = await api.generateReport();
      setLatestReport(rpt);
      setReports((prev) => [rpt, ...prev.filter((x) => x.id !== rpt.id)]);
      showToast(true, `Generated System Vitality Report: ${rpt.vitality_score}/100 (Grade ${rpt.grade}).`);
    } catch (err) {
      showToast(false, err instanceof Error ? err.message : "Failed to generate report.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleActivateProfile = async (profileId: string) => {
    setBusyAction(profileId);
    try {
      const res = await api.executeAction("activate_profile", { profile_id: profileId });
      if (res.requires_elevation && window.voiderDesktop?.runElevatedAction) {
        showToast(true, res.message);
        const elev = await window.voiderDesktop.runElevatedAction("flush_standby_list", {});
        if (elev.ok) {
          showToast(true, `${res.message} Elevated Standby purge also completed.`);
        }
      } else {
        handleActionResult(res);
      }
      refreshLiveTelemetry();
      refreshAudits();
    } finally {
      setBusyAction(null);
    }
  };

  const handleSaveSettings = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavingSettings(true);
    try {
      if (apiKeyInput.trim()) {
        const res = await api.setApiKey(apiKeyInput.trim());
        setGeminiConfigured(res.gemini_configured);
        setApiKeyInput("");
      }
      if (window.voiderDesktop?.setLoginPreference) {
        const updated = await window.voiderDesktop.setLoginPreference(openAtLogin);
        setOpenAtLogin(updated);
      }
      showToast(true, "Settings saved securely to local AppData.");
      setShowSettings(false);
    } catch (err) {
      showToast(false, err instanceof Error ? err.message : "Failed to save settings.");
    } finally {
      setSavingSettings(false);
    }
  };

  return (
    <div className="flex min-h-screen flex-col bg-[#000000] text-[#F4F4F5]">
      {/* Custom Frameless Obsidian Title Bar */}
      <header className="voider-drag sticky top-0 z-30 border-b border-[#272727] bg-[#000000]/95 backdrop-blur-md">
        <div className="flex items-center justify-between gap-4 px-4 py-2.5">
          <div className="flex items-center gap-3">
            <div className="flex h-7 w-7 items-center justify-center rounded-lg border border-[#313131] bg-[#181818]">
              <span className={`h-2.5 w-2.5 rounded-full ${backendReady ? "bg-[#56A8C9]" : "bg-[#EAB308] animate-pulse"}`} />
            </div>
            <span className="title-2 font-semibold tracking-tight text-[#F4F4F5]">Voider</span>
            {telemetry && (
              <span className="hidden sm:inline-flex font-mono caption-2 tabular-nums text-[#71717A]">
                CPU {telemetry.cpu.usage_percent.toFixed(0)}% · RAM {telemetry.memory.usage_percent.toFixed(0)}% · Free {telemetry.disks[0]?.free_gb.toFixed(0) ?? "--"} GB
              </span>
            )}
          </div>

          <div className="voider-no-drag flex items-center gap-2">
            <button
              type="button"
              onClick={() => setShowSettings(true)}
              title="Voider Settings (Gemini API Key & Startup)"
              className="rounded-lg border border-[#272727] bg-[#181818] p-1.5 text-[#A1A1AA] hover:bg-[#272727] hover:text-white"
            >
              <GearSix size={15} />
            </button>
            {window.voiderDesktop && (
              <>
                <button
                  type="button"
                  onClick={() => window.voiderDesktop?.openHud()}
                  title="Open Voice & Problem Copilot (Ctrl+Shift+Space)"
                  className="flex items-center gap-2 rounded-lg border border-[#56A8C9]/40 bg-[#181818] px-3 py-1.5 caption-2 text-[#F4F4F5] hover:bg-[#1F1F1F]"
                >
                  <Microphone size={14} className="text-[#56A8C9]" />
                  <span>Voice Copilot</span>
                </button>
                <button
                  type="button"
                  onClick={() => window.voiderDesktop?.minimize()}
                  aria-label="Minimize window"
                  className="rounded-lg border border-[#272727] bg-[#181818] p-1.5 text-[#A1A1AA] hover:bg-[#272727] hover:text-white"
                >
                  <Minus size={14} />
                </button>
                <button
                  type="button"
                  onClick={() => window.voiderDesktop?.toggleMaximize()}
                  aria-label="Maximize window"
                  className="rounded-lg border border-[#272727] bg-[#181818] p-1.5 text-[#A1A1AA] hover:bg-[#272727] hover:text-white"
                >
                  <CornersOut size={14} />
                </button>
                <button
                  type="button"
                  onClick={() => window.voiderDesktop?.closeToTray()}
                  aria-label="Hide to system tray"
                  className="rounded-lg border border-[#272727] bg-[#181818] p-1.5 text-[#A1A1AA] hover:bg-[#272727] hover:text-[#F87171]"
                >
                  <X size={14} />
                </button>
              </>
            )}
          </div>
        </div>
      </header>

      <div className="flex flex-1">
        {/* MangoDisk-Inspired Grouped Left Sidebar */}
        <aside className="hidden w-60 shrink-0 flex-col justify-between border-r border-[#272727] bg-[#0B0B0C] p-3 md:flex">
          <div className="space-y-4">
            {NAV_GROUPS.map((group) => (
              <div key={group.label}>
                <div className="px-2.5 pb-1.5 caption-2 font-medium uppercase tracking-wider text-[#71717A]">
                  {group.label}
                </div>
                <div className="space-y-0.5">
                  {group.items.map((item) => {
                    const active = tab === item.key;
                    return (
                      <button
                        key={item.key}
                        type="button"
                        onClick={() => setTab(item.key)}
                        className={`flex w-full items-center gap-2.5 rounded-xl px-3 py-2 caption-1 transition-colors duration-150 ${
                          active
                            ? "bg-[#56A8C9] text-[#000000] font-semibold"
                            : "text-[#A1A1AA] hover:bg-[#181818] hover:text-[#F4F4F5]"
                        }`}
                      >
                        {item.icon}
                        <span>{item.label}</span>
                      </button>
                    );
                  })}
                </div>
              </div>
            ))}
          </div>

          <div className="border-t border-[#272727] pt-3">
            <button
              type="button"
              onClick={() => setTab("history")}
              className={`flex w-full items-center justify-between rounded-xl px-3 py-2 caption-1 transition-colors ${
                tab === "history"
                  ? "bg-[#56A8C9] text-[#000000] font-semibold"
                  : "text-[#A1A1AA] hover:bg-[#181818] hover:text-[#F4F4F5]"
              }`}
            >
              <span className="flex items-center gap-2.5">
                <ClockCounterClockwise size={16} />
                <span>Operation History</span>
              </span>
              {rollbacks.length > 0 && (
                <span className="font-mono text-[11px] tabular-nums opacity-80">
                  {rollbacks.length}
                </span>
              )}
            </button>
          </div>
        </aside>

        {/* Main Content Area */}
        <main className="min-w-0 flex-1 px-4 py-5 sm:px-6">
          {/* Mobile/Compact Nav */}
          <div className="mb-4 flex gap-1.5 overflow-x-auto pb-1 md:hidden">
            {[
              ...NAV_GROUPS.flatMap((g) => g.items),
              { key: "history" as TabKey, label: "History", icon: <ClockCounterClockwise size={14} /> },
            ].map((item) => (
              <button
                key={item.key}
                type="button"
                onClick={() => setTab(item.key)}
                className={`flex shrink-0 items-center gap-1.5 rounded-lg border px-2.5 py-1.5 caption-2 ${
                  tab === item.key
                    ? "border-[#56A8C9] bg-[#56A8C9] text-[#000000] font-medium"
                    : "border-[#272727] bg-[#181818] text-[#A1A1AA]"
                }`}
              >
                {item.icon}
                <span>{item.label}</span>
              </button>
            ))}
          </div>

          {backendError && (
            <div className="mb-4 flex items-center justify-between gap-3 rounded-xl border border-[#EAB308]/40 bg-[#181818] px-4 py-3">
              <div className="flex items-center gap-2">
                <WarningCircle size={18} className="text-[#EAB308] shrink-0" />
                <span className="body-2 text-[#F4F4F5]">{backendError}</span>
              </div>
              <button
                type="button"
                onClick={() => {
                  refreshLiveTelemetry();
                  refreshAudits();
                }}
                className="button-xs rounded-lg border border-[#313131] bg-[#272727] text-[#F4F4F5] hover:bg-[#313131]"
              >
                Retry
              </button>
            </div>
          )}

          {toast && (
            <div className="mb-4 flex items-center justify-between gap-3 rounded-xl border border-[#313131] bg-[#181818] px-4 py-3">
              <div className="flex items-center gap-2">
                {toast.ok ? (
                  <CheckCircle size={18} className="text-[#4ADE80] shrink-0" />
                ) : (
                  <WarningCircle size={18} className="text-[#EAB308] shrink-0" />
                )}
                <span className="body-2 text-[#F4F4F5]">{toast.message}</span>
              </div>
              <button
                type="button"
                onClick={() => setToast(null)}
                className="text-[#71717A] hover:text-white"
              >
                <X size={14} />
              </button>
            </div>
          )}

          {tab === "overview" && (
            <OverviewView
              telemetry={telemetry}
              ring={ring}
              latestReport={latestReport}
              profiles={profiles}
              hardwareHealth={hardwareHealth}
              intelligence={intelligence}
              onGenerateReport={handleGenerateReport}
              onActivateProfile={handleActivateProfile}
              onActionExecuted={handlePlanResults}
              busyAction={busyAction}
            />
          )}

          {tab === "telemetry" && (
            <TelemetryView
              telemetry={telemetry}
              onActionResult={handleActionResult}
              onRefresh={() => {
                refreshLiveTelemetry();
                refreshAudits();
              }}
            />
          )}

          {tab === "benchmarks" && <BenchmarkView />}

          {tab === "optimizer" && (
            <OptimizerView
              telemetry={telemetry}
              caches={caches}
              rollbacks={rollbacks}
              whitelist={whitelist}
              onRefresh={refreshAudits}
              onActionResult={handleActionResult}
            />
          )}

          {tab === "large_duplicates" && (
            <LargeDuplicatesView onActionResult={handleActionResult} />
          )}

          {tab === "disk_analysis" && <DiskAnalysisView telemetry={telemetry} />}

          {tab === "privacy" && <PrivacyCleanupView onActionResult={handleActionResult} />}

          {tab === "startup_apps" && (
            <StartupAppsView
              settings={settings}
              onRefresh={refreshAudits}
              onActionResult={handleActionResult}
            />
          )}

          {tab === "system_opt" && (
            <SystemOptimizationView
              onApplied={(msg) => {
                showToast(true, msg);
                refreshAudits();
              }}
            />
          )}

          {tab === "diagnostics" && (
            <DiagnosticsView
              logs={logs}
              settings={settings}
              onRefresh={refreshAudits}
              onActionResult={handleActionResult}
            />
          )}

          {tab === "reports" && (
            <ReportsView
              reports={reports}
              latestReport={latestReport}
              onGenerate={handleGenerateReport}
              onSelectReport={setLatestReport}
              onActionResult={handleActionResult}
              busy={busyAction === "report"}
            />
          )}

          {tab === "history" && <OperationHistoryView onActionResult={handleActionResult} />}
        </main>
      </div>

      {/* Settings Modal (User Gemini API Key & Startup Preference) */}
      {showSettings && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
          <form
            onSubmit={handleSaveSettings}
            className="w-full max-w-md rounded-2xl border border-[#313131] bg-[#181818] p-5 shadow-2xl space-y-4"
          >
            <div className="flex items-center justify-between">
              <div>
                <span className="caption-1 text-[#56A8C9]">Local Configuration</span>
                <h2 className="title-1 text-[#F4F4F5]">Voider Settings</h2>
              </div>
              <button
                type="button"
                onClick={() => setShowSettings(false)}
                className="rounded-lg border border-[#272727] bg-[#1F1F1F] p-1.5 text-[#A1A1AA] hover:text-white"
              >
                <X size={16} />
              </button>
            </div>

            <div>
              <label className="caption-1 text-[#F4F4F5] block">
                Gemini API Key {geminiConfigured ? "(Configured)" : "(Optional for Voice AI)"}
              </label>
              <p className="caption-2 mt-0.5 text-[#71717A]">
                Stored locally in your user AppData folder — never bundled inside the installer.
              </p>
              <input
                type="password"
                value={apiKeyInput}
                onChange={(e) => setApiKeyInput(e.target.value)}
                placeholder={geminiConfigured ? "Enter new key to replace existing" : "AIza..."}
                className="mt-2 w-full rounded-lg border border-[#313131] bg-[#1F1F1F] px-3 py-2 body-2 text-[#F4F4F5] placeholder-[#71717A] focus:border-[#56A8C9] focus:outline-none"
              />
            </div>

            {window.voiderDesktop && (
              <label className="flex items-center justify-between rounded-xl border border-[#272727] bg-[#1F1F1F] p-3 cursor-pointer">
                <div>
                  <div className="title-3 text-[#F4F4F5]">Start Voider with Windows</div>
                  <div className="caption-2 text-[#71717A]">Launch silently to tray on login</div>
                </div>
                <input
                  type="checkbox"
                  checked={openAtLogin}
                  onChange={(e) => setOpenAtLogin(e.target.checked)}
                  className="h-4 w-4 accent-[#56A8C9]"
                />
              </label>
            )}

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setShowSettings(false)}
                className="button-sm rounded-lg border border-[#272727] bg-[#1F1F1F] text-[#A1A1AA] hover:text-white"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={savingSettings}
                className="button-sm rounded-lg bg-[#56A8C9] text-[#000000] hover:opacity-90 disabled:opacity-50"
              >
                {savingSettings ? "Saving..." : "Save Settings"}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
};

export default App;
