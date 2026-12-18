/**
 * Camera owner-lock — on-device face recognition (face-api, local models).
 *
 * Privacy contract:
 * - Video frames NEVER leave the browser. Detection, landmarks, blink
 *   (liveness) and 128-d descriptors are computed locally from
 *   /models/face-api (pinned weights, served from this app).
 * - The only thing persisted is the averaged owner *embedding* — on the
 *   backend at data/owner_face.json (embeddings only, no photos) via
 *   /api/v1/owner-face, which the macOS companion also consults.
 * - Matching is throttled (~1 check/sec on downscaled frames) so the
 *   loop costs near-zero on a fanless MacBook Air.
 */
import { authHeaders } from './api';

// face-api is loaded lazily (client-only dynamic import): its tfjs
// bundle breaks Next.js SSR prerendering when imported statically.
type FaceApiModule = typeof import('@vladmandic/face-api');
let faceapiModule: FaceApiModule | null = null;
async function loadFaceApi(): Promise<FaceApiModule> {
  if (!faceapiModule) faceapiModule = (await import('@vladmandic/face-api')) as FaceApiModule;
  return faceapiModule;
}

export type { OwnerStatus } from '@/store/behaviorStore';

export interface FaceCheck {
  /** true when any face is in frame */
  facePresent: boolean;
  /** all faces in frame (count matters for the multi-face rule) */
  faceCount: number;
  /** euclidean distance to the enrolled owner embedding; null if no face / not enrolled */
  distance: number | null;
  /** gaze centre offset in [-1, 1]; null when no face */
  gaze: { x: number; y: number } | null;
  /** a blink was observed recently (light-touch liveness) */
  blinkSeen: boolean;
}

const MODEL_URL = '/models/face-api';

let modelsPromise: Promise<boolean> | null = null;

export function ensureFaceModels(): Promise<boolean> {
  if (!modelsPromise) {
    modelsPromise = (async () => {
      try {
        const faceapi = await loadFaceApi();
        // Force the CPU backend: the bundled tfjs wasm binaries aren't
        // served by Next, and WebGL is unavailable in some browsers.
        // At ~1 detection/sec on 320px frames, CPU is plenty fast here.
        const tf = (faceapi as unknown as { tf?: { setBackend: (b: string) => Promise<boolean>; ready: () => Promise<void> } }).tf;
        if (tf?.setBackend) {
          try { await tf.setBackend('cpu'); await tf.ready(); } catch { /* default backend */ }
        }
        await Promise.all([
          faceapi.nets.tinyFaceDetector.loadFromUri(MODEL_URL),
          faceapi.nets.faceLandmark68TinyNet.loadFromUri(MODEL_URL),
          faceapi.nets.faceRecognitionNet.loadFromUri(MODEL_URL),
        ]);
        return true;
      } catch (e) {
        console.error('[faceLock] model load failed:', e);
        modelsPromise = null; // allow retry (e.g. after backend rebuild)
        return false;
      }
    })();
  }
  return modelsPromise;
}

/** Euclidean distance between two 128-d descriptors (face-api convention). */
export function descriptorDistance(a: ArrayLike<number>, b: ArrayLike<number>): number {
  let sum = 0;
  const n = Math.min(a.length, b.length);
  for (let i = 0; i < n; i++) {
    const d = a[i] - b[i];
    sum += d * d;
  }
  return Math.sqrt(sum);
}

export function averageDescriptors(list: ArrayLike<number>[]): number[] {
  if (!list.length) return [];
  const dim = list[0].length;
  const avg = new Array(dim).fill(0);
  for (const d of list) {
    // normalize each before averaging so one loud frame can't dominate
    let norm = 0;
    for (let i = 0; i < dim; i++) norm += d[i] * d[i];
    norm = Math.sqrt(norm) || 1;
    for (let i = 0; i < dim; i++) avg[i] += d[i] / norm;
  }
  let norm = 0;
  for (let i = 0; i < dim; i++) { avg[i] /= list.length; norm += avg[i] * avg[i]; }
  norm = Math.sqrt(norm) || 1;
  return avg.map((v) => v / norm);
}

/** Eye-aspect-ratio from 68-point landmarks (blink / liveness signal). */
function eyeAspectRatio(points: { x: number; y: number }[]): number {
  const dist = (a: { x: number; y: number }, b: { x: number; y: number }) =>
    Math.hypot(a.x - b.x, a.y - b.y);
  const ear = (eye: { x: number; y: number }[]) =>
    (eye.length >= 6 ? (dist(eye[1], eye[5]) + dist(eye[2], eye[4])) / (2 * dist(eye[0], eye[3])) : 0);
  const left = ear(points.slice(36, 42));
  const right = ear(points.slice(42, 48));
  return (left + right) / 2;
}

export interface DetectedFace {
  descriptor: number[];
  box: { x: number; y: number; width: number; height: number };
  gaze: { x: number; y: number };
  ear: number;
  /** Detector confidence (face *presence* quality — never identity proof). */
  score: number;
}

/** Detect all faces with descriptors + landmarks in one pass. */
export async function detectFaces(video: HTMLVideoElement): Promise<DetectedFace[]> {
  if (video.readyState < 2 || video.videoWidth === 0) return [];
  const faceapi = await loadFaceApi();
  const results = await faceapi
    // 320px input (not 512): stable-match logic carries reliability, less CPU heat.
    .detectAllFaces(video, new faceapi.TinyFaceDetectorOptions({ inputSize: 320, scoreThreshold: 0.35 }))
    .withFaceLandmarks(true)
    .withFaceDescriptors();
  return results.map((r) => {
    const pts = r.landmarks.positions as unknown as { x: number; y: number }[];
    const cx = (r.detection.box.x + r.detection.box.width / 2) / video.videoWidth; // 0..1
    const cy = (r.detection.box.y + r.detection.box.height / 2) / video.videoHeight;
    return {
      descriptor: Array.from(r.descriptor),
      box: { x: r.detection.box.x, y: r.detection.box.y, width: r.detection.box.width, height: r.detection.box.height },
      gaze: { x: Math.max(-1, Math.min(1, (cx - 0.5) * 2)), y: Math.max(-1, Math.min(1, (cy - 0.5) * 2)) },
      ear: eyeAspectRatio(pts),
      score: (r.detection as unknown as { score?: number }).score ?? 0,
    };
  });
}

/** Start the camera. Caller owns stopCamera()/track stopping. */
export async function startCamera(
  constraints: MediaStreamConstraints = { video: { width: { ideal: 640 }, facingMode: 'user' }, audio: false },
): Promise<MediaStream> {
  return navigator.mediaDevices.getUserMedia(constraints);
}

// ── Backend owner-face storage (embeddings only) ──────────────────────────────

const apiUrl = () => process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

export interface OwnerFaceStatus {
  enrolled: boolean;
  threshold: number;
  last_owner_seen_at: number | null;
  owner_recently_seen?: boolean;
  user_id?: string | null;
  display_name?: string;
  template_count?: number;
  model_id?: string | null;
  face_model_id?: string | null;
  status?: string;
}

export async function fetchOwnerStatus(): Promise<OwnerFaceStatus> {
  const res = await fetch(`${apiUrl()}/api/v1/owner-face/status`, { headers: authHeaders() });
  if (!res.ok) throw new Error(`owner-face status HTTP ${res.status}`);
  return res.json();
}

export async function fetchOwnerDescriptor(): Promise<{ descriptor: number[]; threshold: number } | null> {
  const res = await fetch(`${apiUrl()}/api/v1/owner-face/descriptor`, { headers: authHeaders() });
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`owner-face descriptor HTTP ${res.status}`);
  return res.json();
}

export async function enrollOwnerDescriptor(descriptor: number[], threshold = 0.6): Promise<void> {
  const res = await fetch(`${apiUrl()}/api/v1/owner-face/enroll`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ descriptor, threshold }),
  });
  if (!res.ok) throw new Error(`enroll HTTP ${res.status}`);
}

export async function forgetOwnerFace(): Promise<void> {
  const res = await fetch(`${apiUrl()}/api/v1/owner-face/forget`, {
    method: 'POST',
    headers: authHeaders(),
  });
  if (!res.ok) throw new Error(`forget HTTP ${res.status}`);
}

export async function sendOwnerHeartbeat(recognized: boolean): Promise<void> {
  try {
    await fetch(`${apiUrl()}/api/v1/owner-face/heartbeat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify({ recognized }),
    });
  } catch { /* heartbeat is best-effort (companion consults it) */ }
}

/** Local toggle keys (Settings owns them; chat reads them). */
export const OWNER_LOCK_MODE_KEY = 'donna_owner_lock_mode'; // 'face' | 'off'
export const TEXT_FALLBACK_KEY = 'donna_text_fallback'; // '1' | absent
export const VOCABULARY_KEY = 'donna_vocabulary'; // JSON mirror of backend vocab

export function ownerLockDisabled(): boolean {
  try { return window.localStorage.getItem(OWNER_LOCK_MODE_KEY) === 'off'; } catch { return false; }
}
export function textFallbackEnabled(): boolean {
  try { return window.localStorage.getItem(TEXT_FALLBACK_KEY) === '1'; } catch { return false; }
}

// ── Voiceprint (speaker recognition, second factor) ───────────────────────────

export const VOICE_LOCK_MODE_KEY = 'donna_voice_lock_mode';

export function voiceLockDisabled(): boolean {
  try { return window.localStorage.getItem(VOICE_LOCK_MODE_KEY) === 'off'; } catch { return false; }
}

export interface VoiceprintStatus { enrolled: boolean; threshold: number; samples: number; user_id?: string | null }

export async function fetchVoiceprintStatus(userId?: string | null): Promise<VoiceprintStatus> {
  const q = userId ? `?user_id=${encodeURIComponent(userId)}` : '';
  const res = await fetch(`${apiUrl()}/api/v1/voiceprint/status${q}`, { headers: authHeaders() });
  if (!res.ok) throw new Error(`voiceprint status HTTP ${res.status}`);
  return res.json();
}

export async function enrollVoiceprint(blob: Blob, mode: 'replace' | 'add'): Promise<void> {
  const form = new FormData();
  form.append('file', blob, 'enroll.wav');
  form.append('mode', mode);
  const res = await fetch(`${apiUrl()}/api/v1/voiceprint/enroll`, { method: 'POST', body: form, headers: authHeaders() });
  if (!res.ok) throw new Error(`voiceprint enroll HTTP ${res.status}`);
}

export async function forgetVoiceprint(): Promise<void> {
  const res = await fetch(`${apiUrl()}/api/v1/voiceprint/forget`, { method: 'POST', headers: authHeaders() });
  if (!res.ok) throw new Error(`voiceprint forget HTTP ${res.status}`);
}

export interface VoiceVerifyResult { enrolled: boolean; match: boolean; score: number | null; threshold: number; user_id?: string | null }

export async function verifyVoiceprint(blob: Blob, userId?: string | null): Promise<VoiceVerifyResult> {
  const form = new FormData();
  form.append('file', blob, 'verify.wav');
  if (userId) form.append('user_id', userId);
  const res = await fetch(`${apiUrl()}/api/v1/voiceprint/verify`, { method: 'POST', body: form, headers: authHeaders() });
  if (!res.ok) throw new Error(`voiceprint verify HTTP ${res.status}`);
  return res.json();
}

// ── Multi-user identity registry ──────────────────────────────────────────────

export const PRESENCE_GRACE_KEY = 'donna_presence_grace_ms'; // Settings → Identity
export const PENDING_ENROLL_KEY = 'donna_pending_enroll_user'; // Settings → chat handoff

export function presenceGraceMs(): number {
  try {
    const v = Number(window.localStorage.getItem(PRESENCE_GRACE_KEY));
    if (Number.isFinite(v) && v >= 0 && v <= 60000) return v;
  } catch { /* ignore */ }
  return 10000;
}

export interface IdentitySummary {
  id: string;
  display_name: string;
  role: string;
  status: string;
  profile_status: string;
  permissions: Record<string, boolean>;
  face_enrolled: boolean;
  face_templates: number;
  face_enrolled_at: number | null;
  face_model_id: string | null;
  face_threshold: number;
  voice_enrolled: boolean;
  voice_samples: number;
  voice_enrolled_at: number | null;
  voice_model_id: string | null;
  voice_threshold: number;
  created_at: number | null;
  last_verified_at: number | null;
  last_seen_at: number | null;
}

export interface FaceTemplateRecord {
  user_id: string;
  display_name: string;
  role: string;
  descriptor: number[];
  threshold: number;
  template_version: number;
  enrolled_at: number | null;
}

export interface FaceTemplatesBundle {
  templates: FaceTemplateRecord[];
  incompatible: { user_id: string; display_name: string; reason: string }[];
  guest_access_enabled: boolean;
}

async function apiJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${apiUrl()}${path}`, {
    ...init,
    headers: { ...(init?.body ? { 'Content-Type': 'application/json' } : {}), ...authHeaders(), ...(init?.headers || {}) },
  });
  if (!res.ok) {
    const detail = await res.json().catch(() => null);
    throw new Error(detail?.detail || `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export async function fetchIdentities(): Promise<IdentitySummary[]> {
  const d = await apiJson<{ users: IdentitySummary[] }>('/api/v1/identities/');
  return d.users || [];
}

export async function fetchFaceTemplates(): Promise<FaceTemplatesBundle> {
  return apiJson<FaceTemplatesBundle>('/api/v1/identities/templates/face');
}

export async function createIdentity(displayName: string, role: 'trusted' | 'guest'): Promise<IdentitySummary> {
  return apiJson<IdentitySummary>('/api/v1/identities/', {
    method: 'POST', body: JSON.stringify({ display_name: displayName, role }),
  });
}

export async function updateIdentity(userId: string, patch: Partial<{
  display_name: string; role: string; status: string; permissions: Record<string, boolean>;
}>): Promise<IdentitySummary> {
  return apiJson<IdentitySummary>(`/api/v1/identities/${userId}`, {
    method: 'PATCH', body: JSON.stringify(patch),
  });
}

export async function deleteIdentity(userId: string): Promise<void> {
  await apiJson(`/api/v1/identities/${userId}`, { method: 'DELETE' });
}

export interface FaceSampleQualityInput {
  face_width_ratio?: number; ear?: number; gaze_x?: number; gaze_y?: number; detection_score?: number;
}

/** Transactional multi-template face enrollment for one identity. Throws
 *  with the backend's reason (422 quality/model, 409 duplicate identity). */
export async function enrollFaceForUser(
  userId: string, descriptors: number[][], qualities?: FaceSampleQualityInput[],
): Promise<void> {
  await apiJson(`/api/v1/identities/${userId}/face`, {
    method: 'POST',
    body: JSON.stringify({ descriptors, qualities: qualities || undefined }),
  });
}

/** Transactional multi-sample voice enrollment: every blob is sent in one
 *  request; the backend validates all of them before any write, so a bad
 *  recording can never clobber a good template. */
export async function enrollVoiceForUser(userId: string, blobs: Blob[]): Promise<void> {
  const form = new FormData();
  for (const b of blobs) form.append('files', b, 'enroll.wav');
  const res = await fetch(`${apiUrl()}/api/v1/identities/${userId}/voice`, {
    method: 'POST', body: form, headers: authHeaders(),
  });
  if (!res.ok) {
    const detail = await res.json().catch(() => null);
    throw new Error(detail?.detail || `voice enroll HTTP ${res.status}`);
  }
}

export async function setGuestAccess(enabled: boolean): Promise<void> {
  await apiJson('/api/v1/identities/policy', {
    method: 'PUT', body: JSON.stringify({ guest_access_enabled: enabled }),
  });
}
