import React, { useEffect, useMemo, useState } from "react";
import { MagnifyingGlass, Package, Power, Trash } from "@phosphor-icons/react";
import { api } from "../lib/api";
import type { ExecutionResult, InstalledAppItem, SettingsAuditResponse } from "../types/voider";

interface StartupAppsViewProps {
  settings: SettingsAuditResponse | null;
  onRefresh: () => void;
  onActionResult: (res: ExecutionResult) => void;
}

export const StartupAppsView: React.FC<StartupAppsViewProps> = ({
  settings,
  onRefresh,
  onActionResult,
}) => {
  const [tab, setTab] = useState<"startup" | "apps">("startup");
  const [apps, setApps] = useState<InstalledAppItem[]>([]);
  const [loadingApps, setLoadingApps] = useState(false);
  const [search, setSearch] = useState("");
  const [busyId, setBusyId] = useState<string | null>(null);

  const loadApps = async () => {
    setLoadingApps(true);
    try {
      const list = await api.installedApps();
      setApps(list);
    } finally {
      setLoadingApps(false);
    }
  };

  useEffect(() => {
    if (tab === "apps" && apps.length === 0) {
      loadApps();
    }
  }, [tab, apps.length]);

  const filteredApps = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return apps;
    return apps.filter(
      (a) => a.name.toLowerCase().includes(q) || a.publisher.toLowerCase().includes(q)
    );
  }, [apps, search]);

  const handleToggleStartup = async (name: string, location: string, enable: boolean) => {
    setBusyId(name);
    try {
      const res = await api.toggleStartup(name, location, enable);
      if (res.requires_elevation && window.voiderDesktop?.runElevatedAction) {
        const elev = await window.voiderDesktop.runElevatedAction("toggle_startup_item", {
          name,
          location,
          enable,
        });
        onActionResult({
          ok: elev.ok,
          status: elev.ok ? "applied" : "failed",
          action_id: "toggle_startup_item",
          message: elev.ok
            ? `${enable ? "Enabled" : "Disabled"} '${name}' (${location}) via UAC.`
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
      onRefresh();
    } finally {
      setBusyId(null);
    }
  };

  const handleUninstall = async (app: InstalledAppItem) => {
    setBusyId(app.id);
    try {
      const res = await api.uninstallApp(app.id);
      onActionResult(res);
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#272727] bg-[#181818] p-4">
        <div>
          <span className="caption-1 text-[#56A8C9]">System Tools</span>
          <h1 className="title-1 mt-0.5 text-[#F4F4F5]">Startup Items & App Uninstaller</h1>
        </div>
        <div className="flex rounded-lg border border-[#272727] bg-[#1F1F1F] p-0.5">
          <button
            type="button"
            onClick={() => setTab("startup")}
            className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 caption-2 ${
              tab === "startup" ? "bg-[#272727] text-white" : "text-[#A1A1AA]"
            }`}
          >
            <Power size={14} />
            <span>Startup Items ({settings?.startup_items.length ?? 0})</span>
          </button>
          <button
            type="button"
            onClick={() => setTab("apps")}
            className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 caption-2 ${
              tab === "apps" ? "bg-[#272727] text-white" : "text-[#A1A1AA]"
            }`}
          >
            <Package size={14} />
            <span>App Uninstaller</span>
          </button>
        </div>
      </div>

      {tab === "startup" && (
        <div className="space-y-2">
          {settings?.startup_items.map((item) => (
            <div
              key={`${item.location}-${item.name}`}
              className="flex items-center justify-between gap-4 rounded-xl border border-[#272727] bg-[#181818] p-3.5"
            >
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="title-3 text-[#F4F4F5]">{item.name}</span>
                  <span className="rounded border border-[#313131] bg-[#272727] px-2 py-0.5 font-mono caption-2 text-[#A1A1AA]">
                    {item.location}
                  </span>
                  <span
                    className={`rounded px-2 py-0.5 caption-2 ${
                      item.impact_estimate === "high"
                        ? "bg-[#F87171]/15 text-[#F87171]"
                        : item.impact_estimate === "medium"
                          ? "bg-[#EAB308]/15 text-[#EAB308]"
                          : "bg-[#272727] text-[#A1A1AA]"
                    }`}
                  >
                    {item.impact_estimate} impact{item.boot_delay_ms_est ? ` · ~${(item.boot_delay_ms_est / 1000).toFixed(1)}s` : ""}
                  </span>
                  {item.requires_admin && (
                    <span className="rounded border border-[#EAB308]/40 bg-[#EAB308]/10 px-2 py-0.5 caption-2 text-[#EAB308]">
                      Admin
                    </span>
                  )}
                </div>
                <p className="mt-1 truncate font-mono caption-2 text-[#71717A]">{item.command}</p>
              </div>
              <button
                type="button"
                disabled={busyId === item.name}
                onClick={() => handleToggleStartup(item.name, item.location, !item.enabled)}
                className={`relative h-6 w-11 shrink-0 rounded-full border transition-colors ${
                  item.enabled ? "border-[#56A8C9] bg-[#56A8C9]" : "border-[#313131] bg-[#272727]"
                }`}
              >
                <span
                  className={`block h-4 w-4 rounded-full bg-[#000000] transition-transform ${
                    item.enabled ? "translate-x-5" : "translate-x-1"
                  }`}
                />
              </button>
            </div>
          ))}
        </div>
      )}

      {tab === "apps" && (
        <div className="space-y-3">
          <div className="flex items-center gap-2 rounded-xl border border-[#272727] bg-[#181818] px-3 py-2">
            <MagnifyingGlass size={16} className="text-[#71717A]" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search installed applications..."
              className="body-2 w-full bg-transparent text-[#F4F4F5] placeholder-[#71717A] focus:outline-none"
            />
          </div>

          {loadingApps ? (
            <div className="rounded-xl border border-[#272727] bg-[#181818] p-6 caption-2 text-[#A1A1AA]">
              Loading installed Windows applications...
            </div>
          ) : (
            <div className="max-h-[480px] space-y-2 overflow-y-auto pr-1">
              {filteredApps.map((app) => (
                <div
                  key={app.id}
                  className="flex items-center justify-between gap-4 rounded-xl border border-[#272727] bg-[#181818] p-3.5"
                >
                  <div className="min-w-0">
                    <div className="truncate title-3 text-[#F4F4F5]">{app.name}</div>
                    <div className="caption-2 text-[#A1A1AA]">
                      {app.publisher || "Unknown publisher"} {app.version ? `· v${app.version}` : ""}
                    </div>
                  </div>
                  <div className="flex items-center gap-3 shrink-0">
                    {app.size_mb > 0 && (
                      <span className="font-mono caption-2 tabular-nums text-[#71717A]">
                        {app.size_mb >= 1024 ? `${(app.size_mb / 1024).toFixed(1)} GB` : `${app.size_mb.toFixed(0)} MB`}
                      </span>
                    )}
                    <button
                      type="button"
                      disabled={busyId === app.id}
                      onClick={() => handleUninstall(app)}
                      className="button-xs flex items-center gap-1.5 rounded-lg border border-[#F87171]/40 bg-[#1F1F1F] text-[#F87171] hover:bg-[#F87171]/15"
                    >
                      <Trash size={13} />
                      <span>Uninstall</span>
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
};
