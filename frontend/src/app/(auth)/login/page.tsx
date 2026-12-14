"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { motion } from "framer-motion";
import { TOKEN_STORAGE_KEY } from "@/lib/api";

/**
 * Access page for local-first mode.
 *
 * There are no accounts: S.E.R.A. runs on your own machine for a single
 * local user. If the backend was started with SERA_API_TOKEN set, paste
 * that token here — it is stored only in this browser and sent with API
 * and WebSocket requests. Leave it empty for plain local dev mode.
 */
export default function LoginPage() {
  const router = useRouter();
  const [token, setToken] = useState("");

  const handleContinue = () => {
    try {
      if (token.trim()) window.localStorage.setItem(TOKEN_STORAGE_KEY, token.trim());
      else window.localStorage.removeItem(TOKEN_STORAGE_KEY);
    } catch { /* ignore */ }
    router.push("/chat");
  };

  return (
    <main className="min-h-screen flex items-center justify-center px-4 grain">
      <motion.div
        className="w-full max-w-sm"
        initial={{ opacity: 0, y: 16 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.6 }}
      >
        <div className="text-center mb-10">
          <h1 className="text-2xl font-semibold tracking-tight">S.E.R.A.</h1>
          <p className="text-sera-text-secondary text-sm mt-1 font-light">
            Local-first AI operating system
          </p>
        </div>

        <div className="glass-card p-6 space-y-4">
          <div>
            <label className="block text-xs text-sera-muted mb-1.5 uppercase tracking-wider">
              API Token <span className="normal-case tracking-normal">(optional)</span>
            </label>
            <input
              type="password"
              className="sera-input text-sm"
              placeholder="Only if SERA_API_TOKEN is set on the backend"
              autoComplete="off"
              value={token}
              onChange={(e) => setToken(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter") handleContinue(); }}
            />
          </div>

          <button
            className="sera-btn-primary w-full py-3 text-sm"
            onClick={handleContinue}
          >
            Continue to S.E.R.A.
          </button>

          <div className="pt-4 border-t border-white/[0.06]">
            <p className="text-[11px] text-sera-muted text-center leading-relaxed">
              No account or password — S.E.R.A. is a single-user app that runs
              entirely on this machine. The token field is only needed when the
              backend operator enabled <code>SERA_API_TOKEN</code>; in that case
              every API request must carry it. It is stored only in this browser.
            </p>
          </div>
        </div>
      </motion.div>
    </main>
  );
}
