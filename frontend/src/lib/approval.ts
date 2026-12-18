/**
 * Voice approval decision classifier.
 * Whisper with language=hi returns Devanagari ("हाँ करो", "नहीं मत करो")
 * while Hinglish speakers may also produce Roman ("haan karo").
 * Both scripts must be understood — deny always wins on conflict (safe).
 */
export type ApprovalDecision = 'approve' | 'deny' | 'unclear';

const DENY_ROMAN = /\b(nahi|nahin|nahee|mat\s*karo|mat|no|stop|deny|cancel|dont|don't|never)\b/;
const DENY_DEVANAGARI = ['नहीं', 'मत करो', 'मत', 'रद्द', 'मना', 'स्टॉप', 'नकारो', 'न करना'];
const APPROVE_ROMAN = /\b(haan|han|karo|yes|ok|okay|theek|kar\s*do|chalega|do\s*it|allow|approve|go\s*ahead)\b/;
const APPROVE_DEVANAGARI = ['हाँ', 'हां', 'करो', 'कर दो', 'ठीक', 'चलेगा', 'करिए', 'अनुमति'];

export function classifyApprovalDecision(raw: string): ApprovalDecision {
  const text = (raw ?? '').trim().toLowerCase();
  if (!text) return 'unclear';
  if (DENY_ROMAN.test(text) || DENY_DEVANAGARI.some((w) => text.includes(w))) return 'deny';
  if (APPROVE_ROMAN.test(text) || APPROVE_DEVANAGARI.some((w) => text.includes(w))) return 'approve';
  return 'unclear';
}
