import React, { useEffect, useRef, useState } from "react";
import { Microphone, PaperPlaneTilt, Sparkle, StopCircle } from "@phosphor-icons/react";
import { api } from "../lib/api";
import type { ActionPlan, ExecutionResult, NlpResponse } from "../types/voider";
import { ActionPreviewCard } from "./ActionPreviewCard";

interface CommandBarProps {
  onActionExecuted: (results: ExecutionResult[]) => void;
  compact?: boolean;
  autoFocusTrigger?: number;
}

const SUGGESTED_PROMPTS = [
  "Clear temp files",
  "Run Windows Defender quick scan",
  "Why is my memory usage high",
  "Clean temp and shader caches",
  "Switch to local AI max VRAM mode",
];

export const CommandBar: React.FC<CommandBarProps> = ({
  onActionExecuted,
  compact = false,
  autoFocusTrigger = 0,
}) => {
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState(false);
  const [recording, setRecording] = useState(false);
  const [response, setResponse] = useState<NlpResponse | null>(null);
  const [activePlan, setActivePlan] = useState<ActionPlan | null>(null);
  const [error, setError] = useState<string | null>(null);

  const inputRef = useRef<HTMLInputElement>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<BlobPart[]>([]);

  useEffect(() => {
    if (autoFocusTrigger > 0) {
      inputRef.current?.focus();
    }
  }, [autoFocusTrigger]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        inputRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const submitText = async (textOverride?: string) => {
    const text = (textOverride ?? query).trim();
    if (!text || busy) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.nlpQuery(text);
      setResponse(res);
      if (res.action_plan?.auto_execute) {
        setActivePlan(null);
        const execResults = await api.executePlan(res.action_plan.items);
        onActionExecuted(execResults);
      } else {
        setActivePlan(res.action_plan);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Command failed.");
    } finally {
      setBusy(false);
    }
  };

  const toggleRecording = async () => {
    if (recording) {
      recorderRef.current?.stop();
      setRecording(false);
      return;
    }

    setError(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mimeType = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
        ? "audio/webm;codecs=opus"
        : "audio/webm";
      const rec = new MediaRecorder(stream, { mimeType });
      chunksRef.current = [];

      rec.ondataavailable = (ev) => {
        if (ev.data.size > 0) chunksRef.current.push(ev.data);
      };

      rec.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(chunksRef.current, { type: "audio/webm" });
        if (blob.size < 200) return;
        setBusy(true);
        try {
          const res = await api.nlpVoice(blob, "audio/webm");
          if (res.transcript) setQuery(res.transcript);
          setResponse(res);
          if (res.action_plan?.auto_execute) {
            setActivePlan(null);
            const execResults = await api.executePlan(res.action_plan.items);
            onActionExecuted(execResults);
          } else {
            setActivePlan(res.action_plan);
          }
        } catch (err) {
          setError(err instanceof Error ? err.message : "Voice upload failed.");
        } finally {
          setBusy(false);
        }
      };

      recorderRef.current = rec;
      rec.start();
      setRecording(true);
    } catch {
      setError("Microphone access was blocked or no audio device was detected.");
    }
  };

  return (
    <div className="space-y-3">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          submitText();
        }}
        className="flex items-center gap-2 rounded-2xl border border-[#313131] bg-[#181818] p-2 transition-colors duration-300 focus-within:border-[#56A8C9]"
      >
        <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-[#272727] bg-[#1F1F1F] text-[#56A8C9]">
          <Sparkle size={18} weight="regular" />
        </div>

        <input
          ref={inputRef}
          type="text"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Ask Voider or speak a command, e.g. clear standby RAM or check crash logs"
          className="body-2 w-full bg-transparent px-2 text-[#F4F4F5] placeholder-[#71717A] focus:outline-none"
        />

        <span className="hidden sm:inline-flex rounded border border-[#272727] bg-[#1F1F1F] px-2 py-1 font-mono caption-2 text-[#71717A] shrink-0">
          Ctrl K
        </span>

        <button
          type="button"
          onClick={toggleRecording}
          disabled={busy}
          title={recording ? "Stop recording" : "Speak voice command"}
          className={`button-sm flex items-center gap-2 rounded-lg border transition-all duration-300 active:scale-[0.98] shrink-0 ${
            recording
              ? "border-[#F87171] bg-[#272727] text-[#F87171]"
              : "border-[#272727] bg-[#1F1F1F] text-[#F4F4F5] hover:bg-[#272727]"
          }`}
        >
          {recording ? <StopCircle size={16} /> : <Microphone size={16} />}
          <span>{recording ? "Listening" : "Voice"}</span>
        </button>

        <button
          type="submit"
          disabled={busy || !query.trim()}
          className="button-sm flex items-center gap-2 rounded-lg border border-[#56A8C9]/40 bg-[#56A8C9] text-[#000000] transition-all duration-300 hover:opacity-90 active:scale-[0.98] disabled:opacity-40 shrink-0"
        >
          <PaperPlaneTilt size={15} weight="fill" />
          <span>{busy ? "Thinking" : "Run"}</span>
        </button>
      </form>

      {!compact && (
        <div className="flex flex-wrap items-center gap-2">
          {SUGGESTED_PROMPTS.map((p) => (
            <button
              key={p}
              type="button"
              onClick={() => {
                setQuery(p);
                submitText(p);
              }}
              className="rounded-lg border border-[#272727] bg-[#181818] px-3 py-1.5 caption-2 text-[#A1A1AA] transition-colors duration-300 hover:border-[#313131] hover:bg-[#1F1F1F] hover:text-[#F4F4F5] active:scale-[0.98]"
            >
              {p}
            </button>
          ))}
        </div>
      )}

      {error && (
        <div className="rounded-xl border border-[#F87171]/40 bg-[#181818] p-3 caption-2 text-[#F87171]">
          {error}
        </div>
      )}

      {response && (
        <div className="rounded-2xl border border-[#272727] bg-[#181818] p-4">
          <div className="flex items-center justify-between gap-2">
            <span className="caption-1 text-[#56A8C9]">
              {response.source === "gemini"
                ? "Gemini 3 Flash reasoning"
                : response.source === "fast_path"
                  ? "Local fast path"
                  : "Telemetry fallback"}
            </span>
            <span className="font-mono caption-2 tabular-nums text-[#71717A]">
              {response.latency_ms} ms
            </span>
          </div>
          <p className="body-2 mt-2 text-[#F4F4F5]">{response.answer}</p>
        </div>
      )}

      {activePlan && (
        <ActionPreviewCard
          plan={activePlan}
          onDismiss={() => setActivePlan(null)}
          onExecuted={onActionExecuted}
        />
      )}
    </div>
  );
};
