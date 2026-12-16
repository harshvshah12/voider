import React, { useEffect, useState } from "react";
import { ArrowRight, Gauge, Play } from "@phosphor-icons/react";
import { api } from "../lib/api";
import type { BenchmarkRun } from "../types/voider";

export const BenchmarkView: React.FC = () => {
  const [runs, setRuns] = useState<BenchmarkRun[]>([]);
  const [label, setLabel] = useState("After Optimization");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    try {
      setRuns(await api.benchmarkHistory(20));
    } catch {
      // ignore initial error
    }
  };

  useEffect(() => {
    load();
  }, []);

  const handleRun = async (customLabel?: string) => {
    setBusy(true);
    setError(null);
    try {
      const run = await api.runBenchmark(customLabel || label || "Snapshot");
      setRuns((prev) => [run, ...prev.filter((r) => r.id !== run.id)]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Benchmark failed.");
    } finally {
      setBusy(false);
    }
  };

  const latest = runs[0] || null;
  const baseline = runs.length >= 2 ? runs[runs.length - 1] : null;

  const deltaBadge = (cur: number, base: number, higherBetter = true, unit = "") => {
    const diff = cur - base;
    if (Math.abs(diff) < 0.05) return <span className="text-[#71717A]">0{unit}</span>;
    const improved = higherBetter ? diff > 0 : diff < 0;
    const pct = base > 0 ? ((diff / base) * 100).toFixed(1) : "0.0";
    return (
      <span className={improved ? "text-[#4ADE80]" : "text-[#F87171]"}>
        {diff > 0 ? "+" : ""}
        {diff.toFixed(1)}
        {unit} ({diff > 0 ? "+" : ""}
        {pct}%)
      </span>
    );
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#272727] bg-[#181818] p-4">
        <div>
          <span className="caption-1 text-[#56A8C9]">Before / After Proof Engine</span>
          <h1 className="title-1 mt-0.5 text-[#F4F4F5]">Performance Benchmarks</h1>
          <p className="body-2 mt-1 text-[#A1A1AA]">
            Runs repeatable CPU, memory bandwidth/latency, sequential disk R/W, and scheduling jitter tests to measure real optimization gains.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <input
            type="text"
            value={label}
            onChange={(e) => setLabel(e.target.value)}
            placeholder="Run label (e.g. Baseline)"
            className="body-2 rounded-lg border border-[#313131] bg-[#1F1F1F] px-3 py-1.5 text-[#F4F4F5] focus:border-[#56A8C9] focus:outline-none"
          />
          <button
            type="button"
            disabled={busy}
            onClick={() => handleRun("Baseline")}
            className="button-sm rounded-lg border border-[#313131] bg-[#1F1F1F] text-[#F4F4F5] hover:bg-[#272727] disabled:opacity-50"
          >
            Run Baseline
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => handleRun()}
            className="button-sm flex items-center gap-1.5 rounded-lg bg-[#56A8C9] text-[#000000] hover:opacity-90 disabled:opacity-50"
          >
            <Play size={14} weight="fill" />
            <span>{busy ? "Benchmarking..." : "Run Benchmark"}</span>
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-[#F87171]/40 bg-[#181818] p-3 caption-2 text-[#F87171]">
          {error}
        </div>
      )}

      {latest && baseline && (
        <div className="rounded-2xl border border-[#313131] bg-[#181818] p-4">
          <div className="flex items-center justify-between gap-2">
            <div className="caption-1 text-[#56A8C9]">
              Side-by-Side Comparison: {baseline.label} <ArrowRight size={12} className="inline mx-1" /> {latest.label}
            </div>
            <div className="font-mono caption-2 text-[#A1A1AA]">
              Power Plan: {baseline.power_plan} → {latest.power_plan}
            </div>
          </div>

          <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
            <div className="rounded-xl border border-[#272727] bg-[#1F1F1F] p-3">
              <div className="caption-2 text-[#A1A1AA]">Composite Score</div>
              <div className="mt-1 font-mono title-2 tabular-nums text-[#F4F4F5]">
                {latest.composite_score}/100
              </div>
              <div className="mt-1 font-mono caption-2 tabular-nums">
                {deltaBadge(latest.composite_score, baseline.composite_score, true)}
              </div>
            </div>
            <div className="rounded-xl border border-[#272727] bg-[#1F1F1F] p-3">
              <div className="caption-2 text-[#A1A1AA]">CPU Compute</div>
              <div className="mt-1 font-mono title-2 tabular-nums text-[#F4F4F5]">
                {latest.cpu_ops_per_sec.toFixed(0)} k/s
              </div>
              <div className="mt-1 font-mono caption-2 tabular-nums">
                {deltaBadge(latest.cpu_ops_per_sec, baseline.cpu_ops_per_sec, true, " k/s")}
              </div>
            </div>
            <div className="rounded-xl border border-[#272727] bg-[#1F1F1F] p-3">
              <div className="caption-2 text-[#A1A1AA]">Memory Bandwidth</div>
              <div className="mt-1 font-mono title-2 tabular-nums text-[#F4F4F5]">
                {latest.memory_bandwidth_mbps.toFixed(0)} MB/s
              </div>
              <div className="mt-1 font-mono caption-2 tabular-nums">
                {deltaBadge(latest.memory_bandwidth_mbps, baseline.memory_bandwidth_mbps, true, " MB/s")}
              </div>
            </div>
            <div className="rounded-xl border border-[#272727] bg-[#1F1F1F] p-3">
              <div className="caption-2 text-[#A1A1AA]">Disk Read / Write</div>
              <div className="mt-1 font-mono title-2 tabular-nums text-[#F4F4F5]">
                {latest.disk_read_mbps.toFixed(0)} / {latest.disk_write_mbps.toFixed(0)}
              </div>
              <div className="mt-1 font-mono caption-2 tabular-nums">
                {deltaBadge(latest.disk_read_mbps, baseline.disk_read_mbps, true, " MB/s")}
              </div>
            </div>
            <div className="rounded-xl border border-[#272727] bg-[#1F1F1F] p-3">
              <div className="caption-2 text-[#A1A1AA]">Scheduling Jitter</div>
              <div className="mt-1 font-mono title-2 tabular-nums text-[#F4F4F5]">
                {latest.ui_responsiveness_ms.toFixed(2)} ms
              </div>
              <div className="mt-1 font-mono caption-2 tabular-nums">
                {deltaBadge(latest.ui_responsiveness_ms, baseline.ui_responsiveness_ms, false, " ms")}
              </div>
            </div>
          </div>
        </div>
      )}

      <div className="rounded-2xl border border-[#272727] bg-[#181818] p-4">
        <div className="flex items-center justify-between">
          <span className="caption-1 text-[#56A8C9]">Recorded Benchmark Runs</span>
          <Gauge size={16} className="text-[#56A8C9]" />
        </div>
        {runs.length === 0 ? (
          <p className="body-2 mt-3 text-[#A1A1AA]">
            No benchmarks recorded yet. Run a Baseline before applying optimizations, then run another snapshot afterward to verify measurable gains.
          </p>
        ) : (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="caption-2 text-[#71717A]">
                  <th className="py-2 pr-3">Label</th>
                  <th className="py-2 px-3">Score</th>
                  <th className="py-2 px-3">CPU k-ops/s</th>
                  <th className="py-2 px-3">RAM MB/s</th>
                  <th className="py-2 px-3">Disk R/W MB/s</th>
                  <th className="py-2 px-3">Jitter</th>
                  <th className="py-2 pl-3 text-right">Power Plan</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((r) => (
                  <tr key={r.id} className="border-t border-[#272727]/60">
                    <td className="py-2.5 pr-3">
                      <div className="title-3 text-[#F4F4F5]">{r.label}</div>
                      <div className="font-mono caption-2 text-[#71717A]">
                        {new Date(r.created_at).toLocaleString()}
                      </div>
                    </td>
                    <td className="py-2.5 px-3 font-mono title-3 tabular-nums text-[#56A8C9]">
                      {r.composite_score}
                    </td>
                    <td className="py-2.5 px-3 font-mono caption-1 tabular-nums text-[#F4F4F5]">
                      {r.cpu_ops_per_sec.toFixed(0)}
                    </td>
                    <td className="py-2.5 px-3 font-mono caption-1 tabular-nums text-[#F4F4F5]">
                      {r.memory_bandwidth_mbps.toFixed(0)}
                    </td>
                    <td className="py-2.5 px-3 font-mono caption-1 tabular-nums text-[#F4F4F5]">
                      {r.disk_read_mbps.toFixed(0)} / {r.disk_write_mbps.toFixed(0)}
                    </td>
                    <td className="py-2.5 px-3 font-mono caption-1 tabular-nums text-[#A1A1AA]">
                      {r.ui_responsiveness_ms.toFixed(2)} ms
                    </td>
                    <td className="py-2.5 pl-3 text-right caption-2 text-[#A1A1AA]">
                      {r.power_plan}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
};
