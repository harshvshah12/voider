import React, { useEffect, useState } from "react";
import { ArrowCounterClockwise, ClockCounterClockwise, Terminal } from "@phosphor-icons/react";
import { api } from "../lib/api";
import type { ExecutionResult, OperationHistoryItem } from "../types/voider";

interface OperationHistoryViewProps {
  onActionResult: (res: ExecutionResult) => void;
}

export const OperationHistoryView: React.FC<OperationHistoryViewProps> = ({ onActionResult }) => {
  const [items, setItems] = useState<OperationHistoryItem[]>([]);
  const [busyId, setBusyId] = useState<number | null>(null);

  const load = async () => {
    const data = await api.history(60);
    setItems(data);
  };

  useEffect(() => {
    load();
  }, []);

  const handleUndo = async (rbId: number) => {
    setBusyId(rbId);
    try {
      const res = await api.undoRollback(rbId);
      onActionResult(res);
      await load();
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-3 rounded-2xl border border-[#272727] bg-[#181818] p-4">
        <div>
          <span className="caption-1 text-[#56A8C9]">Audit & Rollback Ledger</span>
          <h1 className="title-1 mt-0.5 text-[#F4F4F5]">Operation History</h1>
        </div>
        <button
          type="button"
          onClick={load}
          className="button-sm rounded-lg border border-[#313131] bg-[#1F1F1F] text-[#A1A1AA] hover:text-white"
        >
          Refresh
        </button>
      </div>

      <div className="space-y-2">
        {items.map((item) => (
          <div
            key={item.id}
            className="flex items-center justify-between gap-4 rounded-xl border border-[#272727] bg-[#181818] p-3.5"
          >
            <div className="flex items-start gap-3 min-w-0">
              <div className="mt-0.5 rounded-lg border border-[#272727] bg-[#1F1F1F] p-2 text-[#56A8C9] shrink-0">
                {item.source === "action" ? <ClockCounterClockwise size={16} /> : <Terminal size={16} />}
              </div>
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="title-3 text-[#F4F4F5]">{item.action_type}</span>
                  <span className="font-mono caption-2 text-[#71717A]">
                    {new Date(item.created_at).toLocaleString()}
                  </span>
                  {item.undone && (
                    <span className="rounded bg-[#272727] px-2 py-0.5 caption-2 text-[#A1A1AA]">
                      Undone
                    </span>
                  )}
                </div>
                <p className="body-2 mt-0.5 text-[#A1A1AA]">{item.summary}</p>
                <p className="truncate font-mono caption-2 text-[#71717A]">{item.target}</p>
              </div>
            </div>

            {item.can_undo && item.rollback_id && (
              <button
                type="button"
                disabled={busyId === item.rollback_id}
                onClick={() => handleUndo(item.rollback_id!)}
                className="button-xs flex items-center gap-1.5 rounded-lg border border-[#56A8C9]/40 bg-[#1F1F1F] text-[#56A8C9] hover:bg-[#272727] shrink-0"
              >
                <ArrowCounterClockwise size={13} />
                <span>Undo</span>
              </button>
            )}
          </div>
        ))}
        {items.length === 0 && (
          <div className="rounded-xl border border-[#272727] bg-[#181818] p-8 text-center caption-2 text-[#A1A1AA]">
            No operations recorded yet. Every cleanup, optimization, and command will appear here.
          </div>
        )}
      </div>
    </div>
  );
};
