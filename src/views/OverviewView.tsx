import React, { useState } from "react";
import { BatteryCharging, Cpu, HardDrive, Lightning, Memory, Pulse, GraphicsCard, Thermometer } from "@phosphor-icons/react";
import type {
  ExecutionResult,
  FlightRecorderPoint,
  HardwareHealthSnapshot,
  ModeProfile,
  PerformanceIntelligenceResponse,
  SystemReport,
  TelemetrySnapshot,
} from "../types/voider";
import { Sparkline } from "../components/Sparkline";
import { CommandBar } from "../components/CommandBar";

interface OverviewViewProps {
  telemetry: TelemetrySnapshot | null;
  ring: FlightRecorderPoint[];
  latestReport: SystemReport | null;
  profiles: ModeProfile[];
  hardwareHealth: HardwareHealthSnapshot | null;
  intelligence: PerformanceIntelligenceResponse | null;
  onGenerateReport: () => Promise<void>;
  onActivateProfile: (profileId: string) => Promise<void>;
  onActionExecuted: (results: ExecutionResult[]) => void;
  busyAction: string | null;
}

export const OverviewView: React.FC<OverviewViewProps> = ({
  telemetry,
  ring,
  latestReport,
  profiles,
  hardwareHealth,
  intelligence,
  onGenerateReport,
  onActivateProfile,
  onActionExecuted,
  busyAction,
}) => {
  const [scrubIdx, setScrubIdx] = useState<number | null>(null);

  if (!telemetry) {
    return (
      <div className="space-y-4">
        <div className="h-24 rounded-2xl border border-[#272727] bg-[#181818] animate-pulse" />
        <div className="grid grid-cols-1 gap-4 md:grid-cols-4">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="h-32 rounded-2xl border border-[#272727] bg-[#181818] animate-pulse" />
          ))}
        </div>
      </div>
    );
  }

  const gpu = telemetry.gpus[0];
  const primaryDisk = telemetry.disks[0];
  const inspectedPt =
    scrubIdx !== null && scrubIdx >= 0 && scrubIdx < ring.length
      ? ring[scrubIdx]
      : ring[ring.length - 1] || null;

  return (
    <div className="space-y-6">
      {/* Hero Header */}
      <div className="flex flex-col justify-between gap-4 rounded-2xl border border-[#272727] bg-[#181818] p-6 md:flex-row md:items-center">
        <div>
          <span className="caption-1 text-[#56A8C9]">System vitality cockpit</span>
          <h1 className="heading-2 hero-text-gradient mt-1">
            {telemetry.hostname} is running at{" "}
            <span className="tabular-nums">
              {latestReport ? `${latestReport.vitality_score}/100` : `${telemetry.memory.usage_percent}% RAM`}
            </span>
          </h1>
          <p className="body-2 mt-1 text-[#A1A1AA]">
            {telemetry.os_version} · Uptime <span className="tabular-nums">{telemetry.uptime_hours} h</span> ·{" "}
            {telemetry.is_admin ? "Administrator token" : "Standard user token"}
          </p>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <button
            type="button"
            disabled={busyAction === "report"}
            onClick={onGenerateReport}
            className="button-sm flex items-center gap-2 rounded-lg border border-[#56A8C9]/40 bg-[#56A8C9] text-[#000000] transition-all duration-300 hover:opacity-90 active:scale-[0.98] disabled:opacity-50"
          >
            <Pulse size={16} weight="bold" />
            <span>{busyAction === "report" ? "Scanning system..." : "Run health audit"}</span>
          </button>
        </div>
      </div>

      {/* Hybrid Voice + Text Command Bar */}
      <CommandBar onActionExecuted={onActionExecuted} />

      {/* 4 Hardware Telemetry Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-2xl border border-[#272727] bg-[#181818] p-4">
          <div className="flex items-center justify-between">
            <span className="caption-1 text-[#A1A1AA]">Processor</span>
            <Cpu size={18} className="text-[#56A8C9]" />
          </div>
          <div className="heading-2 mt-2 font-mono tabular-nums text-[#F4F4F5]">
            {telemetry.cpu.usage_percent.toFixed(1)}%
          </div>
          <p className="caption-2 mt-1 truncate text-[#A1A1AA]">{telemetry.cpu.name}</p>
          <p className="font-mono caption-2 mt-2 tabular-nums text-[#71717A]">
            {telemetry.cpu.freq_current_mhz.toFixed(0)} MHz · {telemetry.cpu.cores_logical} threads
          </p>
        </div>

        <div className="rounded-2xl border border-[#272727] bg-[#181818] p-4">
          <div className="flex items-center justify-between">
            <span className="caption-1 text-[#A1A1AA]">Memory and commit</span>
            <Memory size={18} className="text-[#56A8C9]" />
          </div>
          <div className="heading-2 mt-2 font-mono tabular-nums text-[#F4F4F5]">
            {telemetry.memory.used_gb.toFixed(1)} / {telemetry.memory.total_gb.toFixed(0)} GB
          </div>
          <p className="caption-2 mt-1 tabular-nums text-[#A1A1AA]">
            Standby <span className="font-mono text-[#F4F4F5]">{telemetry.memory.standby_gb.toFixed(1)} GB</span>
          </p>
          <p className="font-mono caption-2 mt-2 tabular-nums text-[#71717A]">
            Commit {telemetry.memory.commit_percent.toFixed(1)}% ({telemetry.memory.commit_used_gb.toFixed(1)} GB)
          </p>
        </div>

        <div className="rounded-2xl border border-[#272727] bg-[#181818] p-4">
          <div className="flex items-center justify-between">
            <span className="caption-1 text-[#A1A1AA]">Graphics and VRAM</span>
            <GraphicsCard size={18} className="text-[#56A8C9]" />
          </div>
          <div className="heading-2 mt-2 font-mono tabular-nums text-[#F4F4F5]">
            {gpu ? `${gpu.utilization_percent.toFixed(0)}%` : "N/A"}
          </div>
          <p className="caption-2 mt-1 truncate text-[#A1A1AA]">
            {gpu ? gpu.name : "No NVIDIA GPU telemetry"}
          </p>
          <p className="font-mono caption-2 mt-2 tabular-nums text-[#71717A]">
            {gpu
              ? `${(gpu.vram_used_mb / 1024).toFixed(1)} / ${(gpu.vram_total_mb / 1024).toFixed(1)} GB · ${gpu.temperature_c ?? "--"} C`
              : "Integrated adapter active"}
          </p>
        </div>

        <div className="rounded-2xl border border-[#272727] bg-[#181818] p-4">
          <div className="flex items-center justify-between">
            <span className="caption-1 text-[#A1A1AA]">Storage and I/O</span>
            <HardDrive size={18} className="text-[#56A8C9]" />
          </div>
          <div className="heading-2 mt-2 font-mono tabular-nums text-[#F4F4F5]">
            {primaryDisk ? `${primaryDisk.free_gb.toFixed(0)} GB free` : "N/A"}
          </div>
          <p className="caption-2 mt-1 tabular-nums text-[#A1A1AA]">
            Read {telemetry.disk_read_mbps.toFixed(1)} MB/s · Write {telemetry.disk_write_mbps.toFixed(1)} MB/s
          </p>
          <p className="font-mono caption-2 mt-2 tabular-nums text-[#71717A]">
            Net {telemetry.network.download_kbps.toFixed(0)} KB/s down · {telemetry.network.upload_kbps.toFixed(0)} KB/s up
          </p>
        </div>
      </div>

      {/* Flight Recorder + Mode Profiles */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <div className="rounded-2xl border border-[#272727] bg-[#181818] p-4 lg:col-span-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <span className="caption-1 text-[#56A8C9]">Flight recorder</span>
              <h2 className="title-2 mt-0.5 text-[#F4F4F5]">
                Rolling 1 Hz timeline ({ring.length} seconds buffered)
              </h2>
            </div>
            {inspectedPt && (
              <div className="font-mono caption-2 tabular-nums text-[#A1A1AA]">
                CPU {inspectedPt.cpu_percent.toFixed(1)}% ({inspectedPt.top_cpu_process}) · RAM{" "}
                {inspectedPt.ram_percent.toFixed(1)}% ({inspectedPt.top_ram_process})
              </div>
            )}
          </div>

          <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="rounded-lg border border-[#272727] bg-[#1F1F1F] p-3">
              <div className="flex items-center justify-between caption-2 text-[#A1A1AA]">
                <span>CPU utilization</span>
                <span className="font-mono tabular-nums text-[#F4F4F5]">
                  {(inspectedPt?.cpu_percent ?? telemetry.cpu.usage_percent).toFixed(1)}%
                </span>
              </div>
              <div className="mt-2">
                <Sparkline
                  values={ring.map((r) => r.cpu_percent)}
                  stroke="#56A8C9"
                  activeIndex={scrubIdx}
                  onSelectIndex={setScrubIdx}
                />
              </div>
            </div>

            <div className="rounded-lg border border-[#272727] bg-[#1F1F1F] p-3">
              <div className="flex items-center justify-between caption-2 text-[#A1A1AA]">
                <span>Memory commit</span>
                <span className="font-mono tabular-nums text-[#F4F4F5]">
                  {(inspectedPt?.commit_percent ?? telemetry.memory.commit_percent).toFixed(1)}%
                </span>
              </div>
              <div className="mt-2">
                <Sparkline
                  values={ring.map((r) => r.commit_percent)}
                  stroke="#4ADE80"
                  activeIndex={scrubIdx}
                  onSelectIndex={setScrubIdx}
                />
              </div>
            </div>
          </div>

          <p className="caption-2 mt-3 text-[#71717A]">
            Click or drag across either timeline to inspect which process spiked CPU or memory at that second.
          </p>
        </div>

        {/* Mode Profiles */}
        <div className="rounded-2xl border border-[#272727] bg-[#181818] p-4">
          <div className="flex items-center justify-between">
            <div>
              <span className="caption-1 text-[#56A8C9]">Contextual presets</span>
              <h2 className="title-2 mt-0.5 text-[#F4F4F5]">Mode profiles</h2>
            </div>
            <Lightning size={18} className="text-[#56A8C9]" />
          </div>

          <div className="mt-3 space-y-2">
            {profiles.map((p) => (
              <div
                key={p.id}
                className="flex flex-col justify-between gap-2 rounded-lg border border-[#272727] bg-[#1F1F1F] p-3"
              >
                <div>
                  <div className="title-3 text-[#F4F4F5]">{p.name}</div>
                  <p className="caption-2 mt-1 text-[#A1A1AA]">{p.description}</p>
                </div>
                <button
                  type="button"
                  disabled={busyAction === p.id}
                  onClick={() => onActivateProfile(p.id)}
                  className="button-xs w-fit rounded-lg border border-[#313131] bg-[#272727] text-[#F4F4F5] transition-colors duration-300 hover:border-[#56A8C9]/50 hover:bg-[#313131] active:scale-[0.98] disabled:opacity-50"
                >
                  {busyAction === p.id ? "Applying..." : "Activate mode"}
                </button>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Intelligent Performance Engine + Hardware Health Strip */}
      {(intelligence || hardwareHealth) && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          {intelligence && (
            <div className="rounded-2xl border border-[#272727] bg-[#181818] p-4 lg:col-span-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className="caption-1 text-[#56A8C9]">Performance intelligence engine</span>
                  <h2 className="title-2 mt-0.5 text-[#F4F4F5]">{intelligence.summary}</h2>
                </div>
                <span className="rounded border border-[#313131] bg-[#1F1F1F] px-2.5 py-1 caption-2 text-[#A1A1AA]">
                  {intelligence.workload_classification}
                </span>
              </div>
              <div className="mt-3 space-y-2">
                {intelligence.insights.slice(0, 3).map((ins) => (
                  <div
                    key={ins.id}
                    className={`rounded-xl border p-3 ${
                      ins.severity === "critical"
                        ? "border-[#F87171]/40 bg-[#1F1F1F]"
                        : ins.severity === "warning"
                          ? "border-[#EAB308]/40 bg-[#1F1F1F]"
                          : "border-[#272727] bg-[#1F1F1F]"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="title-3 text-[#F4F4F5]">{ins.title}</span>
                      <span className="caption-2 text-[#71717A]">{ins.confidence} confidence</span>
                    </div>
                    <p className="caption-2 mt-1 text-[#A1A1AA]">{ins.observation}</p>
                    <p className="caption-2 mt-1 text-[#71717A]">{ins.root_cause}</p>
                  </div>
                ))}
              </div>
            </div>
          )}

          {hardwareHealth && (
            <div className="rounded-2xl border border-[#272727] bg-[#181818] p-4 space-y-3">
              <div>
                <span className="caption-1 text-[#56A8C9]">Hardware health & thermals</span>
                <h2 className="title-2 mt-0.5 text-[#F4F4F5]">Sensors & wear</h2>
              </div>
              <div className="rounded-xl border border-[#272727] bg-[#1F1F1F] p-3">
                <div className="flex items-center justify-between">
                  <span className="caption-2 text-[#A1A1AA] flex items-center gap-1.5">
                    <Thermometer size={14} className="text-[#56A8C9]" />
                    <span>CPU Package</span>
                  </span>
                  <span className="font-mono caption-1 tabular-nums text-[#F4F4F5]">
                    {hardwareHealth.cpu_thermal.value_c !== null
                      ? `${hardwareHealth.cpu_thermal.value_c.toFixed(1)}°C`
                      : "Unavailable"}
                  </span>
                </div>
                <p className="caption-2 mt-1 text-[#71717A]">{hardwareHealth.cpu_thermal.note}</p>
              </div>

              <div className="rounded-xl border border-[#272727] bg-[#1F1F1F] p-3">
                <div className="flex items-center justify-between">
                  <span className="caption-2 text-[#A1A1AA] flex items-center gap-1.5">
                    <BatteryCharging size={14} className="text-[#4ADE80]" />
                    <span>Battery</span>
                  </span>
                  <span className="font-mono caption-1 tabular-nums text-[#F4F4F5]">
                    {hardwareHealth.battery.present
                      ? `${hardwareHealth.battery.charge_percent ?? "--"}%${hardwareHealth.battery.wear_percent != null ? ` · ${hardwareHealth.battery.wear_percent}% wear` : ""}`
                      : "AC / Desktop"}
                  </span>
                </div>
                <p className="caption-2 mt-1 text-[#71717A]">{hardwareHealth.battery.status}</p>
              </div>

              {hardwareHealth.storage_drives.slice(0, 2).map((drv, i) => (
                <div key={i} className="rounded-xl border border-[#272727] bg-[#1F1F1F] p-3">
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate caption-2 text-[#F4F4F5]">{drv.friendly_name}</span>
                    <span className="font-mono caption-2 tabular-nums text-[#56A8C9] shrink-0">
                      {drv.health_status}
                      {drv.temperature_c != null ? ` · ${drv.temperature_c}°C` : ""}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Latest Report Bottlenecks Strip */}
      {latestReport && (
        <div className="rounded-2xl border border-[#272727] bg-[#181818] p-4">
          <div className="flex items-center justify-between">
            <div>
              <span className="caption-1 text-[#56A8C9]">Latest audit insight</span>
              <h2 className="title-2 mt-0.5 text-[#F4F4F5]">{latestReport.headline}</h2>
            </div>
            <span className="font-mono title-1 tabular-nums text-[#F4F4F5]">
              Grade {latestReport.grade}
            </span>
          </div>
          <div className="mt-3 grid grid-cols-1 gap-2 md:grid-cols-3">
            {latestReport.top_bottlenecks.slice(0, 3).map((b, idx) => (
              <div key={idx} className="rounded-lg border border-[#272727] bg-[#1F1F1F] p-3 body-2 text-[#A1A1AA]">
                {b}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};
