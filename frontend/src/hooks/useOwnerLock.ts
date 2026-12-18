'use client';

/**
 * Camera identity loop for the main (oval) screen.
 *
 * Startup contract (the repeated-enrollment fix):
 *   models + identity database load in parallel, with retries. A backend
 *   hiccup is 'unavailable' — never "not enrolled". The enrollment screen
 *   appears only when the identity DB has answered and holds zero face
 *   templates (first setup), when the owner starts it from Settings, or
 *   for an explicit re-enrollment. Recognition failure never mutates
 *   enrollment status, and templates are never silently adapted/overwritten.
 *
 * Enrollment is transactional: multi-sample capture → quality/diversity
 * gates → backend save → re-fetch → live verification frame. Success is
 * reported only after the save call returns 2xx.
 *
 * Matching is on-device; identity confirmation needs a stable match
 * across frames (or one strong match). Frames never leave the browser.
 */
import { useEffect, useRef, useState } from 'react';
import { useBehaviorStore, ownerAllowed } from '@/store/behaviorStore';
import {
  descriptorDistance,
  detectFaces,
  ensureFaceModels,
  enrollFaceForUser,
  enrollOwnerDescriptor,
  fetchFaceTemplates,
  fetchIdentities,
  fetchOwnerStatus,
  ownerLockDisabled,
  presenceGraceMs,
  startCamera,
  PENDING_ENROLL_KEY,
  type FaceSampleQualityInput,
  type FaceTemplateRecord,
  type OwnerFaceStatus,
} from '@/lib/faceLock';

export interface OwnerLockState {
  /** null = identity DB not answered yet; true = ≥1 face template; false = loaded, none */
  enrolled: boolean | null;
  enrollCapture: number;
  enrollNeeded: number;
  enrollStage: string;
  enrollError: string | null;
  retryEnrollSave: () => void;
  startEnrollment: (userId?: string) => Promise<void>;
  cancelEnrollment: () => void;
  retryCamera: () => Promise<void>;
  faceSeen: boolean;
  faceTooSmall: boolean;
  modelsReady: boolean;
  lastLatencyMs: number | null;
  videoRef: React.RefObject<HTMLVideoElement>;
  refreshStatus: () => Promise<OwnerFaceStatus | null>;
}

const BLINK_EAR = 0.21;
const MIN_FACE_RATIO = 0.18;
const MIN_DETECTION_SCORE = 0.5;
// Recognition needs a minimum face size/score too: tiny or blurry faces
// produce noisy descriptors that drift toward *every* template
// (stranger false-accepts). Enrollment uses the stricter gates above.
const RECOGNIZE_MIN_FACE_RATIO = 0.14;
const STRANGER_STREAK_LIMIT = 3; // consecutive non-matching faces → drop session fast
const DUPLICATE_SAMPLE_DISTANCE = 0.15;
const ENROLL_TARGET = 6;
const ENROLL_TIMEOUT_MS = 90000;
const CONFIRM_TICKS = 2;
const AMBIGUOUS_MARGIN = 0.06;

interface CapturedSample {
  descriptor: number[];
  quality: FaceSampleQualityInput;
  bucket: 'center' | 'left' | 'right' | 'up' | 'down';
}

interface TemplateGroup {
  userId: string;
  displayName: string;
  role: string;
  threshold: number;
  descriptors: number[][];
}

export function useOwnerLock(): OwnerLockState {
  const videoRef = useRef<HTMLVideoElement>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const groupsRef = useRef<TemplateGroup[]>([]);
  const enrollingRef = useRef(false);
  const enrollFramesRef = useRef<CapturedSample[]>([]);
  const enrollStartedAtRef = useRef(0);
  const enrollTargetRef = useRef<{ kind: 'registry'; userId: string } | { kind: 'legacy-owner' } | null>(null);
  const pendingSaveRef = useRef<{ descriptors: number[][]; qualities: FaceSampleQualityInput[] } | null>(null);
  const savingRef = useRef(false);
  const lastRecognizedAtRef = useRef(0);
  const lastHeartbeatRef = useRef(0);
  const wasAllowedRef = useRef(false);
  const candidateRef = useRef<{ userId: string; count: number } | null>(null);
  const strangerStreakRef = useRef(0);
  const modelsRetryAtRef = useRef(0);
  const modelsOkRef = useRef(false);
  const runIdRef = useRef(0);
  const cameraRetryAtRef = useRef(0);

  const [enrolled, setEnrolled] = useState<boolean | null>(null);
  const [faceSeen, setFaceSeen] = useState(false);
  const [faceTooSmall, setFaceTooSmall] = useState(false);
  const [enrollCapture, setEnrollCapture] = useState(0);
  const [enrollStage, setEnrollStage] = useState('Seedha camera mein dekho');
  const [enrollError, setEnrollError] = useState<string | null>(null);
  const [modelsReady, setModelsReady] = useState(false);
  const [lastLatencyMs, setLastLatencyMs] = useState<number | null>(null);
  const enrollNeeded = ENROLL_TARGET;

  const store = () => useBehaviorStore.getState();

  const setAgentForStatus = (status: string) => {
    const s = store();
    const lockedNow = ['locked', 'unrecognized', 'unavailable', 'no_enrolled_identity', 'presence_lost'].includes(status);
    if (lockedNow && ['IDLE', 'LOCKED', 'UNRECOGNIZED', 'SLEEPING', 'ENROLLING'].includes(s.state)) {
      s.setState(status === 'unrecognized' ? 'UNRECOGNIZED' : 'LOCKED');
    }
    if (status === 'recognized' && ['LOCKED', 'UNRECOGNIZED', 'ENROLLING', 'SLEEPING'].includes(s.state)) {
      s.setState('IDLE');
    }
  };

  const applyStatus = (status: Parameters<ReturnType<typeof useBehaviorStore.getState>['setOwnerStatus']>[0]) => {
    store().setOwnerStatus(status);
    setAgentForStatus(status);
  };

  const sendHeartbeatForUser = async (userId: string) => {
    try {
      const apiUrl = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
      const { authHeaders } = await import('@/lib/api');
      await fetch(`${apiUrl}/api/v1/owner-face/heartbeat`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeaders() },
        body: JSON.stringify({ recognized: true, user_id: userId }),
      });
    } catch { /* best-effort (companion consults it) */ }
  };

  const clearRecognizedUser = () => {
    if (store().recognizedUser) store().setRecognizedUser(null);
    candidateRef.current = null;
  };

  // ── identity database ───────────────────────────────────────────────────────

  const loadTemplates = async (): Promise<boolean> => {
    const bundle = await fetchFaceTemplates();
    const byUser = new Map<string, TemplateGroup>();
    for (const t of bundle.templates as FaceTemplateRecord[]) {
      const g = byUser.get(t.user_id) || {
        userId: t.user_id, displayName: t.display_name, role: t.role,
        threshold: t.threshold, descriptors: [],
      };
      g.descriptors.push(t.descriptor);
      byUser.set(t.user_id, g);
    }
    groupsRef.current = Array.from(byUser.values());
    const has = groupsRef.current.length > 0;
    const s = store();
    s.setIdentitiesLoaded(true);
    s.setHasEnrolledFace(has);
    setEnrolled(has);
    return true;
  };

  const loadTemplatesWithRetry = async (runId: number): Promise<boolean> => {
    const backoffs = [500, 1500, 3000];
    for (let i = 0; i <= backoffs.length; i++) {
      try {
        return await loadTemplates();
      } catch {
        if (runId !== runIdRef.current) return false;
        if (i < backoffs.length) await new Promise((r) => setTimeout(r, backoffs[i]));
      }
    }
    return false;
  };

  const refreshStatus = async (): Promise<OwnerFaceStatus | null> => {
    try {
      const st = await fetchOwnerStatus();
      await loadTemplates().catch(() => undefined);
      return st;
    } catch {
      return null;
    }
  };

  // ── camera ──────────────────────────────────────────────────────────────────

  const ensureCamera = async (): Promise<boolean> => {
    if (streamRef.current) return true;
    try {
      const stream = await startCamera();
      streamRef.current = stream;
      store().setCameraOn(true);
      const video = videoRef.current;
      if (video) {
        video.srcObject = stream;
        await video.play().catch(() => undefined);
      }
      return true;
    } catch {
      return false;
    }
  };

  const retryCamera = async () => {
    cameraRetryAtRef.current = 0;
    const ok = await ensureCamera();
    if (ok && store().ownerStatus === 'unavailable') {
      applyStatus(groupsRef.current.length ? 'locked' : (store().identitiesLoaded ? 'no_enrolled_identity' : 'initializing'));
    }
  };

  // ── enrollment save (transactional, verify-after-save) ─────────────────────

  const saveEnrollment = async () => {
    const pending = pendingSaveRef.current;
    const target = enrollTargetRef.current;
    if (!pending || !target || savingRef.current) return;
    savingRef.current = true;
    setEnrollError(null);
    try {
      if (target.kind === 'registry') {
        await enrollFaceForUser(target.userId, pending.descriptors, pending.qualities);
      } else {
        // Legacy owner endpoint materializes the primary owner server-side.
        const { averageDescriptors } = await import('@/lib/faceLock');
        await enrollOwnerDescriptor(averageDescriptors(pending.descriptors));
      }
      // Durably saved → re-fetch so this session matches the stored truth.
      let loaded = false;
      try { loaded = await loadTemplates(); } catch { loaded = false; }
      if (!loaded || !store().identitiesLoaded) {
        setEnrollError('Save ho gaya lagta hai, par confirm nahi hua — backend check karke dobara save dabao.');
        return;
      }
      pendingSaveRef.current = null;
      enrollingRef.current = false;
      const userId = target.kind === 'registry' ? target.userId : groupsRef.current[0]?.userId;
      try { window.localStorage.removeItem(PENDING_ENROLL_KEY); } catch { /* ignore */ }
      // Live verification: a fresh frame must match the just-saved template.
      const video = videoRef.current;
      let verified = false;
      if (video && userId) {
        for (let i = 0; i < 3 && !verified; i++) {
          const faces = await detectFaces(video).catch(() => []);
          const g = groupsRef.current.find((x) => x.userId === userId);
          if (g && faces.length) {
            const d = Math.min(...faces.map((f) => Math.min(...g.descriptors.map((t) => descriptorDistance(f.descriptor, t)))));
            verified = d <= g.threshold;
          }
          if (!verified) await new Promise((r) => setTimeout(r, 700));
        }
      }
      setEnrollCapture(0);
      if (verified && userId) {
        const g = groupsRef.current.find((x) => x.userId === userId);
        lastRecognizedAtRef.current = Date.now();
        store().setRecognizedUser({ userId, displayName: g?.displayName || 'Sumeet', role: g?.role || 'owner' });
        applyStatus('recognized');
        store().setState('IDLE');
        window.dispatchEvent(new CustomEvent('donna-enrolled', { detail: { userId, verified: true } }));
      } else {
        // Enrolled durably; recognition will happen naturally when the face
        // is in frame again. Never delete a saved profile on a flaky frame.
        applyStatus(groupsRef.current.length ? 'locked' : 'no_enrolled_identity');
        store().setState('LOCKED');
        setEnrollError('Face save ho gaya ✓ — camera ke saamne aao, DONNA pehchanega.');
        window.dispatchEvent(new CustomEvent('donna-enrolled', { detail: { userId, verified: false } }));
      }
    } catch (e) {
      // The whole point of the fix: failure is visible, retryable with the
      // same captured samples, and NEVER reported as enrolled.
      setEnrollError(e instanceof Error ? e.message : 'Enroll save nahi hua — dobara try karo.');
    } finally {
      savingRef.current = false;
    }
  };

  const stageHint = (samples: CapturedSample[]): string => {
    const has = (b: CapturedSample['bucket']) => samples.some((s) => s.bucket === b);
    if (!has('center') || samples.filter((s) => s.bucket === 'center').length < 2) return 'Seedha camera mein dekho';
    if (!has('left')) return 'Thoda left ghumao';
    if (!has('right')) return 'Thoda right ghumao';
    if (!has('up')) return 'Thoda upar dekho';
    if (!has('down')) return 'Thoda neeche dekho';
    return 'Bas ese hi baithe raho, blink bhi karo…';
  };

  const bucketFor = (gaze: { x: number; y: number }): CapturedSample['bucket'] => {
    if (gaze.x < -0.3) return 'left';
    if (gaze.x > 0.3) return 'right';
    if (gaze.y < -0.3) return 'up';
    if (gaze.y > 0.3) return 'down';
    return 'center';
  };

  const enrollmentComplete = (samples: CapturedSample[]): boolean => {
    if (samples.length < ENROLL_TARGET) return false;
    const buckets = new Set(samples.map((s) => s.bucket));
    return buckets.has('center') && (buckets.has('left') || buckets.has('right'));
  };

  // ── matching ────────────────────────────────────────────────────────────────

  interface MatchResult { userId: string; displayName: string; role: string; distance: number; threshold: number; ambiguous: boolean }

  const matchFace = (descriptor: number[]): MatchResult | null => {
    let best: MatchResult | null = null;
    let secondDistance = Infinity;
    for (const g of groupsRef.current) {
      const d = Math.min(...g.descriptors.map((t) => descriptorDistance(descriptor, t)));
      if (!best || d < best.distance) {
        if (best) secondDistance = Math.min(secondDistance, best.distance);
        best = { userId: g.userId, displayName: g.displayName, role: g.role, distance: d, threshold: g.threshold, ambiguous: false };
      } else if (d < secondDistance) {
        secondDistance = d;
      }
    }
    if (best && secondDistance <= best.threshold && secondDistance - best.distance < AMBIGUOUS_MARGIN) {
      best.ambiguous = true;
    }
    return best;
  };

  const startEnrollmentRef = useRef<(userId?: string) => Promise<void>>(async () => undefined);

  // ── main effect ─────────────────────────────────────────────────────────────

  useEffect(() => {
    const runId = ++runIdRef.current;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const alive = () => !cancelled && runId === runIdRef.current;

    const stopStream = () => {
      streamRef.current?.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
      if (alive()) store().setCameraOn(false);
    };

    const schedule = (ms: number) => {
      if (!alive()) return;
      if (timer) clearTimeout(timer);
      timer = setTimeout(() => { void tick(); }, ms);
    };

    const tickInner = async (): Promise<number> => {
      const s = store();
      if (!alive()) return 1600;
      if (typeof document !== 'undefined' && document.hidden) return 1500;

      // Templates may have failed to load at startup (backend restarting):
      // retry quietly — this is 'unavailable', never 'not enrolled'.
      if (!s.identitiesLoaded && !ownerLockDisabled()) {
        const ok = await loadTemplates().catch(() => false);
        if (!ok) { if (alive() && !enrollingRef.current) applyStatus('unavailable'); return 2500; }
      }

      // Model-load retry: a failed TF/model load at startup must not wedge
      // the loop forever — retry quietly every ~10s until it lands.
      if (!modelsOkRef.current && Date.now() >= modelsRetryAtRef.current) {
        modelsRetryAtRef.current = Date.now() + 10000;
        const ok = await ensureFaceModels().catch(() => false);
        modelsOkRef.current = ok;
        if (ok) {
          setModelsReady(true);
          await ensureCamera();
          if (alive() && store().ownerStatus === 'unavailable') {
            applyStatus(groupsRef.current.length ? 'locked' : (store().identitiesLoaded ? 'no_enrolled_identity' : 'initializing'));
          }
        } else if (alive() && !enrollingRef.current) {
          applyStatus('unavailable');
        }
        if (!modelsOkRef.current) return 2000;
      }

      // Camera retry (denied at startup, unplugged, …) — loop never dies.
      if (!streamRef.current && !ownerLockDisabled()) {
        if (Date.now() >= cameraRetryAtRef.current) {
          cameraRetryAtRef.current = Date.now() + 5000;
          const ok = await ensureCamera();
          if (!ok && alive() && !enrollingRef.current) applyStatus('unavailable');
        }
        if (!streamRef.current) return 1200;
      }

      const video = videoRef.current;
      if (!video || video.readyState < 2 || video.videoWidth === 0) return 700;

      const t0 = performance.now();
      let faces: Awaited<ReturnType<typeof detectFaces>> = [];
      try { faces = await detectFaces(video); } catch { /* transient */ }
      if (alive()) setLastLatencyMs(Math.round(performance.now() - t0));
      setFaceSeen(faces.length > 0);
      const primary = faces.reduce<Awaited<ReturnType<typeof detectFaces>>[number] | null>(
        (a, b) => (!a || b.box.width * b.box.height > a.box.width * a.box.height ? b : a), null);
      if (primary) s.setGaze(primary.gaze);

      // ── enrollment capture ──
      if (enrollingRef.current) {
        if (Date.now() - enrollStartedAtRef.current > ENROLL_TIMEOUT_MS && !pendingSaveRef.current) {
          enrollingRef.current = false;
          setEnrollError('Time khatam — face saaf nahi dikha. Roshni mein dobara try karo.');
          applyStatus(groupsRef.current.length ? 'locked' : 'no_enrolled_identity');
          s.setState('LOCKED');
          return 1200;
        }
        if (savingRef.current || pendingSaveRef.current) return 900; // waiting on save/retry UI
        if (!primary) { setFaceTooSmall(false); return 700; }
        const relW = primary.box.width / Math.max(1, video.videoWidth);
        setFaceTooSmall(relW < MIN_FACE_RATIO);
        const eyesOpen = primary.ear >= BLINK_EAR;
        const sharpEnough = primary.score >= MIN_DETECTION_SCORE;
        if (relW >= MIN_FACE_RATIO && eyesOpen && sharpEnough && faces.length === 1) {
          const duplicate = enrollFramesRef.current.some(
            (c) => descriptorDistance(c.descriptor, primary.descriptor) < DUPLICATE_SAMPLE_DISTANCE);
          if (!duplicate) {
            enrollFramesRef.current.push({
              descriptor: primary.descriptor,
              quality: {
                face_width_ratio: relW, ear: primary.ear,
                gaze_x: primary.gaze.x, gaze_y: primary.gaze.y,
                detection_score: primary.score,
              },
              bucket: bucketFor(primary.gaze),
            });
            setEnrollCapture(enrollFramesRef.current.length);
            setEnrollStage(stageHint(enrollFramesRef.current));
            if (enrollmentComplete(enrollFramesRef.current)) {
              pendingSaveRef.current = {
                descriptors: enrollFramesRef.current.map((c) => c.descriptor),
                qualities: enrollFramesRef.current.map((c) => c.quality),
              };
              enrollFramesRef.current = [];
              void saveEnrollment();
            }
          }
        }
        return 650;
      }

      const graceMs = presenceGraceMs();
      const recognizedFor = s.recognizedUser;
      const withinGrace = lastRecognizedAtRef.current > 0 && Date.now() - lastRecognizedAtRef.current < graceMs;

      if (!groupsRef.current.length) {
        s.setFaceScore(null);
        if (s.identitiesLoaded && !ownerLockDisabled()) {
          if (s.ownerStatus !== 'no_enrolled_identity') applyStatus('no_enrolled_identity');
        }
        return 1500;
      }

      if (!primary) {
        s.setFaceScore(null);
        setFaceTooSmall(false);
        candidateRef.current = null;
        strangerStreakRef.current = 0;
        if (withinGrace) return 1200; // temporary absence: keep session
        if (recognizedFor) {
          clearRecognizedUser();
          applyStatus('presence_lost');
          return 600;
        }
        if (s.ownerStatus !== 'locked') applyStatus('locked');
        return 900;
      }

      // Evaluate *every* quality-passing face (multi-person frames: the
      // enrolled user may not be the largest). Faces that are too small or
      // too blurry to trust never confirm an identity.
      let match: MatchResult | null = null;
      for (const f of faces) {
        const relW = f.box.width / Math.max(1, video.videoWidth);
        if (relW < RECOGNIZE_MIN_FACE_RATIO || f.score < MIN_DETECTION_SCORE) continue;
        const m = matchFace(f.descriptor);
        if (m && (!match || m.distance < match.distance)) match = m;
      }
      if (!match) {
        // Faces exist but none is trustworthy enough to match against.
        s.setFaceScore(null);
        if (recognizedFor && !withinGrace) {
          clearRecognizedUser();
          applyStatus('unrecognized');
        } else if (!recognizedFor && s.ownerStatus !== 'verifying') {
          applyStatus('verifying');
        }
        return 900;
      }
      s.setFaceScore(match.distance);

      const confirmed = !match.ambiguous && match.distance <= match.threshold;
      if (confirmed) {
        strangerStreakRef.current = 0;
        // Conversation must not silently switch users: a different identity
        // only takes over after the current one's grace period expires.
        if (recognizedFor && recognizedFor.userId !== match.userId && withinGrace) {
          return 1200;
        }
        if (candidateRef.current?.userId === match.userId) candidateRef.current.count += 1;
        else candidateRef.current = { userId: match.userId, count: 1 };
        // Always require stable confirmation across frames — a single
        // lucky frame (even a "strong" one) never authenticates. At the
        // verifying cadence this is ~1.6s worst case.
        if (candidateRef.current.count >= CONFIRM_TICKS) {
          const isNew = recognizedFor?.userId !== match.userId;
          lastRecognizedAtRef.current = Date.now();
          if (isNew || !recognizedFor) {
            s.setRecognizedUser({ userId: match.userId, displayName: match.displayName, role: match.role });
            window.dispatchEvent(new CustomEvent('donna-identity-recognized', {
              detail: { userId: match.userId, displayName: match.displayName },
            }));
          }
          applyStatus('recognized');
          if (Date.now() - lastHeartbeatRef.current > 5000) {
            lastHeartbeatRef.current = Date.now();
            void sendHeartbeatForUser(match.userId);
          }
          return 1600;
        }
        if (!recognizedFor && s.ownerStatus !== 'verifying') applyStatus('verifying');
        return 800;
      }

      // A trustworthy face that matches nobody: count it. Brief borderline
      // misses get hysteresis, but a *different person standing there*
      // drops the session fast — "Welcome back" must not linger on a
      // stranger for the whole grace period.
      candidateRef.current = null;
      strangerStreakRef.current += 1;
      const clearlyStranger = match.distance > match.threshold + 0.15;
      const dropNow = strangerStreakRef.current >= STRANGER_STREAK_LIMIT;
      if (recognizedFor && withinGrace && !clearlyStranger && !dropNow) return 1000;
      if (recognizedFor && withinGrace && dropNow) {
        strangerStreakRef.current = 0;
        clearRecognizedUser();
        applyStatus('unrecognized');
        return 900;
      }
      if (recognizedFor && withinGrace && clearlyStranger && strangerStreakRef.current >= 2) {
        strangerStreakRef.current = 0;
        clearRecognizedUser();
        applyStatus('unrecognized');
        return 900;
      }
      if (recognizedFor && !withinGrace) {
        // Grace expired while a non-matching face is in frame: session over.
        strangerStreakRef.current = 0;
        clearRecognizedUser();
        applyStatus('unrecognized');
        return 900;
      }
      if (!recognizedFor) applyStatus('unrecognized');
      return 1000;
    };

    const tick = async () => {
      if (!alive()) return;
      let delay = 1200;
      try { delay = await tickInner(); } catch { delay = 1500; }
      schedule(delay);
    };

    (async () => {
      const s = store();
      if (ownerLockDisabled()) {
        s.setOwnerStatus('disabled');
        s.setRecognizedUser(null);
        if (s.state === 'LOCKED') s.setState('IDLE');
        // Still learn enrollment truth for Settings/chat (no camera).
        await loadTemplatesWithRetry(runId).catch(() => false);
        return;
      }
      applyStatus('initializing');

      // Models and identity DB load in parallel — startup never waits for
      // one before starting the other, and neither blocks the loop.
      const modelsPromise = ensureFaceModels().then((ok) => { modelsOkRef.current = ok; if (alive()) setModelsReady(ok); return ok; });
      const templatesPromise = loadTemplatesWithRetry(runId);
      const [modelsOk, templatesOk] = await Promise.all([modelsPromise, templatesPromise]);
      if (!alive()) return;
      if (!modelsOk) {
        applyStatus('unavailable');
      } else if (!templatesOk) {
        applyStatus('unavailable'); // backend unreachable ≠ not enrolled
      } else if (!groupsRef.current.length) {
        applyStatus('no_enrolled_identity');
      } else {
        applyStatus('locked');
      }

      if (modelsOk) {
        const camOk = await ensureCamera();
        if (!alive()) return;
        if (!camOk) applyStatus('unavailable');
      }

      // Settings → "enroll this new user" handoff.
      let pendingUser: string | null = null;
      try { pendingUser = window.localStorage.getItem(PENDING_ENROLL_KEY); } catch { /* ignore */ }
      if (pendingUser && modelsOk && alive()) {
        void startEnrollmentRef.current?.(pendingUser);
      }
      void tick();
    })();

    // Owner lost while active → interrupt speech, discard utterance.
    // CRITICAL: update wasAllowedRef *before* any set()/dispatch below.
    // Zustand notifies subscribers synchronously, so requestInterrupt()
    // here re-enters this callback (via the voice player's clearInterrupt)
    // — updating the ref last caused unbounded mutual recursion
    // (RangeError: Maximum call stack size exceeded) on owner-lost.
    let notifying = false;
    const unsub = useBehaviorStore.subscribe((st) => {
      if (notifying) return;
      const allowed = ownerAllowed(st.ownerStatus);
      const wasAllowed = wasAllowedRef.current;
      wasAllowedRef.current = allowed;
      if (wasAllowed && !allowed && st.ownerStatus !== 'unknown'
        && st.ownerStatus !== 'initializing' && st.ownerStatus !== 'enrolling'
        && st.ownerStatus !== 'verifying' && st.ownerStatus !== 'no_enrolled_identity') {
        notifying = true;
        try {
          useBehaviorStore.getState().requestInterrupt();
          window.dispatchEvent(new CustomEvent('donna-owner-lost'));
          useBehaviorStore.getState().setState(st.ownerStatus === 'unrecognized' ? 'UNRECOGNIZED' : 'LOCKED');
        } finally {
          notifying = false;
        }
      }
    });

    return () => {
      cancelled = true;
      runIdRef.current += 1;
      if (timer) clearTimeout(timer);
      unsub();
      stopStream();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const startEnrollment = async (userId?: string) => {
    const s = store();
    setEnrollError(null);
    const modelsOk = await ensureFaceModels();
    if (!modelsOk) { applyStatus('unavailable'); setEnrollError('Face model load nahi hua — page refresh karke dobara try karo.'); return; }
    setModelsReady(true);
    modelsOkRef.current = true;
    if (!store().identitiesLoaded) {
      const ok = await loadTemplates().catch(() => false);
      if (!ok) {
        applyStatus('unavailable');
        setEnrollError('Backend se connect nahi ho raha — enroll baad mein hoga, profile delete nahi hua.');
        return;
      }
    }
    let targetUserId = userId || null;
    if (!targetUserId) {
      try { targetUserId = window.localStorage.getItem(PENDING_ENROLL_KEY); } catch { /* ignore */ }
    }
    if (!targetUserId) {
      // First setup (no registry users yet) or owner re-enroll: prefer the
      // registry owner; the legacy endpoint materializes one if needed.
      const users = await fetchIdentities().catch(() => []);
      const owner = users.find((u) => u.role === 'owner') || users[0];
      targetUserId = owner?.id || null;
    }
    const camOk = await ensureCamera();
    if (!camOk) {
      applyStatus('unavailable');
      setEnrollError('Camera nahi mila — browser Settings mein camera permission do.');
      return;
    }
    enrollTargetRef.current = targetUserId
      ? { kind: 'registry', userId: targetUserId }
      : { kind: 'legacy-owner' };
    pendingSaveRef.current = null;
    enrollFramesRef.current = [];
    setEnrollCapture(0);
    setEnrollStage('Seedha camera mein dekho');
    enrollStartedAtRef.current = Date.now();
    enrollingRef.current = true;
    s.setOwnerStatus('enrolling');
    s.setState('ENROLLING');
    window.dispatchEvent(new CustomEvent('donna-enroll-started'));
  };
  startEnrollmentRef.current = startEnrollment;

  const retryEnrollSave = () => { void saveEnrollment(); };

  const cancelEnrollment = () => {
    enrollingRef.current = false;
    enrollFramesRef.current = [];
    pendingSaveRef.current = null;
    setEnrollCapture(0);
    setEnrollError(null);
    try { window.localStorage.removeItem(PENDING_ENROLL_KEY); } catch { /* ignore */ }
    const s = store();
    if (groupsRef.current.length && enrollTargetRef.current?.kind === 'registry') {
      // Existing valid profile (if any) is untouched by a cancelled update.
    }
    applyStatus(groupsRef.current.length ? 'locked' : (s.identitiesLoaded ? 'no_enrolled_identity' : 'initializing'));
    s.setState(groupsRef.current.length ? 'LOCKED' : 'LOCKED');
  };

  return {
    enrolled, enrollCapture, enrollNeeded, enrollStage, enrollError,
    retryEnrollSave, startEnrollment, cancelEnrollment, retryCamera,
    faceSeen, faceTooSmall, modelsReady, lastLatencyMs,
    videoRef, refreshStatus,
  };
}
