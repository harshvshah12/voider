import React, { useState } from "react";
import { Copy, DownloadSimple, FileText, Play } from "@phosphor-icons/react";
import type { ExecutionResult, SystemReport } from "../types/voider";
import { api } from "../lib/api";

interface ReportsViewProps {
  reports: SystemReport[];
  latestReport: SystemReport | null;
  onGenerate: () => Promise<void>;
  onSelectReport: (rpt: SystemReport) => void;
  onActionResult: (res: ExecutionResult) => void;
  busy: boolean;
}

export const ReportsView: React.FC<ReportsViewProps> = ({
  reports,
  latestReport,
  onGenerate,
  onSelectReport,
  onActionResult,
  busy,
}) => {
  const [copied, setCopied] = useState(false);
  const [runningRecId, setRunningRecId] = useState<string | null>(null);

  const handleCopyMarkdown = async () => {
    if (!latestReport) return;
    await navigator.clipboard.writeText(latestReport.markdown);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const handleDownloadMarkdown = () => {
    if (!latestReport) return;
    const blob = new Blob([latestReport.markdown], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `voider-report-${latestReport.id}.md`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleRunRecommendation = async (recId: string, actionId: string, params: Record<string, unknown>) => {
    setRunningRecId(recId);
    try {
      const res = await api.executeAction(actionId, params);
      onActionResult(res);
    } finally {
      setRunningRecId(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#272727] bg-[#181818] p-4">
        <div>
          <span className="caption-1 text-[#56A8C9]">Diagnostic intelligence</span>
          <h2 className="title-1 mt-1 text-[#F4F4F5]">System vitality reports</h2>
        </div>

        <div className="flex items-center gap-2">
          {latestReport && (
            <>
              <button
                type="button"
                onClick={handleCopyMarkdown}
                className="button-xs flex items-center gap-2 rounded-lg border border-[#272727] bg-[#1F1F1F] text-[#F4F4F5] hover:bg-[#272727]"
              >
                <Copy size={14} />
                <span>{copied ? "Copied markdown" : "Copy markdown"}</span>
              </button>
              <button
                type="button"
                onClick={handleDownloadMarkdown}
                className="button-xs flex items-center gap-2 rounded-lg border border-[#272727] bg-[#1F1F1F] text-[#F4F4F5] hover:bg-[#272727]"
              >
                <DownloadSimple size={14} />
                <span>Export MD</span>
              </button>
            </>
          )}
          <button
            type="button"
            disabled={busy}
            onClick={onGenerate}
            className="button-sm flex items-center gap-2 rounded-lg border border-[#56A8C9]/40 bg-[#56A8C9] text-[#000000] hover:opacity-90 active:scale-[0.98] disabled:opacity-50"
          >
            <FileText size={16} />
            <span>{busy ? "Generating report..." : "Generate fresh report"}</span>
          </button>
        </div>
      </div>

      {!latestReport ? (
        <div className="rounded-2xl border border-[#272727] bg-[#181818] p-8 text-center">
          <h3 className="title-1 text-[#F4F4F5]">No report generated yet</h3>
          <p className="body-2 mx-auto mt-2 text-[#A1A1AA]">
            Generate a full six pillar diagnostic report covering CPU, RAM, GPU, caches, OS settings, and Windows Event Viewer logs.
          </p>
        </div>
      ) : (
        <>
          {/* 6 Pillar Score Grid */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {latestReport.pillars.map((pillar) => (
              <div
                key={pillar.key}
                className="rounded-2xl border border-[#272727] bg-[#181818] p-4"
              >
                <div className="flex items-center justify-between">
                  <span className="title-3 text-[#F4F4F5]">{pillar.label}</span>
                  <span
                    className={`font-mono title-1 tabular-nums ${
                      pillar.status === "healthy"
                        ? "text-[#4ADE80]"
                        : pillar.status === "attention"
                          ? "text-[#EAB308]"
                          : "text-[#F87171]"
                    }`}
                  >
                    {pillar.score}/100
                  </span>
                </div>
                <p className="body-2 mt-2 text-[#A1A1AA]">{pillar.detail}</p>
              </div>
            ))}
          </div>

          {/* Prioritized Action Queue */}
          <div className="rounded-2xl border border-[#272727] bg-[#181818] p-4">
            <span className="caption-1 text-[#56A8C9]">Prioritized action queue</span>
            <h3 className="title-1 mt-1 text-[#F4F4F5]">Recommended optimizations</h3>

            {latestReport.recommendations.length === 0 ? (
              <p className="body-2 mt-3 text-[#4ADE80]">
                No critical optimizations needed right now.
              </p>
            ) : (
              <div className="mt-3 space-y-2">
                {latestReport.recommendations.map((rec) => (
                  <div
                    key={rec.id}
                    className="flex flex-col justify-between gap-3 rounded-lg border border-[#272727] bg-[#1F1F1F] p-3 sm:flex-row sm:items-center"
                  >
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="title-3 text-[#F4F4F5]">{rec.title}</span>
                        <span className="rounded border border-[#313131] bg-[#272727] px-2 py-0.5 font-mono caption-2 text-[#56A8C9]">
                          {rec.estimated_gain}
                        </span>
                      </div>
                      <p className="body-2 mt-1 text-[#A1A1AA]">{rec.reason}</p>
                    </div>
                    <button
                      type="button"
                      disabled={runningRecId === rec.id}
                      onClick={() => handleRunRecommendation(rec.id, rec.action_id, rec.params)}
                      className="button-xs flex items-center gap-2 rounded-lg border border-[#56A8C9]/40 bg-[#56A8C9] text-[#000000] shrink-0 active:scale-[0.98] disabled:opacity-50"
                    >
                      <Play size={13} weight="fill" />
                      <span>{runningRecId === rec.id ? "Applying..." : "Execute"}</span>
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        </>
      )}

      {/* Historical Reports List */}
      {reports.length > 1 && (
        <div className="rounded-2xl border border-[#272727] bg-[#181818] p-4">
          <span className="caption-1 text-[#56A8C9]">Audit history</span>
          <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-3">
            {reports.slice(0, 6).map((r) => (
              <button
                key={r.id}
                type="button"
                onClick={() => onSelectReport(r)}
                className={`rounded-lg border p-3 text-left transition-colors duration-200 ${
                  latestReport?.id === r.id
                    ? "border-[#56A8C9]/60 bg-[#1F1F1F]"
                    : "border-[#272727] bg-[#1F1F1F] hover:border-[#313131]"
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="font-mono title-3 tabular-nums text-[#F4F4F5]">
                    {r.vitality_score}/100 ({r.grade})
                  </span>
                  <span className="font-mono caption-2 text-[#71717A]">{r.id}</span>
                </div>
                <div className="caption-2 mt-1 text-[#A1A1AA]">
                  {new Date(r.created_at).toLocaleString()}
                </div>
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};
