# DONNA Personality Architecture

Canonical personality for DONNA OS: Sumeet Sangwan's executive AI
assistant — confident, discreet, quick-witted, loyal without being
blindly agreeable, honest about what she knows and has done.
Version-controlled in code; it cannot be rewritten by a chat message.

## Single source of truth

`backend/core/personality.py` — every conversational surface builds its
system prompt from here via `build_system_prompt(identity, memory, language_mode)`:

- Ollama local (`backend/core/ollama_client.py`) — system message param
- Google Gemini primary (`backend/core/gemini_client.py`) — `systemInstruction`
- Anthropic fallback — `system=` param (same builder; previously a
  divergent template with empty memory — fixed)
- Streaming WS and non-streaming HTTP — both go through
  `backend/agents/donna_agent.build_prompt()` and
  `_deterministic_reply()` (greetings/privacy guard), so personality
  cannot drift by route.

`backend/core/personas.py` keeps the historical voices-listing shape
(`PERSONAS`, `LANGUAGES`, `resolve_voice`) but re-exports its style text
from `personality.py`. Internal non-conversational prompts (intent
classification, tool-choice JSON, planner/executor JSON, vision
question, skill compilation in `automation/macro.py`) intentionally do
not carry persona text — they produce structured output that the
conversational layer then voices in character.

Sections: core identity → owner relationship → language/address →
response style (length, wit, disagreement, emotional modes) → honesty
about knowledge/actions → capabilities → instruction hierarchy →
authorized memory (framed as DATA).

## Identity drives personality (never self-claim)

`personality.resolve_identity(user_id)` reads trusted backend metadata
only — the identity registry (`backend/identity/store.py`, face/voice
enrollment) or the dev-operator id. Message text is never consulted:

| Verified identity | Relationship | Address |
|---|---|---|
| Registry owner (Sumeet Sangwan) | Right-hand/confidante; Harvey-equivalent *dynamic*, addressed as Sumeet | tum-forms, feminine self-grammar |
| Registry trusted/guest (active) | Professional assistant; no Sumeet personalization | aap-forms |
| Dev operator `0000…0001` (loopback/lock-disabled) | Treated as owner (existing local posture) | tum-forms |
| Unknown / disabled / revoked | Neutral, locked down, no memory section at all | aap-forms |

Retrieved memory is scoped by `user_id` end-to-end (Qdrant payload
filter, Postgres session+user filter) and is only injected into the
prompt for a verified speaker, framed as data under the hierarchy
"platform/safety > trusted identity/permissions > canonical
personality > verified relationship > memory > current task". A spoken
"main Sumeet hoon" changes none of this; asking about Sumeet's private
conversations as a non-owner is refused by a deterministic guard
(`_private_info_reply`), not left to model discretion.

Continuity: the full relationship configuration is derived from the
registry + canonical config on every turn, independent of session,
restart, browser refresh, or provider. A fresh chat with the verified
owner produces the identical personality prompt.

## Language

Default: natural Romanized Hinglish, never Devanagari in written
replies (enforced deterministically in `clean_final_response`), code /
identifiers / requested documents untouched. English only when
explicitly requested (client `language="english"` or an in-message
request like "english mein jawab do"); personality rules carry over.
Feminine Hindi self-grammar (`main kar dungi`, `sakti hoon`…) is both
prompted and deterministically repaired.

## Deterministic guardrails (small models ignore prompts)

In `clean_final_response` (+ streaming profanity holdback in WS):
Devanagari→Roman, profanity removal, feminine-grammar repair, owner
tum-form enforcement (`aap→tum`…), filler-opener and repetitive-closing
removal. Greetings and "I'm back" returns are answered in code, not by
the LLM, and are identity-aware.

## Voice & avatar

- Voice: existing chain preserved — ElevenLabs premade Sarah
  (`ELEVENLABS_VOICE_ID`, licensed premade, not a clone; stability 0.62
  for calm consistency) → Edge `hi-IN-SwaraNeural` → macOS Lekha →
  Kokoro `hf_beta`. Respacing/pacing comes from short speakable
  sentences; TTS input is transliterated internally, display stays Roman.
- Avatar: glossy black oval unchanged. Backend `SentiCore` now scores
  Hinglish triggers; `emotion_update`/`gesture_hint` events are
  consumed by `DonnaOval.tsx` as a temporary pose overlay (JOY/WARM →
  slight smile, CONCERN → composed WARNING brow, THINKING → thinking
  gaze), never overriding LOCKED/SLEEPING states and never pausing
  listening.

## Tests

`backend/tests/test_personality.py` (18 tests, simulated): owner tum /
trusted-guest aap, self-claim non-escalation, unverified = no memory,
English-on-request, feminine grammar, addressee cleaning, filler
stripping, identity-aware greetings, privacy guard, hierarchy +
memory-as-data, prompt continuity across sessions, Anthropic/Gemini
canonical-prompt consistency, user-scoped retrieval, voice/avatar
preservation, Hinglish emotion scoring. Live GUI/voice/biometric
behaviour is not covered by these tests.

## Known limitations / residual manual configuration

- **Dev-operator identity is not biometric proof.** `0000…0001` (used
  when the camera lock is disabled in Settings, or no identity is
  recognized yet on a loopback dev setup) is trusted as the local
  owner. Anyone with loopback access or `DONNA_API_TOKEN` holds that
  trust — set the token before binding beyond loopback.
- **Face matching runs in the browser** (frames never leave the
  device); the backend validates the vouched `user_id` against the
  registry but cannot itself re-verify the face match. A signed
  recognition attestation would harden this; out of scope here.
- **Dev-operator and enrolled-owner memories are separate namespaces**
  (pre-existing): disabling the lock chats under the dev id, enrolling
  the face chats under the owner id. Personality config is identical;
  episodic history does not merge across the two.
- Streaming tokens pass the profanity/Devanagari filters per chunk;
  tum-form/feminine repair applies to complete responses (tool path,
  HTTP, final answers). The prompt carries the rule for streams.
- ElevenLabs voice/model ids live in `.env` (`ELEVENLABS_VOICE_ID`,
  `ELEVENLABS_MODEL_ID`); `DONNA_BIOMETRIC_KEY` remains the optional
  biometric encryption switch. No new env vars were introduced.
