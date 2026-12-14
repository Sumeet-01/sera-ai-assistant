import { create } from 'zustand';

// ─── Viseme mouth cue from backend TTS sync ─────────────────────────────
export interface MouthCue {
  start: number; // seconds
  end: number;   // seconds
  value: string; // viseme id, e.g. "A", "B", "C"...
}

// Map viseme ids to mouth openness 0..1 (Preston Blair-ish simplified).
const VISEME_OPENNESS: Record<string, number> = {
  A: 1.0,  // open (ah)
  B: 0.08, // closed (m/b/p)
  C: 0.35, // (s/z)
  D: 0.55, // (t/d)
  E: 0.7,  // (eh)
  F: 0.3,  // (f/v)
  G: 0.5,  //
  H: 0.75, //
  X: 0.12, // rest
};

export function visemeOpenness(value: string): number {
  return VISEME_OPENNESS[value] ?? 0.25;
}

interface AvatarState {
  /** Active mouth cues for the current utterance. */
  mouthCues: MouthCue[];
  /** Audio start timestamp (performance.now ms) for clock sync. */
  audioStartedAt: number | null;
  /** Current mouth openness 0..1 (updated by VisemeController each frame). */
  mouthOpen: number;
  /** Current speech amplitude 0..1 (envelope follower). */
  speechLevel: number;

  setUtterance: (cues: MouthCue[]) => void;
  clearUtterance: () => void;
  setMouth: (open: number, level: number) => void;
}

export const useAvatarStore = create<AvatarState>((set) => ({
  mouthCues: [],
  audioStartedAt: null,
  mouthOpen: 0,
  speechLevel: 0,

  setUtterance: (cues) =>
    set({ mouthCues: cues, audioStartedAt: performance.now(), mouthOpen: 0, speechLevel: 0 }),
  clearUtterance: () =>
    set({ mouthCues: [], audioStartedAt: null, mouthOpen: 0, speechLevel: 0 }),
  setMouth: (open, level) => set({ mouthOpen: open, speechLevel: level }),
}));

/** Openness at a given audio time (seconds since utterance start). */
export function opennessAt(cues: MouthCue[], t: number): number {
  for (const cue of cues) {
    if (t >= cue.start && t <= cue.end) return visemeOpenness(cue.value);
  }
  return 0;
}
