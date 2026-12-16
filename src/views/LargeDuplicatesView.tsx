import React, { useEffect, useState } from "react";
import {
  CheckSquare,
  Code,
  Copy,
  FileMagnifyingGlass,
  MagnifyingGlass,
  ShieldCheck,
  Square,
  Trash,
} from "@phosphor-icons/react";
import { api } from "../lib/api";
import type {
  DevStorageResponse,
  DuplicatesResponse,
  ExecutionResult,
  LargeFilesResponse,
} from "../types/voider";

interface LargeDuplicatesViewProps {
  onActionResult: (res: ExecutionResult) => void;
}

export const LargeDuplicatesView: React.FC<LargeDuplicatesViewProps> = ({ onActionResult }) => {
  const [mode, setMode] = useState<"large" | "duplicates" | "dev">("large");
  const [minSizeMb, setMinSizeMb] = useState<number>(100);
  const [largeData, setLargeData] = useState<LargeFilesResponse | null>(null);
  const [dupData, setDupData] = useState<DuplicatesResponse | null>(null);
  const [devData, setDevData] = useState<DevStorageResponse | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [scanning, setScanning] = useState(false);
  const [busy, setBusy] = useState(false);

  const scanLarge = async (threshold = minSizeMb) => {
    setScanning(true);
    setSelected(new Set());
    try {
      const res = await api.largeFiles(undefined, threshold);
      setLargeData(res);
    } finally {
      setScanning(false);
    }
  };

  const scanDuplicates = async () => {
    setScanning(true);
    setSelected(new Set());
    try {
      const res = await api.duplicates(undefined, 1.0);
      setDupData(res);
    } finally {
      setScanning(false);
    }
  };

  const scanDev = async () => {
    setScanning(true);
    setSelected(new Set());
    try {
      const res = await api.devStorage();
      setDevData(res);
    } finally {
      setScanning(false);
    }
  };

  useEffect(() => {
    scanLarge(100);
  }, []);

  const togglePath = (p: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(p)) next.delete(p);
      else next.add(p);
      return next;
    });
  };

  const selectAllDuplicateExtras = () => {
    if (!dupData) return;
    const next = new Set<string>();
    dupData.groups.forEach((g) => {
      g.files.filter((f) => !f.suggested_keep).forEach((f) => next.add(f.path));
    });
    setSelected(next);
  };

  const handleDelete = async () => {
    if (selected.size === 0) return;
    setBusy(true);
    try {
      const res = await api.deleteFiles(Array.from(selected), true);
      onActionResult(res);
      setSelected(new Set());
      if (mode === "large") await scanLarge(minSizeMb);
      else if (mode === "duplicates") await scanDuplicates();
      else await scanDev();
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#272727] bg-[#181818] p-4">
        <div>
          <span className="caption-1 text-[#56A8C9]">Storage · Safe Recycle-Bin Cleanup</span>
          <h1 className="title-1 mt-0.5 text-[#F4F4F5]">Large Files, Duplicates & Dev Storage</h1>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex rounded-lg border border-[#272727] bg-[#1F1F1F] p-0.5">
            <button
              type="button"
              onClick={() => setMode("large")}
              className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 caption-2 ${
                mode === "large" ? "bg-[#272727] text-white" : "text-[#A1A1AA]"
              }`}
            >
              <FileMagnifyingGlass size={14} />
              <span>Large Files</span>
            </button>
            <button
              type="button"
              onClick={() => {
                setMode("duplicates");
                if (!dupData) scanDuplicates();
              }}
              className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 caption-2 ${
                mode === "duplicates" ? "bg-[#272727] text-white" : "text-[#A1A1AA]"
              }`}
            >
              <Copy size={14} />
              <span>Duplicates</span>
            </button>
            <button
              type="button"
              onClick={() => {
                setMode("dev");
                if (!devData) scanDev();
              }}
              className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 caption-2 ${
                mode === "dev" ? "bg-[#272727] text-white" : "text-[#A1A1AA]"
              }`}
            >
              <Code size={14} />
              <span>Dev Storage</span>
            </button>
          </div>

          {mode === "large" && (
            <>
              <select
                value={minSizeMb}
                onChange={(e) => {
                  const v = Number(e.target.value);
                  setMinSizeMb(v);
                  scanLarge(v);
                }}
                className="rounded-lg border border-[#272727] bg-[#1F1F1F] px-2.5 py-1.5 caption-2 text-[#F4F4F5]"
              >
                <option value={50}>50 MB+</option>
                <option value={100}>100 MB+</option>
                <option value={500}>500 MB+</option>
                <option value={1024}>1 GB+</option>
              </select>
              <button
                type="button"
                disabled={scanning}
                onClick={() => scanLarge(minSizeMb)}
                className="button-sm flex items-center gap-1.5 rounded-lg bg-[#56A8C9] text-[#000000] hover:opacity-90 disabled:opacity-50"
              >
                <MagnifyingGlass size={14} weight="bold" />
                <span>{scanning ? "Scanning..." : "Scan Large Files"}</span>
              </button>
            </>
          )}

          {mode === "duplicates" && (
            <>
              <button
                type="button"
                onClick={selectAllDuplicateExtras}
                disabled={!dupData || dupData.groups.length === 0}
                className="button-sm rounded-lg border border-[#313131] bg-[#1F1F1F] text-[#F4F4F5] hover:bg-[#272727] disabled:opacity-40"
              >
                Select Extras (Keep Best)
              </button>
              <button
                type="button"
                disabled={scanning}
                onClick={scanDuplicates}
                className="button-sm flex items-center gap-1.5 rounded-lg bg-[#56A8C9] text-[#000000] hover:opacity-90 disabled:opacity-50"
              >
                <MagnifyingGlass size={14} weight="bold" />
                <span>{scanning ? "Hashing..." : "Scan Duplicates"}</span>
              </button>
            </>
          )}

          {mode === "dev" && (
            <button
              type="button"
              disabled={scanning}
              onClick={scanDev}
              className="button-sm flex items-center gap-1.5 rounded-lg bg-[#56A8C9] text-[#000000] hover:opacity-90 disabled:opacity-50"
            >
              <MagnifyingGlass size={14} weight="bold" />
              <span>{scanning ? "Scanning..." : "Scan Dev Caches"}</span>
            </button>
          )}
        </div>
      </div>

      {mode === "large" && largeData && (
        <div className="rounded-2xl border border-[#272727] bg-[#181818] p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="caption-2 text-[#A1A1AA]">
              Showing top <strong className="font-mono text-[#F4F4F5]">{largeData.items.length}</strong> of{" "}
              <strong className="font-mono text-[#F4F4F5]">
                {largeData.total_matching_count ?? largeData.items.length}
              </strong>{" "}
              files ≥ {largeData.min_size_mb} MB (
              {(largeData.total_matching_mb ?? largeData.total_mb).toFixed(0)} MB total) in {largeData.drive}
            </span>
            <span className="flex items-center gap-1 caption-2 text-[#4ADE80]">
              <ShieldCheck size={14} />
              <span>Moves to Recycle Bin (recoverable)</span>
            </span>
          </div>

          <div className="max-h-[440px] space-y-1.5 overflow-y-auto pr-1">
            {largeData.items.map((item) => {
              const checked = selected.has(item.path);
              return (
                <button
                  key={item.path}
                  type="button"
                  onClick={() => togglePath(item.path)}
                  className={`flex w-full items-center justify-between gap-3 rounded-xl border p-3 text-left transition-colors ${
                    checked ? "border-[#56A8C9]/50 bg-[#182228]" : "border-[#272727] bg-[#1F1F1F]"
                  }`}
                >
                  <div className="flex items-center gap-3 min-w-0">
                    <span className="text-[#56A8C9] shrink-0">
                      {checked ? <CheckSquare size={17} weight="fill" /> : <Square size={17} />}
                    </span>
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="truncate title-3 text-[#F4F4F5]">{item.name}</span>
                        <span className="rounded border border-[#313131] bg-[#272727] px-2 py-0.5 caption-2 text-[#A1A1AA]">
                          {item.category}
                        </span>
                      </div>
                      <div className="truncate font-mono caption-2 text-[#71717A]">{item.directory}</div>
                    </div>
                  </div>
                  <span className="font-mono caption-1 tabular-nums text-[#56A8C9] shrink-0">
                    {item.size_mb >= 1024 ? `${(item.size_mb / 1024).toFixed(2)} GB` : `${item.size_mb.toFixed(1)} MB`}
                  </span>
                </button>
              );
            })}
            {largeData.items.length === 0 && (
              <div className="py-8 text-center caption-2 text-[#A1A1AA]">
                No files larger than {largeData.min_size_mb} MB found.
              </div>
            )}
          </div>
        </div>
      )}

      {mode === "duplicates" && dupData && (
        <div className="rounded-2xl border border-[#272727] bg-[#181818] p-4 space-y-3">
          <div className="flex items-center justify-between gap-2">
            <span className="caption-2 text-[#A1A1AA]">
              Found <strong className="font-mono text-[#F4F4F5]">{dupData.groups.length}</strong> duplicate groups ({dupData.total_wasted_mb.toFixed(1)} MB wasted) across {dupData.scanned_files.toLocaleString()} scanned files
            </span>
          </div>
          <div className="max-h-[440px] space-y-3 overflow-y-auto pr-1">
            {dupData.groups.map((g) => (
              <div key={g.hash_id} className="rounded-xl border border-[#272727] bg-[#1F1F1F] p-3 space-y-2">
                <div className="flex items-center justify-between">
                  <span className="font-mono caption-2 text-[#A1A1AA]">
                    SHA-256 #{g.hash_id} · {g.count} identical copies
                  </span>
                  <span className="font-mono caption-2 tabular-nums text-[#EAB308]">
                    {g.wasted_mb.toFixed(1)} MB reclaimable
                  </span>
                </div>
                {g.files.map((f) => {
                  const checked = selected.has(f.path);
                  return (
                    <button
                      key={f.path}
                      type="button"
                      onClick={() => togglePath(f.path)}
                      className={`flex w-full items-center justify-between gap-2 rounded-lg border px-3 py-2 text-left ${
                        checked ? "border-[#56A8C9]/50 bg-[#182228]" : "border-[#272727] bg-[#181818]"
                      }`}
                    >
                      <div className="flex items-center gap-2 min-w-0">
                        <span className="text-[#56A8C9] shrink-0">
                          {checked ? <CheckSquare size={16} weight="fill" /> : <Square size={16} />}
                        </span>
                        <div className="min-w-0">
                          <div className="truncate body-2 text-[#F4F4F5]">
                            {f.name}{" "}
                            {f.suggested_keep && (
                              <span className="ml-1 caption-2 text-[#4ADE80]">(Suggested Keep)</span>
                            )}
                          </div>
                          <div className="truncate font-mono caption-2 text-[#71717A]">{f.directory}</div>
                        </div>
                      </div>
                      <span className="font-mono caption-2 tabular-nums text-[#A1A1AA] shrink-0">
                        {g.size_mb.toFixed(1)} MB
                      </span>
                    </button>
                  );
                })}
              </div>
            ))}
            {dupData.groups.length === 0 && (
              <div className="py-8 text-center caption-2 text-[#A1A1AA]">
                No duplicate files ≥ 1 MB found in your user folders.
              </div>
            )}
          </div>
        </div>
      )}

      {mode === "dev" && devData && (
        <div className="rounded-2xl border border-[#272727] bg-[#181818] p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="caption-2 text-[#A1A1AA]">
              Found <strong className="font-mono text-[#F4F4F5]">{devData.items.length}</strong> rebuildable build folders & AI weights ({devData.total_mb.toFixed(0)} MB)
            </span>
          </div>
          <div className="max-h-[440px] space-y-1.5 overflow-y-auto pr-1">
            {devData.items.map((item) => {
              const checked = selected.has(item.path);
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => togglePath(item.path)}
                  className={`flex w-full items-center justify-between gap-3 rounded-xl border p-3 text-left transition-colors ${
                    checked ? "border-[#56A8C9]/50 bg-[#182228]" : "border-[#272727] bg-[#1F1F1F]"
                  }`}
                >
                  <div className="flex items-center gap-3 min-w-0">
                    <span className="text-[#56A8C9] shrink-0">
                      {checked ? <CheckSquare size={17} weight="fill" /> : <Square size={17} />}
                    </span>
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="truncate title-3 text-[#F4F4F5]">{item.name}</span>
                        <span className="rounded border border-[#313131] bg-[#272727] px-2 py-0.5 caption-2 text-[#A1A1AA]">
                          {item.kind}
                        </span>
                        {item.safe_to_clean && (
                          <span className="rounded bg-[#4ADE80]/15 px-2 py-0.5 caption-2 text-[#4ADE80]">
                            Stale ({item.age_days}d)
                          </span>
                        )}
                      </div>
                      <div className="truncate font-mono caption-2 text-[#71717A]">{item.path}</div>
                      <div className="caption-2 text-[#A1A1AA]">{item.note}</div>
                    </div>
                  </div>
                  <span className="font-mono caption-1 tabular-nums text-[#56A8C9] shrink-0">
                    {item.size_mb >= 1024 ? `${(item.size_mb / 1024).toFixed(2)} GB` : `${item.size_mb.toFixed(0)} MB`}
                  </span>
                </button>
              );
            })}
            {devData.items.length === 0 && (
              <div className="py-8 text-center caption-2 text-[#A1A1AA]">
                No large developer build artifacts or local AI blobs found.
              </div>
            )}
          </div>
        </div>
      )}

      {selected.size > 0 && (
        <div className="sticky bottom-3 flex items-center justify-between gap-3 rounded-2xl border border-[#313131] bg-[#181818]/95 px-4 py-3 shadow-2xl">
          <span className="caption-2 text-[#F4F4F5]">
            <strong className="font-mono">{selected.size}</strong> item(s) selected · Will move safely to Windows Recycle Bin
          </span>
          <button
            type="button"
            disabled={busy}
            onClick={handleDelete}
            className="button-sm flex items-center gap-2 rounded-lg bg-[#F87171] text-[#000000] hover:opacity-90 disabled:opacity-50"
          >
            <Trash size={15} weight="fill" />
            <span>{busy ? "Moving..." : `Move to Recycle Bin (${selected.size})`}</span>
          </button>
        </div>
      )}
    </div>
  );
};
