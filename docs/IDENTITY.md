# DONNA OS — Biometric Authentication & Multi-User Identity: Implementation Report

Date: 17 Dec 2026 · Scope: face enrollment persistence, automatic recognition,
speaker verification, multi-user identity management, per-user memory isolation.
The existing UI, oval avatar, personality and Hinglish captions are unchanged.

---

## 1. Root cause of the repeated-enrollment bug

The old workflow broke at four points (all in the startup/enrollment path —
the on-disk storage itself was actually fine):

1. **Silent save failure reported as success.**
   `useOwnerLock` completed enrollment by calling the save endpoint inside a
   `try/catch` that swallowed *every* error (`/* descriptor kept in-memory;
   backend retry on next enroll */`) and then unconditionally set
   `enrolled = true`. If the backend was restarting, the token was wrong, or
   the request hiccuped, the UI said "enrolled" for that page session and the
   template simply did not exist after refresh — so DONNA asked again.
2. **"Backend unreachable" was conflated with "not enrolled".**
   Startup did: models → status fetch → if anything failed, status became
   `locked` and the camera never started. Worse, three early-`return` paths
   (descriptor fetch hiccup, camera failure, model failure) exited *before*
   the recognition interval was created — a dead loop. Enrollment capture
   lived inside that same loop, so tapping "enroll" after such a failure
   deadlocked: camera on, zero samples, forever.
3. **Recognition miss was presented as an enrollment demand.**
   The chat screen rendered a "Face dobara enroll karo" button whenever the
   state was `locked`/`unrecognized`. A single averaged frontal template at a
   fixed 0.6 threshold misses under lighting/angle changes; every miss
   therefore *looked like* "DONNA wants me to enroll again". Tapping the oval
   while enrolled-but-unrecognized also did nothing useful.
4. **Silent template mutation.** Every good match blended the live descriptor
   into the stored template (8% per tick) and periodically overwrote the
   backend copy — unreviewed drift with poisoning potential, and another
   silent-write path that could fail invisibly.

Voice had its own version: `data/voiceprint.json` did not exist on this
machine at all; Settings enrolled sample 1 with `replace` *before* samples
2–3 were recorded (a failure midway left a degraded 1-sample profile), and
all backend errors were swallowed into "mic permission check karo".

## 2. Architecture after the fix

```
Startup:  face models ∥ identity DB (retries) → camera → recognition loop
          (loop is created unconditionally; failures are states, not exits)

Face:     browser (face-api, local weights) → multi-template match per user
          frames never leave the device · embeddings only on the backend
Voice:    browser MediaRecorder → backend mel-MFCC+pitch extraction
          (speaker recognition) — separate from STT (Gemini) and from
          ElevenLabs TTS (DONNA's own voice, never identity evidence)
Identity: backend/identity/store.py → data/identities.json (0600, atomic,
          fsynced, optional AES-GCM via DONNA_BIOMETRIC_KEY)
          migrated from legacy owner_face.json / voiceprint.json
          (legacy files preserved untouched; legacy endpoints kept)
Session:  recognized user_id → WS identity (validated server-side) →
          Postgres sessions/messages + Qdrant memories scoped by user
```

Key guarantees:

- **Enrollment ≠ recognition ≠ authentication** are three distinct states.
  The enroll CTA appears only when the identity DB has answered and holds
  zero face templates, when Settings hands off a specific user, or on an
  explicit owner-initiated re-enrollment.
- **Transactional enrollment.** Face: all descriptors validated (dim, finite,
  model id) + cross-user duplicate check (409) before one atomic write.
  Voice: all samples quality-gated (≥1s voiced, extractable, pairwise
  cosine ≥ 0.60 consistency — mixed speakers rejected) before one write.
  A failed enrollment never touches an existing valid profile.
- **Verify-after-save.** After a 2xx the client re-fetches templates and
  matches a fresh live frame against the just-saved template before
  reporting success. Save failures keep the captured samples and offer
  "Dobara save karo" — no re-capture, no fake success.
- **Quality-gated capture.** Face size ≥18% of frame, eyes open
  (EAR ≥ 0.21), detector score ≥ 0.5, single face, near-duplicate rejection
  (<0.15 distance), pose buckets (center/left/right/up/down guided by gaze),
  ≥6 accepted samples including center + a side turn.
- **Matching.** Per-user multiple templates; distance = min over templates;
  ambiguous (two users within threshold and <0.06 apart) never confirms;
  confirmation needs 2 stable ticks or one strong match (≤0.75×threshold);
  conversation never silently switches users mid-grace; look-away grace is
  configurable (Settings → Identity, default 10s).
- **No silent adaptation.** Templates change only via explicit authenticated
  re-enrollment. The old adaptive-blend overwrite is removed.
- **Face+voice pairing.** Voice verification is scoped to the
  face-recognized user: Sumeet's face + another voice is rejected; Sumeet's
  voice + unknown face stays locked (face gate runs first). Dictation is
  gated the same way. Speaker gate fails closed on explicit mismatch,
  fail-open only on network error (face session already vouched).
- **Multi-user.** Roles owner/trusted/guest (guest policy off by default),
  per-user face+voice templates, permissions, disable/revoke/delete
  (owner cannot be deleted or demoted — lockout guard), duplicate-identity
  guard (409 for owner review), unknown people are never auto-enrolled.
- **Memory isolation.** WS `user_id` must be the dev identity or an active
  registry identity (4403 otherwise); sessions/messages endpoints scope by
  the validated recognized user; episodic retrieval now filters by
  `user_id` as well as `session_id`; a fresh chat session starts on every
  user switch so context cannot bleed across users.
- **Security posture (honest).** Biometrics are a convenience/session layer
  on this single-machine, loopback-first app — the real credential is
  `DONNA_API_TOKEN` (unset = dev mode) and every identity mutation requires
  the authenticated API channel. Liveness is presence/stability across
  frames, **not** presentation-attack detection: a photo or screen replay
  is not reliably rejected (the Mac camera LED + physical presence remain
  the practical barrier). Templates are embeddings only (no photos/audio),
  file is `0600`, optional AES-GCM at rest via `DONNA_BIOMETRIC_KEY`, logs
  never contain embeddings or frames, enrollment/verify endpoints ride the
  existing per-IP rate limiter. Hardening still recommended before any LAN
  exposure: set `DONNA_API_TOKEN` + `DONNA_BIOMETRIC_KEY`, keep loopback bind.

Legacy compatibility: `/api/v1/owner-face/status|descriptor|enroll|forget|
heartbeat` keep their shapes (+ additive fields) — the macOS companion's
enrolled/recently-seen checks keep working (heartbeat now accepts
`user_id`). `/api/v1/voiceprint/*` likewise, with optional `user_id`.

## 3. How to enroll (multi-user)

1. **First setup:** open DONNA → "Mera face enroll karo" appears once →
   follow the gaze prompts (seedha → left → right → upar → neeche) →
   save is verified live before the screen unlocks.
2. **Voice (recommended second factor):** Settings → Voice →
   "Meri awaaz enroll karo" (3 phrases), or per-user in
   Settings → Identity & Access → "Awaaz enroll karo".
3. **Add a person:** Settings → Identity & Access → name + role →
   "Jodo + face enroll" (chat screen opens in enrollment for that user,
   with their consent) → optionally enroll their voice from the same row.
4. **Update samples:** same seat — "Face update karo" replaces templates
   transactionally (old profile survives a failed update).
5. **Remove access:** Disable (temporary), Revoke, or Delete + data
   (permanent, owner identity protected). Forget-face/voice remain under
   Camera & Privacy / Voice.

## 4. Configuration

| Env | Meaning |
|---|---|
| `DONNA_API_TOKEN` | Shared API credential (existing). Set before any LAN exposure. |
| `DONNA_BIOMETRIC_KEY` | Optional urlsafe-base64 32-byte AES-GCM key for `data/identities.json`. Losing it = templates unreadable (re-enroll). See `.env.example`. |
| `NEXT_PUBLIC_API_URL` | Backend URL for the frontend (existing). |

Presence grace (look-away lockout) lives in Settings → Identity & Access
(`donna_presence_grace_ms`, default 10s). Guest access is an identity-policy
toggle, off by default.

## 5. Tests performed

Backend (`backend/.venv/bin/python -m pytest backend/tests/ -q` → **67 passed**):

- New `test_identity_registry.py` (11 tests): legacy migration + file
  preservation, corrupt-registry quarantine, AES-GCM roundtrip + missing-key
  failure, transactional face/voice enrollment (bad input leaves profile
  intact), model-mismatch rejection, duplicate-identity 409, owner
  delete/demote guards, revoked/disabled exclusion from recognition + WS,
  per-user voice match/mismatch, silent-sample rejection, full HTTP
  lifecycle (enroll → re-fetch → second user → revoke → delete).
- Existing suites incl. `test_hex_redesign.py` (owner-face helpers,
  voiceprint primitives) and `test_donna.py` still pass.

Frontend: `npx tsc --noEmit` clean; `next build` succeeds (2 pre-existing
style warnings fixed); live dev-server check in Chromium — chat page boots
with **zero console errors**, and with no camera present shows the
"unavailable + retry" state (not enrollment); Settings → Identity & Access
renders the migrated owner ("Sumeet · 1 template · awaaz: enroll nahi hai").

Live migration verified against the real machine: `data/identities.json`
created from the existing `data/owner_face.json` profile (owner enrolled,
1 template, legacy file untouched, `0600` perms), `/identities/templates/face`
serves the 128-d template, unknown WS identities are rejected (4403),
dev identity still connects.

**Not performed (needs you, real camera/mic):** live face enrollment and
recognition accuracy/latency on your face, second-person impostor checks,
photo-replay behavior, voice enrollment with your real voice in your room,
glasses/beard/lighting variation, companion-app end-to-end. Measure
recognition latency from the tiny status line bottom-left on the chat
screen (last detection pass, ms). False-accept/false-reject rates were not
measured with consented multi-person data — thresholds are inherited
(face-api euclidean 0.6 default; voiceprint cosine 0.88).

Automated-vs-live honesty: synthetic-tone voice tests prove the pipeline and
persistence, not speaker-discrimination accuracy on real voices.

## 6. Remaining limitations / next steps

- No PAD/liveness beyond frame-stability and blink observation — do not
  treat the face lock as bank-grade authentication.
- Matching runs client-side by design (privacy); a tampered client with the
  API token could claim any identity — hence the token is the credential.
  WebAuthn/passkeys for sensitive operations (add/delete users, template
  updates) are the right next step if this ever leaves loopback.
- Voice model is the existing MFCC+pitch template (single average vector);
  a learned speaker embedding (e.g. ECAPA/WeSpeaker ONNX in-browser) would
  raise accuracy but is a model migration — templates are versioned
  (`voice.model_id`) so it can be done with targeted re-enrollment later.
- Face model likewise versioned (`face.model_id`); a model upgrade would
  surface as `incompatible` in the templates bundle and require targeted
  re-enrollment per user, never silent failure.
- Enrollment during backend outage now retries visibly instead of faking
  success — the "Dobara save karo" path keeps samples in memory only for
  that page session.

## 7. Post-live-use fixes (17 Dec, same day)

Two defects found by showing other people to the camera:

1. **`RangeError: Maximum call stack size exceeded` on owner-lost.**
   The owner-lock store subscriber called `requestInterrupt()` *before*
   updating its `wasAllowed` ref. Zustand notifies synchronously, so the
   nested notification (voice player clearing the interrupt) re-entered
   the subscriber with stale state — unbounded mutual recursion, crashing
   at `behaviorStore.clearInterrupt`. Fixed three ways: the subscriber
   updates its ref first and guards re-entrancy; `requestInterrupt`/
   `clearInterrupt` are no-ops when already in the target state. Verified
   against real zustand in Node: old pattern reproduces the overflow,
   shipped pattern terminates.
2. **Stranger false-accepts / lingering “Welcome back”.** Recognition
   previously accepted *any* detected face (no size/quality gate), could
   confirm on a single strong frame, and its 10s hysteresis kept the
   previous identity alive while a different face stood in frame. Now:
   faces must pass size (≥14% frame width) + detector-score gates to be
   matchable, *all* faces in frame are evaluated, confirmation always
   needs 2 stable frames, and 3 consecutive non-matching faces (2 if
   clearly different) drop the session immediately instead of lingering
   for the grace period. Greeting has a 60s per-user cooldown so
   threshold flicker can't re-fire it. The WebSocket layer likewise
   debounces brief recognition loss (12s) instead of reconnect-storming,
   and stops retrying on backend 4403 identity rejections.

## 8. Security audit (17 Dec, later same day)

Findings fixed, each with a regression test (74 backend tests pass):

1. **Role escalation** — `PATCH /identities/{id} {"role":"owner"}` promoted
   any user to owner. Now rejected (422); owner is assigned only by
   legacy migration / first setup. Owner demotion was already blocked.
2. **Guest = full access if recognized** — guests were in the recognition
   bundle regardless of policy, passed WS validation as any active user,
   and could use tools + approve safety prompts. Now: guests are excluded
   from the recognition bundle and WS unless the owner enabled guest
   access; WS enforces per-identity `tools`/`approve` permissions
   (trusted defaults: chat only; owner grants via Settings → Identity →
   Tools/Approve toggles); `set_mode` requires approve permission.
3. **Biometric endpoints reachable from the LAN in dev mode** — with no
   `DONNA_API_TOKEN`, templates could be downloaded, faces enrolled, and
   the owner heartbeat spoofed by any LAN peer. Now router-level
   `require_local_or_token`: token unset ⇒ loopback-only for
   `/owner-face`, `/voiceprint`, `/identities`; token set ⇒ existing
   bearer auth. Backend also logs a loud startup warning in dev mode.
4. **Unbounded uploads/bodies** — voice enroll/verify now cap files
   (≤8, ≤10 MB each, 413 beyond); face-enroll bodies cap at 2 MB.
5. **Verify oracle rate** — biometric routes moved from the 200/min
   default bucket to a dedicated 30/min bucket (`rate_limit_biometric`).

Accepted remaining risks (documented, unchanged by design): in dev mode
(no token) the *general* API (chat/tools) still trusts loopback — bind
loopback or set `DONNA_API_TOKEN` (already the documented posture, now
warned at startup); biometric matching is client-side, so a token holder
can claim any identity (the token, not the face, is the credential);
session listing trusts the validated recognized `user_id` under that same
local trust model; rate limiting is per-process memory.

Voice note: the owner currently has no voiceprint enrolled, so the speaker
gate is dormant by design — stt/tts/chat work exactly as before and every
utterance passes the gate (`enrolled: false` ⇒ no check). Enrolling later
(Settings → Voice) activates it with no other change.

## 9. Run it

Existing flow unchanged (`start_all.py`, or backend
`uvicorn backend.main:app --port 8000` + frontend `npm run dev`).
Restarting the backend migrates/reads `data/identities.json` automatically.
No database migration to run; Postgres schema is unchanged.
