"use client";
/**
 * Donna — Chat Interface
 * Glassmorphic chat panel with voice-push-to-talk, text input,
 * streaming token display, and language mode selector.
 */

import { useState, useRef, useEffect } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { switchLanguage } from "@/lib/api";
import type { DonnaMessage } from "@/hooks/useWebSocket";

interface ChatProps {
  messages: DonnaMessage[];
  streamBuffer: string;
  isThinking: boolean;
  onSendText: (text: string) => void;
  onStartVoice: () => void;
  onStopVoice: () => void;
  recording: boolean;
  voice: "jarvis" | "edith" | "donna";
  language: string;
  onLanguageChange: (l: "english" | "hindi" | "hinglish") => void;
}

const LANG_OPTIONS = [
  { id: "hinglish" as const, label: "HI/EN" },
  { id: "english"  as const, label: "EN" },
  { id: "hindi"    as const, label: "HI" },
];

export default function ChatInterface({
  messages, streamBuffer, isThinking,
  onSendText, onStartVoice, onStopVoice, recording,
  voice, language, onLanguageChange,
}: ChatProps) {
  const [input, setInput] = useState("");
  const scrollRef = useRef<HTMLDivElement>(null);

  const voiceColour = voice === "jarvis" ? "#0066ff" : voice === "edith" ? "#ec4899" : "#00f5ff";

  const handleSend = () => {
    const text = input.trim();
    if (!text) return;
    onSendText(text);
    setInput("");
  };

  const handleKey = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); handleSend(); }
  };

  // Auto-scroll to bottom
  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages, streamBuffer]);

  const handleLanguage = async (l: "english" | "hindi" | "hinglish") => {
    onLanguageChange(l);
    await switchLanguage(l).catch(() => {});
  };

  return (
    <div className="glass flex flex-col h-full max-h-[500px] w-full">
      {/* Header */}
      <div className="flex items-center justify-between px-3 py-2 border-b border-white/10">
        <span className="text-[10px] font-orbi font-bold glow-text-sm" style={{ color: voiceColour }}>
          COMMAND INTERFACE
        </span>
        {/* Language switcher */}
        <div className="flex gap-1">
          {LANG_OPTIONS.map((opt) => (
            <button
              key={opt.id}
              onClick={() => handleLanguage(opt.id)}
              className={[
                "text-[8px] font-mono px-2 py-0.5 rounded-full border transition-all",
                language === opt.id
                  ? "border-donna-cyan text-donna-cyan bg-donna-cyan/10"
                  : "border-white/15 text-white/40 hover:border-white/30",
              ].join(" ")}
            >
              {opt.label}
            </button>
          ))}
        </div>
      </div>

      {/* Messages */}
      <div ref={scrollRef} className="flex-1 overflow-y-auto p-3 space-y-2 min-h-0">
        <AnimatePresence initial={false}>
          {messages.map((msg, i) => (
            <motion.div
              key={i}
              initial={{ opacity: 0, y: 6 }}
              animate={{ opacity: 1, y: 0 }}
              className={`flex ${msg.role === "user" ? "justify-end" : "justify-start"}`}
            >
              <div
                className={[
                  "max-w-[80%] px-3 py-2 rounded-xl text-xs font-mono leading-relaxed",
                  msg.role === "user"
                    ? "bg-white/10 border border-white/15 text-white/90"
                    : "border text-white/85",
                ].join(" ")}
                style={
                  msg.role === "assistant"
                    ? { borderColor: `${voiceColour}40`, backgroundColor: `${voiceColour}0a` }
                    : {}
                }
              >
                {msg.content}
              </div>
            </motion.div>
          ))}

          {/* Streaming response */}
          {streamBuffer && (
            <motion.div
              key="stream"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              className="flex justify-start"
            >
              <div
                className="max-w-[80%] px-3 py-2 rounded-xl text-xs font-mono leading-relaxed border"
                style={{ borderColor: `${voiceColour}40`, backgroundColor: `${voiceColour}0a`, color: voiceColour }}
              >
                {streamBuffer}▋
              </div>
            </motion.div>
          )}

          {/* Thinking dots */}
          {isThinking && !streamBuffer && (
            <motion.div
              key="thinking"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              className="flex justify-start"
            >
              <div className="px-3 py-2 rounded-xl border border-white/10 flex gap-1 items-center">
                {[0, 1, 2].map((i) => (
                  <span
                    key={i}
                    className="w-1.5 h-1.5 rounded-full animate-bounce"
                    style={{ background: voiceColour, animationDelay: `${i * 0.15}s` }}
                  />
                ))}
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </div>

      {/* Input bar */}
      <div className="border-t border-white/10 p-2 flex items-center gap-2">
        {/* Voice button */}
        <motion.button
          onMouseDown={onStartVoice}
          onMouseUp={onStopVoice}
          onTouchStart={onStartVoice}
          onTouchEnd={onStopVoice}
          whileHover={{ scale: 1.05 }}
          whileTap={{ scale: 0.9 }}
          className={[
            "w-9 h-9 rounded-full border-2 flex items-center justify-center flex-shrink-0 transition-all",
            recording
              ? "animate-pulse-glow border-red-500 bg-red-500/20"
              : "border-donna-cyan/40 bg-donna-cyan/10 hover:border-donna-cyan",
          ].join(" ")}
          title="Hold to speak"
        >
          <span className="text-sm">{recording ? "🔴" : "🎤"}</span>
        </motion.button>

        {/* Text input */}
        <textarea
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={handleKey}
          placeholder="Type a command…"
          rows={1}
          className={[
            "flex-1 bg-transparent border border-white/10 rounded-xl px-3 py-2",
            "text-xs font-mono text-white/80 placeholder:text-white/25",
            "focus:outline-none focus:border-opacity-60 resize-none leading-relaxed",
            "transition-colors",
          ].join(" ")}
          style={{ borderColor: voiceColour } as React.CSSProperties}
        />

        {/* Send button */}
        <motion.button
          onClick={handleSend}
          disabled={!input.trim()}
          whileHover={{ scale: 1.05 }}
          whileTap={{ scale: 0.9 }}
          className={[
            "w-9 h-9 rounded-full border-2 flex items-center justify-center flex-shrink-0 transition-all",
            input.trim()
              ? "border-donna-cyan bg-donna-cyan/20 hover:bg-donna-cyan/30 text-donna-cyan"
              : "border-white/10 text-white/20 cursor-not-allowed",
          ].join(" ")}
        >
          <svg className="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2}>
            <line x1="22" y1="2" x2="11" y2="13" />
            <polygon points="22 2 15 22 11 13 2 9 22 2" />
          </svg>
        </motion.button>
      </div>
    </div>
  );
}
