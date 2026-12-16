import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowsOutSimple,
  CheckCircle,
  Keyboard,
  Microphone,
  PaperPlaneTilt,
  SlidersHorizontal,
  Sparkle,
  StopCircle,
  Trash,
  WarningCircle,
  X,
} from "@phosphor-icons/react";
import { api } from "../lib/api";
import type { ChatTurn, ExecutionResult, NlpResponse, VisibleDiffItem } from "../types/voider";
import { ActionPreviewCard } from "../components/ActionPreviewCard";

const BAR_COUNT = 24;

type HudPhase = "idle" | "listening" | "processing" | "result";
type HudViewMode = "chat" | "optimizations";

interface HudMessage {
  id: string;
  role: "user" | "assistant";
  text: string;
  timeLabel: string;
  pending?: boolean;
  nlp?: NlpResponse;
}

function formatNowLabel(): string {
  return new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export const VoiceHudView: React.FC = () => {
  const [phase, setPhase] = useState<HudPhase>("idle");
  const [viewMode, setViewMode] = useState<HudViewMode>("chat");
  const [showTextInput, setShowTextInput] = useState(true);
  const [query, setQuery] = useState("");
  const [messages, setMessages] = useState<HudMessage[]>([]);
  const [activeOptMsgId, setActiveOptMsgId] = useState<string | null>(null);
  const [appliedMsgIds, setAppliedMsgIds] = useState<Record<string, boolean>>({});
  const [loadingOpts, setLoadingOpts] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const inputRef = useRef<HTMLInputElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const rafRef = useRef<number | null>(null);
  const chunksRef = useRef<BlobPart[]>([]);
  const barRefs = useRef<(HTMLDivElement | null)[]>([]);
  const phaseRef = useRef<HudPhase>("idle");
  const stopCancelledRef = useRef(false);
  const messagesRef = useRef<HudMessage[]>([]);

  phaseRef.current = phase;
  messagesRef.current = messages;

  const latestOptMessage = useMemo(() => {
    for (let i = messages.length - 1; i >= 0; i--) {
      const m = messages[i];
      if (m.role === "assistant" && m.nlp?.action_plan && m.nlp.action_plan.items.length > 0) {
        return m;
      }
    }
    return null;
  }, [messages]);

  const resolvedOptMsg = useMemo(() => {
    if (activeOptMsgId) {
      const found = messages.find((m) => m.id === activeOptMsgId && m.nlp?.action_plan);
      if (found) return found;
    }
    return latestOptMessage;
  }, [activeOptMsgId, latestOptMessage, messages]);

  useEffect(() => {
    if (viewMode === "chat" && scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages, error, phase, viewMode]);

  const cleanupAudioGraph = useCallback(() => {
    if (rafRef.current !== null) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
    if (audioCtxRef.current) {
      audioCtxRef.current.close().catch(() => {});
      audioCtxRef.current = null;
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    for (let i = 0; i < BAR_COUNT; i++) {
      const b = barRefs.current[i];
      if (b) b.style.transform = "scaleY(0.18)";
    }
  }, []);

  const buildHistory = (): ChatTurn[] =>
    messagesRef.current
      .filter((m) => !m.pending)
      .slice(-6)
      .map((m) => ({
        role: m.role,
        text: m.text,
      }));

  const replacePendingAndAppendAssistant = useCallback(
    (pendingUserId: string, userFinalText: string, res: NlpResponse) => {
      const assistantId = `a_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`;
      const timeLabel = formatNowLabel();
      setMessages((prev) => {
        const updated = prev.map((m) =>
          m.id === pendingUserId
            ? { ...m, text: userFinalText, pending: false }
            : m
        );
        return [
          ...updated,
          {
            id: assistantId,
            role: "assistant",
            text: res.answer,
            timeLabel,
            nlp: res,
          },
        ];
      });
      if (res.action_plan && res.action_plan.items.length > 0) {
        setActiveOptMsgId(assistantId);
      }
      setPhase("result");
      return assistantId;
    },
    []
  );

  const stopRecordingAndSubmit = useCallback(
    (cancel = false) => {
      stopCancelledRef.current = cancel;
      if (recorderRef.current && recorderRef.current.state !== "inactive") {
        recorderRef.current.stop();
      } else {
        cleanupAudioGraph();
        if (cancel) {
          setPhase("idle");
        }
      }
    },
    [cleanupAudioGraph]
  );

  const startListening = useCallback(async () => {
    if (phaseRef.current === "listening" || phaseRef.current === "processing") return;
    setError(null);
    setViewMode("chat");
    stopCancelledRef.current = false;

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      streamRef.current = stream;

      const audioCtx = new AudioContext();
      audioCtxRef.current = audioCtx;
      const source = audioCtx.createMediaStreamSource(stream);
      const analyser = audioCtx.createAnalyser();
      analyser.fftSize = 128;
      analyser.smoothingTimeConstant = 0.72;
      source.connect(analyser);

      const freqData = new Uint8Array(analyser.frequencyBinCount);
      const timeData = new Uint8Array(analyser.fftSize);
      const startedAt = performance.now();
      let heardSpeech = false;
      let lastSpeechAt = startedAt;

      const mimeType = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
        ? "audio/webm;codecs=opus"
        : "audio/webm";
      const rec = new MediaRecorder(stream, { mimeType });
      recorderRef.current = rec;
      chunksRef.current = [];

      rec.ondataavailable = (ev) => {
        if (ev.data.size > 0) chunksRef.current.push(ev.data);
      };

      rec.onstop = async () => {
        cleanupAudioGraph();
        if (stopCancelledRef.current) {
          setPhase(messagesRef.current.length > 0 ? "result" : "idle");
          return;
        }
        const blob = new Blob(chunksRef.current, { type: "audio/webm" });
        if (blob.size < 450) {
          setPhase(messagesRef.current.length > 0 ? "result" : "idle");
          setError("Audio clip was too short. Click Speak or type your message below.");
          return;
        }
        const pendingId = `u_${Date.now()}`;
        setMessages((prev) => [
          ...prev,
          {
            id: pendingId,
            role: "user",
            text: "Voice message recorded...",
            timeLabel: formatNowLabel(),
            pending: true,
          },
        ]);
        setPhase("processing");
        try {
          const res = await api.nlpVoice(blob, "audio/webm", buildHistory());
          const spoken = res.transcript?.trim() || "Voice check requested";
          replacePendingAndAppendAssistant(pendingId, spoken, res);
        } catch (err) {
          setMessages((prev) => prev.filter((m) => m.id !== pendingId));
          setPhase("result");
          setError(err instanceof Error ? err.message : "Voice command failed.");
        }
      };

      rec.start(150);
      setPhase("listening");

      const tick = () => {
        if (phaseRef.current !== "listening") return;
        analyser.getByteFrequencyData(freqData);
        analyser.getByteTimeDomainData(timeData);

        let sumSq = 0;
        let peak = 0;
        for (let i = 0; i < timeData.length; i++) {
          const norm = Math.abs((timeData[i] - 128) / 128);
          if (norm > peak) peak = norm;
          sumSq += norm * norm;
        }
        const rms = Math.sqrt(sumSq / timeData.length);
        const now = performance.now();

        if (rms > 0.009 || peak > 0.04) {
          heardSpeech = true;
          lastSpeechAt = now;
        }

        for (let i = 0; i < BAR_COUNT; i++) {
          const el = barRefs.current[i];
          if (!el) continue;
          const bin = freqData[Math.min(freqData.length - 1, Math.floor((i * 22) / BAR_COUNT))];
          const amp = Math.max(0.18, Math.min(1, (bin / 255) * 1.2 + rms * 3.5));
          el.style.transform = `scaleY(${amp.toFixed(2)})`;
        }

        if (heardSpeech && now - lastSpeechAt > 2600 && now - startedAt > 1400) {
          stopRecordingAndSubmit(false);
          return;
        }
        if (!heardSpeech && now - startedAt > 12000) {
          stopRecordingAndSubmit(false);
          return;
        }
        rafRef.current = requestAnimationFrame(tick);
      };
      rafRef.current = requestAnimationFrame(tick);
    } catch {
      cleanupAudioGraph();
      setPhase("result");
      setShowTextInput(true);
      setError("Microphone unavailable or blocked. Type your message directly below.");
      setTimeout(() => inputRef.current?.focus(), 40);
    }
  }, [cleanupAudioGraph, replacePendingAndAppendAssistant, stopRecordingAndSubmit]);

  useEffect(() => {
    document.documentElement.style.background = "transparent";
    document.body.style.background = "transparent";

    const unsubStart = window.voiderDesktop?.onHudStartListening(() => {
      startListening();
    });
    const unsubStop = window.voiderDesktop?.onHudStopAndSubmit(() => {
      if (phaseRef.current === "listening") {
        stopRecordingAndSubmit(false);
      } else {
        startListening();
      }
    });

    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        if (viewMode === "optimizations") {
          setViewMode("chat");
          return;
        }
        stopRecordingAndSubmit(true);
        window.voiderDesktop?.hideHud();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      unsubStart?.();
      unsubStop?.();
      cleanupAudioGraph();
    };
  }, [cleanupAudioGraph, startListening, stopRecordingAndSubmit, viewMode]);

  const submitText = async (e: React.FormEvent) => {
    e.preventDefault();
    const q = query.trim();
    if (!q || phase === "processing") return;
    setQuery("");
    setError(null);
    setViewMode("chat");

    const pendingId = `u_${Date.now()}`;
    setMessages((prev) => [
      ...prev,
      {
        id: pendingId,
        role: "user",
        text: q,
        timeLabel: formatNowLabel(),
      },
    ]);
    setPhase("processing");

    try {
      const res = await api.nlpQuery(q, buildHistory());
      replacePendingAndAppendAssistant(pendingId, q, res);
    } catch (err) {
      setPhase("result");
      setError(err instanceof Error ? err.message : "Failed to analyze request.");
    }
  };

  const openAvailableOptimizations = async (msgId?: string) => {
    setError(null);
    if (msgId) {
      setActiveOptMsgId(msgId);
      setViewMode("optimizations");
      return;
    }
    if (viewMode === "optimizations") {
      setViewMode("chat");
      return;
    }
    if (resolvedOptMsg) {
      setActiveOptMsgId(resolvedOptMsg.id);
      setViewMode("optimizations");
      return;
    }

    // No recommendations in chat yet -> run instant read-only optimization scan
    setLoadingOpts(true);
    try {
      const res = await api.nlpQuery("available optimizations", []);
      const assistantId = `a_${Date.now()}`;
      setMessages((prev) => [
        ...prev,
        {
          id: assistantId,
          role: "assistant",
          text: res.answer,
          timeLabel: formatNowLabel(),
          nlp: res,
        },
      ]);
      setActiveOptMsgId(assistantId);
      setViewMode("optimizations");
      setPhase("result");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load available optimizations.");
    } finally {
      setLoadingOpts(false);
    }
  };

  const handlePlanExecuted = (msgId: string, results: ExecutionResult[], diffs?: VisibleDiffItem[]) => {
    setAppliedMsgIds((prev) => ({ ...prev, [msgId]: true }));
    const okResults = results.filter((r) => r.ok);
    const diffNotes = (diffs || []).map((d) => `${d.metric}: ${d.before} -> ${d.after} (${d.delta})`);
    const summaryText =
      okResults.length > 0
        ? `Applied ${okResults.length} optimization(s)${diffNotes.length > 0 ? `: ${diffNotes.join(" · ")}` : "."}`
        : results.map((r) => r.message).join(" ");

    setMessages((prev) => [
      ...prev,
      {
        id: `a_exec_${Date.now()}`,
        role: "assistant",
        text: summaryText,
        timeLabel: formatNowLabel(),
      },
    ]);
  };

  const availableCount = resolvedOptMsg?.nlp?.action_plan?.items.length ?? 0;
  const planMessages = messages.filter((m) => m.nlp?.action_plan && m.nlp.action_plan.items.length > 0);

  return (
    <div className="flex h-screen w-full flex-col justify-end bg-transparent p-3">
      <div className="flex h-full max-h-full w-full flex-col gap-2">
        {/* Main Conversational Chat & Optimizations Card */}
        <div className="flex min-h-0 flex-1 flex-col rounded-2xl border border-[#313131] bg-[#141414]/95 p-3.5 shadow-2xl backdrop-blur-md">
          {/* Header */}
          <div className="mb-2.5 flex items-center justify-between gap-2 border-b border-[#272727] pb-2.5">
            <div className="flex min-w-0 items-center gap-2">
              {viewMode === "optimizations" ? (
                <button
                  type="button"
                  onClick={() => setViewMode("chat")}
                  className="flex items-center gap-1.5 rounded-lg border border-[#272727] bg-[#1F1F1F] px-2.5 py-1 caption-2 text-[#F4F4F5] transition-colors duration-150 hover:border-[#313131] hover:bg-[#272727]"
                >
                  <ArrowLeft size={13} />
                  <span>Back to Chat</span>
                </button>
              ) : (
                <>
                  <span className="h-2 w-2 shrink-0 rounded-full bg-[#4ADE80]" />
                  <span className="title-3 truncate text-[#F4F4F5]">
                    Voider Diagnostic Assistant
                  </span>
                </>
              )}
              <span className="hidden sm:inline-block rounded border border-[#272727] bg-[#1F1F1F] px-2 py-0.5 caption-2 text-[#A1A1AA]">
                {viewMode === "optimizations" ? "Select & Allow Fixes" : "Live Chat"}
              </span>
            </div>

            <div className="flex items-center gap-1.5 shrink-0">
              <button
                type="button"
                disabled={loadingOpts || phase === "processing"}
                onClick={() => openAvailableOptimizations()}
                className={`flex items-center gap-1.5 rounded-lg border px-2.5 py-1 caption-2 font-medium transition-colors duration-150 disabled:opacity-50 ${
                  viewMode === "optimizations"
                    ? "border-[#56A8C9]/60 bg-[#56A8C9]/15 text-[#56A8C9]"
                    : availableCount > 0
                      ? "border-[#56A8C9]/45 bg-[#182228] text-[#56A8C9] hover:bg-[#1E2C34]"
                      : "border-[#272727] bg-[#1F1F1F] text-[#F4F4F5] hover:border-[#313131] hover:bg-[#272727]"
                }`}
              >
                <SlidersHorizontal size={13} />
                <span>{loadingOpts ? "Scanning..." : "Available Optimizations"}</span>
                {availableCount > 0 && (
                  <span className="rounded bg-[#56A8C9]/20 px-1.5 py-0.5 font-mono text-[11px] tabular-nums text-[#56A8C9]">
                    {availableCount}
                  </span>
                )}
              </button>

              {messages.length > 0 && (
                <button
                  type="button"
                  onClick={() => {
                    setMessages([]);
                    setActiveOptMsgId(null);
                    setAppliedMsgIds({});
                    setViewMode("chat");
                    setError(null);
                  }}
                  title="Clear chat"
                  className="rounded-lg border border-[#272727] bg-[#1F1F1F] p-1.5 text-[#A1A1AA] transition-colors duration-150 hover:text-white"
                >
                  <Trash size={13} />
                </button>
              )}
            </div>
          </div>

          {/* Chat Thread View (Default) */}
          {viewMode === "chat" && (
            <div ref={scrollRef} className="flex-1 space-y-3 overflow-y-auto pr-1">
              {messages.length === 0 && !error && phase !== "processing" && (
                <div className="rounded-xl border border-[#272727] bg-[#181818] p-3.5">
                  <div className="caption-1 text-[#56A8C9]">Voider · Ready</div>
                  <p className="body-2 mt-1.5 text-[#F4F4F5]">
                    Tell me what feels slow or broken on your PC, and we can troubleshoot it together in real time.
                  </p>
                  <p className="caption-2 mt-1.5 text-[#A1A1AA]">
                    Try{" "}
                    <span className="text-[#56A8C9]">
                      "Why is my laptop lagging?"
                    </span>{" "}
                    or click{" "}
                    <button
                      type="button"
                      onClick={() => openAvailableOptimizations()}
                      className="text-[#56A8C9] underline underline-offset-2 hover:text-[#7BC0DB]"
                    >
                      Available Optimizations
                    </button>{" "}
                    to review and choose fixes yourself.
                  </p>
                </div>
              )}

              {messages.map((m) => (
                <div key={m.id} className="flex flex-col gap-1.5">
                  {m.role === "user" ? (
                    <div className="ml-auto max-w-[82%] rounded-2xl rounded-br-sm border border-[#56A8C9]/30 bg-[#182228] px-3.5 py-2">
                      <div className="flex items-center justify-between gap-3">
                        <span className="caption-2 font-medium text-[#56A8C9]">You</span>
                        <span className="font-mono text-[11px] tabular-nums text-[#71717A]">
                          {m.timeLabel}
                        </span>
                      </div>
                      <p className="body-2 mt-0.5 text-[#F4F4F5]">{m.text}</p>
                    </div>
                  ) : (
                    <div className="mr-auto max-w-[92%] rounded-2xl rounded-bl-sm border border-[#272727] bg-[#181818] px-3.5 py-2.5 space-y-2">
                      <div className="flex items-center justify-between gap-3">
                        <span className="caption-2 font-medium text-[#56A8C9]">Voider</span>
                        <span className="font-mono text-[11px] tabular-nums text-[#71717A]">
                          {m.nlp ? `${m.nlp.latency_ms} ms` : m.timeLabel}
                        </span>
                      </div>

                      <p className="body-2 text-[#F4F4F5]">{m.text}</p>

                      {m.nlp?.findings && m.nlp.findings.length > 0 && (
                        <div className="flex flex-wrap gap-1.5">
                          {m.nlp.findings.map((f, idx) => (
                            <span
                              key={`${f.label}-${idx}`}
                              className={`rounded-md border px-2 py-0.5 font-mono text-[11px] tabular-nums ${
                                f.severity === "critical"
                                  ? "border-[#F87171]/40 bg-[#F87171]/10 text-[#F87171]"
                                  : f.severity === "warning"
                                    ? "border-[#EAB308]/40 bg-[#EAB308]/10 text-[#EAB308]"
                                    : "border-[#272727] bg-[#1F1F1F] text-[#A1A1AA]"
                              }`}
                            >
                              {f.label}: {f.value}
                            </span>
                          ))}
                        </div>
                      )}

                      {m.nlp?.action_plan && m.nlp.action_plan.items.length > 0 && (
                        <div className="pt-0.5">
                          <button
                            type="button"
                            onClick={() => openAvailableOptimizations(m.id)}
                            className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 caption-2 font-medium transition-colors duration-150 ${
                              appliedMsgIds[m.id]
                                ? "border-[#4ADE80]/40 bg-[#141F18] text-[#4ADE80] hover:bg-[#19281F]"
                                : "border-[#56A8C9]/45 bg-[#182228] text-[#56A8C9] hover:bg-[#1E2C34]"
                            }`}
                          >
                            {appliedMsgIds[m.id] ? (
                              <>
                                <CheckCircle size={13} />
                                <span>Applied · View Changes</span>
                              </>
                            ) : (
                              <>
                                <SlidersHorizontal size={13} />
                                <span>
                                  Available Optimizations ({m.nlp.action_plan.items.length})
                                </span>
                              </>
                            )}
                          </button>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              ))}

              {phase === "processing" && (
                <div className="mr-auto max-w-[75%] rounded-2xl rounded-bl-sm border border-[#272727] bg-[#181818] px-3.5 py-2.5">
                  <div className="flex items-center gap-2">
                    <span className="h-2 w-2 rounded-full bg-[#EAB308] animate-pulse" />
                    <span className="caption-2 text-[#A1A1AA]">
                      Voider is checking live telemetry & thinking...
                    </span>
                  </div>
                </div>
              )}

              {error && (
                <div className="flex items-center gap-2 rounded-lg border border-[#F87171]/40 bg-[#1F1F1F] p-3 caption-2 text-[#F87171]">
                  <WarningCircle size={16} className="shrink-0" />
                  <span>{error}</span>
                </div>
              )}
            </div>
          )}

          {/* Preserved Selectable Optimizations Panel (Shown when user clicks Available Optimizations) */}
          <div
            className={
              viewMode === "optimizations"
                ? "flex-1 space-y-3 overflow-y-auto pr-1"
                : "hidden"
            }
          >
            {planMessages.map((m) => (
              <div
                key={`opt-${m.id}`}
                className={resolvedOptMsg?.id === m.id ? "block" : "hidden"}
              >
                {m.nlp?.action_plan && (
                  <ActionPreviewCard
                    plan={m.nlp.action_plan}
                    onDismiss={() => setViewMode("chat")}
                    onExecuted={(results, diffs) =>
                      handlePlanExecuted(m.id, results, diffs)
                    }
                  />
                )}
              </div>
            ))}
          </div>

          {viewMode === "chat" && showTextInput && (
            <form
              onSubmit={submitText}
              className="mt-2.5 flex items-center gap-2 rounded-xl border border-[#272727] bg-[#1F1F1F] p-1.5 focus-within:border-[#56A8C9]"
            >
              <input
                ref={inputRef}
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Chat with Voider about your PC..."
                className="body-2 w-full bg-transparent px-2 text-[#F4F4F5] placeholder-[#71717A] focus:outline-none"
              />
              <button
                type="submit"
                disabled={!query.trim() || phase === "processing"}
                className="button-xs flex items-center gap-1 rounded-lg border border-[#56A8C9]/40 bg-[#56A8C9] text-[#000000] shrink-0 disabled:opacity-40"
              >
                <PaperPlaneTilt size={14} weight="fill" />
                <span>Send</span>
              </button>
            </form>
          )}
        </div>

        {/* Bottom-Centered Compact Animated Voice Pill */}
        <div className="mx-auto flex w-fit min-w-[360px] max-w-full shrink-0 items-center justify-between gap-3 rounded-full border border-[#313131] bg-[#181818] px-4 py-2 shadow-2xl">
          <div className="voider-drag flex items-center gap-2.5">
            <span
              className={`h-2.5 w-2.5 rounded-full transition-colors duration-200 ${
                phase === "listening"
                  ? "bg-[#56A8C9] animate-pulse"
                  : phase === "processing"
                    ? "bg-[#EAB308] animate-pulse"
                    : "bg-[#4ADE80]"
              }`}
            />
            <span className="caption-1 text-[#F4F4F5] shrink-0">
              {phase === "listening"
                ? "Listening"
                : phase === "processing"
                  ? "Analyzing"
                  : "Voider"}
            </span>
          </div>

          <div className="flex h-6 items-center gap-[2px] px-1">
            {Array.from({ length: BAR_COUNT }, (_, i) => (
              <div
                key={i}
                ref={(el) => {
                  barRefs.current[i] = el;
                }}
                className={`h-5 w-[2.5px] rounded-full transition-transform duration-75 ${
                  phase === "listening"
                    ? "bg-[#56A8C9]"
                    : phase === "processing"
                      ? "bg-[#EAB308]/80 animate-pulse"
                      : "bg-[#313131]"
                }`}
                style={{ transform: "scaleY(0.18)" }}
              />
            ))}
          </div>

          <div className="voider-no-drag flex items-center gap-1.5">
            {phase === "listening" ? (
              <button
                type="button"
                onClick={() => stopRecordingAndSubmit(false)}
                title="Finish speaking and send"
                className="flex items-center gap-1 rounded-full border border-[#F87171]/60 bg-[#272727] px-2.5 py-1 caption-2 text-[#F87171] hover:bg-[#313131]"
              >
                <StopCircle size={14} />
                <span>Done</span>
              </button>
            ) : (
              <button
                type="button"
                onClick={() => startListening()}
                disabled={phase === "processing"}
                title="Start voice recording"
                className="flex items-center gap-1 rounded-full border border-[#313131] bg-[#272727] px-2.5 py-1 caption-2 text-[#56A8C9] hover:bg-[#313131] disabled:opacity-40"
              >
                {phase === "processing" ? <Sparkle size={14} /> : <Microphone size={14} />}
                <span>{phase === "processing" ? "Wait" : "Speak"}</span>
              </button>
            )}

            <button
              type="button"
              onClick={() => {
                setViewMode("chat");
                setShowTextInput((v) => !v);
                setTimeout(() => inputRef.current?.focus(), 40);
              }}
              title="Toggle text input"
              className="rounded-full border border-[#272727] bg-[#1F1F1F] p-1.5 text-[#A1A1AA] hover:bg-[#272727] hover:text-white"
            >
              <Keyboard size={14} />
            </button>

            <button
              type="button"
              onClick={() => window.voiderDesktop?.openDashboard()}
              title="Open full Voider dashboard"
              className="rounded-full border border-[#272727] bg-[#1F1F1F] p-1.5 text-[#A1A1AA] hover:bg-[#272727] hover:text-white"
            >
              <ArrowsOutSimple size={14} />
            </button>

            <button
              type="button"
              onClick={() => {
                stopRecordingAndSubmit(true);
                window.voiderDesktop?.hideHud();
              }}
              title="Dismiss (Esc)"
              className="rounded-full border border-[#272727] bg-[#1F1F1F] p-1.5 text-[#A1A1AA] hover:bg-[#272727] hover:text-white"
            >
              <X size={14} />
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
