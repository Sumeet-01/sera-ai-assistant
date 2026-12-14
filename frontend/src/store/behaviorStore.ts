import { create } from 'zustand';

// ─── Core agent state machine ─────────────────────────────────────────────────
export type SeraState =
  | 'IDLE'
  | 'LISTENING'
  | 'THINKING'
  | 'SPEAKING'
  | 'EXECUTING'
  | 'WARNING'
  | 'SLEEPING';

// ─── Pending safety approval ──────────────────────────────────────────────────
export interface PendingApproval {
  id: string;
  action_type: string;
  description: string;
  risk_level: string;
}

// ─── Thermal warning level ────────────────────────────────────────────────────
export type ThermalLevel = 'safe' | 'warm' | 'hot' | 'critical' | 'unknown';

// ─── Full store interface ──────────────────────────────────────────────────────
interface BehaviorState {
  // ── Existing (preserved) ────────────────────────────────────────────
  state: SeraState;
  setState: (newState: SeraState) => void;

  // ── Phase 5A additions ───────────────────────────────────────────────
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
}

export const useBehaviorStore = create<BehaviorState>((set) => ({
  // ── Existing defaults (unchanged) ─────────────────────────────────
  state: 'IDLE',
  setState: (newState) => set({ state: newState }),

  // ── Phase 5A additions ──────────────────────────────────────────
  agentActivity: '',
  setAgentActivity: (activity) => set({ agentActivity: activity }),

  isSpeaking: false,
  setIsSpeaking: (speaking) => set({ isSpeaking: speaking }),

  interruptRequested: false,
  requestInterrupt: () => set({ interruptRequested: true }),
  clearInterrupt: () => set({ interruptRequested: false }),

  pendingApprovals: [],
  addPendingApproval: (approval) =>
    set((s) => ({ pendingApprovals: [...s.pendingApprovals, approval] })),
  removePendingApproval: (id) =>
    set((s) => ({ pendingApprovals: s.pendingApprovals.filter((a) => a.id !== id) })),

  thermalLevel: 'unknown',
  setThermalLevel: (level) => set({ thermalLevel: level }),

  wsConnected: false,
  setWsConnected: (connected) => set({ wsConnected: connected }),
}));
