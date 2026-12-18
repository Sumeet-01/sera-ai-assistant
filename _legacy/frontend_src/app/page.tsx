"use client";
/**
 * Donna — Main Page
 * Orchestrates the 3D scene, holographic HUD, chat interface,
 * voice selector, health monitor, audio playback, and lip sync.
 */

import { useEffect, useRef, useState, useMemo, useCallback } from "react";
import dynamic from "next/dynamic";
import { motion, AnimatePresence } from "framer-motion";

import HolographicHUD  from "@/components/HolographicHUD";
import ChatInterface   from "@/components/ChatInterface";
import VoiceSelector   from "@/components/VoiceSelector";
import AudioVisualizer from "@/components/AudioVisualizer";
import IncomingCall    from "@/components/IncomingCall";

// Lazy-load heavy modules — only on the client, inside useEffect
const Scene = dynamic(() => import("@/components/Scene"), {
  ssr: false,
  loading: () => <div className="w-full h-full" />,
});

// ── Session ID — computed lazily on the client ───────────────────────────────
function getSessionId(): string {
  if (typeof window === "undefined") return "ssr_session";
  const existing = sessionStorage.getItem("donna_session");
  if (existing) return existing;
  const id = `s_${Math.random().toString(36).slice(2)}`;
  sessionStorage.setItem("donna_session", id);
  return id;
}

// ── Animated background (cyan particles + dark gradient) ─────────────────────
function BackgroundFX({ voice }: { voice: string }) {
  const colour = voice === "jarvis" ? "#0066ff" : voice === "edith" ? "#ec4899" : "#00f5ff";
  return (
    <div className="fixed inset-0 -z-10 overflow-hidden">
      {/* Deep gradient */}
      <div
        className="absolute inset-0"
        style={{
          background: `radial-gradient(ellipse at 20% 50%, ${colour}11 0%, transparent 60%),
                       radial-gradient(ellipse at 80% 20%, #7c3aed11 0%, transparent 50%),
                       linear-gradient(180deg, #050510 0%, #030308 100%)`,
        }}
      />
      {/* Grid */}
      <div
        className="absolute inset-0 opacity-[0.04]"
        style={{
          backgroundImage: `linear-gradient(${colour} 1px, transparent 1px),
                            linear-gradient(90deg, ${colour} 1px, transparent 1px)`,
          backgroundSize: "40px 40px",
        }}
      />
      {/* Ambient glow blobs */}
      <div
        className="absolute w-96 h-96 rounded-full blur-3xl opacity-[0.07] animate-float"
        style={{ background: colour, top: "10%", left: "5%" }}
      />
      <div
        className="absolute w-64 h-64 rounded-full blur-3xl opacity-[0.05] animate-float"
        style={{ background: "#7c3aed", bottom: "15%", right: "8%", animationDelay: "2s" }}
      />
    </div>
  );
}

// ── Main page ─────────────────────────────────────────────────────────────────
export default function HomePage() {
  const [mounted, setMounted]   = useState(false);
  const [voice, setVoice]       = useState<"jarvis" | "edith" | "donna">("donna");
  const [language, setLanguage] = useState<"english" | "hindi" | "hinglish">("hinglish");
  const [showChat, setShowChat] = useState(false);
  const [isSpeaking, setIsSpeaking] = useState(false);
  const [recording, setRecording]   = useState(false);

  // Service state — populated after mount when hooks connect
  const [messages, setMessages]       = useState<{role: "user" | "assistant"; content: string}[]>([]);
  const [streamBuffer, setStreamBuffer] = useState("");
  const [isThinking, setIsThinking]   = useState(false);
  const [transcription, setTranscription] = useState("");
  const [health, setHealth] = useState({
    emotion: "neutral", emotion_confidence: 0.5, heart_rate: 72,
    eye_fatigue: 3, stress_level: 2, speech_energy: "moderate",
    face_detected: false, raw_emotions: {} as Record<string, number>, timestamp: Date.now(),
  });

  // Refs for service instances — initialised lazily in useEffect
  const lipSyncRef  = useRef<any>(null);
  const wsClientRef = useRef<any>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef   = useRef<Blob[]>([]);

  // ── Mount: initialise all services safely ────────────────────────────────
  useEffect(() => {
    setMounted(true);
    let cleanups: (() => void)[] = [];

    (async () => {
      try {
        // 1. LipSync engine
        const { LipSyncEngine } = await import("@/lib/LipSyncEngine");
        lipSyncRef.current = new LipSyncEngine();

        // 2. WebSocket client
        const { getWSClient } = await import("@/lib/wsClient");
        const sessionId = getSessionId();
        const client = getWSClient(sessionId);
        wsClientRef.current = client;

        const removers = [
          client.on("token", (d: unknown) => {
            setIsThinking(false);
            setStreamBuffer((prev: string) => prev + (d as string));
          }),
          client.on("response_done", (d: unknown) => {
            const text = d as string;
            setStreamBuffer("");
            setMessages((prev) => [...prev, { role: "assistant", content: text }]);
          }),
          client.on("audio", (d: unknown) => {
            handleAudioPlayback(d as string);
          }),
          client.on("transcription", (d: unknown) => {
            const t = d as string;
            setTranscription(t);
            setMessages((prev) => [...prev, { role: "user", content: t }]);
          }),
          client.on("thinking", () => setIsThinking(true)),
          client.on("health_update", (d: unknown) => setHealth(d as typeof health)),
        ];
        cleanups.push(...removers);

        const pingInterval = setInterval(() => client.ping(), 15_000);
        client.ping();
        cleanups.push(() => clearInterval(pingInterval));
      } catch (err) {
        console.error("[Donna] Service init error:", err);
      }
    })();

    return () => cleanups.forEach((fn) => fn());
  }, []);

  // ── Audio playback ──────────────────────────────────────────────────────
  const handleAudioPlayback = useCallback((audioB64: string) => {
    if (!audioB64 || !lipSyncRef.current) return;
    try {
      const buf = Uint8Array.from(atob(audioB64), (c) => c.charCodeAt(0)).buffer;
      setIsSpeaking(true);
      lipSyncRef.current.playWAV(buf).catch(() => {});
      const approxMs = (buf.byteLength / 2 / 24000) * 1000 + 500;
      setTimeout(() => setIsSpeaking(false), approxMs);
    } catch { /* ignore decode errors */ }
  }, []);

  // ── Voice push-to-talk handlers ────────────────────────────────────────
  const handleStartVoice = useCallback(async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const recorder = new MediaRecorder(stream, { mimeType: "audio/webm;codecs=opus" });
      chunksRef.current = [];
      recorder.ondataavailable = (e) => { if (e.data.size > 0) chunksRef.current.push(e.data); };
      recorder.start(100);
      recorderRef.current = recorder;
      setRecording(true);
    } catch { /* mic not available */ }
  }, []);

  const handleStopVoice = useCallback(async () => {
    const recorder = recorderRef.current;
    if (!recorder) return;
    return new Promise<void>((resolve) => {
      recorder.onstop = async () => {
        const blob = new Blob(chunksRef.current, { type: "audio/webm" });
        const buf = await blob.arrayBuffer();
        const b64 = btoa(String.fromCharCode(...new Uint8Array(buf)));
        recorder.stream.getTracks().forEach((t) => t.stop());
        setRecording(false);
        wsClientRef.current?.send("voice_input", { audio: b64, language, voice });
        resolve();
      };
      recorder.stop();
    });
  }, [language, voice]);

  const sendText = useCallback((text: string) => {
    setMessages((prev) => [...prev, { role: "user", content: text }]);
    setIsThinking(true);
    wsClientRef.current?.sendChat(text, language, voice);
  }, [language, voice]);

  const voiceAccentColour = voice === "jarvis" ? "#0066ff" : voice === "edith" ? "#ec4899" : "#00f5ff";

  // Show a loading screen until the client is hydrated
  if (!mounted) {
    return (
      <main className="relative w-screen h-screen overflow-hidden select-none bg-black flex items-center justify-center">
        <div className="text-center">
          <div className="text-xs font-mono tracking-[0.4em] text-cyan-400 animate-pulse">
            S · E · R · A
          </div>
          <div className="text-[8px] font-mono text-white/20 mt-2">INITIALISING…</div>
        </div>
      </main>
    );
  }

  return (
    <main className="relative w-screen h-screen overflow-hidden select-none">
      {/* Incoming call overlay (telecom bridge) */}
      <IncomingCall />

      {/* Animated background */}
      <BackgroundFX voice={voice} />

      {/* Full-screen 3D scene */}
      <div className="absolute inset-0">
        <Scene
          lipSync={lipSyncRef.current}
          emotion={health.emotion}
          isSpeaking={isSpeaking}
          voice={voice}
          vrmUrl={undefined}
        />
      </div>

      {/* HUD overlay */}
      <HolographicHUD
        health={health}
        transcription={transcription}
        streamBuffer={streamBuffer}
        isThinking={isThinking}
        voice={voice}
        language={language}
        isSpeaking={isSpeaking}
      />

      {/* ── Left sidebar controls ─────────────────────────────────────── */}
      <div className="fixed left-4 top-1/2 -translate-y-1/2 z-30 flex flex-col gap-3">
        {/* Voice selector */}
        <VoiceSelector current={voice} onChange={setVoice} />

        {/* Audio visualizer */}
        <div className="glass p-2 flex items-center justify-center">
          <AudioVisualizer isSpeaking={isSpeaking} voice={voice} />
        </div>
      </div>

      {/* ── Bottom-right: Chat toggle + quick-action buttons ──────────── */}
      <div className="fixed right-4 bottom-4 z-30 flex flex-col items-end gap-3">
        {/* Chat panel */}
        <AnimatePresence>
          {showChat && (
            <motion.div
              key="chat"
              initial={{ opacity: 0, y: 20, scale: 0.95 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: 20, scale: 0.95 }}
              transition={{ type: "spring", stiffness: 350, damping: 30 }}
              className="w-80 h-[420px]"
            >
              <ChatInterface
                messages={messages}
                streamBuffer={streamBuffer}
                isThinking={isThinking}
                onSendText={(t) => sendText(t)}
                onStartVoice={handleStartVoice}
                onStopVoice={handleStopVoice}
                recording={recording}
                voice={voice}
                language={language}
                onLanguageChange={setLanguage}
              />
            </motion.div>
          )}
        </AnimatePresence>

        {/* Chat toggle button */}
        <motion.button
          onClick={() => setShowChat((v) => !v)}
          whileHover={{ scale: 1.1 }}
          whileTap={{ scale: 0.9 }}
          className={[
            "w-12 h-12 rounded-full border-2 flex items-center justify-center",
            "text-lg transition-all duration-200",
            showChat
              ? "border-donna-cyan bg-donna-cyan/20 text-donna-cyan animate-pulse-glow"
              : "border-white/20 bg-white/5 text-white/60 hover:border-white/40",
          ].join(" ")}
          style={showChat ? { borderColor: voiceAccentColour } : {}}
          title="Toggle chat"
        >
          {showChat ? "✕" : "💬"}
        </motion.button>

        {/* Voice hold-to-talk floating pill */}
        <motion.button
          onMouseDown={handleStartVoice}
          onMouseUp={handleStopVoice}
          onTouchStart={handleStartVoice}
          onTouchEnd={handleStopVoice}
          whileHover={{ scale: 1.05 }}
          whileTap={{ scale: 0.95 }}
          className={[
            "px-4 h-10 rounded-full border-2 flex items-center gap-2 text-xs font-orbi font-bold",
            "transition-all duration-150",
            recording
              ? "border-red-500 bg-red-500/20 text-red-400 animate-pulse-glow"
              : "border-white/25 bg-white/5 text-white/50 hover:border-donna-cyan hover:text-donna-cyan",
          ].join(" ")}
          title="Hold to speak"
        >
          <span className="text-base">{recording ? "🔴" : "🎤"}</span>
          {recording ? "LISTENING…" : "HOLD · SPEAK"}
        </motion.button>
      </div>

      {/* ── Donna wordmark ─────────────────────────────────────────── */}
      <div className="fixed top-4 left-1/2 -translate-x-1/2 z-30 text-center pointer-events-none">
        <div
          className="text-xs font-orbi font-black tracking-[0.4em] glow-text opacity-60"
          style={{ color: voiceAccentColour }}
        >
          S · E · R · A
        </div>
        <div className="text-[7px] font-mono text-white/20 tracking-widest mt-0.5">
          SYNTHETIC EXECUTIVE & RESPONSIVE ASSISTANT
        </div>
      </div>
    </main>
  );
}
