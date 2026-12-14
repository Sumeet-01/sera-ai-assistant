"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { motion } from "framer-motion";

export default function LoginPage() {
  const router = useRouter();
  const [loading, setLoading] = useState(false);

  const handleDevLogin = () => {
    setLoading(true);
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
              Email
            </label>
            <input
              type="email"
              className="sera-input text-sm"
              placeholder="you@example.com"
              autoComplete="email"
            />
          </div>
          <div>
            <label className="block text-xs text-sera-muted mb-1.5 uppercase tracking-wider">
              Password
            </label>
            <input
              type="password"
              className="sera-input text-sm"
              placeholder="••••••••"
              autoComplete="current-password"
            />
          </div>

          <button
            className="sera-btn-primary w-full py-3 text-sm"
            onClick={handleDevLogin}
            disabled={loading}
          >
            {loading ? (
              <div className="w-4 h-4 border-2 border-black/30 border-t-black rounded-full animate-spin" />
            ) : (
              "Sign In"
            )}
          </button>

          <div className="pt-4 border-t border-white/[0.06]">
            <p className="text-[11px] text-sera-muted text-center leading-relaxed">
              Auth is optional. In local mode, click Sign In to proceed
              directly. Cloud auth (Supabase) activates when configured.
            </p>
          </div>
        </div>
      </motion.div>
    </main>
  );
}
