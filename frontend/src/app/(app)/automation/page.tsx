"use client";

import { useCallback, useEffect, useState } from "react";
import { Zap, Plus, Check, X } from "lucide-react";
import { motion } from "framer-motion";
import { seraApi, type AutomationTaskRow } from "@/lib/api";

export default function AutomationPage() {
  const [tasks, setTasks] = useState<AutomationTaskRow[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [title, setTitle] = useState("");
  const [prompt, setPrompt] = useState("");

  const load = useCallback(async () => {
    setLoading(true); setError(null);
    try {
      const d = await seraApi.getTasks();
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
      await seraApi.createTask(title.trim(), { prompt: prompt.trim() });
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
    pending: "text-sera-warning",
    running: "text-sera-accent",
    completed: "text-sera-success",
    failed: "text-red-300",
    cancelled: "text-sera-muted",
  };

  return (
    <div className="p-6 max-w-5xl mx-auto overflow-y-auto h-full">
      <div className="flex items-center justify-between mb-8">
        <div>
          <h1 className="text-2xl font-bold text-sera-text flex items-center gap-3">
            <Zap className="w-6 h-6 text-sera-cyan" />
            Automation Hub
          </h1>
          <p className="text-sm text-sera-muted mt-1">
            Create and manage automated workflows
          </p>
        </div>
      </div>

      <div className="glass-card p-4 mb-6 space-y-2">
        <input
          className="sera-input text-sm w-full"
          placeholder="Task title, e.g. Morning news briefing"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
        />
        <input
          className="sera-input text-sm w-full"
          placeholder="What should SERA do? (stored as the task plan)"
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") create(); }}
        />
        <button className="sera-btn-primary text-sm px-4 flex items-center gap-1" onClick={create}>
          <Plus className="w-4 h-4" /> New Automation
        </button>
        <p className="text-xs text-sera-muted leading-relaxed">
          Tasks are recorded in local Postgres. There is no background scheduler
          yet — approving a task marks it <em>running</em> for record-keeping.
          Immediate automation (search, files, browser, terminal) works today via chat.
        </p>
      </div>

      {error && (
        <div className="glass-card p-4 mb-6 text-sm text-red-300 border border-red-400/30">{error}</div>
      )}

      {loading ? (
        <p className="text-sm text-sera-muted">Loading tasks…</p>
      ) : tasks.length === 0 ? (
        <motion.div className="glass-card p-12 text-center" initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }}>
          <Zap className="w-12 h-12 text-sera-muted/30 mx-auto mb-4" />
          <h3 className="text-lg font-medium text-sera-text mb-2">No automations yet</h3>
          <p className="text-sm text-sera-muted max-w-md mx-auto">
            Create one above. It will be stored as a pending task you can
            approve or cancel here.
          </p>
        </motion.div>
      ) : (
        <div className="space-y-2">
          {tasks.map((t) => (
            <div key={String(t.id)} className="glass-card p-4 flex items-center gap-3 flex-wrap">
              <div className="flex-1 min-w-[200px]">
                <p className="text-sm text-sera-text font-medium">{t.title}</p>
                <p className={`text-xs capitalize ${statusStyle[t.status] ?? "text-sera-muted"}`}>
                  {t.status}
                  {t.plan && typeof t.plan === "object" && "prompt" in t.plan
                    ? ` · ${(t.plan as { prompt?: string }).prompt ?? ""}` : ""}
                </p>
              </div>
              {t.status === "pending" && (
                <button
                  className="sera-btn-primary text-xs px-3 py-2 flex items-center gap-1"
                  onClick={() => act((id) => seraApi.approveTask(id), String(t.id))}
                >
                  <Check className="w-3.5 h-3.5" /> Approve
                </button>
              )}
              {(t.status === "pending" || t.status === "running") && (
                <button
                  className="sera-btn-ghost text-xs px-3 py-2 flex items-center gap-1 border border-white/10"
                  onClick={() => act((id) => seraApi.cancelTask(id), String(t.id))}
                >
                  <X className="w-3.5 h-3.5" /> Cancel
                </button>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
