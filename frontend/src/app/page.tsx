"use client";

/**
 * Landing — Hex homage, functional: pure black, the real animated oval
 * (same component as the chat screen), one huge white line, quiet
 * capability cards for larger screens, one white pill into DONNA.
 * No fire-monster marketing exaggeration; the calm oval is the brand.
 */
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { motion } from "framer-motion";
import { Brain, TerminalSquare, Search, Mail } from "lucide-react";
import DonnaOval from "@/components/oval/DonnaOval";
import { useBehaviorStore } from "@/store/behaviorStore";

const CARDS = [
  { icon: Brain, title: "Memory", body: "Sumeet ne kaha tha — yaad rakhna", pos: "left-[6%] top-[16%] rotate-[-2deg]" },
  { icon: TerminalSquare, title: "Terminal", body: "Project build ho gaya ✓", pos: "right-[5%] top-[22%] rotate-[2deg]" },
  { icon: Search, title: "Search", body: "“Hex dictation apps” — 12 results", pos: "left-[8%] bottom-[20%] rotate-[1.5deg]" },
  { icon: Mail, title: "Mail", body: "Draft ready hai, bhej dun?", pos: "right-[7%] bottom-[14%] rotate-[-1.5deg]" },
];

export default function LandingPage() {
  const router = useRouter();
  const [mounted, setMounted] = useState(false);
  const [size, setSize] = useState(320);

  useEffect(() => {
    useBehaviorStore.getState().setState('IDLE');
    setMounted(true);
    const onResize = () => setSize(Math.max(220, Math.min(340, Math.round(window.innerHeight * 0.42))));
    onResize();
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  if (!mounted) return null;

  const go = () => router.push("/chat");

  return (
    <main className="relative flex min-h-screen flex-col items-center justify-center overflow-hidden bg-black text-white">
      {/* wordmark */}
      <div className="absolute left-[7%] top-8 flex items-center gap-2 text-sm font-medium tracking-[0.18em] text-white/85">
        <span className="flex h-6 w-6 items-center justify-center rounded-md border border-white/25 bg-white/5 text-[11px] font-semibold tracking-normal">D</span>
        DONNA
      </div>
      <div className="absolute right-[7%] top-8 hidden items-center gap-6 text-sm text-white/55 sm:flex">
        <button onClick={() => router.push("/memory")} className="transition-colors hover:text-white">Memory</button>
        <button onClick={go} className="transition-colors hover:text-white">Awaaz</button>
      </div>

      {/* floating capability cards (marketing only, desktop) */}
      {CARDS.map((c, i) => (
        <motion.div
          key={c.title}
          initial={{ opacity: 0, y: 26 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.5 + i * 0.16, duration: 0.7, ease: [0.16, 1, 0.3, 1] }}
          className={`absolute z-10 hidden w-60 rounded-2xl border border-white/10 bg-[#111113]/90 p-4 shadow-2xl backdrop-blur-xl lg:block ${c.pos}`}
        >
          <div className="mb-1.5 flex items-center gap-2">
            <c.icon size={14} className="text-white/60" />
            <span className="text-[13px] font-medium text-white/90">{c.title}</span>
          </div>
          <p className="text-[13px] leading-snug text-white/55">{c.body}</p>
        </motion.div>
      ))}

      <motion.div
        initial={{ opacity: 0, scale: 0.96 }}
        animate={{ opacity: 1, scale: 1 }}
        transition={{ duration: 0.9, ease: [0.16, 1, 0.3, 1] }}
        className="relative z-20 flex flex-col items-center"
      >
        <DonnaOval size={size} interactive={false} />
        <h1 className="mt-10 text-center text-5xl font-semibold tracking-tight md:text-7xl">
          Bolo. DONNA samjhega.
        </h1>
        <p className="mt-4 max-w-md text-center text-base leading-relaxed text-white/50 md:text-lg">
          Voice-first assistant jo tumhara face pehchanta hai,
          sochta hai, bolta hai — aur kaam karke deta hai.
        </p>
        <button
          onClick={go}
          className="mt-9 rounded-full bg-white px-8 py-3 text-sm font-medium text-black transition-transform hover:scale-[1.04] active:scale-95"
        >
          DONNA kholo
        </button>
        <p className="mt-4 text-xs text-white/35">⌥ dabao, bolo, chhodo — DONNA turant jawab dega</p>
      </motion.div>
    </main>
  );
}
