"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  AlertCircle,
  LogOut,
  Mic,
  MicOff,
  PhoneOff,
  RefreshCw,
  Send,
  Volume2,
  Zap,
} from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { AudioCaptureManager, AudioPlaybackManager } from "@/lib/audio";
import { formatPaise } from "@/lib/api";
import type { AuthUser } from "@/lib/auth";
import { cn } from "@/lib/utils";
import { VoiceWebSocketClient } from "@/lib/ws";
import type {
  ConnectionState,
  PendingTransactionDraft,
  ServerEvent,
  ToolActivityItem,
  TranscriptEntry,
} from "@/types/voice";

const SAMPLE_PROMPTS = [
  "Namaste, aaj ka hisaab shuru karein?",
  "Ramesh ka 500 udhaar likh do... nahi, 800 kar do aur 10 Maggi stock se kam kar do.",
  "Suresh Patel kanakkula 300 roobai kadan ezhuthu, apram 3 Tata uppu stock-la irunthu kammi pannu.",
];

function formatTime(): string {
  return new Date().toLocaleTimeString("en-IN", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

function createId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `${Date.now()}-${Math.random().toString(36).slice(2, 9)}`;
}

export interface VoiceAssistantProps {
  user?: AuthUser | null;
  onLogout?: () => void;
  onStateChange?: () => void;
}

export function VoiceAssistant({
  user,
  onLogout,
  onStateChange,
}: VoiceAssistantProps = {}) {
  const [connectionState, setConnectionState] =
    useState<ConnectionState>("disconnected");
  const [sessionId, setSessionId] = useState<string>("");
  const [modelName, setModelName] = useState<string>("gemini-3.8-live");
  const [voiceName, setVoiceName] = useState<string>("Aoede");
  const [muted, setMuted] = useState<boolean>(false);
  const [micLevel, setMicLevel] = useState<number>(0);
  const [latestLatencyMs, setLatestLatencyMs] = useState<number | null>(null);
  const [turnCount, setTurnCount] = useState<number>(0);
  const [interruptionCount, setInterruptionCount] = useState<number>(0);
  const [wasJustInterrupted, setWasJustInterrupted] = useState<boolean>(false);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [textDraft, setTextDraft] = useState<string>("");
  const [transcripts, setTranscripts] = useState<TranscriptEntry[]>([]);
  const [pendingTx, setPendingTx] = useState<PendingTransactionDraft | null>(null);
  const [toolActivity, setToolActivity] = useState<ToolActivityItem[]>([]);
  const [approvalNotice, setApprovalNotice] = useState<string | null>(null);

  const wsRef = useRef<VoiceWebSocketClient | null>(null);
  const captureRef = useRef<AudioCaptureManager | null>(null);
  const playbackRef = useRef<AudioPlaybackManager | null>(null);
  const intendedActiveRef = useRef<boolean>(false);
  const reconnectTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const transcriptContainerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const container = transcriptContainerRef.current;
    if (!container || transcripts.length === 0) {
      return;
    }
    // Pin scroll strictly inside the chat container; scrollIntoView() would scroll the outer page too.
    container.scrollTop = container.scrollHeight;
  }, [transcripts]);

  const appendOrUpdateTranscript = useCallback(
    (role: "user" | "assistant", chunk: string, finished: boolean) => {
      if (!chunk && !finished) {
        return;
      }
      setTranscripts((prev) => {
        const next = [...prev];
        const last = next[next.length - 1];
        if (last && last.role === role && !last.finished) {
          next[next.length - 1] = {
            ...last,
            text: `${last.text}${chunk}`.trimStart(),
            finished,
          };
          return next;
        }
        if (!chunk) {
          return prev;
        }
        next.push({
          id: createId(),
          role,
          text: chunk.trimStart(),
          finished,
          timestamp: formatTime(),
        });
        return next;
      });
    },
    []
  );

  const finalizeLatestAssistant = useCallback((interrupted = false) => {
    setTranscripts((prev) => {
      const next = [...prev];
      for (let i = next.length - 1; i >= 0; i--) {
        if (next[i].role === "assistant" && !next[i].finished) {
          next[i] = { ...next[i], finished: true, interrupted };
          break;
        }
      }
      return next;
    });
  }, []);

  const cleanupResources = useCallback(async () => {
    if (reconnectTimerRef.current) {
      clearTimeout(reconnectTimerRef.current);
      reconnectTimerRef.current = null;
    }
    if (wsRef.current) {
      wsRef.current.disconnect();
      wsRef.current = null;
    }
    if (captureRef.current) {
      await captureRef.current.stop();
      captureRef.current = null;
    }
    if (playbackRef.current) {
      await playbackRef.current.close();
      playbackRef.current = null;
    }
    setMicLevel(0);
    setMuted(false);
  }, []);

  useEffect(() => {
    return () => {
      intendedActiveRef.current = false;
      void cleanupResources();
    };
  }, [cleanupResources]);

  const handleServerEvent = useCallback(
    (event: ServerEvent) => {
      switch (event.type) {
        case "session_status":
          setConnectionState(event.status);
          if (event.model) setModelName(event.model);
          if (event.voice) setVoiceName(event.voice);
          if (event.status === "connected") {
            setErrorBanner(null);
          }
          break;

        case "input_transcript":
          appendOrUpdateTranscript("user", event.text, event.finished);
          break;

        case "output_transcript":
          setWasJustInterrupted(false);
          appendOrUpdateTranscript("assistant", event.text, event.finished);
          break;

        case "interrupted":
          playbackRef.current?.interrupt();
          finalizeLatestAssistant(true);
          setInterruptionCount((c) => c + 1);
          setWasJustInterrupted(true);
          break;

        case "latency":
          setLatestLatencyMs(event.first_audio_ms);
          break;

        case "turn_complete":
          finalizeLatestAssistant(false);
          setTurnCount((c) => c + 1);
          onStateChange?.();
          break;

        case "tool_event":
          setToolActivity((prev) => [
            {
              id: createId(),
              tool: event.tool,
              status: event.status,
              timestamp: formatTime(),
            },
            ...prev.slice(0, 7),
          ]);
          break;

        case "pending_tx":
          setPendingTx(event.pending_tx);
          break;

        case "pending_tx_status":
          setPendingTx((prev) =>
            prev && prev.pending_id === event.pending_id
              ? { ...prev, status: event.status, version: event.version }
              : prev
          );
          break;

        case "state_sync":
          setPendingTx(null);
          onStateChange?.();
          break;

        case "approval_resolved":
          setApprovalNotice(
            event.spoken_notice ||
              `Approval request ${event.status.toLowerCase()}.`
          );
          setPendingTx(null);
          onStateChange?.();
          break;

        case "whatsapp_notice":
          setApprovalNotice(event.message);
          onStateChange?.();
          break;

        case "error":
          setErrorBanner(event.message);
          break;
      }
    },
    [appendOrUpdateTranscript, finalizeLatestAssistant, onStateChange]
  );

  const startSession = useCallback(async () => {
    await cleanupResources();
    setErrorBanner(null);
    intendedActiveRef.current = true;

    const newSessionId = createId();
    setSessionId(newSessionId);
    setConnectionState("connecting");

    const playback = new AudioPlaybackManager();
    playbackRef.current = playback;
    try {
      await playback.init();
    } catch {
      // Playback will retry lazily on first audio chunk if AudioContext was blocked
    }

    const capture = new AudioCaptureManager();
    captureRef.current = capture;

    const socket = new VoiceWebSocketClient(newSessionId, {
      onEvent: handleServerEvent,
      onAudio: (pcm24k) => {
        playbackRef.current?.enqueuePcm24k(pcm24k);
      },
      onSocketError: () => {
        setErrorBanner("WebSocket connection encountered an error.");
      },
      onSocketClose: (wasClean) => {
        if (intendedActiveRef.current && !wasClean) {
          setConnectionState("reconnecting");
          reconnectTimerRef.current = setTimeout(() => {
            if (intendedActiveRef.current) {
              void startSession();
            }
          }, 1500);
        } else if (!intendedActiveRef.current) {
          setConnectionState("disconnected");
        }
      },
    });

    wsRef.current = socket;
    socket.connect();

    try {
      await capture.start(
        (pcmBuffer) => {
          wsRef.current?.sendPcm16k(pcmBuffer);
        },
        (rms) => {
          setMicLevel(Math.min(1, rms * 6));
        }
      );
    } catch (err) {
      const msg =
        err instanceof Error
          ? err.message
          : "Microphone access was denied or unavailable.";
      setErrorBanner(
        `Microphone unavailable (${msg}). You can still send text commands below.`
      );
    }
  }, [cleanupResources, handleServerEvent]);

  const stopSession = useCallback(async () => {
    intendedActiveRef.current = false;
    await cleanupResources();
    setConnectionState("disconnected");
  }, [cleanupResources]);

  const toggleMute = useCallback(() => {
    const next = !muted;
    setMuted(next);
    captureRef.current?.setMuted(next);
    if (next) {
      wsRef.current?.sendJson({ type: "audio_stream_end" });
    }
  }, [muted]);

  const sendTextCommand = useCallback(
    (rawText: string) => {
      const text = rawText.trim();
      if (!text || connectionState !== "connected") return;
      appendOrUpdateTranscript("user", text, true);
      wsRef.current?.sendJson({ type: "text_input", text });
      setTextDraft("");
    },
    [appendOrUpdateTranscript, connectionState]
  );

  const statusBadge = useMemo(() => {
    switch (connectionState) {
      case "connected":
        return { label: "Connected", variant: "success" as const };
      case "connecting":
        return { label: "Connecting", variant: "warning" as const };
      case "reconnecting":
        return { label: "Reconnecting", variant: "warning" as const };
      case "error":
        return { label: "Error", variant: "danger" as const };
      default:
        return { label: "Disconnected", variant: "neutral" as const };
    }
  }, [connectionState]);

  const isSessionActive =
    connectionState === "connected" ||
    connectionState === "connecting" ||
    connectionState === "reconnecting";

  return (
    <div className="bg-background text-foreground">
      {/* Top Bar */}
      <header className="border-b border-border bg-card">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-4 py-3.5 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-primary text-sm font-bold text-primary-foreground">
              KV
            </div>
            <div>
              <h1 className="text-base font-semibold leading-tight">
                Khata Voice
              </h1>
              <p className="text-xs text-muted-foreground">
                Real-Time Kirana Voice Assistant &amp; Store Ledger
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="neutral">
              {modelName} · {voiceName}
            </Badge>
            <Badge variant={statusBadge.variant}>
              <span
                className={cn(
                  "h-1.5 w-1.5 rounded-full",
                  connectionState === "connected" && "bg-emerald-600",
                  (connectionState === "connecting" ||
                    connectionState === "reconnecting") &&
                    "bg-amber-600",
                  connectionState === "error" && "bg-rose-600",
                  (connectionState === "disconnected" ||
                    connectionState === "closed") &&
                    "bg-slate-400"
                )}
              />
              {statusBadge.label}
            </Badge>
            <Badge variant="neutral">
              <Zap className="h-3 w-3 text-emerald-700" />
              {latestLatencyMs !== null
                ? `${Math.round(latestLatencyMs)} ms`
                : "Latency —"}
            </Badge>
            {user && (
              <>
                <Badge variant={user.role === "OWNER" ? "success" : "neutral"}>
                  {user.name} · {user.role}
                </Badge>
                {onLogout && (
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => {
                      void stopSession();
                      onLogout();
                    }}
                  >
                    <LogOut className="h-3.5 w-3.5" />
                    Sign Out
                  </Button>
                )}
              </>
            )}
          </div>
        </div>
      </header>

      {/* Main Content */}
      <div className="mx-auto grid max-w-6xl grid-cols-1 gap-6 px-4 py-6 sm:px-6 lg:grid-cols-12">
        {/* Voice & Transcript Column */}
        <section className="space-y-4 lg:col-span-8">
          {errorBanner && (
            <div
              role="alert"
              className="flex items-start justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-900"
            >
              <div className="flex items-start gap-2.5">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-700" />
                <span>{errorBanner}</span>
              </div>
              <Button
                size="sm"
                variant="outline"
                onClick={() => void startSession()}
              >
                <RefreshCw className="h-3.5 w-3.5" />
                Reconnect
              </Button>
            </div>
          )}

          {/* Large Microphone Controls */}
          <Card>
            <CardContent className="flex flex-col items-center justify-between gap-5 py-6 sm:flex-row">
              <div className="flex items-center gap-4">
                <button
                  type="button"
                  onClick={() =>
                    isSessionActive ? toggleMute() : void startSession()
                  }
                  aria-label={
                    !isSessionActive
                      ? "Start voice session"
                      : muted
                      ? "Unmute microphone"
                      : "Mute microphone"
                  }
                  className={cn(
                    "flex h-16 w-16 shrink-0 items-center justify-center rounded-full border-2 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-900 focus-visible:ring-offset-2",
                    !isSessionActive &&
                      "border-emerald-700 bg-primary text-primary-foreground hover:bg-emerald-800",
                    isSessionActive &&
                      !muted &&
                      "border-emerald-600 bg-emerald-50 text-emerald-800 hover:bg-emerald-100",
                    isSessionActive &&
                      muted &&
                      "border-amber-500 bg-amber-50 text-amber-800 hover:bg-amber-100"
                  )}
                >
                  {!isSessionActive || !muted ? (
                    <Mic className="h-7 w-7" />
                  ) : (
                    <MicOff className="h-7 w-7" />
                  )}
                </button>

                <div>
                  <div className="flex items-center gap-2">
                    <p className="text-base font-semibold">
                      {!isSessionActive
                        ? "Start Hindi / Hinglish / Tamil Voice Session"
                        : muted
                        ? "Microphone Muted"
                        : "Listening — Speak Naturally"}
                    </p>
                    {wasJustInterrupted && (
                      <Badge variant="warning">Playback Interrupted</Badge>
                    )}
                  </div>
                  <p className="mt-0.5 text-sm text-muted-foreground">
                    {!isSessionActive
                      ? "Tap the mic to stream 16 kHz PCM audio directly to Gemini Live."
                      : "You can interrupt or correct yourself mid-sentence anytime."}
                  </p>

                  {/* Mic activity meter */}
                  <div className="mt-2.5 flex items-center gap-2">
                    <span className="text-xs text-muted-foreground">Mic</span>
                    <div className="h-2 w-40 overflow-hidden rounded-full bg-slate-200">
                      <div
                        className="h-full bg-emerald-600 transition-all duration-75"
                        style={{
                          width: `${Math.round(
                            (isSessionActive && !muted ? micLevel : 0) * 100
                          )}%`,
                        }}
                      />
                    </div>
                  </div>
                </div>
              </div>

              <div className="flex shrink-0 items-center gap-2">
                {!isSessionActive ? (
                  <Button size="lg" onClick={() => void startSession()}>
                    <Mic className="h-4 w-4" />
                    Connect Voice
                  </Button>
                ) : (
                  <>
                    <Button variant="outline" onClick={toggleMute}>
                      {muted ? (
                        <>
                          <Mic className="h-4 w-4" /> Unmute
                        </>
                      ) : (
                        <>
                          <MicOff className="h-4 w-4" /> Mute
                        </>
                      )}
                    </Button>
                    <Button
                      variant="destructive"
                      onClick={() => void stopSession()}
                    >
                      <PhoneOff className="h-4 w-4" />
                      End
                    </Button>
                  </>
                )}
              </div>
            </CardContent>
          </Card>

          {approvalNotice && (
            <div className="flex items-center justify-between gap-3 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900">
              <span>{approvalNotice}</span>
              <button
                type="button"
                onClick={() => setApprovalNotice(null)}
                className="text-xs font-medium underline"
              >
                Dismiss
              </button>
            </div>
          )}

          {pendingTx && (
            <Card className="border-amber-300 bg-amber-50/50">
              <CardHeader className="flex-row items-center justify-between space-y-0 border-amber-200 py-3">
                <CardTitle className="text-amber-950">
                  Pending Transaction · v{pendingTx.version}
                </CardTitle>
                <Badge
                  variant={
                    pendingTx.status === "CONFIRMED"
                      ? "success"
                      : pendingTx.status === "REQUIRES_APPROVAL" ||
                        pendingTx.requires_approval
                      ? "danger"
                      : "warning"
                  }
                >
                  {pendingTx.status}
                </Badge>
              </CardHeader>
              <CardContent className="space-y-1.5 py-3 text-sm">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-medium">
                    {pendingTx.customer_name || "Inventory Adjustment"}
                  </span>
                  {pendingTx.credit_delta_paise !== 0 && (
                    <span className="font-semibold">
                      {pendingTx.credit_delta_paise > 0 ? "+ Udhaar " : "Payment "}
                      {formatPaise(Math.abs(pendingTx.credit_delta_paise))}
                    </span>
                  )}
                </div>
                {pendingTx.items.length > 0 && (
                  <p className="text-xs text-slate-700">
                    Items:{" "}
                    {pendingTx.items
                      .map((it) => `${it.product_name} (${it.qty_delta})`)
                      .join(", ")}
                  </p>
                )}
              </CardContent>
            </Card>
          )}

          {/* Live Transcript Feed */}
          <Card>
            <CardHeader className="flex-row items-center justify-between space-y-0">
              <CardTitle>Live Conversation Transcript</CardTitle>
              <span className="text-xs text-muted-foreground">
                {transcripts.length} messages
              </span>
            </CardHeader>
            <CardContent className="space-y-4">
              <div
                ref={transcriptContainerRef}
                className="h-80 space-y-3 overflow-y-auto rounded-lg border border-border bg-slate-50 p-4"
              >
                {transcripts.length === 0 ? (
                  <div className="flex h-full flex-col items-center justify-center text-center text-sm text-muted-foreground">
                    <Volume2 className="mb-2 h-6 w-6 text-slate-400" />
                    <p className="font-medium text-slate-700">
                      No conversation yet
                    </p>
                    <p className="mt-1 max-w-md text-xs">
                      Connect voice and speak in Hindi or Hinglish, e.g.{" "}
                      <em>
                        &ldquo;Ramesh ka 500 udhaar likh do... nahi, 800 kar
                        do&rdquo;
                      </em>
                      .
                    </p>
                  </div>
                ) : (
                  transcripts.map((item) => (
                    <div
                      key={item.id}
                      className={cn(
                        "flex flex-col",
                        item.role === "user" ? "items-end" : "items-start"
                      )}
                    >
                      <div className="mb-1 flex items-center gap-2 text-[11px] text-muted-foreground">
                        <span className="font-medium">
                          {item.role === "user" ? "Shopkeeper" : "Khata Voice"}
                        </span>
                        <span>{item.timestamp}</span>
                        {item.interrupted && (
                          <span className="font-medium text-amber-700">
                            · Interrupted
                          </span>
                        )}
                      </div>
                      <div
                        className={cn(
                          "max-w-[85%] rounded-xl px-3.5 py-2.5 text-sm leading-relaxed",
                          item.role === "user"
                            ? "bg-primary text-primary-foreground"
                            : "border border-border bg-card text-foreground"
                        )}
                      >
                        {item.text}
                        {!item.finished && (
                          <span className="ml-1 inline-block h-3 w-1 animate-pulse bg-current align-middle" />
                        )}
                      </div>
                    </div>
                  ))
                )}
              </div>

              {/* Text Input Fallback & Quick Prompts */}
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  sendTextCommand(textDraft);
                }}
                className="flex gap-2"
              >
                <input
                  type="text"
                  value={textDraft}
                  onChange={(e) => setTextDraft(e.target.value)}
                  disabled={connectionState !== "connected"}
                  placeholder={
                    connectionState === "connected"
                      ? "Type a Hindi / Hinglish test command..."
                      : "Connect voice session first to send commands..."
                  }
                  className="h-10 flex-1 rounded-lg border border-border bg-card px-3 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-slate-900 disabled:bg-slate-100"
                />
                <Button
                  type="submit"
                  disabled={
                    connectionState !== "connected" || !textDraft.trim()
                  }
                >
                  <Send className="h-4 w-4" />
                  Send
                </Button>
              </form>

              <div className="flex flex-wrap gap-2">
                {SAMPLE_PROMPTS.map((prompt) => (
                  <button
                    key={prompt}
                    type="button"
                    disabled={connectionState !== "connected"}
                    onClick={() => sendTextCommand(prompt)}
                    className="rounded-lg border border-border bg-slate-50 px-2.5 py-1.5 text-left text-xs text-slate-700 transition-colors hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {prompt}
                  </button>
                ))}
              </div>
            </CardContent>
          </Card>
        </section>

        {/* Right Diagnostics Column */}
        <aside className="space-y-4 lg:col-span-4">
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Activity className="h-4 w-4 text-emerald-700" />
                Session Telemetry
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-3 text-sm">
              <div className="flex items-center justify-between border-b border-border pb-2">
                <span className="text-muted-foreground">Session ID</span>
                <span className="font-mono text-xs">
                  {sessionId ? sessionId.slice(0, 12) : "—"}
                </span>
              </div>
              <div className="flex items-center justify-between border-b border-border pb-2">
                <span className="text-muted-foreground">Audio Uplink</span>
                <span className="font-medium">16 kHz PCM s16le</span>
              </div>
              <div className="flex items-center justify-between border-b border-border pb-2">
                <span className="text-muted-foreground">Audio Downlink</span>
                <span className="font-medium">24 kHz PCM s16le</span>
              </div>
              <div className="flex items-center justify-between border-b border-border pb-2">
                <span className="text-muted-foreground">Completed Turns</span>
                <span className="font-semibold">{turnCount}</span>
              </div>
              <div className="flex items-center justify-between border-b border-border pb-2">
                <span className="text-muted-foreground">Barge-In Interrupts</span>
                <span className="font-semibold">{interruptionCount}</span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-muted-foreground">Last First-Audio</span>
                <span className="font-semibold">
                  {latestLatencyMs !== null
                    ? `${Math.round(latestLatencyMs)} ms`
                    : "—"}
                </span>
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Agent Tool Calls</CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 text-xs">
              {toolActivity.length === 0 ? (
                <p className="text-muted-foreground">
                  No tool calls executed in this session yet.
                </p>
              ) : (
                toolActivity.map((item) => (
                  <div
                    key={item.id}
                    className="flex items-center justify-between rounded-md border border-border px-2.5 py-1.5"
                  >
                    <span className="font-mono text-[11px]">{item.tool}</span>
                    <Badge
                      variant={
                        item.status === "completed"
                          ? "success"
                          : item.status === "error" || item.status === "canceled"
                          ? "danger"
                          : "neutral"
                      }
                    >
                      {item.status}
                    </Badge>
                  </div>
                ))
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Supported Voice Commands</CardTitle>
            </CardHeader>
            <CardContent className="space-y-2.5 text-xs text-muted-foreground">
              <p>
                <span className="font-medium text-foreground">Credit + Stock:</span>{" "}
                &ldquo;Ramesh ka 500 udhaar likh do, aur 5 Maggi kam kar do.&rdquo;
              </p>
              <p>
                <span className="font-medium text-foreground">Mid-sentence fix:</span>{" "}
                &ldquo;500... nahi, 800 kar do.&rdquo;
              </p>
              <p>
                <span className="font-medium text-foreground">Barge-in:</span>{" "}
                Interrupt anytime while Khata Voice is speaking.
              </p>
            </CardContent>
          </Card>
        </aside>
      </div>
    </div>
  );
}
