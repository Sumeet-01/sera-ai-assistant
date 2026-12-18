"use client";

import { useCallback, useEffect, useState } from "react";
import { Zap, Plus, Check, X } from "lucide-react";
import { motion } from "framer-motion";
import Link from "next/link";
import { ArrowLeft } from "lucide-react";
import { donnaApi, type AutomationTaskRow } from "@/lib/api";

const inputCls =
  "w-full rounded-xl border border-white/12 bg-white/[0.04] px-3.5 py-2.5 text-sm text-white outline-none placeholder:text-white/30 focus:border-white/30 transition-colors";

export default function AutomationPage() {
  const [tasks, setTasks] = useState<AutomationTaskRow[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [title, setTitle] = useState("");
  const [prompt, setPrompt] = useState("");

  const load = useCallback(async () => {
    setLoading(true); setError(null);
    try {
      const d = await donnaApi.getTasks();
      setTasks(d.tasks ?? []);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not reach the backend. Is it running on :8000?");
    } finally { setLoading(false); }
  }, []);

  useEffect(() => { load(); }, [load]);

  const create = async () => {
    if (!title.trim()) return;
    setError(null);
    try {
      await donnaApi.createTask(title.trim(), { prompt: prompt.trim() });
      setTitle(""); setPrompt("");
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not create task.");
    }
  };

  const act = async (fn: (id: string) => Promise<unknown>, id: string) => {
    setError(null);
    try { await fn(id); await load(); }
    catch (e) { setError(e instanceof Error ? e.message : "Action failed."); }
  };

  const statusStyle: Record<string, string> = {
    pending: "text-amber-200/90",
    running: "text-sky-300",
    completed: "text-emerald-300",
    failed: "text-red-300",
    cancelled: "text-white/35",
  };

  return (
    <div className="h-full overflow-y-auto bg-black text-white">
      <div className="mx-auto max-w-3xl px-5 py-6 md:px-6">
        <Link href="/chat" className="mb-5 flex items-center gap-1.5 text-sm text-white/50 transition-colors hover:text-white">
          <ArrowLeft size={15} /> DONNA
        </Link>
        <div className="mb-2 flex items-center gap-3">
          <Zap size={20} className="text-white/50" />
          <h1 className="text-xl font-semibold tracking-tight">Automation</h1>
        </div>
        <p className="mb-6 text-sm text-white/45">Saved tasks aur unke approvals — sab yahi record hota hai.</p>

        <div className="mb-6 space-y-2 rounded-2xl border border-white/[0.07] bg-[#0d0d0f] p-4">
          <input
            className={inputCls}
            placeholder="Task title, e.g. Morning news briefing"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
          />
          <input
            className={inputCls}
            placeholder="What should DONNA do? (stored as the task plan)"
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") create(); }}
          />
          <button onClick={create}
            className="flex items-center gap-1.5 rounded-xl bg-white px-4 py-2.5 text-sm font-medium text-black transition-transform active:scale-95">
            <Plus size={15} /> New Automation
          </button>
          <p className="pt-1 text-xs leading-relaxed text-white/40">
            Tasks are recorded in local Postgres. There is no background scheduler
            yet — approving a task marks it <em>running</em> for record-keeping.
            Immediate automation (search, files, browser, terminal) works today via chat / voice.
          </p>
        </div>

        {error && (
          <div className="mb-5 rounded-xl border border-red-400/25 bg-red-400/[0.06] px-4 py-3 text-sm text-red-200">{error}</div>
        )}

        {loading ? (
          <p className="text-sm text-white/40">Loading tasks…</p>
        ) : tasks.length === 0 ? (
          <motion.div className="rounded-2xl border border-white/[0.07] bg-[#0d0d0f] p-12 text-center"
            initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }}>
            <Zap className="mx-auto mb-4 text-white/20" size={36} />
            <h3 className="mb-2 text-base font-medium text-white/90">No automations yet</h3>
            <p className="mx-auto max-w-md text-sm leading-relaxed text-white/45">
              Create one above. It will be stored as a pending task you can
              approve or cancel here.
            </p>
          </motion.div>
        ) : (
          <div className="divide-y divide-white/[0.06] rounded-2xl border border-white/[0.07] bg-[#0d0d0f]">
            {tasks.map((t) => (
              <div key={String(t.id)} className="flex flex-wrap items-center gap-3 px-4 py-3">
                <div className="min-w-[200px] flex-1">
                  <p className="text-sm font-medium text-white/90">{t.title}</p>
                  <p className={`text-xs capitalize ${statusStyle[t.status] ?? "text-white/40"}`}>
                    {t.status}
                    {t.plan && typeof t.plan === "object" && "prompt" in t.plan
                      ? ` · ${(t.plan as { prompt?: string }).prompt ?? ""}` : ""}
                  </p>
                </div>
                {t.status === "pending" && (
                  <button
                    className="flex items-center gap-1 rounded-lg bg-white px-3 py-2 text-xs font-medium text-black transition-transform active:scale-95"
                    onClick={() => act((id) => donnaApi.approveTask(id), String(t.id))}
                  >
                    <Check size={13} /> Approve
                  </button>
                )}
                {(t.status === "pending" || t.status === "running") && (
                  <button
                    className="flex items-center gap-1 rounded-lg border border-white/15 px-3 py-2 text-xs text-white/80 transition-colors hover:bg-white/10"
                    onClick={() => act((id) => donnaApi.cancelTask(id), String(t.id))}
                  >
                    <X size={13} /> Cancel
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
