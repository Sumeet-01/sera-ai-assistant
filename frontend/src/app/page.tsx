"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { motion } from "framer-motion";

export default function LandingPage() {
  const router = useRouter();
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  if (!mounted) return null;

  return (
    <main className="relative min-h-screen flex items-center justify-center overflow-hidden grain">
      {/* Subtle radial gradient */}
      <div
        className="absolute inset-0"
        style={{
          background: "radial-gradient(ellipse 80% 50% at 50% -20%, rgba(255,255,255,0.03), transparent)",
        }}
      />

      <motion.div
        className="relative z-10 text-center max-w-xl mx-auto px-6"
        initial={{ opacity: 0, y: 16 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 1, ease: [0.16, 1, 0.3, 1] }}
      >
        <h1 className="text-5xl md:text-7xl font-semibold tracking-tight mb-4">
          S.E.R.A.
        </h1>

        <p className="text-sera-text-secondary text-lg md:text-xl mb-2 font-light">
          Synthetic Executive &amp; Responsive Assistant
        </p>

        <p className="text-sera-muted text-sm mb-12 max-w-sm mx-auto leading-relaxed">
          A sovereign AI operating system. Persistent memory.
          Autonomous execution. Zero cloud dependency.
        </p>

        <div className="flex flex-col sm:flex-row gap-3 justify-center">
          <motion.button
            className="sera-btn-primary text-sm px-8 py-3"
            onClick={() => router.push("/chat")}
            whileHover={{ scale: 1.02 }}
            whileTap={{ scale: 0.98 }}
          >
            Open SERA
            <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M13 7l5 5m0 0l-5 5m5-5H6" />
            </svg>
          </motion.button>
          <motion.button
            className="text-sm px-8 py-3 rounded-full border border-white/15 text-sera-text-secondary"
            onClick={() => router.push("/login")}
            whileHover={{ scale: 1.02 }}
            whileTap={{ scale: 0.98 }}
          >
            Access / API Token
          </motion.button>
        </div>

        {/* Capability pills */}
        <motion.div
          className="mt-16 flex flex-wrap gap-2 justify-center"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          transition={{ delay: 0.6, duration: 0.8 }}
        >
          {[
            "Local-First AI",
            "Persistent Memory",
            "Desktop Automation",
            "Voice Control",
            "Cross-Platform",
            "Zero API Costs",
          ].map((feature) => (
            <span key={feature} className="sera-badge">
              {feature}
            </span>
          ))}
        </motion.div>
      </motion.div>
    </main>
  );
}
