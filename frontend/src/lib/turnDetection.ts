/**
 * Hybrid end-of-turn detection (spec §5).
 *
 * A fixed silence timer interrupts natural thinking pauses ("mujhe
 * lagta hai ki… [pause] humein ye analyze karna chahiye"). This layer
 * combines:
 *   1. VAD silence duration (the caller supplies silence ms),
 *   2. an adaptive threshold learned from THIS speaker's observed
 *      continuation gaps (median × 1.5, clamped 550–1600ms, default 850),
 *   3. semantic completeness of the interim transcript: trailing
 *      conjunctions/postpositions, trailing commas and hesitation
 *      fillers mean "not done yet" and extend the wait by up to 900ms.
 *
 * Pure logic, no DOM — unit-testable in principle (see the exported
 * helpers used by tests in docs). Never treats partial transcripts as
 * instructions; it only decides WHEN to finalize the turn.
 */

const DEFAULT_SILENCE_MS = 850;
const MIN_SILENCE_MS = 550;
const MAX_SILENCE_MS = 1600;
const INCOMPLETE_EXTENSION_MS = 900;

const INCOMPLETE_TRAILING_TOKENS = new Set([
  // Roman Hinglish
  'ki', 'aur', 'toh', 'lekin', 'kyunki', 'agar', 'jab', 'phir', 'bhi',
  'se', 'ko', 'ka', 'ke', 'matlab', 'waise', 'waisay', 'actually',
  // Devanagari interim transcripts (hi-IN Web Speech)
  'कि', 'और', 'तो', 'लेकिन', 'क्योंकि', 'अगर', 'जब', 'फिर', 'भी',
  'से', 'को', 'का', 'के', 'मतलब',
]);

const TERMINAL_RE = /[.!?।]["'”’)]?\s*$/;
const HESITATION_RE = /(^|\s)(um+|uh+|aa+h|hmm+|umm+)\s*$/i;

export function isSemanticallyIncomplete(transcript: string): boolean {
  const t = (transcript || '').trim();
  if (!t) return false;
  if (HESITATION_RE.test(t)) return true;
  if (t.endsWith(',')) return true;
  const tokens = t.split(/\s+/);
  const last = (tokens[tokens.length - 1] || '').toLowerCase().replace(/[.!?।]+$/, '');
  if (INCOMPLETE_TRAILING_TOKENS.has(last)) return true;
  return false;
}

export function isTerminalPunctuation(transcript: string): boolean {
  return TERMINAL_RE.test((transcript || '').trim());
}

export class TurnDetector {
  private gaps: number[] = [];

  /** Median-based adaptive threshold; defaults to 850ms with no data. */
  adaptiveSilenceMs(): number {
    if (this.gaps.length < 3) return DEFAULT_SILENCE_MS;
    const sorted = [...this.gaps].sort((a, b) => a - b);
    const median = sorted[Math.floor(sorted.length / 2)];
    return Math.max(MIN_SILENCE_MS, Math.min(MAX_SILENCE_MS, Math.round(median * 1.5)));
  }

  /** Record a pause after which the speaker resumed (a continuation
   *  gap) — these teach the detector this speaker's thinking pauses. */
  recordGap(ms: number): void {
    if (ms < 150 || ms > 2500) return;
    this.gaps.push(ms);
    if (this.gaps.length > 20) this.gaps.shift();
  }

  shouldEnd(silenceMs: number, transcript: string): boolean {
    const threshold = this.adaptiveSilenceMs();
    if (silenceMs < threshold) return false;
    if (isSemanticallyIncomplete(transcript) && silenceMs < threshold + INCOMPLETE_EXTENSION_MS) {
      return false; // mid-thought pause: give them room to continue
    }
    return true;
  }
}
