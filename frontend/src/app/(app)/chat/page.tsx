"use client";

/**
 * DONNA main screen — one glossy black oval on black. No chat bubbles,
 * no typing box (Settings → Text fallback is the only exception, OFF
 * by default), no sidebar. Tap oval = talk, hold oval = push-to-talk,
 * hold ⌥ = dictate, double-tap ⌥ = talk. Camera owner-lock gates all
 * voice/agent actions; enrollment happens right here on first run.
 */
import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { motion, AnimatePresence } from 'framer-motion';
import { Settings as SettingsIcon, Check, X, ScanFace } from 'lucide-react';
import DonnaOval from '@/components/oval/DonnaOval';
import DictationPill from '@/components/oval/DictationPill';
import { useDonnaVoice } from '@/hooks/useDonnaVoice';
import { useOwnerLock } from '@/hooks/useOwnerLock';
import { useBehaviorStore, ownerAllowed } from '@/store/behaviorStore';
import { matchWakePhrase } from '@/lib/wakeword';
import { textFallbackEnabled } from '@/lib/faceLock';

export default function ChatPage() {
  const voice = useDonnaVoice();
  const lock = useOwnerLock();
  const ownerStatus = useBehaviorStore((s) => s.ownerStatus);
  const cameraOn = useBehaviorStore((s) => s.cameraOn);
  const faceScore = useBehaviorStore((s) => s.faceScore);
  const identitiesLoaded = useBehaviorStore((s) => s.identitiesLoaded);
  const recognizedUser = useBehaviorStore((s) => s.recognizedUser);
  const pendingApprovals = useBehaviorStore((s) => s.pendingApprovals);
  const agentState = useBehaviorStore((s) => s.state);

  const [textFallback, setTextFallback] = useState(false);
  const [draft, setDraft] = useState('');
  const [ovalSize, setOvalSize] = useState(380);
  const optionHeldRef = useRef(false);
  const prewarmedRef = useRef(false);
  const voiceRef = useRef(voice);
  voiceRef.current = voice;

  useEffect(() => {
    setTextFallback(textFallbackEnabled());
    const onStorage = () => setTextFallback(textFallbackEnabled());
    window.addEventListener('storage', onStorage);
    const onResize = () => setOvalSize(Math.max(250, Math.min(400, Math.round(window.innerHeight * 0.52))));
    onResize();
    window.addEventListener('resize', onResize);
    return () => { window.removeEventListener('storage', onStorage); window.removeEventListener('resize', onResize); };
  }, []);

  const enrolling = ownerStatus === 'enrolling' || agentState === 'ENROLLING';
  // Enrollment is offered ONLY when the identity database has answered
  // and holds no face templates (first setup), or Settings handed off a
  // specific user to enroll. A recognition miss, a dark room or a backend
  // hiccup must never present this screen again.
  const notEnrolled = identitiesLoaded && lock.enrolled === false && !enrolling && ownerStatus !== 'disabled';
  const locked = ownerStatus === 'locked' || ownerStatus === 'unknown' || ownerStatus === 'initializing';

  // Greet each recognized identity once per page load, with a 60s
  // cooldown per user: borderline flicker (a stranger hovering near the
  // threshold) must not re-fire "Welcome back" on every reacquire.
  const greetedRef = useRef<{ userId: string; at: number } | null>(null);
  useEffect(() => {
    if (recognizedUser) {
      const g = greetedRef.current;
      if (!g || g.userId !== recognizedUser.userId || Date.now() - g.at > 60000) {
        greetedRef.current = { userId: recognizedUser.userId, at: Date.now() };
        voice.announce(`Welcome back, ${recognizedUser.displayName}.`, 'assistant');
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [recognizedUser?.userId, recognizedUser?.displayName]);

  // Pre-warm the microphone once the owner is recognized so ⌥ / tap
  // starts recording with zero cold-start delay.
  useEffect(() => {
    if ((ownerStatus === 'recognized' || ownerStatus === 'disabled') && !prewarmedRef.current) {
      prewarmedRef.current = true;
      void voice.prewarmMic();
    }
  }, [ownerStatus, voice]);

  // ── Wake word "Hey Donna" (browser speech recognition, face-gated) ──
  // Runs only while the owner is recognized and SERA is idle. Saying
  // "Hey Donna" + command sends it straight to SERA; just "Hey Donna"
  // opens the mic. Unsupported browsers simply skip this (⌥/tap still work).
  useEffect(() => {
    if (!(ownerStatus === 'recognized' || ownerStatus === 'disabled')) return;
    const SR = (window as unknown as { SpeechRecognition?: unknown; webkitSpeechRecognition?: unknown }).SpeechRecognition
      || (window as unknown as { webkitSpeechRecognition?: unknown }).webkitSpeechRecognition;
    if (!SR) return;
    let alive = true;
    let rec: { start: () => void; stop: () => void; onresult: unknown; onerror: unknown; onend: unknown } | null = null;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const schedule = (ms: number) => { if (timer) clearTimeout(timer); timer = setTimeout(start, ms); };
    const start = () => {
      if (!alive) return;
      const st = useBehaviorStore.getState();
      const v = voiceRef.current;
      if (!ownerAllowed(st.ownerStatus) || v.listening || v.dictating
        || ['LISTENING', 'THINKING', 'SPEAKING', 'EXECUTING', 'ENROLLING'].includes(st.state)) {
        schedule(1500);
        return;
      }
      try {
        const r = new (SR as new () => Record<string, unknown>)() as unknown as NonNullable<typeof rec>;
        rec = r;
        const rr = r as unknown as Record<string, unknown>;
        rr.continuous = true;
        rr.interimResults = true;
        rr.lang = 'en-IN';
        (r as unknown as { onresult: unknown }).onresult = (e: unknown) => {
          const el = document.activeElement as HTMLElement | null;
          if (el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA')) return;
          const ev = e as { results: ArrayLike<{ 0: { transcript: string } }> };
          let txt = '';
          for (let i = 0; i < ev.results.length; i++) txt += ev.results[i][0].transcript;
          const { matched, remainder } = matchWakePhrase(txt);
          if (!matched) return;
          try { r.stop(); } catch { /* already stopped */ }
          const vv = voiceRef.current;
          if (remainder) void vv.sendText(remainder);
          else void vv.startTalk();
          schedule(3000); // resume wake listening after the exchange settles
        };
        (r as unknown as { onerror: unknown }).onerror = (e: unknown) => {
          if ((e as { error?: string })?.error === 'not-allowed') alive = false;
        };
        (r as unknown as { onend: unknown }).onend = () => { if (alive) schedule(1200); };
        (r as unknown as { start: () => void }).start();
      } catch {
        schedule(2500);
      }
    };
    start();
    return () => {
      alive = false;
      if (timer) clearTimeout(timer);
      try { rec?.stop(); } catch { /* ignore */ }
    };
  }, [ownerStatus]);

  const handleTap = () => {
    if (notEnrolled) { void lock.startEnrollment(); return; }
    if (ownerStatus === 'unavailable') { void lock.retryCamera(); return; }
    void voice.startTalk();
  };

  // ── ⌥ key = engine-style push-to-talk to DONNA (tab focused):
  //    press ⌥ → mic opens instantly → speak → release ⌥ → message
  //    is transcribed and sent to DONNA right away. Esc cancels.
  //    (Global dictation into OTHER apps is the macOS companion's job:
  //    hold ⌥ there = paste at cursor, double-tap ⌥ = talk.)
  useEffect(() => {
    const isEditable = () => {
      const el = document.activeElement as HTMLElement | null;
      return !!el && (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT');
    };
    const onDown = (e: KeyboardEvent) => {
      if (e.key !== 'Alt' || e.repeat || isEditable() || optionHeldRef.current) return;
      e.preventDefault();
      optionHeldRef.current = true;
      void voice.pressStart();
    };
    const onUp = (e: KeyboardEvent) => {
      if (e.key !== 'Alt' || !optionHeldRef.current) return;
      e.preventDefault();
      optionHeldRef.current = false;
      void voice.pressEnd();
    };
    const onKey = (e: KeyboardEvent) => {
      // Esc cancels any active recording: ⌥ push-to-talk or tap/VAD session.
      if (e.key === 'Escape' && (optionHeldRef.current || voice.listening || voice.dictating)) {
        optionHeldRef.current = false;
        voice.cancelRecording();
      }
    };
    window.addEventListener('keydown', onDown);
    window.addEventListener('keyup', onUp);
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('keydown', onDown);
      window.removeEventListener('keyup', onUp);
      window.removeEventListener('keydown', onKey);
    };
  }, [voice]);

  const defaultCaption = (() => {
    if (enrolling) {
      if (lock.enrollError) return lock.enrollError;
      return lock.faceTooSmall
        ? 'Face thoda chhota hai — camera ke paas aao, face circle mein bada rakho.'
        : lock.faceSeen || lock.enrollCapture > 0
          ? `${lock.enrollStage}…`
          : 'Face nahi dikh raha — laptop ke camera ke paas aao, face circle mein bada rakho.';
    }
    if (ownerStatus === 'initializing' || ownerStatus === 'unknown') return 'DONNA jaag rahi hai…';
    if (ownerStatus === 'no_enrolled_identity') return 'Pehli baar? Apna face enroll karo, phir DONNA sirf tumse baat karegi.';
    if (ownerStatus === 'verifying') return recognizedUser ? '' : 'Face pehchanne ki koshish kar rahi hoon…';
    if (ownerStatus === 'unrecognized') return 'Sirf enrolled logo ke liye locked hai.';
    if (ownerStatus === 'unavailable') return 'Camera ya backend nahi mila — Settings mein permission do, ya yahan tap karke dobara try karo.';
    if (ownerStatus === 'locked') return 'Camera locked — face dhoond rahi hoon…';
    return '';
  })();

  const caption = voice.caption || defaultCaption;
  const captionIsDefault = !voice.caption;

  return (
    <div className="relative flex h-full w-full flex-col items-center justify-center bg-black overflow-hidden">
      <DictationPill visible={voice.listening || voice.dictating} levelRef={voice.levelRef} />

      {/* wordmark (top-left, like Hex) + gear (top-right, whisper-quiet) */}
      <Link href="/settings" title="DONNA Settings"
        className="absolute top-5 left-6 z-20 flex items-center gap-2 text-sm font-medium tracking-[0.18em] text-white/80 hover:text-white transition-colors">
        <span className="flex h-6 w-6 items-center justify-center rounded-md border border-white/25 bg-white/5 text-[11px] font-semibold tracking-normal">D</span>
        DONNA
      </Link>
      <div className="absolute top-5 right-6 z-20 flex items-center gap-3">
        {cameraOn && (
          <Link href="/settings" title="Camera on hai — Camera & Privacy kholo"
            className="flex items-center gap-1.5 text-[11px] text-white/45 hover:text-white/80 transition-colors">
            <span className={`inline-block h-1.5 w-1.5 rounded-full ${ownerStatus === 'recognized' ? 'bg-emerald-400' : 'bg-amber-400'} animate-pulse`} />
            <ScanFace size={15} />
          </Link>
        )}
        <Link href="/settings" title="Settings" className="text-white/40 hover:text-white/85 transition-colors">
          <SettingsIcon size={19} />
        </Link>
      </div>

      {/* camera preview — PiP when idle, large circle while enrolling.
          One persistent <video> (stream stays attached), restyled. */}
      <video
        ref={lock.videoRef}
        autoPlay playsInline muted
        className="object-cover bg-neutral-900 transition-all duration-500 ease-out"
        style={enrolling ? {
          position: 'fixed', top: '13%', left: '50%', transform: 'translateX(-50%) scaleX(-1)',
          width: 320, height: 320, borderRadius: '50%', zIndex: 40,
          border: '2px solid rgba(255,255,255,0.35)', boxShadow: '0 0 0 10px rgba(255,255,255,0.05), 0 30px 80px rgba(0,0,0,0.8)',
          transformOrigin: 'center',
        } : {
          position: 'fixed', right: 18, bottom: 18, width: 188, height: 188,
          borderRadius: '50%', zIndex: 30, opacity: cameraOn ? 0.95 : 0,
          transform: 'scaleX(-1)',
          border: ownerStatus === 'recognized' ? '2px solid rgba(52,211,153,0.55)' : '1px solid rgba(255,255,255,0.2)',
          boxShadow: '0 18px 50px rgba(0,0,0,0.7)',
          pointerEvents: cameraOn ? 'auto' : 'none',
        }}
      />

      {/* enrollment progress */}
      {enrolling && (
        <div className="fixed left-1/2 top-[16%] z-50 flex -translate-x-1/2 flex-col items-center" style={{ marginTop: 344 }}>
          <div className="flex gap-1.5 mb-3">
            {Array.from({ length: lock.enrollNeeded }).map((_, i) => (
              <span key={i} className={`h-1.5 w-1.5 rounded-full transition-colors ${i < lock.enrollCapture ? 'bg-white' : 'bg-white/25'}`} />
            ))}
          </div>
          <div className="flex gap-2">
            {lock.enrollError && (
              <button onClick={lock.retryEnrollSave}
                className="rounded-full bg-white px-4 py-1.5 text-xs font-medium text-black transition-transform active:scale-95">
                Dobara save karo
              </button>
            )}
            <button onClick={lock.cancelEnrollment}
              className="rounded-full border border-white/20 px-4 py-1.5 text-xs text-white/70 hover:bg-white/10 transition-colors">
              Cancel
            </button>
          </div>
        </div>
      )}

      {/* the oval */}
      <div className="flex flex-col items-center" style={{ marginTop: enrolling ? '52vh' : 0 }}>
        <DonnaOval
          size={ovalSize}
          onTap={handleTap}
          onHoldStart={() => { if (!notEnrolled) void voice.pressStart(); }}
          onHoldEnd={() => { void voice.pressEnd(); }}
        />

        {/* Enrollment CTA — first setup ONLY (identity DB answered, zero
            templates). Recognition misses never route here; re-enrollment
            lives in Settings → Identity & Access. */}
        {notEnrolled && (
          <button
            onClick={() => { void lock.startEnrollment(); }}
            className="mt-7 rounded-full bg-white px-6 py-2.5 text-sm font-medium text-black transition-transform hover:scale-[1.03] active:scale-95"
          >
            Mera face enroll karo
          </button>
        )}
        {ownerStatus === 'unavailable' && (
          <>
            <button
              onClick={() => { void lock.retryCamera(); }}
              className="mt-7 rounded-full border border-white/25 px-6 py-2.5 text-sm text-white/85 transition-colors hover:bg-white/10"
            >
              Camera dobara on karo
            </button>
            <Link href="/settings"
              className="mt-3 text-xs text-white/40 transition-colors hover:text-white/75">
              Settings mein manual unlock
            </Link>
          </>
        )}

        {/* captions (subtitles, not chat bubbles) */}
        <div className="mt-7 flex h-16 max-w-xl items-start justify-center px-6">
          <AnimatePresence mode="wait">
            {caption && (
              <motion.p
                key={caption.slice(0, 48) + String(voice.captionKind)}
                initial={{ opacity: 0, y: 6, filter: 'blur(4px)' }}
                animate={{ opacity: 1, y: 0, filter: 'blur(0px)' }}
                exit={{ opacity: 0, y: -4 }}
                transition={{ duration: 0.3 }}
                className={`text-center text-[15px] leading-relaxed ${
                  captionIsDefault ? 'text-white/45'
                  : voice.captionKind === 'user' ? 'text-white/55 italic'
                  : voice.captionKind === 'system' ? 'text-amber-200/80 text-sm'
                  : 'text-white/90'
                }`}
              >
                {caption}
              </motion.p>
            )}
          </AnimatePresence>
        </div>

        {/* voice-first approval chip (tap also works) */}
        <AnimatePresence>
          {pendingApprovals.length > 0 && (
            <motion.div
              initial={{ opacity: 0, y: 10, scale: 0.97 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, scale: 0.98 }}
              className="mt-2 w-full max-w-md rounded-2xl border border-amber-300/25 bg-[#141318]/95 px-5 py-4"
            >
              <p className="text-[11px] uppercase tracking-[0.14em] text-amber-200/80 mb-1.5">
                Permission chahiye · {pendingApprovals[0].risk_level} risk
              </p>
              <p className="text-sm leading-relaxed text-white/85">{pendingApprovals[0].description}</p>
              <p className="mt-1 text-xs text-white/40">Bolo — “haan karo” ya “nahi, mat karo”</p>
              <div className="mt-3 flex gap-2">
                <button
                  onClick={() => voice.decideApproval(pendingApprovals[0].id, true)}
                  className="flex flex-1 items-center justify-center gap-1.5 rounded-xl bg-white py-2 text-sm font-medium text-black transition-transform active:scale-95">
                  <Check size={15} /> Haan, karo
                </button>
                <button
                  onClick={() => voice.decideApproval(pendingApprovals[0].id, false)}
                  className="flex flex-1 items-center justify-center gap-1.5 rounded-xl border border-white/15 bg-white/5 py-2 text-sm text-white/85 transition-transform active:scale-95">
                  <X size={15} /> Nahi, mat karo
                </button>
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </div>

      {/* emergency text fallback — only when explicitly enabled in Settings */}
      {textFallback && (
        <form
          className="absolute bottom-6 left-1/2 flex w-full max-w-md -translate-x-1/2 items-center gap-2 px-5"
          onSubmit={(e) => { e.preventDefault(); if (draft.trim()) { void voice.sendText(draft.trim()); setDraft(''); } }}
        >
          <input
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="Emergency text fallback…"
            className="flex-1 rounded-full border border-white/15 bg-white/[0.06] px-5 py-3 text-sm text-white outline-none placeholder:text-white/30 focus:border-white/35"
          />
          <button type="submit" className="rounded-full bg-white px-5 py-3 text-sm font-medium text-black active:scale-95 transition-transform">
            Bhejo
          </button>
        </form>
      )}

      {/* dev-honesty line: last face-match score (tiny, bottom-left) */}
      {cameraOn && !enrolling && (
        <div className="absolute bottom-4 left-5 z-10 text-[10px] tabular-nums text-white/25">
          face match {faceScore !== null ? faceScore.toFixed(2) : '—'} · {ownerStatus}
          {recognizedUser ? ` · ${recognizedUser.displayName}` : ''}
          {lock.lastLatencyMs !== null ? ` · ${lock.lastLatencyMs}ms` : ''}
        </div>
      )}
    </div>
  );
}
