import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowLeft,
  ChartPieSlice,
  Folder,
  File as FileIcon,
  HardDrive,
  MagnifyingGlass,
  SquaresFour,
  XCircle,
} from "@phosphor-icons/react";
import { api } from "../lib/api";
import type { DiskScanStatus, DiskTreeNode, TelemetrySnapshot } from "../types/voider";

interface DiskAnalysisViewProps {
  telemetry: TelemetrySnapshot | null;
}

const PALETTE = [
  "#56A8C9",
  "#4ADE80",
  "#F59E0B",
  "#A78BFA",
  "#FB7185",
  "#38BDF8",
  "#34D399",
  "#FBBF24",
  "#818CF8",
  "#F472B6",
];

function polarToCartesian(cx: number, cy: number, r: number, angleDeg: number) {
  const rad = ((angleDeg - 90) * Math.PI) / 180;
  return {
    x: cx + r * Math.cos(rad),
    y: cy + r * Math.sin(rad),
  };
}

function describeArcSlice(
  cx: number,
  cy: number,
  rInner: number,
  rOuter: number,
  startAngle: number,
  endAngle: number
) {
  const sweep = Math.min(359.95, endAngle - startAngle);
  const end = startAngle + sweep;
  const p1 = polarToCartesian(cx, cy, rOuter, startAngle);
  const p2 = polarToCartesian(cx, cy, rOuter, end);
  const p3 = polarToCartesian(cx, cy, rInner, end);
  const p4 = polarToCartesian(cx, cy, rInner, startAngle);
  const largeArc = sweep > 180 ? 1 : 0;
  return [
    `M ${p1.x.toFixed(2)} ${p1.y.toFixed(2)}`,
    `A ${rOuter} ${rOuter} 0 ${largeArc} 1 ${p2.x.toFixed(2)} ${p2.y.toFixed(2)}`,
    `L ${p3.x.toFixed(2)} ${p3.y.toFixed(2)}`,
    `A ${rInner} ${rInner} 0 ${largeArc} 0 ${p4.x.toFixed(2)} ${p4.y.toFixed(2)}`,
    "Z",
  ].join(" ");
}

interface SunburstSegment {
  node: DiskTreeNode;
  depth: number;
  startAngle: number;
  endAngle: number;
  color: string;
}

function collectSunburstSegments(
  node: DiskTreeNode,
  depth: number,
  maxDepth: number,
  startAngle: number,
  endAngle: number,
  colorIdx: number,
  out: SunburstSegment[]
) {
  if (depth > maxDepth || !node.children.length) return;
  const total = Math.max(1, node.children.reduce((acc, c) => acc + c.size_bytes, 0));
  let cur = startAngle;
  node.children.forEach((child, idx) => {
    const span = ((endAngle - startAngle) * child.size_bytes) / total;
    if (span < 1.2) {
      cur += span;
      return;
    }
    const color = depth === 1 ? PALETTE[idx % PALETTE.length] : PALETTE[colorIdx % PALETTE.length];
    out.push({
      node: child,
      depth,
      startAngle: cur,
      endAngle: cur + span,
      color,
    });
    if (depth < maxDepth && child.children.length > 0) {
      collectSunburstSegments(
        child,
        depth + 1,
        maxDepth,
        cur,
        cur + span,
        depth === 1 ? idx : colorIdx,
        out
      );
    }
    cur += span;
  });
}

export const DiskAnalysisView: React.FC<DiskAnalysisViewProps> = ({ telemetry }) => {
  const drives = useMemo(() => {
    const list = telemetry?.disks.map((d) => d.mountpoint) || ["C:\\"];
    return list.length > 0 ? list : ["C:\\"];
  }, [telemetry]);

  const [selectedDrive, setSelectedDrive] = useState<string>("C:\\");
  const [scan, setScan] = useState<DiskScanStatus | null>(null);
  const [stack, setStack] = useState<DiskTreeNode[]>([]);
  const [viewMode, setViewMode] = useState<"sunburst" | "treemap">("sunburst");
  const [depth, setDepth] = useState<number>(3);
  const [hovered, setHovered] = useState<DiskTreeNode | null>(null);
  const pollRef = useRef<number | null>(null);

  const stopPolling = () => {
    if (pollRef.current !== null) {
      window.clearInterval(pollRef.current);
      pollRef.current = null;
    }
  };

  useEffect(() => {
    api.diskScanStatus().then((st) => {
      if (st.status !== "idle") {
        setScan(st);
        if (st.root) setStack([st.root]);
      }
    }).catch(() => {});
    return () => stopPolling();
  }, []);

  const startScan = async (drive = selectedDrive) => {
    stopPolling();
    const initial = await api.startDiskScan(drive, 3);
    setScan(initial);
    setStack([]);
    setHovered(null);

    pollRef.current = window.setInterval(async () => {
      try {
        const st = await api.diskScanStatus(initial.scan_id);
        setScan(st);
        if (st.status === "completed" || st.status === "cancelled" || st.status === "error") {
          stopPolling();
          if (st.root) {
            setStack([st.root]);
          }
        }
      } catch {
        stopPolling();
      }
    }, 450);
  };

  const cancelScan = async () => {
    stopPolling();
    const st = await api.cancelDiskScan(scan?.scan_id);
    setScan(st);
  };

  const currentNode = stack.length > 0 ? stack[stack.length - 1] : scan?.root || null;
  const activeFocus = hovered || currentNode;

  const segments = useMemo(() => {
    if (!currentNode) return [];
    const out: SunburstSegment[] = [];
    collectSunburstSegments(currentNode, 1, depth, 0, 360, 0, out);
    return out;
  }, [currentNode, depth]);

  const drillInto = (node: DiskTreeNode) => {
    if (!node.is_dir || node.children.length === 0) return;
    setStack((prev) => [...prev, node]);
    setHovered(null);
  };

  return (
    <div className="space-y-4">
      {/* Top Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#272727] bg-[#181818] p-4">
        <div>
          <span className="caption-1 text-[#56A8C9]">Storage · Read-Only Analyzer</span>
          <h1 className="title-1 mt-0.5 text-[#F4F4F5]">Disk Space Analysis</h1>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={selectedDrive}
            onChange={(e) => setSelectedDrive(e.target.value)}
            className="rounded-lg border border-[#313131] bg-[#1F1F1F] px-3 py-1.5 body-2 text-[#F4F4F5] focus:border-[#56A8C9] focus:outline-none"
          >
            {drives.map((d) => (
              <option key={d} value={d}>
                Drive ({d})
              </option>
            ))}
          </select>
          <button
            type="button"
            disabled={scan?.status === "scanning"}
            onClick={() => startScan(selectedDrive)}
            className="button-sm flex items-center gap-2 rounded-lg border border-[#56A8C9]/40 bg-[#56A8C9] text-[#000000] hover:opacity-90 disabled:opacity-50"
          >
            <MagnifyingGlass size={15} weight="bold" />
            <span>{scan?.root ? "Analyze Again" : "Analyze Drive"}</span>
          </button>
        </div>
      </div>

      {/* Live Scan Progress Card (MangoDisk Image 4 Inspired) */}
      {scan?.status === "scanning" && (
        <div className="mx-auto max-w-2xl rounded-2xl border border-[#313131] bg-[#181818] p-6 text-center shadow-2xl">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full border border-[#56A8C9]/40 bg-[#56A8C9]/10">
            <HardDrive size={24} className="text-[#56A8C9] animate-pulse" />
          </div>
          <span className="caption-1 mt-3 block text-[#56A8C9]">Analyzing</span>
          <h2 className="title-1 mt-1 text-[#F4F4F5]">Scanning folders...</h2>

          <div className="mt-4 rounded-xl border border-[#272727] bg-[#1F1F1F] p-3 text-left">
            <div className="caption-2 text-[#71717A]">Current item</div>
            <div className="mt-0.5 truncate font-mono caption-2 text-[#F4F4F5]">
              {scan.current_item || scan.drive}
            </div>
          </div>

          <div className="mt-3 grid grid-cols-3 gap-2.5 text-left">
            <div className="rounded-xl border border-[#272727] bg-[#1F1F1F] p-3">
              <div className="caption-2 text-[#71717A]">Files checked</div>
              <div className="mt-1 font-mono title-3 tabular-nums text-[#F4F4F5]">
                {scan.files_checked.toLocaleString()}
              </div>
            </div>
            <div className="rounded-xl border border-[#272727] bg-[#1F1F1F] p-3">
              <div className="caption-2 text-[#71717A]">Data scanned</div>
              <div className="mt-1 font-mono title-3 tabular-nums text-[#F4F4F5]">
                {scan.gb_scanned.toFixed(1)} GB
              </div>
            </div>
            <div className="rounded-xl border border-[#272727] bg-[#1F1F1F] p-3">
              <div className="caption-2 text-[#71717A]">Elapsed</div>
              <div className="mt-1 font-mono title-3 tabular-nums text-[#F4F4F5]">
                {scan.elapsed_sec.toFixed(0)} sec
              </div>
            </div>
          </div>

          <p className="caption-2 mt-4 text-[#A1A1AA]">
            Fast scan · Scanning only reads file information; cancelling changes nothing.
          </p>
          <button
            type="button"
            onClick={cancelScan}
            className="button-sm mt-3 inline-flex items-center gap-1.5 rounded-lg border border-[#313131] bg-[#1F1F1F] text-[#F4F4F5] hover:bg-[#272727]"
          >
            <XCircle size={15} />
            <span>Cancel</span>
          </button>
        </div>
      )}

      {/* Empty Idle Prompt */}
      {(!scan || scan.status === "idle" || (scan.status === "cancelled" && !currentNode)) && (
        <div className="rounded-2xl border border-[#272727] bg-[#181818] p-8 text-center">
          <HardDrive size={36} className="mx-auto text-[#56A8C9]" />
          <h2 className="title-2 mt-3 text-[#F4F4F5]">Inspect where your disk space goes</h2>
          <p className="body-2 mx-auto mt-1 max-w-lg text-[#A1A1AA]">
            Run a fast, read-only scan of any drive to explore folders with an interactive Sunburst & Treemap chart. Nothing is modified during analysis.
          </p>
          <button
            type="button"
            onClick={() => startScan(selectedDrive)}
            className="button-sm mt-4 inline-flex items-center gap-2 rounded-lg bg-[#56A8C9] text-[#000000] hover:opacity-90"
          >
            <MagnifyingGlass size={15} weight="bold" />
            <span>Start Read-Only Scan ({selectedDrive})</span>
          </button>
        </div>
      )}

      {/* Split Results: Left Folder Tree + Right Sunburst / Treemap */}
      {currentNode && scan?.status !== "scanning" && (
        <div className="grid gap-4 lg:grid-cols-12">
          {/* Left Drillable Folder Tree */}
          <div className="rounded-2xl border border-[#272727] bg-[#181818] p-4 lg:col-span-5">
            <div className="flex items-center justify-between gap-2 border-b border-[#272727] pb-3">
              <div className="flex items-center gap-2 min-w-0">
                {stack.length > 1 && (
                  <button
                    type="button"
                    onClick={() => setStack((prev) => prev.slice(0, -1))}
                    className="rounded-lg border border-[#272727] bg-[#1F1F1F] p-1.5 text-[#A1A1AA] hover:text-white shrink-0"
                    title="Go up one folder"
                  >
                    <ArrowLeft size={14} />
                  </button>
                )}
                <div className="min-w-0">
                  <div className="truncate title-3 text-[#F4F4F5]">{currentNode.path}</div>
                  <div className="font-mono caption-2 tabular-nums text-[#71717A]">
                    {currentNode.children.length} items · {currentNode.file_count.toLocaleString()} files · {currentNode.size_gb.toFixed(2)} GB
                  </div>
                </div>
              </div>
            </div>

            <div className="mt-3 max-h-[470px] space-y-1.5 overflow-y-auto pr-1">
              {currentNode.children.map((child, idx) => (
                <button
                  key={`${child.path}-${idx}`}
                  type="button"
                  onMouseEnter={() => setHovered(child)}
                  onMouseLeave={() => setHovered(null)}
                  onClick={() => drillInto(child)}
                  className="flex w-full items-center justify-between gap-3 rounded-xl border border-[#272727] bg-[#1F1F1F] px-3 py-2 text-left transition-colors duration-150 hover:border-[#56A8C9]/50 hover:bg-[#242424]"
                >
                  <div className="flex items-center gap-2.5 min-w-0">
                    {child.is_dir ? (
                      <Folder size={17} weight="fill" style={{ color: PALETTE[idx % PALETTE.length] }} className="shrink-0" />
                    ) : (
                      <FileIcon size={17} className="text-[#A1A1AA] shrink-0" />
                    )}
                    <div className="min-w-0">
                      <div className="truncate body-2 text-[#F4F4F5]">{child.name}</div>
                      <div className="font-mono caption-2 tabular-nums text-[#71717A]">
                        {child.file_count.toLocaleString()} files
                      </div>
                    </div>
                  </div>
                  <div className="text-right shrink-0">
                    <div className="font-mono caption-1 tabular-nums text-[#F4F4F5]">
                      {child.size_gb >= 0.1 ? `${child.size_gb.toFixed(1)} GB` : `${(child.size_bytes / (1024 ** 2)).toFixed(0)} MB`}
                    </div>
                    <div className="font-mono caption-2 tabular-nums text-[#56A8C9]">
                      {child.percent.toFixed(1)}%
                    </div>
                  </div>
                </button>
              ))}
            </div>
          </div>

          {/* Right Sunburst & Treemap Visualizer */}
          <div className="rounded-2xl border border-[#272727] bg-[#181818] p-4 lg:col-span-7">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#272727] pb-3">
              <div className="font-mono caption-1 tabular-nums text-[#F4F4F5]">
                {currentNode.size_gb.toFixed(1)} GB total
              </div>
              <div className="flex items-center gap-2">
                {viewMode === "sunburst" && (
                  <select
                    value={depth}
                    onChange={(e) => setDepth(Number(e.target.value))}
                    className="rounded-lg border border-[#272727] bg-[#1F1F1F] px-2.5 py-1 caption-2 text-[#F4F4F5]"
                  >
                    <option value={2}>Depth 2</option>
                    <option value={3}>Depth 3</option>
                  </select>
                )}
                <div className="flex rounded-lg border border-[#272727] bg-[#1F1F1F] p-0.5">
                  <button
                    type="button"
                    onClick={() => setViewMode("treemap")}
                    className={`flex items-center gap-1 rounded-md px-2.5 py-1 caption-2 ${
                      viewMode === "treemap" ? "bg-[#272727] text-white" : "text-[#A1A1AA]"
                    }`}
                  >
                    <SquaresFour size={13} />
                    <span>Treemap</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setViewMode("sunburst")}
                    className={`flex items-center gap-1 rounded-md px-2.5 py-1 caption-2 ${
                      viewMode === "sunburst" ? "bg-[#272727] text-white" : "text-[#A1A1AA]"
                    }`}
                  >
                    <ChartPieSlice size={13} />
                    <span>Sunburst</span>
                  </button>
                </div>
              </div>
            </div>

            {viewMode === "sunburst" ? (
              <div className="relative mt-4 flex flex-col items-center justify-center">
                <svg viewBox="0 0 420 420" className="h-[390px] w-[390px] max-w-full">
                  {segments.map((seg, idx) => {
                    const rInner = 66 + (seg.depth - 1) * 44;
                    const rOuter = rInner + 41;
                    const isHover = hovered?.path === seg.node.path && hovered?.name === seg.node.name;
                    return (
                      <path
                        key={`${seg.node.path}-${seg.depth}-${idx}`}
                        d={describeArcSlice(210, 210, rInner, rOuter, seg.startAngle, seg.endAngle)}
                        fill={seg.color}
                        fillOpacity={isHover ? 1 : seg.depth === 1 ? 0.85 : seg.depth === 2 ? 0.65 : 0.45}
                        stroke="#181818"
                        strokeWidth={1.5}
                        className="cursor-pointer transition-opacity duration-150"
                        onMouseEnter={() => setHovered(seg.node)}
                        onMouseLeave={() => setHovered(null)}
                        onClick={() => drillInto(seg.node)}
                      />
                    );
                  })}
                  <circle cx="210" cy="210" r="62" fill="#1F1F1F" stroke="#313131" strokeWidth="1.5" />
                  <text x="210" y="200" textAnchor="middle" fill="#A1A1AA" fontSize="11">
                    {activeFocus?.name.slice(0, 18) || ""}
                  </text>
                  <text x="210" y="222" textAnchor="middle" fill="#F4F4F5" fontSize="16" fontWeight="600">
                    {activeFocus
                      ? activeFocus.size_gb >= 0.1
                        ? `${activeFocus.size_gb.toFixed(1)} GB`
                        : `${(activeFocus.size_bytes / (1024 ** 2)).toFixed(0)} MB`
                      : ""}
                  </text>
                  <text x="210" y="240" textAnchor="middle" fill="#56A8C9" fontSize="11">
                    {activeFocus ? `${activeFocus.percent.toFixed(1)}%` : ""}
                  </text>
                </svg>

                {hovered && (
                  <div className="mt-2 w-full rounded-xl border border-[#313131] bg-[#1F1F1F] px-3 py-2 flex items-center justify-between gap-3">
                    <div className="min-w-0">
                      <div className="truncate title-3 text-[#F4F4F5]">{hovered.name}</div>
                      <div className="truncate font-mono caption-2 text-[#71717A]">{hovered.path}</div>
                    </div>
                    <div className="text-right font-mono caption-2 tabular-nums text-[#56A8C9] shrink-0">
                      {hovered.size_gb.toFixed(2)} GB · {hovered.percent.toFixed(1)}%
                    </div>
                  </div>
                )}
              </div>
            ) : (
              <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-3">
                {currentNode.children.slice(0, 12).map((child, idx) => (
                  <button
                    key={`${child.path}-tm-${idx}`}
                    type="button"
                    onClick={() => drillInto(child)}
                    style={{
                      borderColor: `${PALETTE[idx % PALETTE.length]}55`,
                      backgroundColor: `${PALETTE[idx % PALETTE.length]}14`,
                    }}
                    className="flex flex-col justify-between rounded-xl border p-3 text-left transition-transform duration-150 hover:scale-[1.01]"
                  >
                    <div className="truncate title-3 text-[#F4F4F5]">{child.name}</div>
                    <div className="mt-3 flex items-baseline justify-between font-mono tabular-nums">
                      <span className="caption-1 text-[#F4F4F5]">
                        {child.size_gb >= 0.1 ? `${child.size_gb.toFixed(1)} GB` : `${(child.size_bytes / (1024 ** 2)).toFixed(0)} MB`}
                      </span>
                      <span className="caption-2 text-[#A1A1AA]">{child.percent.toFixed(1)}%</span>
                    </div>
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
