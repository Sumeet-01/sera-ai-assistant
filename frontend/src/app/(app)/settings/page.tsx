"use client";

import { Settings as SettingsIcon, Key, Bell, Palette, Shield } from "lucide-react";
import { motion } from "framer-motion";

export default function SettingsPage() {
  return (
    <div className="p-6 max-w-3xl mx-auto">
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

        {/* Appearance */}
        <motion.div
          className="glass-card p-6"
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.2 }}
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

        {/* Security */}
        <motion.div
          className="glass-card p-6"
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.3 }}
        >
          <h2 className="text-lg font-semibold flex items-center gap-2 mb-4">
            <Shield className="w-4 h-4 text-sera-accent" />
            Security
          </h2>
          <ul className="space-y-2 text-sm text-sera-muted">
            <li className="flex items-center gap-2">
              <div className="w-2 h-2 rounded-full bg-sera-success" />
              Row Level Security enabled on all tables
            </li>
            <li className="flex items-center gap-2">
              <div className="w-2 h-2 rounded-full bg-sera-success" />
              JWT tokens expire after 1 hour
            </li>
            <li className="flex items-center gap-2">
              <div className="w-2 h-2 rounded-full bg-sera-success" />
              Prompt injection detection active
            </li>
            <li className="flex items-center gap-2">
              <div className="w-2 h-2 rounded-full bg-sera-success" />
              Rate limiting on all API endpoints
            </li>
          </ul>
        </motion.div>
      </div>
    </div>
  );
}
