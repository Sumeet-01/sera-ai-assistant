'use client';

/**
 * DONNA voice loop (extracted from the old chat page, behaviour preserved):
 * WebSocket chat + progressive sentence-chunked TTS + viseme sync,
 * persistent mic with VAD utterance detection, interim captions,
 * barge-in, voice-first safety approvals, and Option-key dictation.
 *
 * STT authority stays backend Whisper/Hex (/api/v1/perception/stt);
 * Web Speech interim results are used only as a live caption aid.
 * Every action is gated by the camera owner-lock: no recognized owner
 * (and lock not explicitly disabled in Settings) → nothing is sent,
 * nothing executes, nothing is spoken to a stranger.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { useBehaviorStore, ownerAllowed, type PendingApproval } from '@/store/behaviorStore';
import { MODE_STORAGE_KEY, authHeaders, getApiToken } from '@/lib/api';
import { classifyApprovalDecision } from '@/lib/approval';
import { fetchVoiceprintStatus, verifyVoiceprint, voiceLockDisabled } from '@/lib/faceLock';
import { TurnDetector } from '@/lib/turnDetection';

export type CaptionKind = 'user' | 'assistant' | 'system';

const PERSONA = 'donna';
const LANGUAGE = 'hinglish';
const DEV_USER_ID = '00000000-0000-0000-0000-000000000001';
const SILENCE_END_MS = 850;
const NO_SPEECH_TIMEOUT_MS = 9000;

function pickMime(): string | undefined {
  if (typeof MediaRecorder === 'undefined') return undefined;
  for (const m of ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus']) {
    if (MediaRecorder.isTypeSupported(m)) return m;
  }
  return undefined;
}

export interface DonnaVoice {
  listening: boolean;
  dictating: boolean;
  caption: string;
  captionKind: CaptionKind;
  announce: (text: string, kind?: CaptionKind) => void;
  levelRef: React.RefObject<number>;
  startTalk: () => Promise<void>;
  stopTalk: () => void;
  pressStart: () => Promise<void>;
  pressEnd: () => Promise<void>;
  prewarmMic: () => Promise<void>;
  cancelRecording: () => void;
  startDictation: () => Promise<boolean>;
  stopDictation: () => Promise<string>;
  cancelDictation: () => void;
  sendText: (text: string) => Promise<void>;
  decideApproval: (id: string, approved: boolean) => void;
  lockedNow: () => boolean;
}

export function useDonnaVoice(): DonnaVoice {
  const [listening, setListening] = useState(false);
  const [dictating, setDictating] = useState(false);
  const [caption, setCaption] = useState('');
  const [captionKind, setCaptionKind] = useState<CaptionKind>('assistant');
  const recognizedUserId = useBehaviorStore((s) => s.recognizedUser?.userId || null);

  const wsRef = useRef<WebSocket | null>(null);
  const wsUserRef = useRef<string | null>(null); // identity the live socket belongs to
  const sessionId = useRef(crypto.randomUUID());
  const ttsAbortRef = useRef<AbortController | null>(null);
  const speakBufferRef = useRef('');
  const chunkSeqRef = useRef(0);
  const deliverSeqRef = useRef(0);
  const pendingChunksRef = useRef(new Map<number, unknown>());
  const captionTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const approvalSpokenRef = useRef<Set<string>>(new Set());
  const streamCaptionRef = useRef('');
  // Hybrid turn detection + stale-response rejection (§5/§10/§11):
  // the detector learns this speaker's continuation gaps; the active
  // response id lets late tokens from a barged-in turn be dropped.
  const turnDetectorRef = useRef(new TurnDetector());
  const interimTextRef = useRef('');
  const activeResponseIdRef = useRef<string | null>(null);

  // mic / VAD
  const streamRef = useRef<MediaStream | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const analyserRef = useRef<AnalyserNode | null>(null);
  const levelRef = useRef(0);
  const vadTimerRef = useRef<ReturnType<typeof setInterval> | null>(null); // tap-listen VAD
  const bargeTimerRef = useRef<ReturnType<typeof setInterval> | null>(null); // barge-in watch
  const approvalTimerRef = useRef<ReturnType<typeof setInterval> | null>(null); // approval listen
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<BlobPart[]>([]);
  const discardRef = useRef(false);
  const interimRef = useRef<unknown>(null);
  const sessionRef = useRef(0); // increments per utterance; stale async work checks it
  const approvalListenRef = useRef(false);
  const micIdleTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const { setState, requestInterrupt } = useBehaviorStore.getState();

  const lockedNow = useCallback(() => {
    return !ownerAllowed(useBehaviorStore.getState().ownerStatus);
  }, []);

  /** Backend identity for chat/memory scoping: the face-verified user when
   *  present, else the fixed dev identity (lock disabled / first setup). */
  const activeUserId = useCallback((): string => {
    return useBehaviorStore.getState().recognizedUser?.userId || DEV_USER_ID;
  }, []);
  const activeUserName = useCallback((): string => {
    return useBehaviorStore.getState().recognizedUser?.displayName || 'Sumeet';
  }, []);

  const showCaption = useCallback((text: string, kind: CaptionKind, holdMs = 6000) => {
    setCaption(text);
    setCaptionKind(kind);
    if (captionTimerRef.current) clearTimeout(captionTimerRef.current);
    if (holdMs > 0) {
      captionTimerRef.current = setTimeout(() => { setCaption(''); }, holdMs);
    }
  }, []);

  // ── Progressive TTS (identical chunking/ordering to the old chat page) ──
  const flushPendingChunks = useCallback(() => {
    while (pendingChunksRef.current.has(deliverSeqRef.current)) {
      const payload = pendingChunksRef.current.get(deliverSeqRef.current);
      pendingChunksRef.current.delete(deliverSeqRef.current);
      deliverSeqRef.current += 1;
      if (payload) {
        window.dispatchEvent(new CustomEvent('play-donna-voice', { detail: { fullSyncPayload: payload } }));
      }
    }
  }, []);

  const failChunk = useCallback((seq: number) => {
    pendingChunksRef.current.set(seq, null);
    flushPendingChunks();
  }, [flushPendingChunks]);

  const ttsWarnedRef = useRef(false);
  const fetchSpeakChunk = useCallback(async (text: string, seq: number, signal: AbortSignal) => {
    const warnOnce = (why: string) => {
      console.error(`[DONNA voice] TTS chunk failed (${why})`, text.slice(0, 60));
      if (!ttsWarnedRef.current) {
        ttsWarnedRef.current = true;
        showCaption('Awaaz nahi aa rahi — voice provider fail ho gaya. Captions chal rahe hain; backend terminal mein ElevenLabs/Edge errors check karo.', 'system', 12000);
      }
    };
    try {
      const apiUrl = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
      const form = new FormData();
      form.append('text', text);
      form.append('persona', PERSONA);
      form.append('language', LANGUAGE);
      const res = await fetch(`${apiUrl}/api/v1/perception/tts/sync`, {
        method: 'POST', body: form, signal, headers: authHeaders(),
      });
      if (signal.aborted) return;
      if (!res.ok) { warnOnce(`HTTP ${res.status}`); failChunk(seq); return; }
      const data = await res.json();
      if (data.audio && !signal.aborted) {
        ttsWarnedRef.current = false;
        pendingChunksRef.current.set(seq, data);
        flushPendingChunks();
      } else if (!signal.aborted) { warnOnce('empty audio'); failChunk(seq); }
    } catch (e) {
      if (!signal.aborted) { warnOnce((e as Error)?.message || 'network'); failChunk(seq); }
      if ((e as Error)?.name !== 'AbortError') console.error('[DONNA voice] TTS chunk error:', e);
    }
  }, [failChunk, flushPendingChunks, showCaption]);

  const queueSpeakText = useCallback((text: string) => {
    const clean = text.trim();
    if (!clean || !ttsAbortRef.current || ttsAbortRef.current.signal.aborted) return;
    const seq = chunkSeqRef.current++;
    void fetchSpeakChunk(clean, seq, ttsAbortRef.current.signal);
  }, [fetchSpeakChunk]);

  const speakStreamingText = useCallback((token: string) => {
    speakBufferRef.current += token;
    let guard = 0;
    while (guard++ < 20) {
      const buf = speakBufferRef.current;
      const sent = buf.match(/^([\s\S]{6,}?[.!?]["'”’]?)(?=\s|$)/);
      if (sent) { queueSpeakText(sent[1]); speakBufferRef.current = buf.slice(sent[0].length); continue; }
      const clauseAt = Math.max(buf.indexOf(','), buf.indexOf(';'));
      if (clauseAt >= 20 && buf.length > clauseAt + 1) {
        queueSpeakText(buf.slice(0, clauseAt + 1));
        speakBufferRef.current = buf.slice(clauseAt + 1);
        continue;
      }
      if (buf.length >= 80) {
        const cut = buf.lastIndexOf(' ', 80);
        const at = cut >= 40 ? cut : 80;
        queueSpeakText(buf.slice(0, at));
        speakBufferRef.current = buf.slice(at);
        continue;
      }
      break;
    }
  }, [queueSpeakText]);

  const flushSpeakBuffer = useCallback(() => {
    const rest = speakBufferRef.current.trim();
    speakBufferRef.current = '';
    if (rest.length >= 4) queueSpeakText(rest);
  }, [queueSpeakText]);

  const resetSpeech = useCallback(() => {
    ttsAbortRef.current?.abort();
    ttsAbortRef.current = new AbortController();
    speakBufferRef.current = '';
    chunkSeqRef.current = 0;
    deliverSeqRef.current = 0;
    pendingChunksRef.current.clear();
    requestInterrupt();
  }, [requestInterrupt]);

  const speakNow = useCallback((text: string) => {
    resetSpeech();
    speakBufferRef.current = '';
    speakStreamingText(text);
    flushSpeakBuffer();
  }, [resetSpeech, speakStreamingText, flushSpeakBuffer]);

  const announce = useCallback((text: string, kind: CaptionKind = 'system') => {
    showCaption(text, kind);
  }, [showCaption]);

  // ── WebSocket chat ─────────────────────────────────────────────────────────
  const decideApproval = useCallback((id: string, approved: boolean) => {
    useBehaviorStore.getState().removePendingApproval(id);
    approvalSpokenRef.current.delete(id);
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: approved ? 'approve' : 'deny', request_id: id }));
    } else {
      showCaption('Connection band hai — decision nahi gaya, kuch run nahi hua.', 'system');
    }
  }, [showCaption]);

  useEffect(() => {
    // One socket per identity, switched deliberately:
    // - switching user → fresh chat session (no cross-user context bleed)
    // - brief recognition loss (null) → keep the user's socket/session for
    //   12s instead of reconnecting as dev and back (flap/reconnect storm)
    // - backend 4403 (identity not in registry) → stop retrying, say why
    let cancelled = false;
    let retryTimer: ReturnType<typeof setTimeout> | null = null;
    let switchTimer: ReturnType<typeof setTimeout> | null = null;
    const apiUrl = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
    const token = getApiToken();

    const connectFor = (uid: string) => {
      if (cancelled) return;
      if (wsUserRef.current !== uid) {
        sessionId.current = crypto.randomUUID();
        wsUserRef.current = uid;
      }
      try { wsRef.current?.close(); } catch { /* already closed */ }
      const wsUrl = apiUrl.replace('http', 'ws') + `/ws/${uid}` + (token ? `?token=${encodeURIComponent(token)}` : '');
      const connect = () => {
        if (cancelled) return;
        try {
          const ws = new WebSocket(wsUrl);
          wsRef.current = ws;
          ws.onopen = () => {
            useBehaviorStore.getState().setWsConnected(true);
            try {
              const mode = window.localStorage.getItem(MODE_STORAGE_KEY);
              if (mode === 'supervised' || mode === 'autopilot' || mode === 'lockdown') {
                ws.send(JSON.stringify({ type: 'set_mode', mode }));
              }
            } catch { /* ignore */ }
          };
        ws.onmessage = (event) => {
          const data = JSON.parse(event.data);
          const store = useBehaviorStore.getState();
          if (data.response_id && activeResponseIdRef.current && data.response_id !== activeResponseIdRef.current) {
            return; // stale token from a barged-in/cancelled turn — drop it
          }
          if (data.event === 'proactive_suggestion') {
            // Real dated intention coming due (§42/§43). Speak it only
            // when idle — never talk over an ongoing exchange.
            const st = useBehaviorStore.getState();
            if (!st.isSpeaking && st.state !== 'LISTENING') {
              const text = String(data.data?.content || '');
              if (text) { showCaption(text, 'assistant'); speakNow(text); }
            }
          } else if (data.event === 'token') {
            store.setState('SPEAKING');
            speakStreamingText(data.data);
            streamCaptionRef.current += data.data;
            setCaption(streamCaptionRef.current);
            setCaptionKind('assistant');
          } else if (data.event === 'response_done') {
            store.setState(store.ownerStatus === 'recognized' || store.ownerStatus === 'disabled' ? 'IDLE' : store.state);
            flushSpeakBuffer();
            streamCaptionRef.current='';
            showCaption(String(data.data), 'assistant', 14000);
            const approval = data.metadata?.approval_required;
            if (approval?.id) {
              store.addPendingApproval({
                id: approval.id, action_type: approval.action_type ?? 'tool',
                description: approval.description ?? String(data.data).slice(0, 200),
                risk_level: approval.risk_level ?? 'high',
              });
            }
            startBargeWatchRef.current?.();
          } else if (data.event === 'approval_required') {
            const a = data.data ?? {};
            if (a.id) {
              store.addPendingApproval({
                id: a.id, action_type: a.action_type ?? 'tool',
                description: a.description ?? '', risk_level: a.risk_level ?? 'high',
              });
            }
          } else if (data.event === 'approval_executed') {
            if (data.data?.id) store.removePendingApproval(data.data.id);
          } else if (data.event === 'denied') {
            store.removePendingApproval(data.data);
            showCaption("Theek hai — ye action nahi karenge.", 'assistant');
            speakNow('Theek hai, ye action nahi karenge.');
          } else if (data.event === 'approval_failed') {
            store.removePendingApproval(data.data);
            showCaption('Ye approval ab valid nahi hai — kuch run nahi hua.', 'system');
          } else if (data.event === 'thinking') {
            store.setState('THINKING');
          } else if (data.event === 'emotion_update') {
            const emotion = data.data?.emotion ?? data.data;
            if (emotion) window.dispatchEvent(new CustomEvent('donna-gesture', { detail: { gesture: emotion } }));
          } else if (data.event === 'gesture_hint') {
            const gesture = data.data?.gesture;
            if (gesture) window.dispatchEvent(new CustomEvent('donna-gesture', { detail: { gesture } }));
          } else if (data.event === 'executing') {
            store.setState('EXECUTING');
          } else if (data.event === 'approved') {
            store.removePendingApproval(data.data);
          } else if (data.event === 'error') {
            store.setState('WARNING');
            setTimeout(() => { if (useBehaviorStore.getState().state === 'WARNING') useBehaviorStore.getState().setState('IDLE'); }, 2600);
          }
        };
          ws.onclose = (ev: CloseEvent) => {
            useBehaviorStore.getState().setWsConnected(false);
            if (cancelled) return;
            if (ev.code === 4403 || ev.code === 4401) {
              // Identity rejected / bad token: retrying will never help.
              wsUserRef.current = null;
              showCaption(ev.code === 4403
                ? 'Ye identity backend par valid nahi hai — Settings → Identity & Access check karo.'
                : 'API token invalid hai — Settings → Access check karo.', 'system');
              return;
            }
            retryTimer = setTimeout(connect, 3000);
          };
          ws.onerror = () => ws.close();
        } catch {
          if (!cancelled) retryTimer = setTimeout(connect, 3000);
        }
      };
      connect();
    };

    const desired = recognizedUserId || DEV_USER_ID;
    const current = wsUserRef.current;
    if (!recognizedUserId && current && current !== DEV_USER_ID
      && wsRef.current?.readyState === WebSocket.OPEN) {
      switchTimer = setTimeout(() => { if (!cancelled) connectFor(DEV_USER_ID); }, 12000);
      return () => {
        cancelled = true;
        if (switchTimer) clearTimeout(switchTimer);
        // socket intentionally kept: next effect either reuses it (same
        // user back) or connectFor() closes it (different user).
      };
    }
    connectFor(desired);
    return () => {
      cancelled = true;
      if (retryTimer) clearTimeout(retryTimer);
      if (switchTimer) clearTimeout(switchTimer);
      wsRef.current?.close();
      wsUserRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [recognizedUserId]);

  useEffect(() => () => { try { wsRef.current?.close(); } catch { /* ignore */ } }, []);

  // Restore latest session id for the *recognized* user only (episodic
  // continuity without cross-user leakage).
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const apiUrl = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
        const scoped = recognizedUserId ? `?user_id=${encodeURIComponent(recognizedUserId)}` : '';
        const res = await fetch(`${apiUrl}/api/v1/sessions${scoped}`, { headers: authHeaders() });
        if (!res.ok) return;
        const d = await res.json();
        const latest = d.sessions?.[0];
        if (!cancelled && latest?.id) sessionId.current = latest.id;
      } catch { /* backend offline — fresh session */ }
    })();
    return () => { cancelled = true; };
  }, [recognizedUserId]);

  // ── Mic / VAD ──────────────────────────────────────────────────────────────
  const ensureMic = useCallback(async (opts?: { silent?: boolean }): Promise<boolean> => {
    if (micIdleTimerRef.current) { clearTimeout(micIdleTimerRef.current); micIdleTimerRef.current = null; }
    if (streamRef.current && analyserRef.current) {
      // A suspended AudioContext feeds the analyser silence (dead VAD) even
      // though MediaRecorder still captures — always try to resume it.
      if (audioCtxRef.current?.state === 'suspended') void audioCtxRef.current.resume().catch(() => undefined);
      return true;
    }
    try {
      let deviceId: string | undefined;
      try { deviceId = window.localStorage.getItem('donna_mic_device') || undefined; } catch { /* ignore */ }
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true, noiseSuppression: true, autoGainControl: true,
          ...(deviceId ? { deviceId: { exact: deviceId } } : {}),
        },
      }).catch(async () => {
        // stale saved device (unplugged) — fall back to the default mic
        return navigator.mediaDevices.getUserMedia({
          audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
        });
      });
      streamRef.current = stream;
      const Ctx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      const ctx = new Ctx();
      audioCtxRef.current = ctx;
      if (ctx.state === 'suspended') void ctx.resume().catch(() => undefined);
      const src = ctx.createMediaStreamSource(stream);
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 512;
      src.connect(analyser);
      analyserRef.current = analyser;
      const buf = new Float32Array(analyser.fftSize);
      const meter = () => {
        if (!analyserRef.current) return;
        analyser.getFloatTimeDomainData(buf);
        let sum = 0;
        for (let i = 0; i < buf.length; i++) { const v = buf[i]; sum += v * v; }
        const rms = Math.sqrt(sum / buf.length);
        // float RMS: silence ~0.002, laptop-mic speech ~0.02-0.15.
        // scale x7, mild smoothing so bursts register immediately.
        levelRef.current = levelRef.current * 0.5 + Math.min(1, rms * 7) * 0.5;
        requestAnimationFrame(meter);
      };
      requestAnimationFrame(meter);
      return true;
    } catch (e) {
      console.error('[DONNA voice] mic unavailable:', e);
      if (!opts?.silent) {
        showCaption('Mic allow karo — Settings mein mic permission do.', 'system');
        setState('WARNING');
        setTimeout(() => { if (useBehaviorStore.getState().state === 'WARNING') setState('IDLE'); }, 2600);
      }
      return false;
    }
  }, [setState, showCaption]);

  const clearMicIdleTimer = useCallback(() => {
    if (micIdleTimerRef.current) { clearTimeout(micIdleTimerRef.current); micIdleTimerRef.current = null; }
  }, []);

  // Release the pre-warmed mic after 30s idle: keeps coreaudiod/camera
  // daemons cold between commands (next press reopens in ~instant time
  // because getUserMedia is already permission-granted/cached by the OS).
  const scheduleMicRelease = useCallback(() => {
    clearMicIdleTimer();
    micIdleTimerRef.current = setTimeout(() => {
      streamRef.current?.getTracks().forEach((tr) => tr.stop());
      streamRef.current = null;
      analyserRef.current = null;
      void audioCtxRef.current?.close().catch(() => undefined);
      audioCtxRef.current = null;
      levelRef.current = 0;
      micIdleTimerRef.current = null;
    }, 30000);
  }, [clearMicIdleTimer]);

  const startRecorder = useCallback((): boolean => {
    clearMicIdleTimer();
    if (!streamRef.current || typeof MediaRecorder === 'undefined') return false;
    chunksRef.current = [];
    discardRef.current = false;
    const mime = pickMime();
    const mr = mime ? new MediaRecorder(streamRef.current, { mimeType: mime }) : new MediaRecorder(streamRef.current);
    recorderRef.current = mr;
    mr.ondataavailable = (e) => { if (e.data.size > 0) chunksRef.current.push(e.data); };
    mr.start(200);
    return true;
  }, [clearMicIdleTimer]);

  const stopRecorder = useCallback(async (): Promise<Blob | null> => {
    const mr = recorderRef.current;
    if (!mr || mr.state === 'inactive') return null;
    const stopped = new Promise<void>((resolve) => { mr.onstop = () => resolve(); });
    try { mr.stop(); } catch { /* already stopped */ }
    await stopped;
    recorderRef.current = null;
    scheduleMicRelease();
    if (discardRef.current) return null;
    return new Blob(chunksRef.current, { type: mr.mimeType || 'audio/webm' });
  }, [scheduleMicRelease]);

  const blobToWav16k = useCallback(async (blob: Blob): Promise<Blob> => {
    try {
      const ctx = audioCtxRef.current ?? new AudioContext();
      const decoded = await ctx.decodeAudioData(await blob.arrayBuffer());
      const dur = Math.max(0.1, decoded.duration);
      const offline = new OfflineAudioContext(1, Math.ceil(dur * 16000), 16000);
      const src = offline.createBufferSource();
      src.buffer = decoded;
      src.connect(offline.destination);
      src.start();
      const rendered = await offline.startRendering();
      const samples = rendered.getChannelData(0);
      const bytesPerSample = 2;
      const wav = new ArrayBuffer(44 + samples.length * bytesPerSample);
      const view = new DataView(wav);
      const wstr = (off: number, s: string) => { for (let i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i)); };
      wstr(0, 'RIFF'); view.setUint32(4, 36 + samples.length * bytesPerSample, true);
      wstr(8, 'WAVE'); wstr(12, 'fmt ');
      view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
      view.setUint32(24, 16000, true); view.setUint32(28, 16000 * bytesPerSample, true);
      view.setUint16(32, bytesPerSample, true); view.setUint16(34, 16, true);
      wstr(36, 'data'); view.setUint32(40, samples.length * bytesPerSample, true);
      for (let i = 0; i < samples.length; i++) {
        const s = Math.max(-1, Math.min(1, samples[i]));
        view.setInt16(44 + i * bytesPerSample, s < 0 ? s * 0x8000 : s * 0x7fff, true);
      }
      return new Blob([wav], { type: 'audio/wav' });
    } catch {
      return blob; // decode failed — upload original, backend normalizes too
    }
  }, []);

  const transcribe = useCallback(async (blobIn: Blob): Promise<string> => {
    const blob = await blobToWav16k(blobIn);
    const apiUrl = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
    const form = new FormData();
    form.append('file', blob, blob.type === 'audio/wav' ? 'voice.wav' : 'voice.webm');
    form.append('language', 'hi');
    const res = await fetch(`${apiUrl}/api/v1/perception/stt`, { method: 'POST', body: form, headers: authHeaders() });
    if (!res.ok) throw new Error(`STT HTTP ${res.status}`);
    const data = await res.json();
    return (data.text ?? '').trim();
  }, [blobToWav16k]);

  // Interim captions via Web Speech (display only; STT backend is authority)
  const startInterim = useCallback(() => {
    try {
      const SR = (window as unknown as { SpeechRecognition?: unknown; webkitSpeechRecognition?: unknown }).SpeechRecognition
        || (window as unknown as { webkitSpeechRecognition?: unknown }).webkitSpeechRecognition;
      if (!SR) return;
      const rec = new (SR as new () => Record<string, unknown>)();
      rec.continuous = true;
      rec.interimResults = true;
      rec.lang = 'hi-IN';
      rec.onresult = (e: unknown) => {
        const ev = e as { results: ArrayLike<{ 0: { transcript: string } }> };
        let txt = '';
        for (let i = 0; i < ev.results.length; i++) txt += ev.results[i][0].transcript;
        interimTextRef.current = txt;
        if (txt.trim()) { setCaption(txt.trim()); setCaptionKind('user'); }
      };
      rec.onerror = () => undefined;
      (rec as { start: () => void }).start();
      interimRef.current = rec;
    } catch { /* interim is optional */ }
  }, []);

  const stopInterim = useCallback(() => {
    try { (interimRef.current as { stop?: () => void } | null)?.stop?.(); } catch { /* ignore */ }
    interimRef.current = null;
    interimTextRef.current = '';
  }, []);

  const clearVad = useCallback(() => {
    if (vadTimerRef.current) { clearInterval(vadTimerRef.current); vadTimerRef.current = null; }
  }, []);
  const clearBarge = useCallback(() => {
    if (bargeTimerRef.current) { clearInterval(bargeTimerRef.current); bargeTimerRef.current = null; }
  }, []);
  const clearAllTimers = useCallback(() => {
    clearVad(); clearBarge();
    if (approvalTimerRef.current) { clearInterval(approvalTimerRef.current); approvalTimerRef.current = null; }
  }, [clearVad, clearBarge]);

  // Speaker gate: after STT, verify the SAME recording's voiceprint against
  // the *face-recognized* user's template. Face≠voice pairings never pass:
  // another person's speech is dropped even under the owner's face, and
  // the owner's voice alone never unlocks an unknown face (face gate runs
  // first, in lockedNow()). Fail-open only on network error (face lock
  // already vouched this session); an explicit mismatch always rejects.
  const verifyVoiceGate = useCallback(async (blob: Blob): Promise<boolean> => {
    if (voiceLockDisabled()) return true;
    const userId = useBehaviorStore.getState().recognizedUser?.userId || undefined;
    try {
      const st = await fetchVoiceprintStatus(userId);
      if (!st.enrolled) return true;
      const res = await verifyVoiceprint(blob, userId);
      if (!res.enrolled || res.match) return true;
      const name = activeUserName();
      showCaption(`Ye awaaz ${name} ki nahi lagti — sirf ${name} ki awaaz sunta hoon.`, 'system');
      speakNow(`Ye awaaz ${name} ki nahi lagti.`);
      return false;
    } catch {
      return true; // endpoint unreachable — face lock still protects
    }
  }, [activeUserName, showCaption, speakNow]);

  const sendText = useCallback(async (text: string) => {
    const clean = text.trim();
    if (!clean) return;
    if (lockedNow()) { showCaption('Sirf Sumeet ke liye locked hai.', 'system'); return; }
    resetSpeech();
    streamCaptionRef.current='';
    setCaption(clean);
    setCaptionKind('user');
    showCaption(clean, 'user', 0);
    setState('THINKING');
    const responseId = crypto.randomUUID();
    activeResponseIdRef.current = responseId;
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({
        type: 'chat', text: clean, session_id: sessionId.current,
        persona: PERSONA, language: LANGUAGE, response_id: responseId,
      }));
    } else {
      try {
        const apiUrl = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
        const res = await fetch(`${apiUrl}/api/v1/chat`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', ...authHeaders() },
          body: JSON.stringify({ message: clean, session_id: sessionId.current, user_id: activeUserId(), persona: PERSONA, language: LANGUAGE }),
        });
        const d = await res.json();
        setState('IDLE');
        if (d.response) { showCaption(d.response, 'assistant'); speakNow(d.response); startBargeWatchRef.current?.(); }
        if (d.metadata?.approval_required?.id) {
          const a = d.metadata.approval_required;
          useBehaviorStore.getState().addPendingApproval({
            id: a.id, action_type: a.action_type ?? 'tool',
            description: a.description ?? '', risk_level: a.risk_level ?? 'high',
          });
        }
      } catch {
        setState('WARNING');
        showCaption('DONNA offline hai — backend check karo.', 'system');
        setTimeout(() => { if (useBehaviorStore.getState().state === 'WARNING') setState('IDLE'); }, 3000);
      }
    }
  }, [activeUserId, lockedNow, resetSpeech, setState, showCaption, speakNow]);

  // ── Barge-in watch (while DONNA speaks) ─────────────────────────────────────
  const startBargeWatchRef = useRef<(() => void) | null>(null);
  const startBargeWatch = useCallback(() => {
    clearBarge();
    let loudTicks = 0;
    bargeTimerRef.current = setInterval(() => {
      const store = useBehaviorStore.getState();
      if (!store.isSpeaking) { clearBarge(); return; }
      if (lockedNow()) { clearBarge(); return; }
      // An approval decision listen owns the mic right now — never barge over it.
      if (approvalListenRef.current) return;
      if (levelRef.current > 0.38) {
        loudTicks += 1;
        if (loudTicks >= 2) { // ~200ms of loud onset = owner interrupting (echo-gated, §10 target)
          clearBarge();
          // Tell the backend what was actually played, and invalidate
          // the in-flight response id so its late tokens are dropped.
          try {
            if (wsRef.current?.readyState === WebSocket.OPEN) {
              wsRef.current.send(JSON.stringify({
                type: 'interrupt', session_id: sessionId.current,
                played_text: streamCaptionRef.current,
              }));
            }
          } catch { /* best effort */ }
          activeResponseIdRef.current = null;
          resetSpeech();
          // Brief INTERRUPTED pose (avatar acknowledges the cut-in),
          // then LISTENING via beginListen. Guard: only auto-revert if
          // nothing else has moved the state machine on since.
          store.setState('INTERRUPTED');
          setTimeout(() => {
            const s = useBehaviorStore.getState();
            if (s.state === 'INTERRUPTED') s.setState('LISTENING');
          }, 350);
          void beginListenRef.current?.();
        }
      } else loudTicks = 0;
    }, 100);
  }, [clearBarge, lockedNow, resetSpeech]);
  startBargeWatchRef.current = startBargeWatch;

  // ── Listen session (tap oval): VAD-ended utterance → STT → agent ──────────
  const beginListenRef = useRef<((attempt?: number) => Promise<void>) | null>(null);
  const beginListen = useCallback(async (attempt = 0) => {
    if (lockedNow()) { showCaption('Sirf Sumeet ke liye locked hai.', 'system'); return; }
    if (!(await ensureMic())) return;
    if (audioCtxRef.current?.state === 'suspended') void audioCtxRef.current.resume().catch(() => undefined);
    const mySession = ++sessionRef.current;
    resetSpeech();
    showCaption('', 'user', 0);
    setListening(true);
    setState('LISTENING');
    if (!startRecorder()) { setListening(false); return; }
    startInterim();
    clearVad();
    let startedAt = Date.now();
    let speechSeen = false;
    let lastSpeechAt = Date.now();
    const SPEECH_LEVEL = 0.06; // float-RMS meter (x7): speech ~0.15-0.9, room tone ~0.01-0.03

    // After "sun nahi paaya, dobara bolo" she must actually LISTEN again —
    // speak the prompt, wait for it to finish, then re-enter LISTENING once.
    const askAgainAndRelisten = async () => {
      showCaption('Sun nahi paaya — ek baar aur bolo?', 'system');
      speakNow('Sun nahi paaya, ek baar aur bolo?');
      const t0 = Date.now();
      while (useBehaviorStore.getState().isSpeaking && Date.now() - t0 < 6000) {
        await new Promise((r) => setTimeout(r, 200));
      }
      if (sessionRef.current !== mySession || lockedNow()) { setState('IDLE'); return; }
      await beginListenRef.current?.(attempt + 1);
    };

    vadTimerRef.current = setInterval(async () => {
      if (sessionRef.current !== mySession) return;
      if (lockedNow()) { discardRef.current = true; }
      // While DONNA herself is speaking (retry prompt), her own voice must
      // not count as user speech and must not burn the timeout window.
      if (useBehaviorStore.getState().isSpeaking) {
        startedAt = Date.now();
        lastSpeechAt = Date.now();
        return;
      }
      const lvl = levelRef.current;
      if (lvl > SPEECH_LEVEL) {
        // Speech resumed after a pause → teach the turn detector this
        // speaker's continuation gaps (adaptive endpointing, §5).
        if (speechSeen && Date.now() - lastSpeechAt > 150) {
          turnDetectorRef.current.recordGap(Date.now() - lastSpeechAt);
        }
        speechSeen = true; lastSpeechAt = Date.now();
      }
      const now = Date.now();
      // Hybrid endpointing: adaptive silence + semantic completeness
      // of the interim transcript (thinking pauses are not turn ends).
      const dueEnd = speechSeen && turnDetectorRef.current.shouldEnd(
        now - lastSpeechAt, interimTextRef.current,
      );
      const dueTimeout = !speechSeen && now - startedAt > NO_SPEECH_TIMEOUT_MS;
      if (dueEnd || dueTimeout || discardRef.current) {
        clearVad();
        stopInterim();
        const blob = discardRef.current ? null : await stopRecorder();
        setListening(false);
        if (discardRef.current || !blob) { discardRef.current = false; if (!dueTimeout) setState('IDLE'); return; }
        // Even on VAD timeout, send the audio to Whisper — it hears speech
        // far quieter than our energy gate. Only truly empty audio retries.
        setState('THINKING');
        try {
          const text = await transcribe(blob);
          if (sessionRef.current !== mySession) return;
          if (text) {
            if (!(await verifyVoiceGate(blob))) { setState('IDLE'); return; }
            await sendText(text); return;
          }
          if (attempt < 1) { await askAgainAndRelisten(); return; }
          setState('IDLE');
          showCaption('Sun nahi paaya — oval dabaa ke hold karke bolo.', 'system');
        } catch {
          if (attempt < 1 && sessionRef.current === mySession) { await askAgainAndRelisten(); return; }
          setState('WARNING');
          showCaption('Samajh nahi aaya — ek baar aur bolo?', 'system');
          setTimeout(() => { if (useBehaviorStore.getState().state === 'WARNING') setState('IDLE'); }, 2600);
        }
      }
    }, 100);
  }, [clearVad, ensureMic, lockedNow, resetSpeech, sendText, setState, showCaption, speakNow, startInterim, startRecorder, stopInterim, stopRecorder, transcribe, verifyVoiceGate]);
  beginListenRef.current = beginListen;

  const startTalk = useCallback(async () => {
    if (listening || dictating) { // tap again = stop & send what was said
      sessionRef.current += 1;
      clearVad();
      stopInterim();
      const blob = await stopRecorder();
      setListening(false);
      if (blob && !lockedNow()) {
        setState('THINKING');
        try {
          const text = await transcribe(blob);
          if (text && (await verifyVoiceGate(blob))) void sendText(text);
          else setState('IDLE');
        } catch { /* ignore */ }
      }
      return;
    }
    if (useBehaviorStore.getState().isSpeaking) resetSpeech();
    await beginListen();
  }, [beginListen, clearVad, dictating, listening, lockedNow, resetSpeech, sendText, setState, stopInterim, stopRecorder, transcribe, verifyVoiceGate]);

  const stopTalk = useCallback(() => { void startTalk(); }, [startTalk]);

  // ── Press-and-hold oval (push-to-talk) ─────────────────────────────────────
  const pressStart = useCallback(async () => {
    if (lockedNow()) { showCaption('Sirf Sumeet ke liye locked hai.', 'system'); return; }
    if (!(await ensureMic())) return;
    sessionRef.current += 1;
    if (useBehaviorStore.getState().isSpeaking) resetSpeech();
    setListening(true);
    setState('LISTENING');
    startRecorder();
    startInterim();
  }, [ensureMic, lockedNow, resetSpeech, setState, showCaption, startInterim, startRecorder]);

  const pressEnd = useCallback(async () => {
    if (!listening) return;
    stopInterim();
    const blob = await stopRecorder();
    setListening(false);
    if (!blob || lockedNow()) { setState('IDLE'); return; }
    setState('THINKING');
    try {
      const text = await transcribe(blob);
      if (text) {
        if (!(await verifyVoiceGate(blob))) { setState('IDLE'); return; }
        await sendText(text);
      }
      else { setState('IDLE'); showCaption('Sun nahi paaya — hold karke thoda zor se bolo.', 'system'); }
    } catch { setState('IDLE'); showCaption('Samajh nahi aaya — ek baar aur bolo?', 'system'); }
  }, [listening, lockedNow, sendText, setState, showCaption, stopInterim, stopRecorder, transcribe, verifyVoiceGate]);

  // ── Dictation (Option hold): transcribe → paste at cursor / clipboard ─────
  const startDictation = useCallback(async (): Promise<boolean> => {
    if (lockedNow()) { showCaption('Sirf Sumeet ke liye locked hai.', 'system'); return false; }
    if (!(await ensureMic())) return false;
    sessionRef.current += 1;
    if (useBehaviorStore.getState().isSpeaking) resetSpeech();
    setDictating(true);
    setState('LISTENING');
    return startRecorder();
  }, [ensureMic, lockedNow, resetSpeech, setState, showCaption, startRecorder]);

  const cancelDictation = useCallback(() => {
    discardRef.current = true;
    void stopRecorder().finally(() => {
      setDictating(false);
      discardRef.current = false;
      setState('IDLE');
    });
  }, [setState, stopRecorder]);

  const stopDictation = useCallback(async (): Promise<string> => {
    const blob = await stopRecorder();
    setDictating(false);
    if (!blob || lockedNow()) { setState('IDLE'); return ''; }
    try {
      const text = await transcribe(blob);
      setState('IDLE');
      if (!text) return '';
      // Dictation is gated by the same speaker check as chat commands:
      // another person's voice under the owner's face must not paste text.
      if (!(await verifyVoiceGate(blob))) return '';
      // In-browser: if a real editable is focused (text-fallback input etc.),
      // insert at the cursor exactly there. Otherwise clipboard — the
      // native companion (companion/) performs the true cross-app paste.
      const el = document.activeElement as (HTMLInputElement | HTMLTextAreaElement | null);
      const editable = el && (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT') && typeof el.setRangeText === 'function';
      if (editable && el) {
        const start = el.selectionStart ?? el.value.length;
        const end = el.selectionEnd ?? start;
        el.setRangeText(text, start, end, 'end');
        el.dispatchEvent(new Event('input', { bubbles: true }));
        showCaption(text, 'user');
      } else {
        try { await navigator.clipboard.writeText(text); } catch { /* clipboard denied */ }
        showCaption(`“${text}” — clipboard mein hai, jahan chahiye ⌘V karo.`, 'system');
      }
      return text;
    } catch {
      setState('IDLE');
      return '';
    }
  }, [lockedNow, setState, showCaption, stopRecorder, transcribe, verifyVoiceGate]);

  // ── Owner lost mid-utterance: discard everything in flight ────────────────
  useEffect(() => {
    const onLost = () => {
      sessionRef.current += 1;
      discardRef.current = true;
      clearAllTimers();
      stopInterim();
      void stopRecorder();
      setListening(false);
      setDictating(false);
      approvalListenRef.current = false;
    };
    window.addEventListener('donna-owner-lost', onLost);
    return () => window.removeEventListener('donna-owner-lost', onLost);
  }, [clearAllTimers, stopInterim, stopRecorder]);

  // ── Voice-first approvals: speak the action, listen for haan/nahi ─────────
  const pendingApprovals = useBehaviorStore((s) => s.pendingApprovals);
  useEffect(() => {
    if (!pendingApprovals.length || approvalListenRef.current) return;
    const a: PendingApproval = pendingApprovals[0];
    if (approvalSpokenRef.current.has(a.id)) return;
    approvalSpokenRef.current.add(a.id);
    approvalListenRef.current = true;
    const run = async (attempt = 0) => {
      speakNow(`Ek action ke liye tumhari permission chahiye. ${a.description}. Bolo, haan karo, ya nahi mat karo.`);
      // wait for the spoken prompt to finish (echo discipline), max ~7s
      const t0 = Date.now();
      while (useBehaviorStore.getState().isSpeaking && Date.now() - t0 < 7000) {
        await new Promise((r) => setTimeout(r, 200));
      }
      await new Promise((r) => setTimeout(r, 400));
      if (lockedNow()) { approvalListenRef.current = false; return; }
      if (!(await ensureMic())) { approvalListenRef.current = false; return; }
      if (!useBehaviorStore.getState().pendingApprovals.some((p) => p.id === a.id)) { approvalListenRef.current = false; return; }
      setListening(true); // pill shows while the decision is being spoken
      startRecorder();
      const startedAt = Date.now();
      let speechSeen = false;
      let lastSpeechAt = Date.now();
      const iv = setInterval(async () => {
        if (levelRef.current > 0.06) { speechSeen = true; lastSpeechAt = Date.now(); }
        const done = (speechSeen && Date.now() - lastSpeechAt > SILENCE_END_MS) || Date.now() - startedAt > 8000;
        if (!done) return;
        clearInterval(iv);
        if (approvalTimerRef.current === iv) approvalTimerRef.current = null;
        stopInterim();
        const blob = await stopRecorder();
        setListening(false);
        if (!blob || lockedNow()) { approvalListenRef.current = false; return; }
        try {
          // Whisper hi-mode returns Devanagari ("हाँ करो") — classifier
          // understands both Devanagari and Roman Hinglish.
          const spoken = await transcribe(blob);
          const voiceOk = await verifyVoiceGate(blob);
          const decision = voiceOk ? classifyApprovalDecision(spoken) : 'unclear';
          if (decision === 'deny') { approvalListenRef.current = false; decideApproval(a.id, false); }
          else if (decision === 'approve') { approvalListenRef.current = false; decideApproval(a.id, true); }
          else if (attempt < 1) {
            showCaption('Approval ke liye bolo — haan karo, ya nahi mat karo.', 'system');
            if (useBehaviorStore.getState().pendingApprovals.some((x) => x.id === a.id)) void run(attempt + 1);
            else approvalListenRef.current = false;
          } else {
            approvalListenRef.current = false;
            showCaption('Approval ke liye bolo — haan karo, ya nahi mat karo. Ya chip par tap karo.', 'system');
          }
        } catch {
          approvalListenRef.current = false;
          /* approval chip tap remains available */
        }
      }, 120);
      approvalTimerRef.current = iv;
    };
    void run();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pendingApprovals]);

  useEffect(() => () => {
    clearAllTimers();
    stopInterim();
    streamRef.current?.getTracks().forEach((t) => t.stop());
    audioCtxRef.current?.close().catch(() => undefined);
  }, [clearAllTimers, stopInterim]);

  // Warm the mic stream + AudioContext in the background (after owner
  // recognition) so the next ⌥ press starts recording instantly.
  const prewarmMic = useCallback(async () => {
    await ensureMic({ silent: true });
    if (audioCtxRef.current?.state === 'suspended') void audioCtxRef.current.resume().catch(() => undefined);
  }, [ensureMic]);

  const cancelRecording = useCallback(() => {
    sessionRef.current += 1;
    discardRef.current = true;
    clearVad();
    stopInterim();
    void stopRecorder().finally(() => {
      discardRef.current = false;
      setListening(false);
      setDictating(false);
      setState('IDLE');
    });
  }, [clearVad, setState, stopInterim, stopRecorder]);

  return {
    listening, dictating, caption, captionKind, announce, levelRef,
    prewarmMic, cancelRecording,
    startTalk, stopTalk, pressStart, pressEnd,
    startDictation, stopDictation, cancelDictation,
    sendText, decideApproval, lockedNow,
  };
}
