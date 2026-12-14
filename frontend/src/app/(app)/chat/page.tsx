"use client";

import { useState, useRef, useEffect, useCallback } from "react";
import { motion, AnimatePresence } from "framer-motion";
import ReactMarkdown from "react-markdown";
import dynamic from "next/dynamic";
import { useBehaviorStore } from "@/store/behaviorStore";
import { MODE_STORAGE_KEY, authHeaders, getApiToken, seraApi } from "@/lib/api";
import {
  Send, Mic, Loader2, ShieldAlert, Check, X,
} from "lucide-react";

// 3D avatar loads client-side only (no SSR for WebGL).
const AvatarScene = dynamic(() => import("@/components/avatar/AvatarScene"), {
  ssr: false,
  loading: () => (
    <div className="flex h-full w-full items-center justify-center">
      <div className="h-24 w-24 animate-pulse rounded-full bg-cyan-500/20 blur-xl" />
    </div>
  ),
});

interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  timestamp: number;
  metadata?: {
    model?: string;
    provider?: string;
    latency_ms?: number;
    intent?: string;
    approval_required?: {
      id: string;
      action_type: string;
      risk_level: string;
      description: string;
    };
  };
}

function emotionToGesture(emotion: string): string {
  const map: Record<string, string> = {
    JOY: 'JOY_LIFT',
    CONCERN: 'CONCERN_LEAN',
    THINKING: 'THINK_TILT',
    FOCUSED: 'SPEAK_EMPHASIS',
    WARM: 'IDLE_NOD',
  };
  return map[emotion] ?? 'IDLE_NOD';
}

export default function ChatPage() {
  const [messages, setMessages]           = useState<Message[]>([]);
  const [input, setInput]                 = useState("");
  const [isLoading, setIsLoading]         = useState(false);
  const [isStreaming, setIsStreaming]     = useState(false);
  const [streamingContent, setStreamingContent] = useState("");
  const [wsConnected, setWsConnected]     = useState(false);
  const [ollamaStatus, setOllamaStatus]   = useState<"checking" | "connected" | "disconnected">("checking");
  const [isRecording, setIsRecording]     = useState(false);
  const [persona, setPersona]             = useState("donna");
  const [language, setLanguage]           = useState("english");
  const [voiceOptions, setVoiceOptions]   = useState<{ id: string; label: string; tts_voice: string }[]>([
    { id: "jarvis", label: "JARVIS", tts_voice: "am_adam" },
    { id: "edith", label: "EDITH", tts_voice: "af_sarah" },
    { id: "donna", label: "DONNA", tts_voice: "af_bella" },
  ]);
  const [languageOptions, setLanguageOptions] = useState<{ id: string; label: string }[]>([
    { id: "english", label: "English" },
    { id: "hinglish", label: "Hinglish" },
    { id: "hindi", label: "हिन्दी" },
  ]);

  const messagesEndRef  = useRef<HTMLDivElement>(null);
  const inputRef        = useRef<HTMLTextAreaElement>(null);
  const wsRef           = useRef<WebSocket | null>(null);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const audioChunksRef  = useRef<BlobPart[]>([]);
  const sessionId       = useRef(crypto.randomUUID());
  const ttsAbortRef     = useRef<AbortController | null>(null);
  const speakBufferRef  = useRef("");
  const speakQueueRef   = useRef<string[]>([]);
  const speakBusyRef    = useRef(false);

  // Persona/language refs (stable inside WS callbacks).
  const personaRef = useRef(persona);
  const languageRef = useRef(language);
  useEffect(() => { personaRef.current = persona; }, [persona]);
  useEffect(() => { languageRef.current = language; }, [language]);

  // Load voice + language options from backend (fallbacks pre-set above).
  useEffect(() => {
    const load = async () => {
      try {
        const apiUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
        const res = await fetch(`${apiUrl}/api/v1/voices`, { headers: authHeaders() });
        if (!res.ok) return;
        const d = await res.json();
        if (Array.isArray(d.voices) && d.voices.length > 0) setVoiceOptions(d.voices);
        if (Array.isArray(d.languages) && d.languages.length > 0) setLanguageOptions(d.languages);
      } catch { /* keep fallbacks */ }
    };
    load();
  }, []);

  const { setState }    = useBehaviorStore();
  const requestInterrupt = useBehaviorStore((s) => s.requestInterrupt);
  const isSpeaking      = useBehaviorStore((s) => s.isSpeaking);
  const agentState      = useBehaviorStore((s) => s.state);
  const pendingApprovals = useBehaviorStore((s) => s.pendingApprovals);
  const removePendingApproval = useBehaviorStore((s) => s.removePendingApproval);
  const addPendingApproval = useBehaviorStore((s) => s.addPendingApproval);

  // Auto-scroll on new messages
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, streamingContent]);

  // Check Ollama status
  useEffect(() => {
    const check = async () => {
      try {
        const res = await fetch(`${process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"}/health`, { headers: authHeaders() });
        const d = await res.json();
        setOllamaStatus(d.services?.ollama?.status === "connected" ? "connected" : "disconnected");
      } catch { setOllamaStatus("disconnected"); }
    };
    check();
    const t = setInterval(check, 30000);
    return () => clearInterval(t);
  }, []);

  // ── Progressive voice output (streaming TTS) ─────────────────────────────
  // Tokens arrive via WS; each complete sentence is sent to TTS immediately
  // so S.E.R.A. starts talking while the rest is still being written.
  // Voice resolution happens server-side from persona + language.

  const fetchSpeakChunk = useCallback(async (text: string, signal: AbortSignal) => {
    try {
      const apiUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
      const form = new FormData();
      form.append("text", text);
      form.append("persona", personaRef.current);
      form.append("language", languageRef.current);

      const res = await fetch(`${apiUrl}/api/v1/perception/tts/sync`, {
        method: "POST", body: form, signal, headers: authHeaders(),
      });
      if (!res.ok || signal.aborted) return;
      const data = await res.json();
      if (data.audio && !signal.aborted) {
        window.dispatchEvent(new CustomEvent("play-sera-voice", {
          detail: { fullSyncPayload: data },
        }));
      }
    } catch (e: any) {
      if (e?.name !== "AbortError") console.error('[S.E.R.A. Chat] chunk TTS error:', e);
    } finally {
      speakBusyRef.current = false;
      pumpSpeakQueue();
    }
  }, []);

  const pumpSpeakQueue = useCallback(() => {
    if (speakBusyRef.current) return;
    const next = speakQueueRef.current.shift();
    if (!next || !ttsAbortRef.current) return;
    speakBusyRef.current = true;
    void fetchSpeakChunk(next, ttsAbortRef.current.signal);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fetchSpeakChunk]);

  const queueSpeakText = useCallback((text: string) => {
    const clean = text.trim();
    if (!clean || !ttsAbortRef.current || ttsAbortRef.current.signal.aborted) return;
    speakQueueRef.current.push(clean);
    pumpSpeakQueue();
  }, [pumpSpeakQueue]);

  /** Split complete sentences off the streaming buffer and queue them. */
  const speakStreamingText = useCallback((token: string) => {
    speakBufferRef.current += token;
    const buf = speakBufferRef.current;
    // Complete sentence: ends with . ! ? (optionally quoted) followed by
    // whitespace+capital, or a newline. Minimum 12 chars to avoid fragments.
    const re = /(.{12,}?[.!?]["']?(?:\s+(?=[A-Z0-9"\u0900-\u097F])|\n+\s*|\s*$))/g;
    let match: RegExpExecArray | null;
    let consumed = 0;
    let guard = 0;
    while ((match = re.exec(buf)) !== null && guard < 20) {
      guard += 1;
      const sentence = match[1].trim();
      if (sentence.length >= 12) {
        queueSpeakText(sentence);
        consumed = match.index + match[1].length;
      } else {
        break;
      }
    }
    if (consumed > 0) speakBufferRef.current = buf.slice(consumed);
    // Safety cap: if buffer grows huge without sentence breaks (code etc.),
    // speak it in 280-char slices at clause boundaries.
    if (speakBufferRef.current.length > 420) {
      const long = speakBufferRef.current;
      const cut = Math.max(
        long.lastIndexOf(", ", 280),
        long.lastIndexOf("; ", 280),
        long.lastIndexOf(" — ", 280),
      );
      const slice = (cut > 120 ? long.slice(0, cut + 1) : long.slice(0, 280)).trim();
      if (slice) queueSpeakText(slice);
      speakBufferRef.current = cut > 120 ? long.slice(cut + 1) : long.slice(280);
    }
  }, [queueSpeakText]);

  /** Speak whatever is left in the buffer at end of stream. */
  const flushSpeakBuffer = useCallback(() => {
    const rest = speakBufferRef.current.trim();
    speakBufferRef.current = "";
    if (rest.length >= 4) queueSpeakText(rest);
  }, [queueSpeakText]);

  /** Reset speech pipeline for a new user message (aborts stale audio). */
  const resetSpeech = useCallback(() => {
    ttsAbortRef.current?.abort();
    ttsAbortRef.current = new AbortController();
    speakBufferRef.current = "";
    speakQueueRef.current = [];
    speakBusyRef.current = false;
    requestInterrupt();
  }, [requestInterrupt]);

  // Legacy full-text entry (HTTP fallback path reuses chunking below).
  const triggerVoice = useCallback(async (text: string) => {
    // Split the complete response into speakable chunks and queue them.
    speakBufferRef.current = "";
    const parts = text.match(/.{24,}?[.!?]["']?(?:\s+|\n+|$)|.+$/g) ?? [text];
    for (const part of parts) {
      const clean = part.trim();
      if (clean.length >= 4) queueSpeakText(clean);
    }
  }, [queueSpeakText]);

  // ── WebSocket ──────────────────────────────────────────────────────────────
  useEffect(() => {
    const apiUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
    const devUserId = "00000000-0000-0000-0000-000000000001";
    const token = getApiToken();
    const wsUrl  = apiUrl.replace("http", "ws") + `/ws/${devUserId}`
      + (token ? `?token=${encodeURIComponent(token)}` : "");
    let cancelled = false;

    const appendAssistant = (content: string) =>
      setMessages((p) => [...p, {
        id: crypto.randomUUID(), role: "assistant" as const,
        content, timestamp: Date.now(),
      }]);

    const connect = () => {
      if (cancelled) return;
      try {
        const ws = new WebSocket(wsUrl);
        wsRef.current = ws;

        ws.onopen = () => {
          setWsConnected(true);
          // Apply the safety mode chosen on the Settings page.
          try {
            const mode = window.localStorage.getItem(MODE_STORAGE_KEY);
            if (mode === "supervised" || mode === "autopilot" || mode === "lockdown") {
              ws.send(JSON.stringify({ type: "set_mode", mode }));
            }
          } catch { /* ignore */ }
        };

        ws.onmessage = (event) => {
          const data = JSON.parse(event.data);

          if (data.event === "token") {
            setIsStreaming(true);
            setStreamingContent((p) => p + data.data);
            // Progressive speech: speak each complete sentence as it arrives.
            speakStreamingText(data.data);
            // Don't set SPEAKING from streaming — voice player handles it
          } else if (data.event === "response_done") {
            setIsStreaming(false);
            setIsLoading(false);
            setState("IDLE");
            setMessages((p) => [
              ...p,
              {
                id: crypto.randomUUID(),
                role: "assistant",
                content: data.data,
                timestamp: Date.now(),
                metadata: data.metadata,
              },
            ]);
            setStreamingContent("");
            // Flush any remaining partial sentence for speech. The full text
            // was already spoken progressively — do NOT re-speak it.
            flushSpeakBuffer();
            // Fallback: structured approval in metadata (the dedicated
            // approval_required event below is the primary path).
            const approval = data.metadata?.approval_required;
            if (approval?.id) {
              addPendingApproval({
                id: approval.id,
                action_type: approval.action_type ?? "tool",
                description: approval.description ?? String(data.data).slice(0, 200),
                risk_level: approval.risk_level ?? "high",
              });
            }
          } else if (data.event === "approval_required") {
            const a = data.data ?? {};
            if (a.id) {
              addPendingApproval({
                id: a.id,
                action_type: a.action_type ?? "tool",
                description: a.description ?? "",
                risk_level: a.risk_level ?? "high",
              });
            }
          } else if (data.event === "approval_executed") {
            if (data.data?.id) removePendingApproval(data.data.id);
          } else if (data.event === "denied") {
            removePendingApproval(data.data);
            appendAssistant("_Understood — I won't run that action._");
          } else if (data.event === "approval_failed") {
            removePendingApproval(data.data);
            appendAssistant("⚠️ That approval request is no longer valid (already handled). Nothing was run.");
          } else if (data.event === "thinking") {
            setIsLoading(true);
            setState("THINKING");
          } else if (data.event === "emotion_update") {
            // Forward to avatar gesture system via window event.
            const emotion = data.data?.emotion ?? data.data;
            if (emotion) {
              window.dispatchEvent(new CustomEvent("sera-gesture", {
                detail: { gesture: emotionToGesture(String(emotion)) },
              }));
            }
          } else if (data.event === "gesture_hint") {
            const gesture = data.data?.gesture;
            if (gesture) {
              window.dispatchEvent(new CustomEvent("sera-gesture", { detail: { gesture } }));
            }
          } else if (data.event === "executing") {
            setState("EXECUTING");
          } else if (data.event === "approved") {
            removePendingApproval(data.data);
          } else if (data.event === "error") {
            setIsLoading(false);
            setIsStreaming(false);
            setState("WARNING");
            setTimeout(() => setState("IDLE"), 3000);
          }
        };

        ws.onclose = () => {
          setWsConnected(false);
          // Do not resurrect the socket after unmount (zombie reconnect).
          if (!cancelled) setTimeout(connect, 3000);
        };
        ws.onerror = () => ws.close();
      } catch {
        if (!cancelled) setTimeout(connect, 3000);
      }
    };
    connect();
    return () => {
      cancelled = true;
      wsRef.current?.close();
    };
  }, []);  // eslint-disable-line react-hooks/exhaustive-deps

  // ── Restore the most recent saved conversation (if any) ───────────────────
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const { sessions } = await seraApi.getSessions();
        const latest = sessions?.[0];
        if (!latest?.id) return;
        const { messages: saved } = await seraApi.getMessages(latest.id);
        if (cancelled || !saved?.length) return;
        sessionId.current = latest.id;
        setMessages(saved
          .filter((m) => m.role === "user" || m.role === "assistant")
          .map((m) => ({
            id: crypto.randomUUID(),
            role: m.role as "user" | "assistant",
            content: m.content,
            timestamp: m.created_at ? Date.parse(m.created_at) || Date.now() : Date.now(),
            metadata: m.metadata,
          })));
      } catch { /* backend offline — keep the fresh session */ }
    })();
    return () => { cancelled = true; };
  }, []);

  // ── Shell actions: New Chat reset + Search (⌘K) focus ─────────────────────
  useEffect(() => {
    const onNewChat = () => {
      resetSpeech();
      setMessages([]);
      setInput("");
      setStreamingContent("");
      setIsLoading(false);
      setIsStreaming(false);
      setState("IDLE");
      sessionId.current = crypto.randomUUID();
    };
    const onFocus = () => inputRef.current?.focus();
    window.addEventListener("sera-new-chat", onNewChat);
    window.addEventListener("sera-focus-input", onFocus);
    return () => {
      window.removeEventListener("sera-new-chat", onNewChat);
      window.removeEventListener("sera-focus-input", onFocus);
    };
  }, [resetSpeech, setState]);

  // ── Send text message ──────────────────────────────────────────────────────
  const devUserId = "00000000-0000-0000-0000-000000000001";

  const sendMessage = useCallback(async () => {
    const text = input.trim();
    if (!text || isLoading) return;

    resetSpeech();

    setMessages((p) => [
      ...p,
      { id: crypto.randomUUID(), role: "user", content: text, timestamp: Date.now() },
    ]);
    setInput("");
    setIsLoading(true);
    setState("THINKING");

    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({
        type: "chat", text, session_id: sessionId.current,
        persona: personaRef.current, language: languageRef.current,
      }));
    } else {
      // HTTP fallback
      try {
        const apiUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
        const res = await fetch(`${apiUrl}/api/v1/chat`, {
          method: "POST",
          headers: { "Content-Type": "application/json", ...authHeaders() },
          body: JSON.stringify({
            message: text, session_id: sessionId.current, user_id: devUserId,
            persona: personaRef.current, language: languageRef.current,
          }),
        });
        const d = await res.json();
        setMessages((p) => [
          ...p,
          { id: crypto.randomUUID(), role: "assistant", content: d.response || "No response", timestamp: Date.now(), metadata: d.metadata },
        ]);
        setState("IDLE");
        if (d.metadata?.approval_required?.id) {
          const a = d.metadata.approval_required;
          addPendingApproval({
            id: a.id, action_type: a.action_type ?? "tool",
            description: a.description ?? d.response?.slice(0, 200) ?? "",
            risk_level: a.risk_level ?? "high",
          });
        }
        if (d.response) triggerVoice(d.response);
      } catch (e) {
        console.error(e);
        setState("WARNING");
        setTimeout(() => setState("IDLE"), 3000);
      } finally {
        setIsLoading(false);
      }
    }
  }, [input, isLoading, resetSpeech, setState, addPendingApproval, triggerVoice]);



  // ── Voice input (STT via mic) ─────────────────────────────────────────────
  const toggleRecording = async () => {
    if (isSpeaking) {
      requestInterrupt();
      await new Promise(r => setTimeout(r, 150));
    }

    if (isRecording) {
      mediaRecorderRef.current?.stop();
      setIsRecording(false);
      setState("THINKING");
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mr = new MediaRecorder(stream, { mimeType: "audio/webm" });
      mediaRecorderRef.current = mr;
      audioChunksRef.current   = [];

      mr.ondataavailable = (e) => { if (e.data.size > 0) audioChunksRef.current.push(e.data); };
      mr.onstop = async () => {
        stream.getTracks().forEach(t => t.stop());
        const blob = new Blob(audioChunksRef.current, { type: "audio/webm" });
        setState("THINKING");

        try {
          const apiUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
          const form   = new FormData();
          form.append("file", blob, "voice.webm");
          form.append("language", languageRef.current === "english" ? "en" : "hi");
          const res  = await fetch(`${apiUrl}/api/v1/perception/stt`, { method: "POST", body: form, headers: authHeaders() });
          const data = await res.json();
          if (data.text?.trim()) {
            setInput(data.text.trim());
            // Auto-send after STT
            resetSpeech();
            setMessages(p => [...p, { id: crypto.randomUUID(), role: "user", content: data.text.trim(), timestamp: Date.now() }]);
            setIsLoading(true);
            setState("THINKING");
            if (wsRef.current?.readyState === WebSocket.OPEN) {
              wsRef.current.send(JSON.stringify({
                type: "chat", text: data.text.trim(), session_id: sessionId.current,
                persona: personaRef.current, language: languageRef.current,
              }));
              setInput("");
            }
          } else {
            setState("IDLE");
          }
        } catch (e) {
          console.error("STT error:", e);
          setState("WARNING");
          setTimeout(() => setState("IDLE"), 3000);
        } finally {
          setIsLoading(false);
        }
      };

      mr.start();
      setIsRecording(true);
      setState("LISTENING");
    } catch (err) {
      console.error("Mic denied:", err);
      setState("WARNING");
      setTimeout(() => setState("IDLE"), 3000);
    }
  };

  // ── Approval actions ─────────────────────────────────────────────────────
  // Never fake the outcome locally: the backend consumes the approval,
  // executes (or discards) the stored tool call, and replies with
  // approval_executed/denied + a real response_done summary.
  const handleApproval = useCallback((id: string, approved: boolean) => {
    removePendingApproval(id);
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({
        type: approved ? "approve" : "deny",
        request_id: id,
      }));
      return;
    }
    setMessages((p) => [
      ...p,
      {
        id: crypto.randomUUID(),
        role: "assistant",
        content: "⚠️ Chat connection is closed, so your decision was not sent and nothing was run. Reconnect and ask again.",
        timestamp: Date.now(),
      },
    ]);
  }, [removePendingApproval]);

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendMessage(); }
  };

  // ── State label for UI ─────────────────────────────────────────────────────
  const stateLabel: Record<string, string> = {
    IDLE:      "I am listening.",
    LISTENING: "Listening...",
    THINKING:  "Thinking...",
    SPEAKING:  "Speaking...",
    EXECUTING: "Executing...",
    WARNING:   "Something went wrong.",
    SLEEPING:  "Sleeping.",
  };

  return (
    <div className="flex h-full w-full flex-col bg-black md:flex-row">

      {/* ── 3D Avatar panel ── */}
      <div
        className="relative h-[34%] w-full shrink-0 border-b border-white/10 md:h-auto md:w-[38%] md:min-w-[300px] md:border-b-0 md:border-r"
        style={{
          background: "radial-gradient(ellipse 90% 70% at 50% 40%, rgba(8,47,73,0.5), #000 75%)",
        }}
      >
        <AvatarScene />
        {/* State label overlay */}
        <div style={{ position: "absolute", top: 18, left: 0, right: 0, textAlign: "center", pointerEvents: "none" }}>
          <p style={{ fontSize: 11, fontWeight: 600, color: "rgba(255,255,255,0.4)", letterSpacing: "0.14em" }}>S.E.R.A.</p>
          <AnimatePresence mode="wait">
            <motion.p
              key={agentState}
              initial={{ opacity: 0, y: 4 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -4 }}
              transition={{ duration: 0.3 }}
              style={{ marginTop: 4, fontSize: 13, color: "rgba(255,255,255,0.6)", letterSpacing: "0.02em" }}
            >
              {stateLabel[agentState] || ""}
            </motion.p>
          </AnimatePresence>
        </div>
        {/* Status dots overlay */}
        <div style={{
          position: "absolute", bottom: 14, left: 0, right: 0,
          display: "flex", gap: 16, justifyContent: "center",
          fontSize: 11, color: "rgba(255,255,255,0.35)", fontWeight: 500, letterSpacing: "0.06em",
        }}>
          <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <span style={{ width: 6, height: 6, borderRadius: "50%", background: ollamaStatus === "connected" ? "#4ade80" : "#f87171", display: "inline-block" }} />
            Local Compute
          </span>
          <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <span style={{ width: 6, height: 6, borderRadius: "50%", background: wsConnected ? "#4ade80" : "#f87171", display: "inline-block" }} />
            Neural Link
          </span>
        </div>
      </div>

      {/* ── Conversation panel ── */}
      <div className="flex min-h-0 min-w-0 flex-1 flex-col">

      <header style={{ padding: "20px 24px 14px", borderBottom: "1px solid rgba(255,255,255,0.07)", flexShrink: 0 }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
          <p style={{ fontSize: 11, fontWeight: 600, color: "rgba(255,255,255,0.4)", letterSpacing: "0.1em" }}>CONVERSATION</p>
          {/* Voice persona switcher */}
          <div style={{ display: "flex", gap: 6 }}>
            {voiceOptions.map((v) => (
              <button
                key={v.id}
                onClick={() => { resetSpeech(); setPersona(v.id); }}
                title={`${v.label} voice`}
                style={{
                  fontSize: 10, fontWeight: 700, letterSpacing: "0.08em",
                  padding: "5px 11px", borderRadius: 20, cursor: "pointer",
                  border: persona === v.id ? "1px solid rgba(103,232,249,0.6)" : "1px solid rgba(255,255,255,0.12)",
                  background: persona === v.id ? "rgba(103,232,249,0.14)" : "transparent",
                  color: persona === v.id ? "#a5f3fc" : "rgba(255,255,255,0.45)",
                  transition: "all 0.2s",
                }}
              >
                {v.label}
              </button>
            ))}
          </div>
        </div>
        {/* Language switcher */}
        <div style={{ display: "flex", gap: 6, marginTop: 10 }}>
          {languageOptions.map((l) => (
            <button
              key={l.id}
              onClick={() => { resetSpeech(); setLanguage(l.id); }}
              title={`${l.label}`}
              style={{
                fontSize: 10, fontWeight: 600, letterSpacing: "0.04em",
                padding: "4px 10px", borderRadius: 20, cursor: "pointer",
                border: language === l.id ? "1px solid rgba(74,222,128,0.6)" : "1px solid rgba(255,255,255,0.1)",
                background: language === l.id ? "rgba(74,222,128,0.12)" : "transparent",
                color: language === l.id ? "#bbf7d0" : "rgba(255,255,255,0.4)",
                transition: "all 0.2s",
              }}
            >
              {l.label}
            </button>
          ))}
        </div>
        <AnimatePresence mode="wait">
          <motion.p
            key={agentState}
            initial={{ opacity: 0, y: 4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -4 }}
            transition={{ duration: 0.3 }}
            style={{ marginTop: 8, fontSize: 13, color: "rgba(255,255,255,0.55)", letterSpacing: "0.02em" }}
          >
            {stateLabel[agentState] || ""}
          </motion.p>
        </AnimatePresence>
      </header>

      <div style={{ flex: 1, overflowY: "auto", padding: "24px", display: "flex", flexDirection: "column", gap: 10 }}>
        <div style={{ width: "100%", maxWidth: 840, margin: "0 auto", display: "flex", flexDirection: "column", gap: 10 }}>
              {messages.map((msg) => (
                <motion.div
                  key={msg.id}
                  initial={{ opacity: 0, y: 6, filter: "blur(4px)" }}
                  animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
                  transition={{ duration: 0.35 }}
                  style={{ display: "flex", justifyContent: msg.role === "user" ? "flex-end" : "flex-start" }}
                >
                  <div style={{
                    maxWidth: "88%",
                    background: msg.role === "user" ? "rgba(255,255,255,0.1)" : "rgba(255,255,255,0.05)",
                    border: "1px solid rgba(255,255,255,0.07)",
                    borderRadius: msg.role === "user" ? "18px 18px 4px 18px" : "18px 18px 18px 4px",
                    padding: "10px 14px",
                    fontSize: 13,
                    lineHeight: 1.55,
                    color: "rgba(255,255,255,0.88)",
                  }}>
                    {msg.role === "user" ? (
                      <p>{msg.content}</p>
                    ) : (
                      <div className="sera-markdown">
                        <ReactMarkdown>{msg.content}</ReactMarkdown>
                      </div>
                    )}
                    {msg.metadata?.model && msg.role === "assistant" && (
                      <p style={{ fontSize: 10, color: "rgba(255,255,255,0.3)", marginTop: 6 }}>
                        {msg.metadata.model}
                      </p>
                    )}
                  </div>
                </motion.div>
              ))}

              {/* Streaming */}
              {isStreaming && streamingContent && (
                <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} style={{ display: "flex" }}>
                  <div style={{
                    maxWidth: "88%",
                    background: "rgba(255,255,255,0.05)",
                    border: "1px solid rgba(255,255,255,0.07)",
                    borderRadius: "18px 18px 18px 4px",
                    padding: "10px 14px",
                    fontSize: 13, lineHeight: 1.55, color: "rgba(255,255,255,0.88)",
                  }}>
                    <div className="sera-markdown">
                      <ReactMarkdown>{streamingContent}</ReactMarkdown>
                    </div>
                    <span style={{ display: "inline-block", width: 2, height: 14, background: "rgba(255,255,255,0.8)", animation: "pulse 1s infinite", marginLeft: 2, verticalAlign: "middle" }} />
                  </div>
                </motion.div>
              )}

              {/* Loading dots */}
              {isLoading && !isStreaming && (
                <div style={{ display: "flex", gap: 5, padding: "8px 4px" }}>
                  {[0, 1, 2].map(i => (
                    <motion.span key={i}
                      style={{ width: 6, height: 6, borderRadius: "50%", background: "rgba(255,255,255,0.4)", display: "inline-block" }}
                      animate={{ opacity: [0.3, 1, 0.3], y: [0, -4, 0] }}
                      transition={{ duration: 0.8, delay: i * 0.15, repeat: Infinity }}
                    />
                  ))}
                </div>
              )}

              <div ref={messagesEndRef} style={{ height: 8 }} />
        </div>
      </div>

      <div style={{
        padding: "14px 24px 20px", borderTop: "1px solid rgba(255,255,255,0.07)", flexShrink: 0,
      }}>
        <div style={{ maxWidth: 680, margin: "0 auto", display: "flex", alignItems: "flex-end", gap: 10 }}>

          {/* Text input box */}
          <div style={{
            flex: 1,
            background: "rgba(255,255,255,0.06)",
            backdropFilter: "blur(24px)",
            border: "1px solid rgba(255,255,255,0.1)",
            borderRadius: 28,
            display: "flex", alignItems: "flex-end", overflow: "hidden",
            transition: "border-color 0.2s",
          }}>
            <textarea
              ref={inputRef}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="Ask S.E.R.A. anything..."
              style={{
                flex: 1, background: "transparent", border: "none", outline: "none",
                fontSize: 14, padding: "14px 18px",
                resize: "none", minHeight: 52, maxHeight: 180,
                color: "rgba(255,255,255,0.9)",
                fontFamily: "inherit", lineHeight: 1.5,
                caretColor: "white",
              }}
              rows={1}
              onInput={(e) => {
                const t = e.target as HTMLTextAreaElement;
                t.style.height = "auto";
                t.style.height = Math.min(t.scrollHeight, 180) + "px";
              }}
            />

            {/* Mic button */}
            <button
              onClick={toggleRecording}
              title={isRecording ? "Stop recording" : "Voice input"}
              style={{
                padding: "12px 14px",
                background: isRecording ? "rgba(239,68,68,0.2)" : "transparent",
                border: "none", cursor: "pointer",
                color: isRecording ? "#f87171" : "rgba(255,255,255,0.45)",
                transition: "all 0.2s",
                display: "flex", alignItems: "center",
              }}
            >
              {isRecording
                ? <div style={{ width: 18, height: 18, borderRadius: 4, background: "#f87171", animation: "pulse 1s infinite" }} />
                : <Mic size={18} />
              }
            </button>
          </div>

          {/* Send button */}
          <button
            onClick={sendMessage}
            disabled={(!input.trim() && !isLoading) || isLoading}
            style={{
              width: 52, height: 52, borderRadius: "50%", border: "none",
              background: input.trim() ? "white" : "rgba(255,255,255,0.1)",
              color: input.trim() ? "black" : "rgba(255,255,255,0.3)",
              cursor: input.trim() ? "pointer" : "default",
              display: "flex", alignItems: "center", justifyContent: "center",
              transition: "all 0.2s",
              flexShrink: 0,
            }}
          >
            {isLoading && !isStreaming
              ? <Loader2 size={20} style={{ animation: "spin 1s linear infinite" }} />
              : <Send size={18} />
            }
          </button>
        </div>
      </div>

      {/* Approval modal */}
      <AnimatePresence>
        {pendingApprovals.length > 0 && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            style={{
              position: "fixed", inset: 0, zIndex: 50,
              background: "rgba(0,0,0,0.6)", backdropFilter: "blur(4px)",
              display: "flex", alignItems: "center", justifyContent: "center", padding: 20,
            }}
          >
            <motion.div
              initial={{ opacity: 0, y: 12, scale: 0.97 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: 8, scale: 0.98 }}
              transition={{ duration: 0.25 }}
              style={{
                width: "100%", maxWidth: 440,
                background: "rgba(20,20,28,0.95)",
                border: "1px solid rgba(251,191,36,0.3)",
                borderRadius: 16, padding: 22,
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 12 }}>
                <ShieldAlert size={20} color="#fbbf24" />
                <p style={{ fontSize: 14, fontWeight: 600, color: "rgba(255,255,255,0.92)" }}>
                  Approval required
                </p>
              </div>
              {pendingApprovals.map((a) => (
                <div key={a.id} style={{ marginBottom: 14 }}>
                  <p style={{ fontSize: 12, color: "rgba(255,255,255,0.55)", marginBottom: 4 }}>
                    {a.action_type} · risk: {a.risk_level} · {a.id.slice(0, 8)}
                  </p>
                  <p style={{ fontSize: 13, color: "rgba(255,255,255,0.85)", lineHeight: 1.5 }}>
                    {a.description}
                  </p>
                  <div style={{ display: "flex", gap: 10, marginTop: 14 }}>
                    <button
                      onClick={() => handleApproval(a.id, true)}
                      style={{
                        flex: 1, display: "flex", alignItems: "center", justifyContent: "center", gap: 6,
                        background: "white", color: "black", border: "none", borderRadius: 10,
                        padding: "10px 0", fontSize: 13, fontWeight: 600, cursor: "pointer",
                      }}
                    >
                      <Check size={15} /> Approve
                    </button>
                    <button
                      onClick={() => handleApproval(a.id, false)}
                      style={{
                        flex: 1, display: "flex", alignItems: "center", justifyContent: "center", gap: 6,
                        background: "rgba(255,255,255,0.08)", color: "rgba(255,255,255,0.85)",
                        border: "1px solid rgba(255,255,255,0.12)", borderRadius: 10,
                        padding: "10px 0", fontSize: 13, fontWeight: 600, cursor: "pointer",
                      }}
                    >
                      <X size={15} /> Deny
                    </button>
                  </div>
                </div>
              ))}
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>

      </div>{/* end conversation panel */}
    </div>
  );
}
