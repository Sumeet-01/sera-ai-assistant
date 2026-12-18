/**
 * Wake-phrase matching for "Hey Donna".
 * Pure helper (unit-tested): detects the wake phrase anywhere in an
 * interim/final transcript and returns the remainder as the command.
 *   "Hey Donna, kal ka reminder set karo" -> { matched: true, remainder: "kal ka reminder set karo" }
 *   "donna"                                -> { matched: true, remainder: "" } (just wake)
 *   "mera naam donna hai"                  -> phrase needs hey/hello prefix OR leading "donna"
 */
export interface WakeMatch {
  matched: boolean;
  remainder: string;
}

const WAKE_RE = /\b(?:hey|hello|hi|ok|okay)\s+donna\b/;
const LEADING_RE = /^\s*donna\b/;

export function matchWakePhrase(text: string): WakeMatch {
  if (!text?.trim()) return { matched: false, remainder: text ?? '' };
  const lower = text.toLowerCase();
  const m = lower.match(WAKE_RE) ?? lower.match(LEADING_RE);
  if (!m || m.index === undefined) return { matched: false, remainder: text };
  const remainder = text
    .slice(m.index + m[0].length)
    .replace(/^[\s,.:;!-]+/, '')
    .trim();
  return { matched: true, remainder };
}
