"use client";
/**
 * Donna — Incoming Call Overlay
 * Full-screen animated WS-triggered holographic call intercept UI.
 */

import { motion, AnimatePresence } from "framer-motion";
import { useEffect, useState } from "react";
import { getWSClient } from "@/lib/wsClient";

interface CallData { caller_name: string; number: string; timestamp: string; }

export default function IncomingCall() {
  const [call, setCall] = useState<CallData | null>(null);
  const [status, setStatus] = useState<"ringing" | "intercepted" | null>(null);

  useEffect(() => {
    const client = getWSClient();
    const remove = client.on("incoming_call", (d) => {
      setCall(d as CallData);
      setStatus("ringing");
    });
    return remove;
  }, []);

  const intercept = () => setStatus("intercepted");
  const dismiss   = () => { setCall(null); setStatus(null); };

  return (
    <AnimatePresence>
      {call && status === "ringing" && (
        <motion.div
          key="call-overlay"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm"
        >
          <motion.div
            initial={{ scale: 0.85, y: 20 }}
            animate={{ scale: 1, y: 0 }}
            exit={{ scale: 0.85, y: 20 }}
            transition={{ type: "spring", stiffness: 300, damping: 25 }}
            className="glass hud-bracket p-6 w-80 text-center"
          >
            {/* Pulse rings */}
            <div className="relative w-20 h-20 mx-auto mb-4">
              {[1, 2, 3].map((i) => (
                <div
                  key={i}
                  className="absolute inset-0 rounded-full border border-donna-cyan pulse-ring"
                  style={{ animationDelay: `${i * 0.4}s` }}
                />
              ))}
              <div className="w-20 h-20 rounded-full bg-donna-cyan/10 border border-donna-cyan flex items-center justify-center text-3xl">
                📞
              </div>
            </div>

            <div className="text-[9px] font-mono text-donna-cyan/60 uppercase tracking-widest mb-1">
              INCOMING CALL
            </div>
            <div className="text-lg font-orbi font-bold glow-text mb-0.5">{call.caller_name}</div>
            <div className="text-xs font-mono text-white/40">{call.number}</div>

            <div className="flex gap-3 mt-5 justify-center">
              <motion.button
                onClick={intercept}
                whileHover={{ scale: 1.05 }}
                whileTap={{ scale: 0.95 }}
                className="px-4 py-2 rounded-xl bg-donna-cyan/20 border border-donna-cyan text-donna-cyan text-xs font-orbi font-bold"
              >
                INTERCEPT
              </motion.button>
              <motion.button
                onClick={dismiss}
                whileHover={{ scale: 1.05 }}
                whileTap={{ scale: 0.95 }}
                className="px-4 py-2 rounded-xl bg-red-500/20 border border-red-500 text-red-400 text-xs font-orbi font-bold"
              >
                DECLINE
              </motion.button>
            </div>
          </motion.div>
        </motion.div>
      )}

      {call && status === "intercepted" && (
        <motion.div
          key="intercepted"
          initial={{ opacity: 0, y: -20 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0 }}
          className="fixed top-4 left-1/2 -translate-x-1/2 z-50"
        >
          <div className="glass px-4 py-2 flex items-center gap-3">
            <span className="w-2 h-2 rounded-full bg-green-400 animate-pulse" />
            <span className="text-xs font-mono text-green-400">
              Donna handling call from {call.caller_name}
            </span>
            <button onClick={dismiss} className="text-white/30 hover:text-white ml-2 text-xs">✕</button>
          </div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
