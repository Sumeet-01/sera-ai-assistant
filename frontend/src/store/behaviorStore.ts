import { create } from 'zustand';

// ─── Core agent state machine ─────────────────────────────────────────────────
export type DonnaState =
  | 'IDLE'
  | 'INTERRUPTED'
  | 'LISTENING'
  | 'THINKING'
  | 'SPEAKING'
  | 'EXECUTING'
  | 'WARNING'
  | 'SLEEPING'
  | 'LOCKED'
  | 'UNRECOGNIZED'
  | 'ENROLLING';

// ─── Camera owner-lock ────────────────────────────────────────────────────────
// Identity status is deliberately separate from enrollment status and from
// the agent state machine: a user can be enrolled but not currently
// recognized, and a backend hiccup ('unavailable') must never be presented
// as "not enrolled".
export type OwnerStatus =
  | 'unknown'        // face engine not ready yet (initializing)
  | 'initializing'   // models / identity database still loading
  | 'no_enrolled_identity' // identity DB loaded, zero face templates (first setup only)
  | 'locked'         // no face in frame
  | 'verifying'      // face in frame, match not yet confirmed across frames
  | 'presence_lost'  // recognized user gone beyond the grace period
  | 'unrecognized'   // a face is present but it is not an enrolled identity
  | 'recognized'     // an enrolled identity's face verified
  | 'enrolling'
  | 'unavailable'    // camera denied / no camera / model load failed / backend unreachable
  | 'disabled';      // owner explicitly disabled the camera check in Settings

/** The identity the camera currently vouches for (null unless recognized). */
export interface RecognizedIdentity {
  userId: string;
  displayName: string;
  role: string;
}

// ─── Pending safety approval ──────────────────────────────────────────────────
export interface PendingApproval {
  id: string;
  action_type: string;
  description: string;
  risk_level: string;
}

/** Gaze target in [-1, 1] (x: right positive, y: down positive). Written by
 *  the owner-lock loop (face centre) or cursor tracking; read by the
 *  oval's rAF loop via getState() so no React re-render happens per frame. */
export interface GazeTarget { x: number; y: number }

// ─── Full store interface ─────────────────────────────────────────────────────
interface BehaviorState {
  state: DonnaState;
  setState: (newState: DonnaState) => void;

  /** What the agent is currently doing (displayed in UI) */
  agentActivity: string;
  setAgentActivity: (activity: string) => void;

  /** Whether assistant speech is currently playing. */
  isSpeaking: boolean;
  setIsSpeaking: (speaking: boolean) => void;

  /** Interrupt signal — set true to stop TTS + flush queue */
  interruptRequested: boolean;
  requestInterrupt: () => void;
  clearInterrupt: () => void;

  /** Safety approvals pending from backend */
  pendingApprovals: PendingApproval[];
  addPendingApproval: (approval: PendingApproval) => void;
  removePendingApproval: (id: string) => void;

  /** Thermal state from backend health check */
  thermalLevel: ThermalLevel;
  setThermalLevel: (level: ThermalLevel) => void;

  /** WebSocket connection status */
  wsConnected: boolean;
  setWsConnected: (connected: boolean) => void;

  /** Camera owner-lock */
  ownerStatus: OwnerStatus;
  setOwnerStatus: (s: OwnerStatus) => void;
  /** Currently face-verified identity (drives WS user + memory scope). */
  recognizedUser: RecognizedIdentity | null;
  setRecognizedUser: (u: RecognizedIdentity | null) => void;
  /** Identity database has answered at least once (templates loaded). */
  identitiesLoaded: boolean;
  setIdentitiesLoaded: (v: boolean) => void;
  /** At least one active identity has a face template. */
  hasEnrolledFace: boolean;
  setHasEnrolledFace: (v: boolean) => void;
  /** Last face-match distance (euclidean); null when no face compared. */
  faceScore: number | null;
  setFaceScore: (score: number | null) => void;
  /** Whether the camera track is currently live (privacy indicator). */
  cameraOn: boolean;
  setCameraOn: (on: boolean) => void;
  gaze: GazeTarget;
  setGaze: (g: GazeTarget) => void;
}

export type ThermalLevel = 'safe' | 'warm' | 'hot' | 'critical' | 'unknown';

export const useBehaviorStore = create<BehaviorState>((set, get) => ({
  state: 'LOCKED',
  setState: (newState) => set({ state: newState }),

  agentActivity: '',
  setAgentActivity: (activity) => set({ agentActivity: activity }),

  isSpeaking: false,
  setIsSpeaking: (speaking) => set({ isSpeaking: speaking }),

  interruptRequested: false,
  // No-op when already in the target state: zustand notifies subscribers on
  // every set(), and subscribers themselves set state (owner-lost →
  // requestInterrupt → player clears → …). Guarding here makes that
  // re-entrant notification chain terminate instead of overflowing.
  requestInterrupt: () => { if (!get().interruptRequested) set({ interruptRequested: true }); },
  clearInterrupt: () => { if (get().interruptRequested) set({ interruptRequested: false }); },

  pendingApprovals: [],
  addPendingApproval: (approval) =>
    set((s) => ({ pendingApprovals: [...s.pendingApprovals, approval] })),
  removePendingApproval: (id) =>
    set((s) => ({ pendingApprovals: s.pendingApprovals.filter((a) => a.id !== id) })),

  thermalLevel: 'unknown',
  setThermalLevel: (level) => set({ thermalLevel: level }),

  wsConnected: false,
  setWsConnected: (connected) => set({ wsConnected: connected }),

  ownerStatus: 'unknown',
  setOwnerStatus: (ownerStatus) => set({ ownerStatus }),
  recognizedUser: null,
  setRecognizedUser: (recognizedUser) => set({ recognizedUser }),
  identitiesLoaded: false,
  setIdentitiesLoaded: (identitiesLoaded) => set({ identitiesLoaded }),
  hasEnrolledFace: false,
  setHasEnrolledFace: (hasEnrolledFace) => set({ hasEnrolledFace }),
  faceScore: null,
  setFaceScore: (faceScore) => set({ faceScore }),
  cameraOn: false,
  setCameraOn: (cameraOn) => set({ cameraOn }),
  gaze: { x: 0, y: 0 },
  setGaze: (gaze) => set({ gaze }),
}));

/** Voice/agent actions are allowed only for a verified owner, or when the
 *  owner has explicitly disabled the camera check in Settings. */
export function ownerAllowed(status: OwnerStatus): boolean {
  return status === 'recognized' || status === 'disabled';
}
