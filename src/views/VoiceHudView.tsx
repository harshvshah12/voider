import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowsOutSimple,
  Keyboard,
  Microphone,
  PaperPlaneTilt,
  Sparkle,
  StopCircle,
  Trash,
  WarningCircle,
  X,
} from "@phosphor-icons/react";
import { api } from "../lib/api";
import type { ChatTurn, NlpResponse } from "../types/voider";
import { ActionPreviewCard } from "../components/ActionPreviewCard";

const BAR_COUNT = 24;

type HudPhase = "idle" | "listening" | "processing" | "result";

interface HudMessage {
  id: string;
  role: "user" | "assistant";
  text: string;
  nlp?: NlpResponse;
}

export const VoiceHudView: React.FC = () => {
  const [phase, setPhase] = useState<HudPhase>("idle");
  const [showTextInput, setShowTextInput] = useState(true);
  const [query, setQuery] = useState("");
  const [messages, setMessages] = useState<HudMessage[]>([]);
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

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages, error, phase]);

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
    messagesRef.current.slice(-6).map((m) => ({
      role: m.role,
      text: m.text,
    }));

  const appendNlpResponse = useCallback((userText: string, res: NlpResponse) => {
    const spoken = res.transcript?.trim() || userText.trim() || "Analyzed live PC state";
    setMessages((prev) => [
      ...prev,
      { id: `u_${Date.now()}`, role: "user", text: spoken },
      { id: `a_${Date.now() + 1}`, role: "assistant", text: res.answer, nlp: res },
    ]);
    setPhase("result");
  }, []);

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
          setError("Audio clip was too short. Click Mic and speak, or type your problem below.");
          return;
        }
        setPhase("processing");
        try {
          const res = await api.nlpVoice(blob, "audio/webm", buildHistory());
          appendNlpResponse(res.transcript || "[Voice Message]", res);
        } catch (err) {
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

        // Sensitive adaptive threshold so normal speaking volume always registers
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

        // Allow natural 2.6s pauses while explaining a problem; timeout after 12s of total silence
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
      setError("Microphone unavailable or blocked. Type your problem directly below.");
      setTimeout(() => inputRef.current?.focus(), 40);
    }
  }, [appendNlpResponse, cleanupAudioGraph, stopRecordingAndSubmit]);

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
  }, [cleanupAudioGraph, startListening, stopRecordingAndSubmit]);

  const submitText = async (e: React.FormEvent) => {
    e.preventDefault();
    const q = query.trim();
    if (!q || phase === "processing") return;
    setQuery("");
    setError(null);
    setPhase("processing");
    try {
      const res = await api.nlpQuery(q, buildHistory());
      appendNlpResponse(q, res);
    } catch (err) {
      setPhase("result");
      setError(err instanceof Error ? err.message : "Failed to analyze request.");
    }
  };

  return (
    <div className="flex h-screen w-full flex-col justify-end bg-transparent p-3">
      <div className="flex max-h-full w-full flex-col gap-2">
        {/* Scrollable Conversational Diagnosis & Recommendations Panel */}
        <div className="flex max-h-[440px] flex-col rounded-2xl border border-[#313131] bg-[#141414]/95 p-3.5 shadow-2xl backdrop-blur-md">
          <div className="mb-2 flex items-center justify-between gap-2 border-b border-[#272727] pb-2">
            <div className="flex items-center gap-2">
              <span className="h-2 w-2 rounded-full bg-[#4ADE80]" />
              <span className="caption-1 text-[#F4F4F5]">
                Voider Diagnostic Assistant
              </span>
              <span className="rounded border border-[#272727] bg-[#1F1F1F] px-2 py-0.5 caption-2 text-[#A1A1AA]">
                Read-Only Analysis · Confirm Before Apply
              </span>
            </div>
            {messages.length > 0 && (
              <button
                type="button"
                onClick={() => setMessages([])}
                title="Clear conversation"
                className="rounded-lg border border-[#272727] bg-[#1F1F1F] p-1.5 text-[#A1A1AA] hover:text-white"
              >
                <Trash size={13} />
              </button>
            )}
          </div>

          <div ref={scrollRef} className="flex-1 space-y-3 overflow-y-auto pr-1">
            {messages.length === 0 && !error && (
              <div className="rounded-xl border border-[#272727] bg-[#181818] p-3">
                <p className="body-2 text-[#F4F4F5]">
                  Explain what is happening on your PC (e.g.,{" "}
                  <span className="text-[#56A8C9]">
                    "My laptop is lagging and C: drive is almost full"
                  </span>{" "}
                  or{" "}
                  <span className="text-[#56A8C9]">
                    "Games are stuttering"
                  </span>
                  ).
                </p>
                <p className="caption-2 mt-1 text-[#A1A1AA]">
                  Voider inspects your live telemetry, logs, and caches read-only, explains the root cause, and lets you accept or skip each recommendation.
                </p>
              </div>
            )}

            {messages.map((m) => (
              <div key={m.id} className="space-y-2">
                {m.role === "user" ? (
                  <div className="ml-auto max-w-[85%] rounded-xl border border-[#56A8C9]/30 bg-[#182228] px-3 py-2">
                    <div className="caption-2 text-[#56A8C9]">You</div>
                    <div className="body-2 text-[#F4F4F5]">{m.text}</div>
                  </div>
                ) : (
                  <div className="rounded-xl border border-[#272727] bg-[#181818] p-3 space-y-2.5">
                    <div className="flex items-center justify-between gap-2">
                      <span className="caption-1 text-[#56A8C9]">Voider Analysis</span>
                      {m.nlp && (
                        <span className="font-mono caption-2 tabular-nums text-[#71717A]">
                          {m.nlp.latency_ms} ms
                        </span>
                      )}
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

                    {m.nlp?.action_plan && (
                      <ActionPreviewCard
                        plan={m.nlp.action_plan}
                        onDismiss={() => {
                          setMessages((prev) =>
                            prev.map((item) =>
                              item.id === m.id && item.nlp
                                ? { ...item, nlp: { ...item.nlp, action_plan: null } }
                                : item
                            )
                          );
                        }}
                        onExecuted={() => {
                          // Keep the card visible so the user sees Before/After diffs
                        }}
                      />
                    )}
                  </div>
                )}
              </div>
            ))}

            {error && (
              <div className="flex items-center gap-2 rounded-lg border border-[#F87171]/40 bg-[#1F1F1F] p-3 caption-2 text-[#F87171]">
                <WarningCircle size={16} className="shrink-0" />
                <span>{error}</span>
              </div>
            )}
          </div>

          {showTextInput && (
            <form
              onSubmit={submitText}
              className="mt-2.5 flex items-center gap-2 rounded-xl border border-[#272727] bg-[#1F1F1F] p-1.5 focus-within:border-[#56A8C9]"
            >
              <input
                ref={inputRef}
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Describe your PC issue or ask for a check..."
                className="body-2 w-full bg-transparent px-2 text-[#F4F4F5] placeholder-[#71717A] focus:outline-none"
              />
              <button
                type="submit"
                disabled={!query.trim() || phase === "processing"}
                className="button-xs flex items-center gap-1 rounded-lg border border-[#56A8C9]/40 bg-[#56A8C9] text-[#000000] shrink-0 disabled:opacity-40"
              >
                <PaperPlaneTilt size={14} weight="fill" />
                <span>Analyze</span>
              </button>
            </form>
          )}
        </div>

        {/* Bottom-Centered Compact Animated Voice Pill */}
        <div className="mx-auto flex w-fit min-w-[360px] max-w-full items-center justify-between gap-3 rounded-full border border-[#313131] bg-[#181818] px-4 py-2 shadow-2xl">
          <div className="voider-drag flex items-center gap-2.5">
            <span
              className={`h-2.5 w-2.5 rounded-full transition-colors duration-300 ${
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
                title="Finish speaking and analyze"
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
