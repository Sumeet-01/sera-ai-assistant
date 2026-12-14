"use client";

import { useEffect, useState } from "react";
import { Settings as SettingsIcon, Key, Palette, Shield, ShieldCheck, ShieldAlert } from "lucide-react";
import { motion } from "framer-motion";
import { MODE_STORAGE_KEY, getApiToken } from "@/lib/api";

type Mode = "supervised" | "autopilot" | "lockdown";

const MODES: { id: Mode; label: string; blurb: string; icon: typeof Shield }[] = [
  {
    id: "supervised", label: "Supervised", icon: Shield,
    blurb: "High-risk actions (terminal, clicks, typing) ask you first. Recommended.",
  },
  {
    id: "autopilot", label: "Autopilot", icon: ShieldCheck,
    blurb: "Only critical actions (running generated skills) ask first. Everything else runs immediately.",
  },
  {
    id: "lockdown", label: "Lockdown", icon: ShieldAlert,
    blurb: "Every tool action asks first — including reads and searches.",
  },
];

export default function SettingsPage() {
  const [mode, setMode] = useState<Mode>("supervised");
  const [tokenConfigured, setTokenConfigured] = useState(false);

  useEffect(() => {
    try {
      const saved = window.localStorage.getItem(MODE_STORAGE_KEY);
      if (saved === "supervised" || saved === "autopilot" || saved === "lockdown") setMode(saved);
    } catch { /* ignore */ }
    setTokenConfigured(Boolean(getApiToken()));
  }, []);

  const chooseMode = (next: Mode) => {
    setMode(next);
    try { window.localStorage.setItem(MODE_STORAGE_KEY, next); } catch { /* ignore */ }
    window.dispatchEvent(new CustomEvent("sera-mode-changed", { detail: { mode: next } }));
  };

  return (
    <div className="p-6 max-w-3xl mx-auto overflow-y-auto h-full">
      <h1 className="text-2xl font-bold text-sera-text flex items-center gap-3 mb-8">
        <SettingsIcon className="w-6 h-6 text-sera-muted" />
        Settings
      </h1>

      <div className="space-y-6">
        {/* API Configuration */}
        <motion.div
          className="glass-card p-6"
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.1 }}
        >
          <h2 className="text-lg font-semibold flex items-center gap-2 mb-4">
            <Key className="w-4 h-4 text-sera-accent" />
            API Configuration
          </h2>
          <div className="space-y-4">
            <div>
              <label className="block text-sm text-sera-muted mb-1.5">
                Backend URL
              </label>
              <input
                className="sera-input"
                defaultValue={process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"}
                readOnly
              />
            </div>
            <p className="text-xs text-sera-muted">
              API keys and service credentials are managed server-side via environment variables.
              See <code className="text-sera-cyan">.env.example</code> for all options.
            </p>
          </div>
        </motion.div>

        {/* Execution / safety mode */}
        <motion.div
          className="glass-card p-6"
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.2 }}
        >
          <h2 className="text-lg font-semibold flex items-center gap-2 mb-4">
            <Shield className="w-4 h-4 text-sera-accent" />
            Safety Mode
          </h2>
          <div className="space-y-2">
            {MODES.map((m) => (
              <button
                key={m.id}
                onClick={() => chooseMode(m.id)}
                className={`w-full text-left flex items-start gap-3 p-3 rounded-xl border transition-all ${
                  mode === m.id
                    ? "border-sera-accent/40 bg-sera-accent/10"
                    : "border-white/[0.06] hover:border-white/15"
                }`}
              >
                <m.icon className={`w-4 h-4 mt-0.5 shrink-0 ${mode === m.id ? "text-sera-accent" : "text-sera-muted"}`} />
                <span>
                  <span className="block text-sm font-medium text-sera-text capitalize">{m.label}</span>
                  <span className="block text-xs text-sera-muted mt-0.5">{m.blurb}</span>
                </span>
              </button>
            ))}
          </div>
          <p className="text-xs text-sera-muted mt-3">
            Applies on the next chat connection (or immediately if chat is open).
            Stored locally in this browser.
          </p>
        </motion.div>

        {/* Appearance */}
        <motion.div
          className="glass-card p-6"
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.3 }}
        >
          <h2 className="text-lg font-semibold flex items-center gap-2 mb-4">
            <Palette className="w-4 h-4 text-sera-accent" />
            Appearance
          </h2>
          <p className="text-sm text-sera-muted">
            Theme: <strong className="text-sera-text">Obsidian Neural</strong>
            <br />
            Additional themes coming in future updates.
          </p>
        </motion.div>

        {/* Security — honest status */}
        <motion.div
          className="glass-card p-6"
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.4 }}
        >
          <h2 className="text-lg font-semibold flex items-center gap-2 mb-4">
            <Shield className="w-4 h-4 text-sera-accent" />
            Security
          </h2>
          <ul className="space-y-2 text-sm text-sera-muted">
            <li className="flex items-center gap-2">
              <div className={`w-2 h-2 rounded-full ${tokenConfigured ? "bg-sera-success" : "bg-sera-warning"}`} />
              {tokenConfigured
                ? "API token in use — backend requires Authorization: Bearer <token>"
                : "Local dev mode — no authentication. Keep the backend on localhost, or set SERA_API_TOKEN on the server and paste the token on the Access page."}
            </li>
            <li className="flex items-center gap-2">
              <div className="w-2 h-2 rounded-full bg-sera-success" />
              All data stays local: Postgres, Qdrant and Redis run on this machine via Docker
            </li>
            <li className="flex items-center gap-2">
              <div className="w-2 h-2 rounded-full bg-sera-success" />
              Safety gate on every tool call, with an approval dialog for high-risk actions
            </li>
            <li className="flex items-center gap-2">
              <div className="w-2 h-2 rounded-full bg-sera-success" />
              Rate limiting on /api/ routes (per-IP, in-memory)
            </li>
          </ul>
        </motion.div>
      </div>
    </div>
  );
}
