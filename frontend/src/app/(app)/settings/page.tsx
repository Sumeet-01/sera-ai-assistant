"use client";

/**
 * Settings — Hex Video-2 language: dark flat grouped rows, hairline
 * separators, icon + label (+ grey sub) left, value/toggle right,
 * blue iOS toggles. Sections: General / Voice / Camera & Privacy /
 * Memory / Automation / History / Status.
 */
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  ArrowLeft, Mic, Keyboard, MessageSquareText, ScanFace, Trash2, Plus,
  Brain, Zap, History as HistoryIcon, Activity, Shield, ShieldCheck, ShieldAlert,
  Camera, Video, Lock, LockOpen, RefreshCw, Check, Users, UserPlus, Ban, KeyRound,
} from "lucide-react";
import { MODE_STORAGE_KEY, authHeaders, getApiToken, donnaApi } from "@/lib/api";
import {
  OWNER_LOCK_MODE_KEY, TEXT_FALLBACK_KEY, VOICE_LOCK_MODE_KEY,
  PENDING_ENROLL_KEY, PRESENCE_GRACE_KEY,
  fetchOwnerStatus, forgetOwnerFace, type OwnerFaceStatus,
  fetchVoiceprintStatus, enrollVoiceprint, forgetVoiceprint, voiceLockDisabled, type VoiceprintStatus,
  fetchIdentities, createIdentity, updateIdentity, deleteIdentity,
  enrollVoiceForUser, setGuestAccess, presenceGraceMs,
  type IdentitySummary,
} from "@/lib/faceLock";

type Section = "general" | "voice" | "camera" | "identity" | "memory" | "automation" | "history" | "status";
type Mode = "supervised" | "autopilot" | "lockdown";

const SECTIONS: { id: Section; label: string; icon: typeof Mic }[] = [
  { id: "general", label: "General", icon: Keyboard },
  { id: "voice", label: "Voice", icon: Mic },
  { id: "camera", label: "Camera & Privacy", icon: ScanFace },
  { id: "identity", label: "Identity & Access", icon: Users },
  { id: "memory", label: "Memory", icon: Brain },
  { id: "automation", label: "Automation", icon: Zap },
  { id: "history", label: "History", icon: HistoryIcon },
  { id: "status", label: "Status", icon: Activity },
];

function Toggle({ on, onChange, label }: { on: boolean; onChange: (v: boolean) => void; label: string }) {
  return (
    <button
      role="switch" aria-checked={on} aria-label={label}
      onClick={() => onChange(!on)}
      className={`relative h-6 w-11 shrink-0 rounded-full transition-colors duration-200 ${on ? "bg-[#2f7bff]" : "bg-white/20"}`}
    >
      <span className={`absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition-all duration-200 ${on ? "left-[22px]" : "left-0.5"}`} />
    </button>
  );
}

function Row({ icon: Icon, label, sub, children }: {
  icon: typeof Mic; label: string; sub?: string; children?: React.ReactNode;
}) {
  return (
    <div className="flex min-h-[56px] items-center gap-3 px-4 py-2.5">
      <Icon size={16} className="shrink-0 text-white/50" />
      <div className="min-w-0 flex-1">
        <p className="text-sm text-white/90">{label}</p>
        {sub && <p className="truncate text-xs text-white/40">{sub}</p>}
      </div>
      {children}
    </div>
  );
}

function Group({ title, children }: { title?: string; children: React.ReactNode }) {
  return (
    <div className="mb-6">
      {title && <p className="mb-2 px-1 text-xs font-medium uppercase tracking-[0.12em] text-white/40">{title}</p>}
      <div className="divide-y divide-white/[0.06] rounded-2xl border border-white/[0.07] bg-[#0d0d0f]">{children}</div>
    </div>
  );
}

function Keycap({ children }: { children: React.ReactNode }) {
  return (
    <span className="inline-flex h-7 min-w-7 items-center justify-center rounded-md border border-white/20 bg-gradient-to-b from-white/12 to-white/[0.03] px-1.5 text-[13px] text-white/85 shadow-[inset_0_-2px_0_rgba(255,255,255,0.08)]">
      {children}
    </span>
  );
}

export default function SettingsPage() {
  const router = useRouter();
  const [section, setSection] = useState<Section>("general");
  const [mode, setMode] = useState<Mode>("supervised");
  const [textFallback, setTextFallback] = useState(false);
  const [cameraCheckPaused, setCameraCheckPaused] = useState(false);
  const [owner, setOwner] = useState<OwnerFaceStatus | null>(null);
  const [permMsg, setPermMsg] = useState("");
  const [mics, setMics] = useState<MediaDeviceInfo[]>([]);
  const [micId, setMicId] = useState("");
  const [vocab, setVocab] = useState<{ wrong: string; right: string }[]>([]);
  const [vocabWrong, setVocabWrong] = useState("");
  const [vocabRight, setVocabRight] = useState("");
  const [vocabSaved, setVocabSaved] = useState(false);
  const [sessions, setSessions] = useState<{ id: string; title?: string; updated_at?: string }[]>([]);
  const [historyMsgs, setHistoryMsgs] = useState<{ role: string; content: string }[]>([]);
  const [health, setHealth] = useState<{ backend: boolean; ollama: string } | null>(null);
  const [voiceprint, setVoiceprint] = useState<VoiceprintStatus | null>(null);
  const [voiceLockPaused, setVoiceLockPaused] = useState(false);
  const [vpBusy, setVpBusy] = useState("");
  const [vpMsg, setVpMsg] = useState("");
  const [identities, setIdentities] = useState<IdentitySummary[]>([]);
  const [guestAccess, setGuestAccess] = useState(false);
  const [newUserName, setNewUserName] = useState("");
  const [newUserRole, setNewUserRole] = useState<"trusted" | "guest">("trusted");
  const [idBusy, setIdBusy] = useState("");
  const [idMsg, setIdMsg] = useState("");
  const [presenceGrace, setPresenceGrace] = useState(10000);
  const [showDiagnostics, setShowDiagnostics] = useState(false);

  const loadOwner = useCallback(async () => {
    try { setOwner(await fetchOwnerStatus()); } catch { setOwner(null); }
  }, []);

  const loadIdentities = useCallback(async () => {
    try {
      const users = await fetchIdentities();
      setIdentities(users);
      // guest policy via its own endpoint
      try {
        const res = await fetch(`${process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"}/api/v1/identities/policy`, { headers: authHeaders() });
        if (res.ok) setGuestAccess(Boolean((await res.json()).guest_access_enabled));
      } catch { /* policy row stays as-is */ }
    } catch { setIdentities([]); }
  }, []);

  const loadHealth = useCallback(async () => {
    try {
      const res = await fetch(`${process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"}/health`, { headers: authHeaders() });
      const d = await res.json();
      setHealth({ backend: true, ollama: d.services?.ollama?.status ?? "unknown" });
    } catch { setHealth({ backend: false, ollama: "disconnected" }); }
  }, []);

  const loadVocab = useCallback(async () => {
    try {
      const res = await fetch(`${process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"}/api/v1/perception/vocabulary`, { headers: authHeaders() });
      const d = await res.json();
      setVocab(d.entries ?? []);
    } catch { /* backend offline */ }
  }, []);

  const loadMics = useCallback(async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      stream.getTracks().forEach((t) => t.stop());
      const devices = await navigator.mediaDevices.enumerateDevices();
      setMics(devices.filter((d) => d.kind === "audioinput"));
    } catch { setPermMsg("Mic permission nahi mili — browser Settings mein allow karo."); }
  }, []);

  useEffect(() => {
    try {
      const m = window.localStorage.getItem(MODE_STORAGE_KEY);
      if (m === "supervised" || m === "autopilot" || m === "lockdown") setMode(m);
      setTextFallback(window.localStorage.getItem(TEXT_FALLBACK_KEY) === "1");
      setCameraCheckPaused(window.localStorage.getItem(OWNER_LOCK_MODE_KEY) === "off");
      setMicId(window.localStorage.getItem("donna_mic_device") || "");
    } catch { /* ignore */ }
    void loadOwner(); void loadHealth(); void loadVocab(); void loadIdentities();
    fetchVoiceprintStatus().then(setVoiceprint).catch(() => setVoiceprint(null));
    setVoiceLockPaused(voiceLockDisabled());
    setPresenceGrace(presenceGraceMs());
  }, [loadHealth, loadOwner, loadVocab, loadIdentities]);

  useEffect(() => {
    if (section === "identity") void loadIdentities();
    if (section === "voice") void loadMics();
    if (section === "history" && !sessions.length) {
      donnaApi.getSessions().then((d) => setSessions(d.sessions ?? [])).catch(() => undefined);
    }
    if (section === "status") void loadHealth();
  }, [section, loadMics, loadHealth, sessions.length]);

  const chooseMode = (next: Mode) => {
    setMode(next);
    try { window.localStorage.setItem(MODE_STORAGE_KEY, next); } catch { /* ignore */ }
    window.dispatchEvent(new CustomEvent("donna-mode-changed", { detail: { mode: next } }));
  };

  const toggleTextFallback = (v: boolean) => {
    setTextFallback(v);
    try { v ? window.localStorage.setItem(TEXT_FALLBACK_KEY, "1") : window.localStorage.removeItem(TEXT_FALLBACK_KEY); } catch { /* ignore */ }
  };

  const toggleCameraPause = (v: boolean) => {
    // v = paused
    setCameraCheckPaused(v);
    try { v ? window.localStorage.setItem(OWNER_LOCK_MODE_KEY, "off") : window.localStorage.removeItem(OWNER_LOCK_MODE_KEY); } catch { /* ignore */ }
    setPermMsg(v ? "Camera check paused (manual unlock). Chat screen reload karne par lagega." : "Camera check on. Chat screen reload karne par lagega.");
  };

  const saveVocab = async (entries: { wrong: string; right: string }[]) => {
    setVocab(entries);
    try {
      await fetch(`${process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"}/api/v1/perception/vocabulary`, {
        method: "PUT",
        headers: { "Content-Type": "application/json", ...authHeaders() },
        body: JSON.stringify({ entries }),
      });
      setVocabSaved(true);
      setTimeout(() => setVocabSaved(false), 1800);
    } catch { /* offline */ }
  };

  const requestPermission = async (kind: "audio" | "video") => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia(kind === "audio" ? { audio: true } : { video: true, audio: false });
      stream.getTracks().forEach((t) => t.stop());
      setPermMsg(kind === "audio" ? "Mic permission mil gayi ✓" : "Camera permission mil gayi ✓");
    } catch { setPermMsg("Permission deny hui — browser site settings mein allow karo."); }
  };

  const forgetFace = async () => {
    try { await forgetOwnerFace(); } catch { /* ignore */ }
    await loadOwner();
    setPermMsg("Face bhool gaya — DONNA ab locked hai. Dobara enroll karna hoga.");
  };

  const modeIcon = (m: Mode) => (m === "supervised" ? Shield : m === "autopilot" ? ShieldCheck : ShieldAlert);

  const recordOnce = async (ms: number): Promise<Blob> => {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const mr = new MediaRecorder(stream);
    const chunks: BlobPart[] = [];
    mr.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
    mr.start(200);
    await new Promise((r) => setTimeout(r, ms));
    const done = new Promise<void>((res) => { mr.onstop = () => res(); });
    mr.stop();
    await done;
    stream.getTracks().forEach((tr) => tr.stop());
    return new Blob(chunks, { type: mr.mimeType || "audio/webm" });
  };

  const enrollVoice = async () => {
    setVpMsg("");
    try {
      // Capture ALL samples first, then one transactional save: a failed
      // recording can never degrade an already-enrolled voice.
      const blobs: Blob[] = [];
      for (let i = 0; i < 3; i++) {
        setVpBusy(`Bolo: “Mera naam Sumeet hai” (${i + 1}/3)…`);
        blobs.push(await recordOnce(2800));
      }
      setVpBusy("Save kar raha hoon…");
      const ownerId = identities.find((u) => u.role === "owner")?.id;
      if (ownerId) {
        await enrollVoiceForUser(ownerId, blobs);
      } else {
        for (let i = 0; i < blobs.length; i++) {
          await enrollVoiceprint(blobs[i], i === 0 ? "replace" : "add");
        }
      }
      setVoiceprint(await fetchVoiceprintStatus(ownerId));
      void loadIdentities();
      setVpMsg("Awaaz enroll ho gayi ✓ — ab DONNA sirf tumhari awaaz sunega.");
    } catch (e) {
      setVpMsg(`Enroll nahi ho paya: ${e instanceof Error ? e.message : "mic/backend check karo"}`);
    } finally { setVpBusy(""); }
  };

  const toggleVoiceLock = (paused: boolean) => {
    setVoiceLockPaused(paused);
    try { paused ? window.localStorage.setItem(VOICE_LOCK_MODE_KEY, "off") : window.localStorage.removeItem(VOICE_LOCK_MODE_KEY); } catch { /* ignore */ }
  };

  // ── Identity & Access ───────────────────────────────────────────────────────
  const addUser = async () => {
    const name = newUserName.trim();
    if (!name) { setIdMsg("Pehle naam likho."); return; }
    setIdBusy("create");
    try {
      const created = await createIdentity(name, newUserRole);
      try { window.localStorage.setItem(PENDING_ENROLL_KEY, created.id); } catch { /* ignore */ }
      setNewUserName("");
      setIdMsg(`${created.display_name} ban gaya — face enroll ke liye chat screen khul rahi hai. Unki sehmati (consent) lena zaroori hai.`);
      await loadIdentities();
      router.push("/chat");
    } catch (e) {
      setIdMsg(`User nahi bana: ${e instanceof Error ? e.message : "backend check karo"}`);
    } finally { setIdBusy(""); }
  };

  const enrollFaceFor = (userId: string) => {
    try { window.localStorage.setItem(PENDING_ENROLL_KEY, userId); } catch { /* ignore */ }
    router.push("/chat");
  };

  const enrollVoiceFor = async (user: IdentitySummary) => {
    setIdBusy(`voice-${user.id}`);
    setIdMsg("");
    try {
      const blobs: Blob[] = [];
      for (let i = 0; i < 3; i++) {
        setIdBusy(`voice-${user.id} · bolo (${i + 1}/3)…`);
        blobs.push(await recordOnce(2800));
      }
      setIdBusy(`voice-${user.id}`);
      await enrollVoiceForUser(user.id, blobs);
      setIdMsg(`${user.display_name} ki awaaz enroll ho gayi ✓`);
      await loadIdentities();
    } catch (e) {
      setIdMsg(`${user.display_name} ki awaaz enroll nahi hui: ${e instanceof Error ? e.message : "mic check karo"}`);
    } finally { setIdBusy(""); }
  };

  const setUserStatus = async (user: IdentitySummary, status: string) => {
    setIdBusy(`status-${user.id}`);
    try {
      await updateIdentity(user.id, { status });
      setIdMsg(`${user.display_name}: ${status}`);
      await loadIdentities();
    } catch (e) {
      setIdMsg(e instanceof Error ? e.message : "Update nahi hua");
    } finally { setIdBusy(""); }
  };

  const removeUser = async (user: IdentitySummary) => {
    if (!window.confirm(`${user.display_name} ka profile aur saara biometric data delete karein? Ye wapas nahi aayega.`)) return;
    setIdBusy(`delete-${user.id}`);
    try {
      await deleteIdentity(user.id);
      setIdMsg(`${user.display_name} delete ho gaya — biometric data bhi gaya.`);
      await loadIdentities();
    } catch (e) {
      setIdMsg(e instanceof Error ? e.message : "Delete nahi hua");
    } finally { setIdBusy(""); }
  };

  const setPermission = async (user: IdentitySummary, key: "tools" | "approve", value: boolean) => {
    setIdBusy(`perm-${user.id}-${key}`);
    try {
      await updateIdentity(user.id, { permissions: { [key]: value } });
      await loadIdentities();
    } catch (e) {
      setIdMsg(e instanceof Error ? e.message : "Permission update nahi hua");
    } finally { setIdBusy(""); }
  };

  const toggleGuestAccess = async (v: boolean) => {
    setGuestAccess(v);
    try { await setGuestAccess(v); } catch { setGuestAccess(!v); }
  };

  const changePresenceGrace = (ms: number) => {
    setPresenceGrace(ms);
    try { window.localStorage.setItem(PRESENCE_GRACE_KEY, String(ms)); } catch { /* ignore */ }
  };

  const fmtWhen = (ts: number | null) => ts ? new Date(ts * 1000).toLocaleString() : "—";
  const tokenConfigured = typeof window !== "undefined" && Boolean(getApiToken());

  return (
    <div className="h-full overflow-y-auto bg-black text-white">
      <div className="mx-auto flex max-w-5xl gap-0 px-4 py-6 md:gap-8 md:px-6">
        {/* rail */}
        <aside className="sticky top-6 hidden h-fit w-52 shrink-0 md:block">
          <Link href="/chat" className="mb-5 flex items-center gap-1.5 text-sm text-white/60 transition-colors hover:text-white">
            <ArrowLeft size={15} /> DONNA
          </Link>
          <p className="mb-3 text-lg font-semibold tracking-tight">Settings</p>
          <nav className="space-y-0.5">
            {SECTIONS.map((s) => (
              <button key={s.id} onClick={() => setSection(s.id)}
                className={`flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition-colors ${section === s.id ? "bg-white/[0.08] text-white" : "text-white/55 hover:bg-white/[0.04] hover:text-white/85"}`}>
                <s.icon size={15} className="text-white/45" /> {s.label}
              </button>
            ))}
          </nav>
          <p className="mt-6 px-3 text-[11px] leading-relaxed text-white/30">
            Donna v3.2 · local-first<br />Token {tokenConfigured ? "configured" : "not set (dev mode)"}
          </p>
        </aside>

        {/* content */}
        <main className="min-w-0 flex-1">
          <Link href="/chat" className="mb-4 flex items-center gap-1.5 text-sm text-white/60 md:hidden">
            <ArrowLeft size={15} /> DONNA
          </Link>
          {/* mobile section chips */}
          <div className="mb-5 flex gap-1.5 overflow-x-auto pb-1 md:hidden">
            {SECTIONS.map((s) => (
              <button key={s.id} onClick={() => setSection(s.id)}
                className={`shrink-0 rounded-full px-3.5 py-1.5 text-xs transition-colors ${section === s.id ? "bg-white text-black" : "border border-white/15 text-white/65"}`}>
                {s.label}
              </button>
            ))}
          </div>

          {permMsg && (
            <div className="mb-5 rounded-xl border border-white/10 bg-white/[0.04] px-4 py-3 text-sm text-white/75">{permMsg}</div>
          )}

          {section === "general" && (
            <>
              <Group title="Shortcut">
                <Row icon={Keyboard} label="Shortcut" sub="⌥ dabao, bolo, chhodo — message turant DONNA ko. Global dictate: companion app">
                  <Keycap>⌥</Keycap><span className="text-white/30 text-xs">option</span>
                </Row>
                <Row icon={MessageSquareText} label="Text fallback (emergency only)" sub="Off by default — main screen par typing nahi hoti">
                  <Toggle on={textFallback} onChange={toggleTextFallback} label="Text fallback" />
                </Row>
              </Group>

              <Group title="Safety mode">
                {(["supervised", "autopilot", "lockdown"] as Mode[]).map((m) => {
                  const Icon = modeIcon(m);
                  return (
                    <button key={m} onClick={() => chooseMode(m)} className="flex w-full items-center gap-3 px-4 py-3 text-left transition-colors hover:bg-white/[0.03]">
                      <Icon size={16} className={mode === m ? "text-white" : "text-white/40"} />
                      <span className="flex-1">
                        <span className="block text-sm capitalize text-white/90">{m}</span>
                        <span className="block text-xs text-white/40">
                          {m === "supervised" && "High-risk actions permission maangte hain. Recommended."}
                          {m === "autopilot" && "Sirf critical actions permission maangte hain."}
                          {m === "lockdown" && "Har tool action permission maangta hai."}
                        </span>
                      </span>
                      {mode === m && <Check size={15} className="text-white" />}
                    </button>
                  );
                })}
              </Group>

              <Group title="Access">
                <Row icon={Lock} label="API token" sub={tokenConfigured ? "Configured (is browser mein saved)" : "Dev mode — token set nahi hai (loopback)"}>
                  <Link href="/login" className="rounded-lg border border-white/15 px-3 py-1.5 text-xs text-white/80 transition-colors hover:bg-white/10">Badlo</Link>
                </Row>
                <Row icon={Activity} label="Backend URL" sub={process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"}>
                  <span className={`h-2 w-2 rounded-full ${health?.backend ? "bg-emerald-400" : "bg-red-400"}`} />
                </Row>
              </Group>
            </>
          )}

          {section === "voice" && (
            <>
              <Group title="Input">
                <Row icon={Mic} label="Microphone" sub="Mac ka mic Bluetooth se behtar hai dictation ke liye">
                  <select value={micId} onChange={(e) => { setMicId(e.target.value); try { e.target.value ? window.localStorage.setItem("donna_mic_device", e.target.value) : window.localStorage.removeItem("donna_mic_device"); } catch { /* ignore */ } }}
                    className="max-w-[190px] rounded-lg border border-white/15 bg-[#17171a] px-2.5 py-1.5 text-xs text-white/85 outline-none">
                    <option value="">Default microphone</option>
                    {mics.map((d, i) => (
                      <option key={d.deviceId || i} value={d.deviceId}>{d.label || `Microphone ${i + 1}`}</option>
                    ))}
                  </select>
                  <button onClick={() => void loadMics()} title="Mic list refresh karo" className="rounded-lg border border-white/15 p-2 text-white/70 transition-colors hover:bg-white/10">
                    <RefreshCw size={14} />
                  </button>
                </Row>
                <Row icon={Mic} label="Mic permission" sub="Mic sirf bolte waqt khulta hai">
                  <button onClick={() => void requestPermission("audio")} className="rounded-lg border border-white/15 px-3 py-1.5 text-xs text-white/80 transition-colors hover:bg-white/10">Allow karao</button>
                </Row>
                <Row icon={Activity} label="Speech model (sunna)" sub="Google Gemini cloud — koi local model nahi chalta">
                  <span className="text-xs text-white/50">Gemini</span>
                </Row>
                <Row icon={MessageSquareText} label="Voice model (bolna)" sub="ElevenLabs cloud · Sarah voice · eleven_v4_turbo">
                  <span className="text-xs text-white/50">ElevenLabs</span>
                </Row>
                <Row icon={MessageSquareText} label="Turn off mic when not dictating" sub="Privacy: mic band rehta hai jab use nahi ho raha">
                  <span className="relative h-6 w-11 rounded-full bg-[#2f7bff]"><span className="absolute left-[22px] top-0.5 h-5 w-5 rounded-full bg-white" /></span>
                </Row>
              </Group>

              <Group title="Vocabulary — sahi spelling">
                {vocab.map((v, i) => (
                  <div key={i} className="flex items-center gap-3 px-4 py-2.5">
                    <span className="flex-1 text-sm text-white/60">{v.wrong}</span>
                    <span className="text-white/30">→</span>
                    <span className="flex-1 text-sm text-white/90">{v.right}</span>
                    <button onClick={() => void saveVocab(vocab.filter((_, j) => j !== i))} className="text-white/40 transition-colors hover:text-red-300" title="Hatao">
                      <Trash2 size={15} />
                    </button>
                  </div>
                ))}
                <div className="flex flex-wrap items-center gap-2 px-4 py-3">
                  <input value={vocabWrong} onChange={(e) => setVocabWrong(e.target.value)} placeholder="Jo sunta hai (galat)"
                    className="w-36 rounded-lg border border-white/12 bg-white/[0.04] px-3 py-2 text-sm text-white outline-none placeholder:text-white/30 focus:border-white/30" />
                  <span className="text-white/30">→</span>
                  <input value={vocabRight} onChange={(e) => setVocabRight(e.target.value)} placeholder="Sahi spelling"
                    className="w-36 rounded-lg border border-white/12 bg-white/[0.04] px-3 py-2 text-sm text-white outline-none placeholder:text-white/30 focus:border-white/30"
                    onKeyDown={(e) => { if (e.key === "Enter" && vocabWrong.trim() && vocabRight.trim()) { void saveVocab([...vocab, { wrong: vocabWrong.trim().toLowerCase(), right: vocabRight.trim() }]); setVocabWrong(""); setVocabRight(""); } }} />
                  <button
                    onClick={() => { if (vocabWrong.trim() && vocabRight.trim()) { void saveVocab([...vocab, { wrong: vocabWrong.trim().toLowerCase(), right: vocabRight.trim() }]); setVocabWrong(""); setVocabRight(""); } }}
                    className="flex items-center gap-1 rounded-lg bg-white px-3 py-2 text-xs font-medium text-black transition-transform active:scale-95">
                    <Plus size={13} /> Add
                  </button>
                  {vocabSaved && <span className="flex items-center gap-1 text-xs text-emerald-300"><Check size={13} /> Saved</span>}
                </div>
              </Group>
            </>
          )}

          {section === "voice" && (
            <Group title="Awaaz ki pehchan (voiceprint)">
              <Row icon={Mic} label="Voice enrolled" sub={voiceprint?.enrolled ? `${voiceprint.samples} sample(s) saved — face ke saath awaaz bhi match hogi` : "Abhi koi awaaz enroll nahi hai — neeche record karo"}>
                <span className={`text-xs ${voiceprint?.enrolled ? "text-emerald-300" : "text-amber-200/90"}`}>{voiceprint?.enrolled ? "On" : "Off"}</span>
              </Row>
              <Row icon={Mic} label="Pause voice check" sub="On karne par sirf face dekha jayega (awaaz nahi)">
                <Toggle on={voiceLockPaused} onChange={toggleVoiceLock} label="Pause voice check" />
              </Row>
              <div className="flex flex-wrap items-center gap-2 px-4 py-3">
                <button onClick={() => void enrollVoice()} disabled={!!vpBusy}
                  className="rounded-lg bg-white px-4 py-2 text-sm font-medium text-black transition-transform hover:scale-[1.02] active:scale-95 disabled:opacity-50">
                  {vpBusy || "Meri awaaz enroll karo"}
                </button>
                <button onClick={async () => { try { await forgetVoiceprint(); } catch { /* ignore */ } setVoiceprint(await fetchVoiceprintStatus().catch(() => null)); setVpMsg("Awaaz bhool gaya — voice check band hai jab tak dobara enroll na karo."); }}
                  disabled={!voiceprint?.enrolled}
                  className="flex items-center gap-1.5 rounded-lg border border-red-400/25 px-4 py-2 text-sm text-red-200 transition-colors hover:bg-red-400/10 disabled:opacity-35">
                  <Trash2 size={14} /> Awaaz bhool jao
                </button>
                {vpMsg && <p className="w-full text-xs text-white/55">{vpMsg}</p>}
                <p className="w-full text-[11px] leading-relaxed text-white/35">
                  Privacy: sirf tumhari awaaz ka numeric template is machine par rehta hai — recording save nahi hoti.
                  Kisi aur ki awaaz (chahe face tumhara ho) DONNA ignore karegi.
                </p>
              </div>
            </Group>
          )}

          {section === "camera" && (
            <>
              <Group title="Owner lock">
                <Row icon={ScanFace} label="Face enrolled" sub={owner?.enrolled ? `Enrolled ${owner.last_owner_seen_at ? "· last verified " + new Date(owner.last_owner_seen_at * 1000).toLocaleTimeString() : ""}` : "Abhi tak koi face enroll nahi hai"}>
                  <span className={`text-xs ${owner?.enrolled ? "text-emerald-300" : "text-amber-200/90"}`}>{owner?.enrolled ? "On" : "Off"}</span>
                </Row>
                <Row icon={Video} label="Camera permission" sub="Video frames browser ke bahar kabhi nahi jaate">
                  <button onClick={() => void requestPermission("video")} className="rounded-lg border border-white/15 px-3 py-1.5 text-xs text-white/80 transition-colors hover:bg-white/10">Allow karao</button>
                </Row>
                <Row icon={LockOpen} label="Pause camera check (manual unlock)" sub="On karne par DONNA bina face-check ke chalega — sirf apne risk par">
                  <Toggle on={cameraCheckPaused} onChange={toggleCameraPause} label="Pause camera check" />
                </Row>
                <Row icon={Activity} label="Match threshold" sub="Strict rakha hai — stranger accept hone se behtar hai kabhi-kabhi dobara dikhana">
                  <span className="text-xs tabular-nums text-white/60">{owner?.threshold?.toFixed(2) ?? "0.60"}</span>
                </Row>
              </Group>

              <Group title="Actions">
                <div className="flex flex-wrap gap-2 px-4 py-3">
                  <Link href="/chat" className="rounded-lg bg-white px-4 py-2 text-sm font-medium text-black transition-transform hover:scale-[1.02] active:scale-95">
                    {owner?.enrolled ? "Face dobara enroll karo (chat screen)" : "Apna face enroll karo (chat screen)"}
                  </Link>
                  <button onClick={() => void forgetFace()} disabled={!owner?.enrolled}
                    className="flex items-center gap-1.5 rounded-lg border border-red-400/25 px-4 py-2 text-sm text-red-200 transition-colors hover:bg-red-400/10 disabled:opacity-35">
                    <Trash2 size={14} /> Mera face bhool jao
                  </button>
                </div>
                <p className="px-4 pb-4 text-xs leading-relaxed text-white/40">
                  Sirf face <span className="text-white/65">embedding</span> (numbers) is machine par store hota hai —
                  photo kabhi save nahi hoti. Blink/movement se light liveness check hota hai; ye convenience lock hai,
                  bank-grade liveness nahi. Mac ka green camera light tumhara hardware guarantee hai.
                </p>
              </Group>
            </>
          )}

          {section === "identity" && (
            <>
              <Group title="Enrolled log (Identity & Access)">
                {identities.length === 0 && (
                  <p className="px-4 py-4 text-sm text-white/40">Koi identity nahi mili — backend band ho sakta hai, ya pehla face enroll chat screen se karo.</p>
                )}
                {identities.map((u) => (
                  <div key={u.id} className="px-4 py-3">
                    <div className="flex items-center gap-3">
                      <Users size={16} className="shrink-0 text-white/50" />
                      <div className="min-w-0 flex-1">
                        <p className="text-sm text-white/90">
                          {u.display_name}
                          <span className="ml-2 rounded-full border border-white/15 px-2 py-0.5 text-[10px] uppercase tracking-wide text-white/55">{u.role}</span>
                          {u.status !== "active" && (
                            <span className="ml-2 rounded-full border border-red-300/30 px-2 py-0.5 text-[10px] uppercase tracking-wide text-red-200/90">{u.status}</span>
                          )}
                        </p>
                        <p className="text-xs text-white/40">
                          Face: {u.face_enrolled ? `${u.face_templates} template(s) · ${fmtWhen(u.face_enrolled_at)}` : "enroll nahi hai"}
                          {" · "}Awaaz: {u.voice_enrolled ? `${u.voice_samples} sample(s)` : "enroll nahi hai"}
                          {" · "}Last verified: {fmtWhen(u.last_verified_at)}
                        </p>
                      </div>
                    </div>
                    <div className="mt-2.5 flex flex-wrap gap-1.5 pl-7">
                      <button onClick={() => enrollFaceFor(u.id)} disabled={!!idBusy}
                        className="rounded-lg bg-white px-3 py-1.5 text-xs font-medium text-black transition-transform hover:scale-[1.02] active:scale-95 disabled:opacity-50">
                        {u.face_enrolled ? "Face update karo" : "Face enroll karo"}
                      </button>
                      <button onClick={() => void enrollVoiceFor(u)} disabled={!!idBusy}
                        className="rounded-lg border border-white/15 px-3 py-1.5 text-xs text-white/85 transition-colors hover:bg-white/10 disabled:opacity-50">
                        {idBusy.startsWith(`voice-${u.id}`) ? idBusy.split("·")[1]?.trim().startsWith("bolo") ? "Sun raha hoon…" : "Save…" : (u.voice_enrolled ? "Awaaz update karo" : "Awaaz enroll karo")}
                      </button>
                      {u.status === "active" ? (
                        <button onClick={() => void setUserStatus(u, "disabled")} disabled={!!idBusy}
                          className="flex items-center gap-1 rounded-lg border border-white/15 px-3 py-1.5 text-xs text-white/80 transition-colors hover:bg-white/10 disabled:opacity-50">
                          <Ban size={12} /> Disable
                        </button>
                      ) : (
                        <button onClick={() => void setUserStatus(u, "active")} disabled={!!idBusy}
                          className="rounded-lg border border-white/15 px-3 py-1.5 text-xs text-white/85 transition-colors hover:bg-white/10 disabled:opacity-50">
                          Enable
                        </button>
                      )}
                      {u.role !== "owner" && (
                        <>
                          <button onClick={() => void setPermission(u, "tools", !u.permissions.tools)} disabled={!!idBusy}
                            className="rounded-lg border border-white/15 px-3 py-1.5 text-xs text-white/80 transition-colors hover:bg-white/10 disabled:opacity-50">
                            Tools: {u.permissions.tools ? "on" : "off"}
                          </button>
                          <button onClick={() => void setPermission(u, "approve", !u.permissions.approve)} disabled={!!idBusy}
                            className="rounded-lg border border-white/15 px-3 py-1.5 text-xs text-white/80 transition-colors hover:bg-white/10 disabled:opacity-50">
                            Approve: {u.permissions.approve ? "on" : "off"}
                          </button>
                        </>
                      )}
                      {u.role === "owner" ? (
                        <button onClick={() => void setUserStatus(u, "revoked")} disabled={!!idBusy}
                          className="rounded-lg border border-red-400/25 px-3 py-1.5 text-xs text-red-200 transition-colors hover:bg-red-400/10 disabled:opacity-50">
                          Revoke
                        </button>
                      ) : (
                        <button onClick={() => void removeUser(u)} disabled={!!idBusy}
                          className="flex items-center gap-1 rounded-lg border border-red-400/25 px-3 py-1.5 text-xs text-red-200 transition-colors hover:bg-red-400/10 disabled:opacity-50">
                          <Trash2 size={12} /> Delete + data
                        </button>
                      )}
                    </div>
                  </div>
                ))}
                {idMsg && <p className="px-4 pb-3 text-xs text-white/55">{idMsg}</p>}
              </Group>

              <Group title="Naya user jodo (owner hi jod sakta hai)">
                <div className="flex flex-wrap items-center gap-2 px-4 py-3">
                  <input value={newUserName} onChange={(e) => setNewUserName(e.target.value)}
                    placeholder="Naam (jaise Priya)"
                    className="w-44 rounded-lg border border-white/12 bg-white/[0.04] px-3 py-2 text-sm text-white outline-none placeholder:text-white/30 focus:border-white/30"
                    onKeyDown={(e) => { if (e.key === "Enter") void addUser(); }} />
                  <select value={newUserRole} onChange={(e) => setNewUserRole(e.target.value as "trusted" | "guest")}
                    className="rounded-lg border border-white/15 bg-[#17171a] px-2.5 py-2 text-xs text-white/85 outline-none">
                    <option value="trusted">Trusted user</option>
                    <option value="guest">Guest</option>
                  </select>
                  <button onClick={() => void addUser()} disabled={!!idBusy || !newUserName.trim()}
                    className="flex items-center gap-1.5 rounded-lg bg-white px-3 py-2 text-xs font-medium text-black transition-transform active:scale-95 disabled:opacity-40">
                    <UserPlus size={13} /> Jodo + face enroll
                  </button>
                </div>
                <p className="px-4 pb-4 text-xs leading-relaxed text-white/40">
                  Sirf unki jaankari aur sehmati (consent) se hi enroll karo. Anjaan chehre kabhi auto-enroll nahi hote.
                  Har user ka apna face + awaaz template, apni memory aur apni permissions hoti hain — Sumeet ki private baatein kisi aur ko nahi milti.
                </p>
              </Group>

              <Group title="Access policy">
                <Row icon={KeyRound} label="Guest access" sub="Off by default — on karne par guest identity pehchani ja sakti hai (restricted)">
                  <Toggle on={guestAccess} onChange={toggleGuestAccess} label="Guest access" />
                </Row>
                <Row icon={Lock} label="Presence lock grace" sub="Kitni der gayab rehne par DONNA lock ho — thode der ke liye hatne par session bana rehta hai">
                  <select value={presenceGrace} onChange={(e) => changePresenceGrace(Number(e.target.value))}
                    className="rounded-lg border border-white/15 bg-[#17171a] px-2.5 py-1.5 text-xs text-white/85 outline-none">
                    <option value={5000}>5 second</option>
                    <option value={10000}>10 second</option>
                    <option value={15000}>15 second</option>
                    <option value={30000}>30 second</option>
                  </select>
                </Row>
                <Row icon={Shield} label="Secure recovery" sub="Camera/mic kharab ho to Camera & Privacy mein manual unlock hai — owner kabhi permanently lock nahi hota">
                  <span className="text-xs text-white/50">Manual unlock</span>
                </Row>
              </Group>
            </>
          )}

          {section === "memory" && (
            <Group title="Memory">
              <Link href="/memory" className="block transition-colors hover:bg-white/[0.03]">
                <Row icon={Brain} label="Memory Explorer kholo" sub="Facts, episodic log, procedures — sab yahi se manage hota hai">
                  <span className="text-white/40">›</span>
                </Row>
              </Link>
            </Group>
          )}

          {section === "automation" && (
            <Group title="Automation">
              <Link href="/automation" className="block transition-colors hover:bg-white/[0.03]">
                <Row icon={Zap} label="Automation Hub kholo" sub="Saved tasks, approvals, status">
                  <span className="text-white/40">›</span>
                </Row>
              </Link>
            </Group>
          )}

          {section === "history" && (
            <Group title="History — purani conversations">
              {sessions.length === 0 && (
                <p className="px-4 py-4 text-sm text-white/40">Koi saved session nahi mila (backend off ho sakta hai).</p>
              )}
              {sessions.map((s) => (
                <button key={s.id}
                  onClick={async () => {
                    try {
                      const d = await donnaApi.getMessages(s.id);
                      setHistoryMsgs((d.messages ?? []).filter((m) => m.role === "user" || m.role === "assistant"));
                    } catch { setHistoryMsgs([]); }
                  }}
                  className="flex w-full items-center gap-3 px-4 py-3 text-left transition-colors hover:bg-white/[0.03]">
                  <HistoryIcon size={15} className="text-white/40" />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm text-white/85">{s.title || "Conversation"}</span>
                    <span className="block text-xs text-white/35">{s.updated_at ? new Date(s.updated_at).toLocaleString() : s.id.slice(0, 8)}</span>
                  </span>
                </button>
              ))}
              {historyMsgs.length > 0 && (
                <div className="max-h-96 space-y-2 overflow-y-auto px-4 py-4">
                  {historyMsgs.map((m, i) => (
                    <p key={i} className="text-sm leading-relaxed">
                      <span className="mr-2 text-white/35 capitalize">{m.role}</span>
                      <span className="text-white/80">{m.content}</span>
                    </p>
                  ))}
                </div>
              )}
            </Group>
          )}

          {section === "status" && (
            <Group title="System status">
              <Row icon={Activity} label="Backend" sub={health ? (health.backend ? "Chal raha hai" : "Band hai — start_all.py chalao") : "Checking…"}>
                <span className={`h-2 w-2 rounded-full ${health?.backend ? "bg-emerald-400" : "bg-red-400"}`} />
              </Row>
              <Row icon={Activity} label="Developer diagnostics" sub="Model/identity readiness aur matching details — sirf jab tum on karo">
                <Toggle on={showDiagnostics} onChange={setShowDiagnostics} label="Developer diagnostics" />
              </Row>
              {showDiagnostics && (
                <>
                  <Row icon={ScanFace} label="Identity database" sub={identities.length ? `${identities.length} identity(ies) · ${identities.filter((u) => u.face_enrolled).length} face enrolled · ${identities.filter((u) => u.voice_enrolled).length} voice enrolled` : "Koi identity nahi mili (backend off, ya pehla enroll baki hai)"}>
                    <span className={`h-2 w-2 rounded-full ${identities.length ? "bg-emerald-400" : "bg-amber-400"}`} />
                  </Row>
                  <Row icon={ScanFace} label="Face model" sub={owner?.enrolled ? `Template model: ${owner.face_model_id || "—"} · threshold ${owner.threshold?.toFixed(2) ?? "—"}` : "Abhi koi face template nahi"}>
                    <span className="text-xs text-white/50">{owner?.enrolled ? "ready" : "—"}</span>
                  </Row>
                  <Row icon={Mic} label="Voiceprint" sub={voiceprint?.enrolled ? `${voiceprint.samples} sample(s) · threshold ${voiceprint.threshold?.toFixed(2)}` : "Owner voice enroll nahi hai"}>
                    <span className="text-xs text-white/50">{voiceprint?.enrolled ? "ready" : "—"}</span>
                  </Row>
                  <Row icon={Camera} label="Guest access policy" sub={guestAccess ? "Enabled (owner ne on kiya hai)" : "Disabled (default)"}>
                    <span className="text-xs text-white/50">{guestAccess ? "on" : "off"}</span>
                  </Row>
                  <p className="px-4 py-3 text-[11px] leading-relaxed text-white/35">
                    Matching score, latency aur live authentication state chat screen ke neeche-left tiny line mein dikhta hai
                    (face match · status · naam · ms). Recognition latency camera/model ready hone ke baad measure hoti hai.
                  </p>
                </>
              )}
              <Row icon={Brain} label="Ollama / Gemini brain" sub={health?.ollama ?? "—"}>
                <span className={`h-2 w-2 rounded-full ${health?.ollama === "connected" ? "bg-emerald-400" : "bg-white/25"}`} />
              </Row>
              <Row icon={Camera} label="macOS companion" sub="companion/ folder — build karke Accessibility permission do">
                <Link href="/chat" className="text-xs text-white/60 underline-offset-2 hover:underline">Guide ↑</Link>
              </Row>
              <div className="px-4 py-3">
                <button onClick={() => void loadHealth()} className="flex items-center gap-1.5 rounded-lg border border-white/15 px-3 py-1.5 text-xs text-white/80 transition-colors hover:bg-white/10">
                  <RefreshCw size={13} /> Refresh
                </button>
              </div>
            </Group>
          )}
        </main>
      </div>
    </div>
  );
}
