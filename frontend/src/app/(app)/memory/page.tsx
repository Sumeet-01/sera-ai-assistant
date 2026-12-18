"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ArrowLeft, Search, Trash2, Plus, Brain } from "lucide-react";
import { motion } from "framer-motion";
import { donnaApi, type MemoryFactRow } from "@/lib/api";

type Tab = "Semantic Facts" | "Episodic Log" | "Procedures";

interface ChatMsg { role: string; content: string; created_at?: string }

const inputCls =
  "w-full rounded-xl border border-white/12 bg-white/[0.04] px-3.5 py-2.5 text-sm text-white outline-none placeholder:text-white/30 focus:border-white/30 transition-colors";

export default function MemoryPage() {
  const [tab, setTab] = useState<Tab>("Semantic Facts");
  const [facts, setFacts] = useState<MemoryFactRow[]>([]);
  const [episodic, setEpisodic] = useState<ChatMsg[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [newContent, setNewContent] = useState("");
  const [newCategory, setNewCategory] = useState("fact");

  const loadFacts = useCallback(async () => {
    setLoading(true); setError(null);
    try {
      const d = await donnaApi.getMemoryFacts();
      setFacts(d.facts ?? []);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not reach the backend. Is it running on :8000?");
    } finally { setLoading(false); }
  }, []);

  const loadEpisodic = useCallback(async () => {
    setLoading(true); setError(null);
    try {
      const { sessions } = await donnaApi.getSessions();
      const latest = sessions?.[0];
      if (!latest?.id) { setEpisodic([]); return; }
      const { messages } = await donnaApi.getMessages(latest.id);
      setEpisodic(messages ?? []);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not reach the backend. Is it running on :8000?");
    } finally { setLoading(false); }
  }, []);

  useEffect(() => {
    if (tab === "Semantic Facts") loadFacts();
    else if (tab === "Episodic Log") loadEpisodic();
  }, [tab, loadFacts, loadEpisodic]);

  const runSearch = async () => {
    if (!query.trim()) return loadFacts();
    setLoading(true); setError(null);
    try {
      const d = await donnaApi.searchMemory(query.trim());
      setFacts(d.results ?? []);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Search failed.");
    } finally { setLoading(false); }
  };

  const addFact = async () => {
    if (!newContent.trim()) return;
    setError(null);
    try {
      await donnaApi.createMemoryFact(newCategory, newContent.trim());
      setNewContent("");
      await loadFacts();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not save memory.");
    }
  };

  const removeFact = async (id: string) => {
    setError(null);
    try {
      await donnaApi.deleteMemoryFact(id);
      setFacts((p) => p.filter((f) => String(f.id) !== String(id)));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not delete memory.");
    }
  };

  return (
    <div className="h-full overflow-y-auto bg-black text-white">
      <div className="mx-auto max-w-3xl px-5 py-6 md:px-6">
        <Link href="/chat" className="mb-5 flex items-center gap-1.5 text-sm text-white/50 transition-colors hover:text-white">
          <ArrowLeft size={15} /> DONNA
        </Link>
        <div className="mb-2 flex items-center gap-3">
          <Brain size={20} className="text-white/50" />
          <h1 className="text-xl font-semibold tracking-tight">Memory</h1>
        </div>
        <p className="mb-6 text-sm text-white/45">DONNA jo kuch tumhare baare mein seekhta hai — sab yahi milega.</p>

        {/* tabs */}
        <div className="mb-6 flex gap-1 rounded-full border border-white/10 bg-white/[0.04] p-1 w-fit max-w-full overflow-x-auto">
          {(["Semantic Facts", "Episodic Log", "Procedures"] as Tab[]).map((t) => (
            <button
              key={t}
              onClick={() => setTab(t)}
              className={`shrink-0 rounded-full px-4 py-1.5 text-[13px] transition-colors ${
                tab === t ? "bg-white text-black font-medium" : "text-white/60 hover:text-white"
              }`}
            >
              {t}
            </button>
          ))}
        </div>

        {error && (
          <div className="mb-5 rounded-xl border border-red-400/25 bg-red-400/[0.06] px-4 py-3 text-sm text-red-200">{error}</div>
        )}

        {tab === "Semantic Facts" && (
          <>
            <div className="mb-3 flex gap-2">
              <div className="relative flex-1">
                <Search size={15} className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-white/35" />
                <input
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  onKeyDown={(e) => { if (e.key === "Enter") runSearch(); }}
                  placeholder="Memories search karo (semantic)…"
                  className={`${inputCls} pl-10`}
                />
              </div>
              <button onClick={runSearch} disabled={loading}
                className="rounded-xl bg-white px-4 text-sm font-medium text-black transition-transform active:scale-95 disabled:opacity-50">
                Search
              </button>
            </div>

            <div className="mb-6 flex flex-wrap gap-2 rounded-2xl border border-white/[0.07] bg-[#0d0d0f] p-3">
              <select
                value={newCategory}
                onChange={(e) => setNewCategory(e.target.value)}
                className="rounded-xl border border-white/12 bg-[#17171a] px-3 py-2.5 text-sm text-white/85 outline-none"
              >
                {["fact", "preference", "project", "person", "goal"].map((c) => (
                  <option key={c} value={c}>{c}</option>
                ))}
              </select>
              <input
                value={newContent}
                onChange={(e) => setNewContent(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter") addFact(); }}
                placeholder="Add a memory, e.g. “Prefers dark roast coffee”"
                className={`${inputCls} min-w-[220px] flex-1`}
              />
              <button onClick={addFact}
                className="flex items-center gap-1 rounded-xl bg-white px-4 py-2.5 text-sm font-medium text-black transition-transform active:scale-95">
                <Plus size={15} /> Add
              </button>
            </div>

            {loading ? (
              <p className="text-sm text-white/40">Loading memories…</p>
            ) : facts.length === 0 ? (
              <motion.div className="rounded-2xl border border-white/[0.07] bg-[#0d0d0f] p-12 text-center"
                initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }}>
                <Brain className="mx-auto mb-4 text-white/20" size={36} />
                <h3 className="mb-2 text-base font-medium text-white/90">No memories found</h3>
                <p className="mx-auto max-w-md text-sm leading-relaxed text-white/45">
                  Facts DONNA saves are stored in local Postgres (and mirrored to Qdrant
                  for search). Tell DONNA “remember that …” in chat, or add one above.
                </p>
              </motion.div>
            ) : (
              <div className="divide-y divide-white/[0.06] rounded-2xl border border-white/[0.07] bg-[#0d0d0f]">
                {facts.map((f) => (
                  <div key={String(f.id)} className="flex items-start gap-3 px-4 py-3">
                    <span className="mt-0.5 shrink-0 rounded-full border border-white/12 px-2 py-0.5 text-[10px] uppercase tracking-wider text-white/50 capitalize">{f.category}</span>
                    <p className="flex-1 text-sm leading-relaxed text-white/85">{f.content}</p>
                    <button
                      onClick={() => removeFact(String(f.id))}
                      title="Delete this memory"
                      className="shrink-0 p-1 text-white/35 transition-colors hover:text-red-300"
                    >
                      <Trash2 size={15} />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </>
        )}

        {tab === "Episodic Log" && (
          loading ? (
            <p className="text-sm text-white/40">Loading conversation…</p>
          ) : episodic.length === 0 ? (
            <div className="rounded-2xl border border-white/[0.07] bg-[#0d0d0f] p-12 text-center">
              <p className="mb-2 text-base font-medium text-white/90">No saved conversation yet</p>
              <p className="mx-auto max-w-md text-sm leading-relaxed text-white/45">
                Messages from your most recent chat session will appear here.
                Chat with DONNA first — conversations persist in local Postgres.
              </p>
            </div>
          ) : (
            <div className="divide-y divide-white/[0.06] rounded-2xl border border-white/[0.07] bg-[#0d0d0f]">
              {episodic.map((m, i) => (
                <div key={i} className="px-4 py-3 text-sm">
                  <span className="mr-2 capitalize text-white/35">{m.role}</span>
                  <span className="whitespace-pre-wrap text-white/80">{m.content}</span>
                </div>
              ))}
            </div>
          )
        )}

        {tab === "Procedures" && (
          <motion.div className="rounded-2xl border border-white/[0.07] bg-[#0d0d0f] p-6 text-sm leading-relaxed text-white/55"
            initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }}>
            No procedures browser yet. Learned skills are compiled to Python files under
            <span className="text-white/80"> backend/skills/ </span>
            on this machine. Ask DONNA in chat to “learn how to …” to create one.
          </motion.div>
        )}
      </div>
    </div>
  );
}
