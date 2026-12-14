"use client";

import { useState, useEffect } from "react";
import { useRouter, usePathname } from "next/navigation";
import { motion, AnimatePresence } from "framer-motion";
import {
  MessageSquare,
  Brain,
  Zap,
  Settings,
  Plus,
  Search,
  Menu,
  X,
  Shield,
  ShieldCheck,
  ShieldAlert,
} from "lucide-react";
import SeraVoicePlayer from "@/components/voice/SeraVoicePlayer";

const navItems = [
  { label: "Chat", href: "/chat", icon: MessageSquare },
  { label: "Memory", href: "/memory", icon: Brain },
  { label: "Automation", href: "/automation", icon: Zap },
  { label: "Settings", href: "/settings", icon: Settings },
];

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [isMobile, setIsMobile] = useState(false);
  const [safetyMode, setSafetyMode] = useState("supervised");

  useEffect(() => {
    const check = () => setIsMobile(window.innerWidth < 768);
    check();
    window.addEventListener("resize", check);
    return () => window.removeEventListener("resize", check);
  }, []);

  useEffect(() => {
    if (isMobile) setSidebarOpen(false);
  }, [isMobile]);

  const SafetyIcon = safetyMode === "supervised" ? Shield : safetyMode === "autopilot" ? ShieldCheck : ShieldAlert;
  const safetyColor = safetyMode === "supervised" ? "text-sera-success" : safetyMode === "autopilot" ? "text-sera-warning" : "text-sera-error";

  return (
    <div className="flex h-screen overflow-hidden bg-sera-bg grain">
      {/* Overlay */}
      <AnimatePresence>
        {sidebarOpen && isMobile && (
          <motion.div
            className="fixed inset-0 z-40 bg-black/70 backdrop-blur-sm"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            onClick={() => setSidebarOpen(false)}
          />
        )}
      </AnimatePresence>

      {/* Sidebar */}
      <AnimatePresence>
        {sidebarOpen && (
          <motion.aside
            className={`${isMobile ? "fixed z-50" : "relative"} flex flex-col w-56 h-full`}
            style={{ background: "rgba(0,0,0,0.95)", borderRight: "1px solid rgba(255,255,255,0.06)" }}
            initial={{ x: -224 }}
            animate={{ x: 0 }}
            exit={{ x: -224 }}
            transition={{ duration: 0.3, ease: [0.16, 1, 0.3, 1] }}
          >
            {/* Logo */}
            <div className="flex items-center gap-3 px-5 py-5">
              <div className="w-6 h-6 rounded-md border border-white/20 flex items-center justify-center text-[10px] font-semibold">S</div>
              <div>
                <h2 className="text-sm font-semibold tracking-tight">S.E.R.A.</h2>
                <p className="text-[10px] text-sera-muted">v3.1 · Local</p>
              </div>
              {isMobile && (
                <button className="ml-auto sera-btn-ghost p-1" onClick={() => setSidebarOpen(false)}>
                  <X className="w-4 h-4" />
                </button>
              )}
            </div>

            {/* New Chat */}
            <div className="px-3 py-2">
              <button
                className="sera-btn-ghost w-full justify-start gap-2 text-xs"
                onClick={() => router.push("/chat")}
              >
                <Plus className="w-3.5 h-3.5" />
                New Chat
              </button>
            </div>

            {/* Nav */}
            <nav className="flex-1 px-3 space-y-0.5 mt-2">
              {navItems.map((item) => {
                const isActive = pathname === item.href;
                return (
                  <button
                    key={item.href}
                    className={`w-full flex items-center gap-3 px-3 py-2 rounded-xl text-xs transition-all duration-200 ${
                      isActive
                        ? "bg-white/[0.06] text-sera-text"
                        : "text-sera-text-secondary hover:text-sera-text hover:bg-white/[0.03]"
                    }`}
                    onClick={() => {
                      router.push(item.href);
                      if (isMobile) setSidebarOpen(false);
                    }}
                  >
                    <item.icon className="w-4 h-4" />
                    {item.label}
                  </button>
                );
              })}
            </nav>

            {/* Safety mode indicator */}
            <div className="px-5 py-4 border-t border-white/[0.06]">
              <div className="flex items-center gap-2 text-[10px]">
                <SafetyIcon className={`w-3 h-3 ${safetyColor}`} />
                <span className="text-sera-muted capitalize">{safetyMode} Mode</span>
              </div>
              <div className="flex items-center gap-2 mt-2 text-[10px] text-sera-muted">
                <div className="w-1.5 h-1.5 rounded-full bg-sera-success" />
                All systems local
              </div>
            </div>
          </motion.aside>
        )}
      </AnimatePresence>

      {/* Main */}
      <main className="flex-1 flex flex-col min-w-0 relative">
        <header className="flex items-center gap-3 px-4 py-3 border-b border-white/[0.06] bg-black/80 backdrop-blur-xl z-10">
          {!sidebarOpen && (
            <button className="sera-btn-ghost p-2" onClick={() => setSidebarOpen(true)}>
              <Menu className="w-4 h-4" />
            </button>
          )}
          <div className="flex-1" />
          <button className="sera-btn-ghost p-2 text-sera-muted" title="Search (⌘K)">
            <Search className="w-4 h-4" />
          </button>
        </header>
        <div className="flex-1 overflow-hidden">{children}</div>
      </main>
      <SeraVoicePlayer />
    </div>
  );
}
