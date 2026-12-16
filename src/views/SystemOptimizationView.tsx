import React, { useEffect, useMemo, useState } from "react";
import { ArrowClockwise, CheckCircle, RocketLaunch, ShieldCheck } from "@phosphor-icons/react";
import { api } from "../lib/api";
import type { OptimizationToggle, VisibleDiffItem } from "../types/voider";

interface SystemOptimizationViewProps {
  onApplied: (message: string) => void;
}

type CategoryFilter =
  | "pending"
  | "all"
  | "performance"
  | "productivity"
  | "privacy"
  | "storage"
  | "gaming"
  | "appearance";

export const SystemOptimizationView: React.FC<SystemOptimizationViewProps> = ({ onApplied }) => {
  const [toggles, setToggles] = useState<OptimizationToggle[]>([]);
  const [draft, setDraft] = useState<Record<string, boolean>>({});
  const [filter, setFilter] = useState<CategoryFilter>("all");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [diffs, setDiffs] = useState<VisibleDiffItem[]>([]);

  const loadToggles = async () => {
    setLoading(true);
    try {
      const items = await api.optimizations();
      setToggles(items);
      const map: Record<string, boolean> = {};
      items.forEach((t) => {
        map[t.id] = t.current_enabled;
      });
      setDraft(map);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadToggles();
  }, []);

  const pendingChanges = useMemo(() => {
    const out: Record<string, boolean> = {};
    toggles.forEach((t) => {
      if (draft[t.id] !== undefined && draft[t.id] !== t.current_enabled) {
        out[t.id] = draft[t.id];
      }
    });
    return out;
  }, [toggles, draft]);

  const pendingCount = Object.keys(pendingChanges).length;

  const counts = useMemo(() => {
    const c: Record<string, number> = {
      pending: pendingCount,
      all: toggles.length,
      performance: 0,
      productivity: 0,
      privacy: 0,
      storage: 0,
      gaming: 0,
      appearance: 0,
    };
    toggles.forEach((t) => {
      c[t.category] = (c[t.category] || 0) + 1;
    });
    return c;
  }, [toggles, pendingCount]);

  const visibleToggles = useMemo(() => {
    if (filter === "all") return toggles;
    if (filter === "pending") {
      return toggles.filter((t) => draft[t.id] !== undefined && draft[t.id] !== t.current_enabled);
    }
    return toggles.filter((t) => t.category === filter);
  }, [toggles, filter, draft]);

  const applyRecommended = () => {
    const next = { ...draft };
    toggles.forEach((t) => {
      next[t.id] = t.recommended_enabled;
    });
    setDraft(next);
  };

  const handleApply = async () => {
    if (pendingCount === 0) return;
    setBusy(true);
    try {
      const res = await api.applyOptimizations(pendingChanges);
      setDiffs(res.diffs);
      onApplied(res.summary);
      await loadToggles();
    } finally {
      setBusy(false);
    }
  };

  const categories: { key: CategoryFilter; label: string }[] = [
    { key: "pending", label: "Pending" },
    { key: "all", label: "All" },
    { key: "performance", label: "Performance" },
    { key: "productivity", label: "Productivity" },
    { key: "privacy", label: "Privacy" },
    { key: "storage", label: "Storage" },
    { key: "gaming", label: "Gaming" },
    { key: "appearance", label: "Appearance" },
  ];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#272727] bg-[#181818] p-4">
        <div>
          <span className="caption-1 text-[#56A8C9]">System Tools · Staged & Reversible</span>
          <h1 className="title-1 mt-0.5 text-[#F4F4F5]">System Optimization</h1>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={applyRecommended}
            className="button-sm rounded-lg border border-[#313131] bg-[#1F1F1F] text-[#F4F4F5] hover:bg-[#272727]"
          >
            Stage Recommended
          </button>
          <button
            type="button"
            onClick={loadToggles}
            className="button-sm flex items-center gap-1.5 rounded-lg border border-[#313131] bg-[#1F1F1F] text-[#A1A1AA] hover:text-white"
          >
            <ArrowClockwise size={14} />
            <span>Check Again</span>
          </button>
        </div>
      </div>

      {/* Category Pills */}
      <div className="flex flex-wrap items-center gap-1.5">
        {categories.map((cat) => {
          const active = filter === cat.key;
          return (
            <button
              key={cat.key}
              type="button"
              onClick={() => setFilter(cat.key)}
              className={`rounded-full border px-3 py-1 caption-2 transition-colors ${
                active
                  ? "border-[#56A8C9]/50 bg-[#56A8C9] text-[#000000] font-medium"
                  : "border-[#272727] bg-[#181818] text-[#A1A1AA] hover:text-white"
              }`}
            >
              {cat.label}{" "}
              <span className="font-mono tabular-nums opacity-80">{counts[cat.key] ?? 0}</span>
            </button>
          );
        })}
      </div>

      {diffs.length > 0 && (
        <div className="rounded-2xl border border-[#4ADE80]/30 bg-[#141A16] p-4">
          <div className="flex items-center gap-2 caption-1 text-[#4ADE80]">
            <CheckCircle size={16} />
            <span>Applied Changes Verified</span>
          </div>
          <div className="mt-2 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {diffs.map((d, i) => (
              <div key={i} className="rounded-lg border border-[#272727] bg-[#181818] px-3 py-2">
                <div className="caption-2 text-[#A1A1AA]">{d.metric}</div>
                <div className="mt-0.5 font-mono caption-2 text-[#4ADE80]">
                  {d.before} → {d.after}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Toggle List */}
      <div className="space-y-2">
        {loading ? (
          <div className="rounded-2xl border border-[#272727] bg-[#181818] p-6 caption-2 text-[#A1A1AA]">
            Reading live Windows configuration...
          </div>
        ) : visibleToggles.length === 0 ? (
          <div className="rounded-2xl border border-[#272727] bg-[#181818] p-6 caption-2 text-[#A1A1AA]">
            No items in this filter.
          </div>
        ) : (
          visibleToggles.map((t) => {
            const enabled = draft[t.id] ?? t.current_enabled;
            const changed = enabled !== t.current_enabled;
            return (
              <div
                key={t.id}
                className={`flex items-center justify-between gap-4 rounded-xl border p-3.5 transition-colors ${
                  changed
                    ? "border-[#56A8C9]/50 bg-[#182026]"
                    : "border-[#272727] bg-[#181818]"
                }`}
              >
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="title-3 text-[#F4F4F5]">{t.title}</span>
                    {changed && (
                      <span className="rounded bg-[#56A8C9]/20 px-2 py-0.5 caption-2 text-[#56A8C9]">
                        Pending
                      </span>
                    )}
                    {t.requires_admin && (
                      <span className="rounded border border-[#EAB308]/40 bg-[#EAB308]/10 px-2 py-0.5 caption-2 text-[#EAB308]">
                        Admin
                      </span>
                    )}
                    {t.requires_restart && (
                      <span className="rounded border border-[#313131] bg-[#272727] px-2 py-0.5 caption-2 text-[#A1A1AA]">
                        Restart
                      </span>
                    )}
                    {t.requires_signout && (
                      <span className="rounded border border-[#313131] bg-[#272727] px-2 py-0.5 caption-2 text-[#A1A1AA]">
                        Sign-out
                      </span>
                    )}
                  </div>
                  <p className="body-2 mt-0.5 text-[#A1A1AA]">{t.description}</p>
                  <p className="caption-2 mt-1 flex items-center gap-1.5 text-[#71717A]">
                    <ShieldCheck size={13} className="text-[#4ADE80] shrink-0" />
                    <span>{t.impact_note}</span>
                  </p>
                </div>

                <button
                  type="button"
                  role="switch"
                  aria-checked={enabled}
                  onClick={() => setDraft((prev) => ({ ...prev, [t.id]: !enabled }))}
                  className={`relative h-6 w-11 shrink-0 rounded-full border transition-colors duration-200 ${
                    enabled
                      ? "border-[#56A8C9] bg-[#56A8C9]"
                      : "border-[#313131] bg-[#272727]"
                  }`}
                >
                  <span
                    className={`block h-4 w-4 rounded-full bg-[#000000] transition-transform duration-200 ${
                      enabled ? "translate-x-5" : "translate-x-1"
                    }`}
                  />
                </button>
              </div>
            );
          })
        )}
      </div>

      {/* Bottom Staged Action Bar */}
      <div className="sticky bottom-3 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#313131] bg-[#181818]/95 px-4 py-3 shadow-2xl backdrop-blur-md">
        <div className="caption-2 text-[#A1A1AA]">
          Pending changes:{" "}
          <span className="font-mono tabular-nums text-[#F4F4F5]">{pendingCount} items</span>
          {" · "}Every change is logged to Operation History with 1-click Undo.
        </div>
        <div className="flex items-center gap-2">
          {pendingCount > 0 && (
            <button
              type="button"
              onClick={loadToggles}
              className="button-sm rounded-lg border border-[#272727] bg-[#1F1F1F] text-[#A1A1AA] hover:text-white"
            >
              Discard
            </button>
          )}
          <button
            type="button"
            disabled={pendingCount === 0 || busy}
            onClick={handleApply}
            className="button-sm flex items-center gap-2 rounded-lg bg-[#56A8C9] text-[#000000] hover:opacity-90 disabled:opacity-40"
          >
            <RocketLaunch size={15} weight="fill" />
            <span>{busy ? "Applying..." : `Apply Changes (${pendingCount})`}</span>
          </button>
        </div>
      </div>
    </div>
  );
};
