"use client";
/**
 * Donna — Holographic HUD
 * Glassmorphic overlay panels with real-time system telemetry, health metrics,
 * live transcription, and SVG liquid-glass filter.
 */

import { motion, AnimatePresence } from "framer-motion";
import { useEffect, useState } from "react";
import { fetchSystemMetrics } from "@/lib/api";
import type { HealthData } from "@/hooks/useHealthMonitor";

// ── Types ─────────────────────────────────────────────────────────────────────
interface HUDProps {
  health: HealthData;
  transcription: string;
  streamBuffer: string;
  isThinking: boolean;
  voice: "jarvis" | "edith" | "donna";
  language: string;
  isSpeaking: boolean;
}

interface SystemMetrics {
  cpu_percent: number;
  ram_percent: number;
  disk_percent: number;
  battery: { percent: number; plugged: boolean } | null;
}

// ── Sub-components ────────────────────────────────────────────────────────────

function MeterBar({ value, color = "#00f5ff" }: { value: number; color?: string }) {
  return (
    <div className="meter-bar w-full">
      <div
        className="meter-fill"
        style={{ width: `${Math.min(100, value)}%`, background: `linear-gradient(90deg, #0066ff, ${color})` }}
      />
    </div>
  );
}

function GlassPanel({
  children,
  className = "",
  delay = 0,
}: {
  children: React.ReactNode;
  className?: string;
  delay?: number;
}) {
  return (
    <motion.div
      className={`glass hud-bracket p-3 ${className}`}
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.4, delay, ease: [0.16, 1, 0.3, 1] }}
    >
      {children}
    </motion.div>
  );
}

function Label({ children }: { children: React.ReactNode }) {
  return (
    <span className="text-[9px] font-mono uppercase tracking-widest text-donna-cyan opacity-60">
      {children}
    </span>
  );
}

// ── Top-left: System telemetry ────────────────────────────────────────────────

function SystemPanel({ voice }: { voice: string }) {
  const [metrics, setMetrics] = useState<SystemMetrics | null>(null);

  useEffect(() => {
    const update = async () => {
      try { setMetrics(await fetchSystemMetrics()); } catch { /* backend not ready */ }
    };
    update();
    const id = setInterval(update, 3000);
    return () => clearInterval(id);
  }, []);

  const voiceColour = voice === "jarvis" ? "text-blue-400" : voice === "edith" ? "text-pink-400" : "text-donna-cyan";
  const voiceLabel  = voice === "jarvis" ? "J.A.R.V.I.S" : voice === "edith" ? "E.D.I.T.H" : "DONNA";

  return (
    <GlassPanel className="w-52" delay={0.05}>
      {/* Title */}
      <div className={`font-orbi text-xs font-bold mb-3 glow-text-sm ${voiceColour}`}>
        Donna · {voiceLabel}
      </div>

      {metrics ? (
        <div className="space-y-2">
          {[
            { label: "CPU", value: metrics.cpu_percent },
            { label: "RAM", value: metrics.ram_percent },
            { label: "DISK", value: metrics.disk_percent },
          ].map(({ label, value }) => (
            <div key={label}>
              <div className="flex justify-between mb-1">
                <Label>{label}</Label>
                <span className="text-[9px] font-mono text-white/60">{value.toFixed(0)}%</span>
              </div>
              <MeterBar
                value={value}
                color={value > 80 ? "#f87171" : value > 60 ? "#fbbf24" : "#00f5ff"}
              />
            </div>
          ))}
          {metrics.battery && (
            <div>
              <div className="flex justify-between mb-1">
                <Label>BATTERY</Label>
                <span className="text-[9px] font-mono text-white/60">
                  {metrics.battery.plugged ? "⚡" : "🔋"} {metrics.battery.percent.toFixed(0)}%
                </span>
              </div>
              <MeterBar value={metrics.battery.percent} color="#22c55e" />
            </div>
          )}
        </div>
      ) : (
        <div className="text-[9px] font-mono text-white/30">Connecting to backend…</div>
      )}
    </GlassPanel>
  );
}

// ── Top-right: Health & emotion ───────────────────────────────────────────────

function HealthPanel({ health }: { health: HealthData }) {
  const emotionClass = `emotion-${health.emotion}`;
  const emotionEmoji: Record<string, string> = {
    happy: "😊", sad: "😢", angry: "😠", fear: "😨",
    surprised: "😮", disgust: "🤢", neutral: "😐",
  };
  return (
    <GlassPanel className="w-52" delay={0.1}>
      <div className="font-orbi text-xs font-bold mb-3 glow-text-sm text-donna-cyan">BIOMETRICS</div>

      <div className="space-y-2">
        {/* Emotion */}
        <div className="flex items-center justify-between">
          <Label>MOOD</Label>
          <span className={`text-xs font-mono font-bold ${emotionClass}`}>
            {emotionEmoji[health.emotion] || "😐"} {health.emotion.toUpperCase()}
          </span>
        </div>
        <MeterBar value={health.emotion_confidence * 100} color="#a78bfa" />

        {/* Heart rate */}
        <div className="flex items-center justify-between mt-1">
          <Label>HEART RATE</Label>
          <span className="text-xs font-mono text-red-400">
            ♥ {health.heart_rate} bpm
          </span>
        </div>

        {/* Eye fatigue */}
        <div>
          <div className="flex justify-between mb-1">
            <Label>EYE FATIGUE</Label>
            <span className="text-[9px] font-mono text-white/60">{health.eye_fatigue.toFixed(1)}/10</span>
          </div>
          <MeterBar
            value={health.eye_fatigue * 10}
            color={health.eye_fatigue > 7 ? "#f87171" : "#fbbf24"}
          />
        </div>

        {/* Stress */}
        <div>
          <div className="flex justify-between mb-1">
            <Label>STRESS</Label>
            <span className="text-[9px] font-mono text-white/60">{health.stress_level.toFixed(1)}/10</span>
          </div>
          <MeterBar
            value={health.stress_level * 10}
            color={health.stress_level > 6 ? "#f87171" : "#22c55e"}
          />
        </div>

        {!health.face_detected && (
          <div className="text-[9px] font-mono text-yellow-400/60 text-center mt-1">
            ⚠ No face detected
          </div>
        )}
      </div>
    </GlassPanel>
  );
}

// ── Bottom-centre: Transcription / thinking ───────────────────────────────────

function TranscriptionPanel({
  transcription,
  streamBuffer,
  isThinking,
  isSpeaking,
}: {
  transcription: string;
  streamBuffer: string;
  isThinking: boolean;
  isSpeaking: boolean;
}) {
  return (
    <GlassPanel className="max-w-xl w-full" delay={0.15}>
      <div className="flex items-center gap-2 mb-2">
        <Label>LIVE TRANSCRIPT</Label>
        {isSpeaking && (
          <span className="flex gap-0.5">
            {[...Array(5)].map((_, i) => (
              <span
                key={i}
                className="inline-block w-0.5 bg-donna-cyan rounded-full animate-wave"
                style={{ height: `${8 + i * 3}px`, animationDelay: `${i * 0.1}s` }}
              />
            ))}
          </span>
        )}
        {isThinking && !isSpeaking && (
          <span className="flex gap-1">
            {[0, 1, 2].map((i) => (
              <span
                key={i}
                className="w-1 h-1 rounded-full bg-donna-cyan animate-bounce"
                style={{ animationDelay: `${i * 0.15}s` }}
              />
            ))}
          </span>
        )}
      </div>

      <div className="min-h-[36px] text-sm font-mono text-white/80 leading-relaxed">
        <AnimatePresence mode="wait">
          {streamBuffer ? (
            <motion.span
              key="stream"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              className="text-donna-cyan"
            >
              {streamBuffer}▋
            </motion.span>
          ) : transcription ? (
            <motion.span
              key="transcript"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              className="text-white/70 italic"
            >
              "{transcription}"
            </motion.span>
          ) : (
            <motion.span
              key="idle"
              initial={{ opacity: 0 }}
              animate={{ opacity: 0.3 }}
              className="text-white/30 text-xs"
            >
              Awaiting input…
            </motion.span>
          )}
        </AnimatePresence>
      </div>
    </GlassPanel>
  );
}

// ── Bottom-left: Language badge ───────────────────────────────────────────────

function StatusBadges({ language }: { language: string }) {
  const langLabel: Record<string, string> = {
    hinglish: "HI/EN", english: "EN", hindi: "HI",
  };
  const [time, setTime] = useState("");
  useEffect(() => {
    const fmt = () => new Date().toLocaleTimeString("en-IN", { hour12: false });
    setTime(fmt());
    const id = setInterval(() => setTime(fmt()), 1000);
    return () => clearInterval(id);
  }, []);
  return (
    <GlassPanel className="w-36" delay={0.2}>
      <Label>LANGUAGE</Label>
      <div className="mt-1 text-sm font-orbi font-bold glow-text">
        {langLabel[language] || language.toUpperCase()}
      </div>
      <div className="mt-2 text-[8px] font-mono text-white/30">
        {time}
      </div>
    </GlassPanel>
  );
}

// ── SVG liquid-glass filter ───────────────────────────────────────────────────

function LiquidGlassSVG() {
  return (
    <svg className="absolute w-0 h-0" aria-hidden="true">
      <defs>
        <filter id="liquid-glass">
          <feTurbulence
            type="turbulence"
            baseFrequency="0.015 0.025"
            numOctaves="3"
            seed="2"
            result="noise"
          />
          <feDisplacementMap
            in="SourceGraphic"
            in2="noise"
            scale="6"
            xChannelSelector="R"
            yChannelSelector="G"
          />
        </filter>
      </defs>
    </svg>
  );
}

// ── Main HUD ──────────────────────────────────────────────────────────────────

export default function HolographicHUD({
  health, transcription, streamBuffer, isThinking, voice, language, isSpeaking,
}: HUDProps) {
  return (
    <>
      {/* Scanline overlay */}
      <div className="scan-overlay" />

      {/* SVG liquid-glass filter definition */}
      <LiquidGlassSVG />

      {/* HUD panels */}
      <div className="fixed inset-0 pointer-events-none z-20 p-4 flex flex-col justify-between">
        {/* Row 1: top panels */}
        <div className="flex justify-between items-start">
          <div className="pointer-events-auto">
            <SystemPanel voice={voice} />
          </div>
          <div className="pointer-events-auto">
            <HealthPanel health={health} />
          </div>
        </div>

        {/* Row 3: bottom panels */}
        <div className="flex justify-between items-end pb-2">
          <div className="pointer-events-auto">
            <StatusBadges language={language} />
          </div>
          <div className="pointer-events-auto flex-1 mx-4 max-w-xl">
            <TranscriptionPanel
              transcription={transcription}
              streamBuffer={streamBuffer}
              isThinking={isThinking}
              isSpeaking={isSpeaking}
            />
          </div>
        </div>
      </div>
    </>
  );
}
