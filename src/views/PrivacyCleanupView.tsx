import React, { useEffect, useState } from "react";
import { Broom, CheckSquare, MagnifyingGlass, ShieldCheck, Square } from "@phosphor-icons/react";
import { api } from "../lib/api";
import type { ExecutionResult, PrivacyScanResponse } from "../types/voider";

interface PrivacyCleanupViewProps {
  onActionResult: (res: ExecutionResult) => void;
}

export const PrivacyCleanupView: React.FC<PrivacyCleanupViewProps> = ({ onActionResult }) => {
  const [data, setData] = useState<PrivacyScanResponse | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [scanning, setScanning] = useState(false);
  const [busy, setBusy] = useState(false);

  const runScan = async () => {
    setScanning(true);
    try {
      const res = await api.scanPrivacy();
      setData(res);
      setSelected(new Set(res.targets.filter((t) => t.size_mb > 0 && !t.requires_app_close).map((t) => t.id)));
    } finally {
      setScanning(false);
    }
  };

  useEffect(() => {
    runScan();
  }, []);

  const toggle = (id: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const handleClean = async () => {
    if (selected.size === 0) return;
    setBusy(true);
    try {
      const res = await api.cleanPrivacy(Array.from(selected));
      onActionResult(res);
      await runScan();
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#272727] bg-[#181818] p-4">
        <div>
          <span className="caption-1 text-[#56A8C9]">Privacy & Security</span>
          <h1 className="title-1 mt-0.5 text-[#F4F4F5]">Privacy Cleanup</h1>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={scanning}
            onClick={runScan}
            className="button-sm flex items-center gap-1.5 rounded-lg border border-[#313131] bg-[#1F1F1F] text-[#F4F4F5] hover:bg-[#272727]"
          >
            <MagnifyingGlass size={14} />
            <span>{scanning ? "Scanning..." : "Scan Again"}</span>
          </button>
          <button
            type="button"
            disabled={busy || selected.size === 0}
            onClick={handleClean}
            className="button-sm flex items-center gap-1.5 rounded-lg bg-[#56A8C9] text-[#000000] hover:opacity-90 disabled:opacity-40"
          >
            <Broom size={15} weight="fill" />
            <span>{busy ? "Cleaning..." : `Clean Selected (${selected.size})`}</span>
          </button>
        </div>
      </div>

      <div className="space-y-2">
        {data?.targets.map((t) => {
          const checked = selected.has(t.id);
          return (
            <button
              key={t.id}
              type="button"
              onClick={() => toggle(t.id)}
              className={`flex w-full items-start justify-between gap-4 rounded-xl border p-4 text-left transition-colors ${
                checked ? "border-[#56A8C9]/50 bg-[#182228]" : "border-[#272727] bg-[#181818]"
              }`}
            >
              <div className="flex items-start gap-3">
                <span className="mt-0.5 text-[#56A8C9] shrink-0">
                  {checked ? <CheckSquare size={18} weight="fill" /> : <Square size={18} />}
                </span>
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="title-3 text-[#F4F4F5]">{t.name}</span>
                    <span className="rounded border border-[#313131] bg-[#272727] px-2 py-0.5 caption-2 text-[#A1A1AA]">
                      {t.category}
                    </span>
                    {t.requires_app_close && (
                      <span className="rounded border border-[#EAB308]/40 bg-[#EAB308]/10 px-2 py-0.5 caption-2 text-[#EAB308]">
                        Close {t.requires_app_close}
                      </span>
                    )}
                  </div>
                  <p className="body-2 mt-1 text-[#A1A1AA]">{t.description}</p>
                  <p className="caption-2 mt-1 flex items-center gap-1.5 text-[#71717A]">
                    <ShieldCheck size={13} className="text-[#4ADE80]" />
                    <span>{t.safe_note}</span>
                  </p>
                </div>
              </div>
              <div className="text-right font-mono tabular-nums shrink-0">
                <div className="caption-1 text-[#56A8C9]">{t.size_mb.toFixed(1)} MB</div>
                <div className="caption-2 text-[#71717A]">{t.item_count} items</div>
              </div>
            </button>
          );
        })}
      </div>
    </div>
  );
};
