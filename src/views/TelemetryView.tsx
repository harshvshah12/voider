import React, { useState } from "react";
import { ShieldCheck, Leaf, Scissors, ShieldPlus } from "@phosphor-icons/react";
import type { ExecutionResult, TelemetrySnapshot } from "../types/voider";
import { api } from "../lib/api";

interface TelemetryViewProps {
  telemetry: TelemetrySnapshot | null;
  onActionResult: (res: ExecutionResult) => void;
  onRefresh: () => void;
}

export const TelemetryView: React.FC<TelemetryViewProps> = ({
  telemetry,
  onActionResult,
  onRefresh,
}) => {
  const [filter, setFilter] = useState("");
  const [busyProc, setBusyProc] = useState<string | null>(null);

  if (!telemetry) {
    return <div className="h-64 rounded-2xl border border-[#272727] bg-[#181818] animate-pulse" />;
  }

  const filtered = telemetry.top_processes.filter((p) =>
    p.name.toLowerCase().includes(filter.toLowerCase())
  );

  const handleTrimSingle = async (name: string) => {
    setBusyProc(name);
    try {
      const res = await api.executeAction("trim_working_sets", { targets: [name] });
      onActionResult(res);
      onRefresh();
    } finally {
      setBusyProc(null);
    }
  };

  const handleEcoQos = async (name: string) => {
    setBusyProc(name);
    try {
      const res = await api.executeAction("enable_eco_qos", { process_name: name, enable: true });
      onActionResult(res);
      onRefresh();
    } finally {
      setBusyProc(null);
    }
  };

  const handleWhitelistToggle = async (name: string, currentlyWhitelisted: boolean) => {
    if (currentlyWhitelisted) {
      await api.removeWhitelist(name);
    } else {
      await api.addWhitelist(name);
    }
    onRefresh();
  };

  const mem = telemetry.memory;
  const gpu = telemetry.gpus[0];

  return (
    <div className="space-y-6">
      {/* Memory Breakdown + CPU Per-Core Grid */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-2xl border border-[#272727] bg-[#181818] p-4">
          <span className="caption-1 text-[#56A8C9]">Memory architecture</span>
          <h2 className="title-1 mt-1 text-[#F4F4F5]">
            Physical, Standby, and Commit allocation
          </h2>

          <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3">
            {[
              ["Active private", `${mem.active_private_gb.toFixed(2)} GB`],
              ["Standby list", `${mem.standby_gb.toFixed(2)} GB`],
              ["Modified pages", `${mem.modified_gb.toFixed(2)} GB`],
              ["Kernel pool", `${mem.kernel_gb.toFixed(2)} GB`],
              ["Commit charge", `${mem.commit_used_gb.toFixed(1)} / ${mem.commit_limit_gb.toFixed(1)} GB`],
              ["Available RAM", `${mem.available_gb.toFixed(2)} GB`],
            ].map(([label, val]) => (
              <div key={label} className="rounded-lg border border-[#272727] bg-[#1F1F1F] p-3">
                <div className="caption-2 text-[#A1A1AA]">{label}</div>
                <div className="font-mono title-2 mt-1 tabular-nums text-[#F4F4F5]">{val}</div>
              </div>
            ))}
          </div>
        </div>

        <div className="rounded-2xl border border-[#272727] bg-[#181818] p-4">
          <div className="flex items-center justify-between">
            <div>
              <span className="caption-1 text-[#56A8C9]">Logical core map</span>
              <h2 className="title-1 mt-1 text-[#F4F4F5]">
                {telemetry.cpu.cores_physical} cores / {telemetry.cpu.cores_logical} threads
              </h2>
            </div>
            <span className="font-mono caption-2 tabular-nums text-[#A1A1AA]">
              {telemetry.cpu.context_switches_per_sec.toFixed(0)} ctx/s
            </span>
          </div>

          <div className="mt-4 grid grid-cols-4 gap-2 sm:grid-cols-6">
            {telemetry.cpu.per_core.map((val, idx) => (
              <div
                key={idx}
                className="rounded-lg border border-[#272727] bg-[#1F1F1F] p-2 text-center"
              >
                <div className="caption-2 text-[#71717A]">C{idx}</div>
                <div
                  className={`font-mono title-3 mt-0.5 tabular-nums ${
                    val > 80 ? "text-[#F87171]" : val > 50 ? "text-[#EAB308]" : "text-[#F4F4F5]"
                  }`}
                >
                  {val.toFixed(0)}%
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* GPU Per-Process VRAM Table (when NVIDIA GPU present) */}
      {gpu && (
        <div className="rounded-2xl border border-[#272727] bg-[#181818] p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <span className="caption-1 text-[#56A8C9]">GPU telemetry</span>
              <h2 className="title-1 mt-1 text-[#F4F4F5]">
                {gpu.name} · Driver {gpu.driver_version || "Detected"}
              </h2>
            </div>
            <div className="font-mono caption-2 tabular-nums text-[#A1A1AA]">
              Load {gpu.utilization_percent}% · Power {gpu.power_draw_w ?? "--"} W · Temp {gpu.temperature_c ?? "--"} C · Fan{" "}
              {gpu.fan_percent ?? "--"}%
            </div>
          </div>

          {gpu.processes.length > 0 ? (
            <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {gpu.processes.slice(0, 9).map((gp) => (
                <div
                  key={`${gp.pid}-${gp.name}`}
                  className="flex items-center justify-between rounded-lg border border-[#272727] bg-[#1F1F1F] p-3"
                >
                  <div>
                    <div className="title-3 text-[#F4F4F5]">{gp.name}</div>
                    <div className="font-mono caption-2 tabular-nums text-[#71717A]">
                      PID {gp.pid} · {gp.gpu_type}
                    </div>
                  </div>
                  <span className="font-mono title-3 tabular-nums text-[#56A8C9]">
                    {gp.vram_mb.toFixed(0)} MB
                  </span>
                </div>
              ))}
            </div>
          ) : (
            <p className="body-2 mt-2 text-[#A1A1AA]">
              No active GPU process allocations reported right now.
            </p>
          )}
        </div>
      )}

      {/* Grouped Process Tree Inspector */}
      <div className="rounded-2xl border border-[#272727] bg-[#181818] p-4">
        <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
          <div>
            <span className="caption-1 text-[#56A8C9]">Grouped process tree</span>
            <h2 className="title-1 mt-1 text-[#F4F4F5]">
              Top resource consumers collapsed by app
            </h2>
          </div>

          <input
            type="text"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            placeholder="Filter process name"
            className="body-2 rounded-lg border border-[#272727] bg-[#1F1F1F] px-3 py-2 text-[#F4F4F5] placeholder-[#71717A] focus:border-[#56A8C9] focus:outline-none"
          />
        </div>

        <div className="mt-4 overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="caption-1 text-[#71717A]">
                <th className="py-2 pr-3">Application</th>
                <th className="py-2 px-3">Role</th>
                <th className="py-2 px-3">Procs</th>
                <th className="py-2 px-3">CPU</th>
                <th className="py-2 px-3">RAM</th>
                <th className="py-2 px-3">Disk I/O</th>
                <th className="py-2 px-3">VRAM</th>
                <th className="py-2 pl-3 text-right">Controls</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((proc) => (
                <tr
                  key={proc.name}
                  title={proc.exe_path || proc.name}
                  className="rounded-lg transition-colors duration-200 hover:bg-[#1F1F1F]"
                >
                  <td className="py-2.5 pr-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="title-3 text-[#F4F4F5]">{proc.name}</span>
                      {proc.is_foreground && (
                        <span className="inline-flex items-center rounded border border-[#4ADE80]/40 bg-[#4ADE80]/10 px-2 py-0.5 caption-2 text-[#4ADE80]">
                          Foreground
                        </span>
                      )}
                      {proc.is_protected && (
                        <span className="inline-flex items-center gap-1 rounded border border-[#313131] bg-[#272727] px-2 py-0.5 caption-2 text-[#A1A1AA]">
                          <ShieldCheck size={12} /> OS locked
                        </span>
                      )}
                      {!proc.is_protected && proc.is_whitelisted && (
                        <span className="inline-flex items-center gap-1 rounded border border-[#56A8C9]/40 bg-[#1F1F1F] px-2 py-0.5 caption-2 text-[#56A8C9]">
                          Whitelisted
                        </span>
                      )}
                    </div>
                  </td>
                  <td className="py-2.5 px-3 caption-2 text-[#A1A1AA]">
                    {proc.role === "system_critical"
                      ? "System"
                      : proc.role === "active"
                        ? "Active"
                        : "Background"}
                  </td>
                  <td className="py-2.5 px-3 font-mono caption-2 tabular-nums text-[#A1A1AA]">
                    {proc.process_count}
                  </td>
                  <td className="py-2.5 px-3 font-mono body-2 tabular-nums text-[#F4F4F5]">
                    {proc.cpu_percent.toFixed(1)}%
                  </td>
                  <td className="py-2.5 px-3 font-mono body-2 tabular-nums text-[#F4F4F5]">
                    {proc.ram_mb.toFixed(0)} MB
                  </td>
                  <td className="py-2.5 px-3 font-mono caption-2 tabular-nums text-[#A1A1AA]">
                    {((proc.disk_read_kbps || 0) + (proc.disk_write_kbps || 0)).toFixed(0)} KB/s
                  </td>
                  <td className="py-2.5 px-3 font-mono body-2 tabular-nums text-[#56A8C9]">
                    {proc.vram_mb > 0 ? `${proc.vram_mb.toFixed(0)} MB` : "0 MB"}
                  </td>
                  <td className="py-2.5 pl-3 text-right">
                    <div className="inline-flex items-center gap-2">
                      <button
                        type="button"
                        disabled={proc.is_protected || busyProc === proc.name}
                        onClick={() => handleTrimSingle(proc.name)}
                        title="Trim process working set"
                        className="rounded-lg border border-[#272727] bg-[#1F1F1F] p-2 text-[#A1A1AA] transition-colors duration-300 hover:bg-[#272727] hover:text-white disabled:opacity-35"
                      >
                        <Scissors size={14} />
                      </button>
                      <button
                        type="button"
                        disabled={proc.is_protected || busyProc === proc.name}
                        onClick={() => handleEcoQos(proc.name)}
                        title="Apply Windows Efficiency Mode (EcoQoS)"
                        className="rounded-lg border border-[#272727] bg-[#1F1F1F] p-2 text-[#A1A1AA] transition-colors duration-300 hover:bg-[#272727] hover:text-[#4ADE80] disabled:opacity-35"
                      >
                        <Leaf size={14} />
                      </button>
                      <button
                        type="button"
                        disabled={proc.is_protected}
                        onClick={() => handleWhitelistToggle(proc.name, proc.is_whitelisted)}
                        title={proc.is_whitelisted ? "Remove from auto trim whitelist" : "Protect in whitelist"}
                        className={`rounded-lg border p-2 transition-colors duration-300 disabled:opacity-35 ${
                          proc.is_whitelisted
                            ? "border-[#56A8C9]/50 bg-[#272727] text-[#56A8C9]"
                            : "border-[#272727] bg-[#1F1F1F] text-[#A1A1AA] hover:bg-[#272727] hover:text-white"
                        }`}
                      >
                        <ShieldPlus size={14} />
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
