"use client";
/**
 * S.E.R.A — Voice Selector
 * Animated selector to switch between JARVIS, EDITH, and Donna voice profiles.
 */

import { motion } from "framer-motion";
import { switchVoice } from "@/lib/api";

interface VoiceSelectorProps {
  current: "jarvis" | "edith" | "donna";
  onChange: (v: "jarvis" | "edith" | "donna") => void;
}

const VOICES = [
  {
    id: "jarvis" as const,
    label: "J.A.R.V.I.S",
    sub: "British Male",
    colour: "#0066ff",
    glow: "shadow-[0_0_20px_#0066ff88]",
    icon: "🤖",
  },
  {
    id: "edith" as const,
    label: "E.D.I.T.H",
    sub: "American Female",
    colour: "#ec4899",
    glow: "shadow-[0_0_20px_#ec489988]",
    icon: "👓",
  },
  {
    id: "donna" as const,
    label: "DONNA",
    sub: "Warm & Witty",
    colour: "#00f5ff",
    glow: "shadow-[0_0_20px_#00f5ff88]",
    icon: "⚡",
  },
];

export default function VoiceSelector({ current, onChange }: VoiceSelectorProps) {
  const handleSelect = async (v: "jarvis" | "edith" | "donna") => {
    onChange(v);
    await switchVoice(v).catch(() => {});
  };

  return (
    <div className="glass p-3 w-52">
      <div className="text-[9px] font-mono uppercase tracking-widest text-sera-cyan opacity-60 mb-2">
        VOICE PROFILE
      </div>
      <div className="flex flex-col gap-1.5">
        {VOICES.map((v) => {
          const active = current === v.id;
          return (
            <motion.button
              key={v.id}
              onClick={() => handleSelect(v.id)}
              whileHover={{ scale: 1.02 }}
              whileTap={{ scale: 0.97 }}
              className={[
                "relative flex items-center gap-2 px-3 py-2 rounded-xl text-left",
                "border transition-all duration-200",
                active
                  ? `border-[${v.colour}] bg-[${v.colour}]/10 ${v.glow}`
                  : "border-white/10 bg-white/[0.03] hover:border-white/20",
              ].join(" ")}
              style={active ? { borderColor: v.colour, backgroundColor: `${v.colour}15` } : {}}
            >
              {/* Active indicator */}
              {active && (
                <motion.span
                  layoutId="voice-active"
                  className="absolute inset-0 rounded-xl opacity-10"
                  style={{ background: v.colour }}
                  transition={{ type: "spring", stiffness: 400, damping: 30 }}
                />
              )}

              <span className="text-lg">{v.icon}</span>
              <div>
                <div
                  className={`text-[11px] font-orbi font-bold ${active ? "glow-text-sm" : "text-white/70"}`}
                  style={active ? { color: v.colour, textShadow: `0 0 8px ${v.colour}` } : {}}
                >
                  {v.label}
                </div>
                <div className="text-[8px] font-mono text-white/30">{v.sub}</div>
              </div>

              {active && (
                <span className="ml-auto flex gap-0.5">
                  {[...Array(3)].map((_, i) => (
                    <span
                      key={i}
                      className="w-0.5 rounded-full animate-wave"
                      style={{
                        height: `${6 + i * 2}px`,
                        background: v.colour,
                        animationDelay: `${i * 0.1}s`,
                      }}
                    />
                  ))}
                </span>
              )}
            </motion.button>
          );
        })}
      </div>
    </div>
  );
}
