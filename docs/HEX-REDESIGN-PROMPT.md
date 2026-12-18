# DONNA — Hex Clone UI/UX + Real-Time Voice + Camera Owner-Recognition
## ULTRA-DETAILED MASTER PROMPT (copy-paste this whole prompt into the coding agent, with the 2 videos attached)

---

You are a senior product engineer + interaction designer + macOS engineer.
Your job is NOT to add another feature to a chatbot. Your job is to
completely redesign Donna's front face so it feels — visually, in
motion, and in behaviour — like **Hex**, and to make Donna talk to me
in real time, voice-first, with the laptop camera recognising *me* and
refusing to respond to anyone else.

Do not stop, do not ask me which option I prefer, do not deliver a
half-polished mockup, and do not claim something works until you have
run it and tested it. Work phase by phase (Section 13), verify each
phase, and finish only when every acceptance test in Section 12 passes.

---

## 1. THE ONE-SENTENCE MISSION

Delete the chatbot UI. Replace it with one calm, glossy black oval
character on a pure black screen that I talk to with my voice (and hold
the Option key to dictate into any app), that listens, thinks, speaks
back in Hinglish, executes my real agent tasks, looks at my face
through the camera, and goes completely silent / locked the moment the
face in front of it is not mine.

## 2. NON-NEGOTIABLES (if any of these is missing, the job is NOT done)

1. **No typing box anywhere on the main screen.** No textarea, no
   "Ask Donna anything...", no Send button, no chat bubbles, no
   sidebar chat-history list on the main screen. Ever. My voice is the
   input. (A hidden emergency fallback is allowed only behind Settings,
   off by default — see Section 8.4.)
2. **The character is a glossy black VERTICAL OVAL, exactly like Hex's**
   — not a sphere, not a cyan/pink aurora orb, not a humanoid, not a
   robot head. Black glossy body, white specular highlight, simple
   white cartoon face (Section 5 gives the exact spec).
3. **Hold Option (⌥) → speak → text is pasted where my cursor is**, in
   ANY app: Chrome/Google search box, Mail, Slack/Discord, Figma,
   a code editor, a notes app — exactly like Hex does in Video 1.
   Release Option → dictation stops → text already pasted.
4. **Tap/click the oval (or say its name) → talk mode**: I speak, DONNA
   transcribes, thinks, answers me OUT LOUD in the existing Donna
   Hinglish female voice, and can run its real tools (terminal, files,
   browser, memory, search). I can interrupt it mid-sentence by
   speaking (barge-in) and it stops talking instantly.
5. **Camera owner-lock**: DONNA uses the laptop camera to recognise
   *my* face (owner enrollment, Section 9). Only when my face is
   recognised does it listen, think, speak or execute anything.
   If a stranger's face is in front of the camera, or my face leaves
   the frame: DONNA does not respond, does not transcribe-and-act,
   does not execute tools, does not speak. It goes to LOCKED state.
6. **Butter-smooth, premium animation at 60fps.** Every state change,
   eye movement, blink, mouth movement and overlay appearance must be
   spring-animated (framer-motion / spring physics), with no flicker,
   no layout jump, no jank, no loading spinner in the middle of the
   screen. If it looks like a default UI kit, you failed.
7. **Do not break the working backend.** The agent loop, tool registry,
   memory, safety approvals, STT and TTS pipelines already work
   (Section 3). You are redesigning the face and the conversation
   loop — not rewriting the brain. Existing backend tests must still
   pass at the end.

## 3. PROJECT TRUTH — WHAT ALREADY EXISTS (read these files first, build on them)

Repo: `Donna/` — a local-first AI OS for one MacBook (owner: Sumeet).

**Stack:** Next.js 14 (App Router, TypeScript, Tailwind) frontend on
`frontend/`; FastAPI (Python 3.12) backend on `backend/`; Postgres +
Redis + Qdrant via `docker-compose.yml`; Ollama / Gemini as brain;
Expo mobile app in `mobile/` (do NOT redesign mobile in this task —
leave it working, touch it only if a shared contract changes).

**Already WORKING — preserve, do not rewrite:**
- `backend/main.py` — FastAPI app + WebSocket `/ws/{user_id}` streaming
  chat, `thinking / token / response_done / executing /
  approval_required / emotion_update / gesture_hint` events.
- `backend/agents/donna_agent.py` + `tool_registry.py` — agent loop
  (intent → tool → observe → verify), 17 tools, safety gating.
- `backend/core/safety.py` — risk assessment + single-use approvals
  (approving executes the stored tool; denying discards it).
- `backend/perception/voice.py` — STT: Hex local models
  (`hex transcribe`, whisper-large-v3-turbo) → faster-whisper fallback.
  TTS: Edge Neural female (`hi-IN-SwaraNeural` for Donna) → macOS
  Lekha → Kokoro-ONNX fallback chain. Never raises; silence-safe.
- `backend/api/routes/perception.py` — `POST /stt`, `POST /tts/sync`
  (returns audio + viseme `mouthCues`).
- Memory: semantic (Qdrant) + episodic (Postgres), REST-verified.
- `backend/tests/` — 22 tests passing against the real Docker stack.
  Run them before you start and after you finish; report the result.
- Fixed persona/language (owner preference): **Donna, Hinglish
  only.** There are intentionally no persona/language switchers.
  Replies are spoken Hinglish. Keep this.

**Current UI — this is what you are DELETING/replacing:**
- `frontend/src/app/(app)/chat/page.tsx` (~880 lines) — a classic
  chatbot: left 3D-avatar panel, right conversation panel with chat
  bubbles, a big textarea ("Ask Donna anything..."), a mic icon
  button and a round Send button. Voice input currently records with
  `getUserMedia({audio:true})` + `MediaRecorder`, posts to `/stt`,
  then auto-sends. Streaming TTS chunking (sentence/clause flushing,
  ordered chunk delivery, `requestInterrupt()` barge-in) already
  exists in this file — **extract and keep that logic**, delete the
  chat-bubble/textarea presentation around it.
- `frontend/src/components/avatar/DonnaAvatar.tsx` — current avatar is
  a stationary cyan/blue/pink aurora **sphere** shader with a halo
  sprite and an Alexa-style base ring. It never moves; only the
  surface shimmers. **Replace this look entirely** with the Hex oval
  (Section 5). You may keep the shader/Three plumbing only if it can
  produce the glossy black oval face; otherwise rebuild the avatar
  as DOM/SVG + framer-motion (Section 5.6). Smoothness beats tech
  loyalty.
- `frontend/src/app/(app)/layout.tsx` — sidebar (Chat/Memory/
  Automation/Settings, New Chat, safety-mode footer) + top header
  with a Search icon that only focuses the old textarea. **Remove
  the sidebar and header-search from the main experience.** Memory /
  Automation / Settings survive only as a minimal Hex-style settings
  surface (Section 10), reachable by a tiny unobtrusive gear/logo —
  never as a competing dashboard on the main screen.
- `frontend/src/app/page.tsx` — marketing landing page ("Donna"
  headline, capability pills, Open DONNA button). Restyle it to the
  same black/Hex language (Section 10.2) or redirect straight into
  the oval experience. No separate visual language.
- `frontend/src/store/behaviorStore.ts` — state machine
  `IDLE | LISTENING | THINKING | SPEAKING | EXECUTING | WARNING |
  SLEEPING`, `isSpeaking`, `interruptRequested`, `pendingApprovals`,
  `wsConnected`. Keep this contract; ADD the new states in Section 9
  (`LOCKED`, `UNRECOGNIZED`, `ENROLLING`) instead of inventing a
  parallel store.
- `frontend/src/components/voice/DonnaVoicePlayer.tsx`,
  `avatarStore.ts` (mouthCues/timeline) — keep playing synced audio;
  its output now drives the oval's mouth/energy instead of the orb.

**What does NOT exist yet — you must build it:**
- No camera code anywhere. No `video` track, no face detection, no
  face recognition, no enrollment. (Grepping `getUserMedia` today
  finds only the audio-only call in `chat/page.tsx`.)
- No global Option-key listener, no OS-level overlay, no
  paste-at-cursor outside the browser tab.
- No wake-word. No continuous/VAD listening. No owner verification.

## 4. THE REFERENCE VIDEOS — EXACTLY WHAT TO COPY

Two screen recordings are attached. Study them frame-by-frame before
writing any code. Do not copy their marketing text or download buttons
— copy their **interaction model, the character, and the visual
language**.

### Video 1 — `Screen Recording 2026-12-15 at 6.58.07 PM.mov` (2m22s, Hex landing page + live dictation)
- Pure black background (`#000` / near-black), enormous white
  sans-serif headline "Speak. It appears." with a quiet grey subline.
  Nothing else competes for attention.
- Centre stage: the glossy black **vertical oval character** floating
  in black space. Smooth black gel/plastic body, bright white
  specular highlight sweeping the top-left edge, thick soft rim light.
  Face: two white oval eyes with black pupils, two short white
  eyebrow dashes, one small curved white smile line. That is the
  whole face. It blinks. Its eyes move. Its brows and mouth change.
- The character IS the product. In the marketing animation it gets
  angry and catches fire while notification cards explode around it —
  that is an advert exaggeration. **Copy the calm oval, its face, its
  material and its motion. Do NOT make DONNA a permanently flaming
  monster.** At most, a subtle warm rim-glow may appear in the
  `EXECUTING`/`WARNING` states (Section 5.5).
- A dark glassy notification-card world floats around the oval (mail,
  chat, GitHub, calendar cards): this shows *where* Hex is used —
  inside every app, at the cursor. DONNA's version of this world is
  its real tools/memory/automation, glimpsed only subtly (Section 6.3),
  never as a dashboard.
- At the top edge of the screen, a tiny dark **pill / Dynamic-Island
  style overlay** appears while dictating: a small rounded capsule
  with a live dot-matrix/waveform animation inside it. It appears
  instantly on key-press, animates with my voice level, and vanishes
  the instant I finish. This pill is DONNA's dictation indicator too.
- Dictation landing spots shown: an email compose field ("See the
  changelog." appears with a Send button), chat reply boxes, comment
  boxes. The text simply **appears where the cursor already was** —
  grey interim words first, then final text. No app switch, no
  textbox in Hex, no copy-paste dance by me.

### Video 2 — `Screen Recording 2026-12-15 at 6.54.54 PM.mov` (40s, Hex Settings + Chrome dictation target)
- Hex Settings: a dark, flat, native-looking list. Left rail:
  General / Output / History / Meetings / Annotate / Labs. Right side:
  grouped rows with a small icon, a label, a short grey description
  under some rows, and a value or toggle on the right edge
  (Shortcut = ⌥ keycap, Shortcut mode = "Hold or double-tap",
  Language = English, Speech model = Whisper large-v3-turbo,
  Microphone = MacBook Air Microphone, toggles ON in blue for
  "Turn off the mic when not dictating", "Words on screen",
  "Learn from corrections", etc.). Hairline row separators, generous
  row height, zero decoration. **This is the exact template for
  DONNA's Settings/Memory/Automation surface** (Section 10).
  Key behaviours to steal: hold-or-double-tap shortcut mode; mic
  opens only while dictating (privacy); mic device picker; vocabulary
  (custom words that must be spelled a certain way).
- Then: a plain Chrome new-tab / Google page. The Google search box
  is focused and empty. I hold Option, speak, and the spoken words
  land directly in that search box. This is the acceptance test in
  miniature: **DONNA dictation must work when Chrome — not DONNA — is
  the focused app** (requires the macOS companion, Section 7.3).

## 5. THE OVAL — FULL CHARACTER SPECIFICATION

Build `DonnaOval` (replacing `DonnaAvatar`'s look). It must be
indistinguishable in spirit from Hex's oval at a glance: glossy black
egg, white simple face, floating in black.

### 5.1 Body / material
- Shape: vertical oval/egg, taller than wide (roughly 1 : 1.3
  width:height), perfectly smooth, no seams, no ring at the base, no
  halo sprite, no particles, no floor shadow gimmick.
- Material: near-black glossy gel/plastic. Deep black base
  (`#050505`–`#0a0a0a`) with a bright, soft white specular highlight
  along the top-left curve (the "wet balloon" highlight in the
  videos), a gentle rim light separating the body from the pure-black
  background, and a very subtle bottom bounce light. If you use
  Three.js: `MeshPhysicalMaterial` (black, roughness ~0.15,
  clearcoat 1) on a sphere scaled `y ≈ 1.25`, with a strong soft
  key light top-left. If you use DOM/SVG/CSS: layered radial/linear
  gradients reproducing the same highlight + rim. Screenshot-compare
  against the videos; iterate until the silhouette and highlight
  match.
- Presence: the oval floats centred, slightly above screen centre,
  with an extremely subtle idle "breathing" (scale/position sine,
  ±0.5% max, slow) so it feels alive but never distracting. It must
  never rotate away, drift around, or bounce like a mascot toy.

### 5.2 Face (the only facial features allowed)
- **Eyes:** two white vertical ovals, side by side in the upper-middle
  of the body, each with a black pupil. Pupils look TOWARD something:
  toward my face position from the camera when available (Section 9),
  otherwise toward the cursor; during `THINKING` they glance up-left
  (classic thinking look, as in the videos); during `LISTENING` they
  fix straight at me.
- **Brows:** two short white rounded dashes above the eyes. They
  raise when listening, come together/angle down in `WARNING`, and
  stay neutral-relaxed in `IDLE`.
- **Mouth:** one small white curved line. It is a smile in `IDLE`,
  opens/scales with live speech energy while `SPEAKING` (drive it
  from the existing mouthCues/speechLevel pipeline — viseme-shaped
  open-close, not a random wiggle), flattens in `THINKING`, and
  becomes a small "o"/wavy line in `WARNING`.
- **Blinking:** natural, irregular blink every 2–6 seconds (eyes
  squash shut for ~120ms). Never metronomic. No blink while speaking
  mid-word if it would look broken — subtle is fine.

### 5.3 Size & layout on the main screen
- The main screen is **black, full-viewport, and contains essentially
  one thing: the oval**, roughly 300–420px tall on a laptop screen,
  centred horizontally, just above vertical centre.
- Beneath the oval, in place of chat bubbles: ONE line of live
  caption text (Section 6.2). Above the oval: nothing, or at most a
  tiny "DONNA" wordmark in the top-left like Hex's logo. No headers,
  no status-dot rows, no "Local Compute / Neural Link" debug labels
  on the main screen (move those to Settings → Status, Hex-style).
- The oval is the button: clicking/tapping it toggles talk mode.
  Hover: it very slightly leans/scales toward the cursor (spring,
  ≤2%). Press-and-hold on the oval = push-to-talk as a mouse
  fallback to the Option key.

### 5.4 Motion quality (this is where "premium" is won or lost)
- All transitions spring-based (framer-motion `spring` with sensible
  stiffness/damping, or physics-equivalent). State changes must
  cross-fade/morph the face (eyes, brows, mouth, rim glow) over
  ~250–400ms — never snap, never pop, never hard-cut.
- Eye gaze follows with damped lag (lerp), so it feels like tissue
  and attention, not a servo.
- Respect `prefers-reduced-motion`: damp idle breathing/blinking
  amplitudes accordingly.
- Target a steady 60fps: no per-frame React re-renders for animation
  (drive Three.js/`useFrame` or CSS transforms/refs outside React
  state, exactly as the current avatar already does with its
  `useFrame` loop). Test on the M-series target machine; frame-skip
  / drop resolution before ever dropping smoothness.

### 5.5 State → face mapping (extend `behaviorStore`, keep old states)
- `LOCKED` (new): eyes closed / half-lidded, mouth flat, rim light
  dimmed to grey, oval slightly desaturated and still. Caption:
  "Camera locked — looking for Sumeet…" (only shown briefly; see 9.4).
  This is the default state on load and whenever the owner is absent.
- `UNRECOGNIZED` (new): brows angled, eyes narrowed at the camera,
  mouth a flat/wavy line, rim light faint warning red only at the
  edge. DONNA says nothing out loud to a stranger (Section 9.4).
- `IDLE` (owner recognised, doing nothing): calm smile, soft blink,
  pupils gently toward my face, neutral rim.
- `LISTENING`: brows raised a touch, pupils locked on my face,
  mouth small attentive line, rim light brightens subtly; the
  dictation/working pill (Section 6.1) is visible; live interim
  caption words appear under the oval as I speak.
- `THINKING`: pupils glance up-and-to-the-side, mouth flattens,
  brows knit slightly; a very slow, quiet shimmer travels the rim.
  No spinner, no dots, no skeleton text.
- `SPEAKING`: mouth opens/closes with live TTS energy + visemes,
  pupils back on my face, brows expressive within a small range,
  rim glow breathes with speech level. Barge-in returns it to
  `LISTENING` instantly (Section 8.3).
- `EXECUTING`: pupils glance down-right (as if working), rim light
  warms slightly (soft amber, NOT a fire/explosion effect), mouth
  neutral. Tool progress is spoken, not shown as a log panel.
- `WARNING`: brows angled down-in, mouth small wavy line, brief
  soft red rim pulse, then settle. Errors are primarily SPOKEN
  ("Samajh nahi aaya, ek baar aur bolo?") in Hinglish, not red boxes.
- `SLEEPING`: eyes closed, body still, rim nearly off. Entered after
  prolonged owner absence or explicit "so jao" voice command;
  any owner-recognised speech or oval tap wakes it.

### 5.6 Implementation route (agent's choice, result is fixed)
Either (a) rebuilt Three.js oval in `AvatarScene`/`DonnaAvatar`
(scaled sphere, physical material, separate eye/brow/mouth meshes
animated in `useFrame`), or (b) DOM/SVG oval with CSS-gradient body
+ framer-motion face parts driven by refs. Pick whichever hits the
reference look and 60fps more reliably on this machine; justify the
choice in one paragraph in your final report. Do NOT ship the old
cyan aurora sphere with a face drawn on it.

## 6. MAIN SCREEN LAYOUT — "ONE OVAL, BLACK SCREEN, NOTHING ELSE"

### 6.1 The pill overlay (Hex's top-centre capsule)
- While dictating or listening: a small dark pill appears at the top
  centre of the screen (in-browser: fixed top-centre; via companion:
  floating `NSPanel`, Section 7.3), roughly 120×28px, fully rounded,
  near-black glass with a hairline border, containing a live
  waveform/dot-matrix animation driven by real mic level (WebAudio
  `AnalyserNode`). It springs in on key-down, springs out on
  key-up/end-of-utterance. It must never cover the oval.
- This pill replaces every "Recording… / Listening…" label and spinner.

### 6.2 Captions instead of chat bubbles
- Under the oval, at most ONE–TWO lines of text, centred, white/grey,
  fading like subtitles:
  - While I speak: live interim transcript (grey, updating word by
    word — exactly like the dictated text "materialising" in Video 1).
  - While DONNA speaks: its spoken words appear as clean white text
    in sync, then fade out a few seconds after speech ends.
- No scroll-back conversation column, no user/assistant bubbles, no
  timestamps, no model names, no markdown rendering on the main
  screen. (Long/code-heavy tool answers: DONNA summarises them aloud
  in 1–2 spoken sentences and, if needed, puts the full text on the
  clipboard / into the target app — see Section 7.2. The full
  transcript stays available in Settings → History, Hex-style.)
- Empty/idle screen shows only the oval. That emptiness is the design.

### 6.3 The world around the oval
- Keep the background pure black. If you add ambience, it may only be
  an extremely subtle radial lift behind the oval (so the black body
  reads against black) — no gradients-as-decoration, no glass cards,
  no floating UI windows by default. The floating-card energy from
  Video 1 belongs to the marketing page (Section 10.2), not the
  conversation screen.

## 7. INPUT MODEL — TWO MODES, ONE KEY, ZERO TYPING

### 7.1 Dictation mode (hold Option) — "Speak. It appears."
- Hold either Option key (configurable side, like Hex Settings)
  → pill appears → mic opens → I speak (Hinglish/English mix allowed,
  matching the STT language behaviour already in `voice.py`) →
  release Option (or pause > ~1.2s in double-tap mode) → transcription
  finalises (Hex local model → faster-whisper fallback, existing
  `/stt` pipeline) → **text is pasted at the current cursor in
  whatever app is focused.**
- Interim words may stream into the target like Hex's grey text if
  the companion supports it; final text must land cleanly, spelled
  per custom vocabulary (Section 10.1), with correct casing/punctuation
  cleanup (no leading capitalisation glitches in Hinglish mode).
- While dictating to another app, DONNA does NOT speak back, does NOT
  run tools, and does NOT switch focus. It is invisible except the pill.
- Esc cancels a dictation mid-hold and pastes nothing.

### 7.2 Talk mode (tap oval / double-tap Option / wake phrase) — conversation with the agent
- Tap the oval, double-tap Option, or press-and-hold the oval →
  pill + `LISTENING` → I speak → STT → send over the existing
  WebSocket (`{type:"chat", text, session_id, persona:"donna",
  language:"hinglish"}`) → streamed tokens → progressive TTS exactly
  as today (sentence/clause chunking in the current chat page logic,
  `/tts/sync` + visemes) → oval speaks, mouth syncs, captions show.
- `EXECUTING` tool work is narrated in one short spoken line
  ("Ruko, terminal mein check karta hoon…") and confirmed in one
  short spoken line. Safety approvals today are a modal with
  Approve/Deny buttons; in talk mode approvals become **voice-first**:
  DONNA speaks the action + risk, then listens for "haan, karo" /
  "nahi, mat karo" (also accept tap on Approve/Deny if the user taps
  the oval's subtle approval chip). The backend approval contract
  (`approval_required` → approve/deny over WS) must stay intact.
- Wake phrase (optional stretch, only if reliable): a local,
  always-on "Hey Donna" detector gated by the owner-lock (Section 9)
  — face must be present before the wake word even evaluates. If you
  cannot make it reliable and private on this machine, ship
  tap/double-tap activation and say so honestly. Never ship a wake
  word that fires for strangers.

### 7.3 The hard technical truth — the macOS companion (do not fake this)
A browser tab **cannot** listen for a global Option key, float over
other apps, or paste into Chrome/Mail/Figma. Hex can because it is a
native macOS app. Therefore:
- Build a tiny native macOS menu-bar companion app (new folder
  `companion/` — Swift, `NSPanel` floating pill window, `CGEventTap`
  or Carbon hotkey for either Option key with hold + double-tap
  detection, `NSPasteboard` + simulated ⌘V at cursor, Accessibility
  permission prompt flow like Hex's first-run). Release build must be
  documented (Xcode / `swift build` instructions + README in
  `companion/`).
- The companion talks to the existing backend/frontend over localhost
  only (same `DONNA_API_TOKEN` if set): audio → existing `/stt`,
  dictation text → paste; talk-mode text → the same agent WebSocket
  path, so tools/memory/safety are identical whichever surface I use.
- Layers, in order: (1) companion + Option-dictation-to-any-app AND
  in-browser oval talk mode — the full Hex behaviour; if the native
  companion genuinely cannot be completed in this run, (2) in-browser
  dictation only (hold Option while the DONNA tab is focused, Space/
  oval-hold fallback, clipboard copy of the transcript) **plus** the
  companion scaffold with the exact remaining step written down.
  Never claim global paste works from a `<textarea>` trick.
- Privacy defaults borrowed from Hex Settings: mic opens only while
  dictating/talking ("turn off the mic when not dictating" ON by
  default); camera runs only for the owner-check loop (Section 9)
  with a visible indicator whenever it is on; nothing is recorded or
  sent anywhere except the existing local STT/agent pipeline.

### 7.4 Fallbacks that must exist (invisible unless needed)
- Mic denied / camera denied (browser permission): oval shows a calm
  spoken + one-line caption instruction ("Settings mein mic/camera
  allow karo"), Settings → General has the re-request buttons.
  Never a dead screen, never a browser error string.
- Backend/Ollama offline: oval in `WARNING`, speaks one Hinglish line
  that DONNA is offline; health stays visible only in Settings → Status.
- STT returns empty: stay in `LISTENING` for one retry cycle, then
  `IDLE` with a soft spoken "sun nahi paaya".

## 8. REAL-TIME VOICE LOOP — FLUENCY REQUIREMENTS

### 8.1 Listening
- Use `getUserMedia({audio})` once into a persistent stream + VAD
  (energy-based or Silero-style; your choice, document it) for
  talk mode: utterance ends on ~700–900ms trailing silence, not on a
  button press. Interim transcript streams to captions (Web Speech
  interim results if available as a *display* aid are fine, but the
  authoritative transcript must come from the existing Whisper/Hex
  pipeline — do not silently swap STT engines).
- Echo discipline: while DONNA is speaking, its own TTS must not be
  transcribed as my speech. Gate the mic with `isSpeaking` +
  interrupt detection (short-loud-speech onset = my barge-in).

### 8.2 Speaking
- Preserve the current progressive pipeline: tokens stream → each
  complete sentence/clause immediately queued to `/tts/sync` →
  ordered playback via `DonnaVoicePlayer` → visemes drive the oval
  mouth. First audible audio should start well before the full reply
  is generated. Keep Donna/Hinglish voice resolution server-side.

### 8.3 Barge-in (hard requirement)
If I start speaking while DONNA is talking: stop TTS within ~150ms,
flush queued chunks, oval snaps (spring) `SPEAKING → LISTENING`,
caption clears, and my new utterance is processed as the next turn.
The existing `requestInterrupt()` mechanism is your foundation —
wire the VAD onset to it and test it explicitly.

### 8.4 The one hidden typing fallback
Settings → General gets a single toggle, default OFF:
"Text fallback (emergency only)". OAuth-free, unobtrusive, clearly
labelled as a fallback for noisy rooms/mic failure. When OFF, no
textarea exists in the DOM of the main screen (verify in DevTools —
client-side conditional render, not just CSS-hidden). When ON, a
minimal single-line input is allowed to appear. This toggle is the
ONLY typing surface you may keep.

## 9. CAMERA OWNER-RECOGNITION — "ONLY TALKS TO ME"

### 9.1 Principle
The camera's only job is answering one question continuously:
**is Sumeet's face the face in front of this laptop right now?**
Yes → oval wakes to `IDLE` and voice is accepted. No / nobody /
uncertain → `LOCKED`/`UNRECOGNIZED`, mic (for agent purposes) is
ignored, nothing is executed, DONNA does not speak to strangers.
Dictation-to-other-apps (7.1) is the one exception: it still requires
an enrolled, recently-recognised owner within the last N seconds
(default 60s, configurable), because the Option key alone could be
pressed by anyone. A stranger holding Option hears/see nothing pasted.

### 9.2 Enrollment (one-time, guided, local)
- First run (no owner embedding on disk): `LOCKED` oval + caption
  "Camera on karo — apna face enroll karo" → tap oval / Settings →
  General → "Enroll my face" → browser permission prompt →
  full-screen framing guide (oval outline guide, like a face-id
  enrol circle) → capture 5–10 frames at slight angles while I look
  straight / slightly left / slightly right → compute embeddings →
  average → store.
- Storage: local only — `data/owner_face.json` (gitignored; add it to
  `.gitignore`) or a Postgres row, your call, but: embeddings only,
  **never raw photos**, never uploaded anywhere, deletable from
  Settings ("Forget my face" wipes it instantly and re-locks).
- Engine: on-device in the browser preferred (MediaPipe FaceMesh /
  FaceDetector + a face-embedding model such as `@vladmandic/face-api`
  or MediaPipe face-embedding tasks — your choice, pin versions,
  models from local/public assets). Video frames never leave the
  browser for matching. If you must match server-side, frames are
  processed in memory, never written to disk, and you must document
  why. Target machine is a fanless MacBook Air — keep inference
  throttled (e.g. check every 500ms–1s, downscaled frames) so the
  camera loop costs ~0% when idle-looking.

### 9.3 Verification loop & thresholds
- States: no face → `LOCKED` (sleeping oval, grey). Face present but
  embedding distance > threshold → `UNRECOGNIZED`. Match →
  `IDLE` (owner present). Use cosine similarity with a threshold you
  calibrate during enrollment and print (in dev logs) for me to see;
  default to a strict threshold — false-accepting a stranger is the
  worst failure here, worse than occasionally re-asking the owner.
- Liveness, light-touch: require natural micro-movement/blink across
  checks (embedding drift + eyelid/blink signal from landmarks) so a
  static photo held to the camera does not unlock. Document honestly
  what level of spoof-resistance this gives (it is convenience +
  social locking, not banking-grade liveness — say so in the UI copy
  and your report).
- Re-verification: continuous while owner-present; if my face leaves
  frame > 3s → back to `LOCKED`, any in-flight listening utterance is
  discarded, pending TTS is stopped (don't finish a sentence to an
  empty chair), and no tool executes on a half-heard command.
- Multi-face rule: if 2+ faces are present and the largest/closest
  face is not mine → treat as unrecognized for agent execution
  (still allow dictation only if my face was the recognised one
  within the window in 9.1). Never execute on "someone in the group
  said karo".

### 9.4 Behaviour per state (what humans must observe)
- Stranger speaks: oval stays `UNRECOGNIZED`, eyes narrowed at
  camera, **no voice reply, no transcript-to-agent, no tool run**,
  caption (if any) only: "Sirf Sumeet ke liye locked hai." A single
  soft chime is allowed once on transition into `UNRECOGNIZED`,
  never repeated nagging.
- Owner returns: `LOCKED → IDLE` spring transition, tiny greeting
  only if I speak first or after long absence (one short spoken
  "Aa gaye? Bolo." is charming — but only after ≥5 min absence, and
  never on every head-turn). No greeting spam.
- Camera unavailable/denied: fall back to token/manual unlock in
  Settings (existing `DONNA_API_TOKEN` flow) and say so in one line.
  The lock must fail CLOSED for agent execution, open only for the
  owner's explicit manual override in Settings.
- Indicator: whenever the camera track is live, a small camera dot/
  icon sits by the pill/oval (inside the browser UI; the macOS green
  camera LED stays my hardware guarantee). Clicking it opens
  Settings → Privacy with "Pause camera check" (which forces
  `LOCKED`) and "Forget my face".

### 9.5 Mobile
Out of scope for redesign, but do not break `mobile/` builds. If the
owner-lock contract gains fields, mirror them optionally in mobile
settings later — note it as follow-up, don't half-build it now.

## 10. SURFACES AROUND THE OVAL (Hex language, minimal)

### 10.1 Settings (and Memory/Automation/History inside it)
One dark screen, Hex Video-2 layout: left rail (General / Voice /
Camera & Privacy / Memory / Automation / History / Status), right
grouped rows with icon + label + optional grey sub-description +
value/toggle on the right. Hairlines, 56–64px rows, white/grey on
black, blue toggles. Contents:
- General: Shortcut (⌥ keycap display) + Shortcut mode (Hold /
  Double-tap), Wake oval on tap (on), Text fallback toggle (OFF,
  Section 8.4), Launch companion at login (when companion exists).
- Voice: Mic device picker (enumerate `audioinput`), Speech model
  (read-only display of the active engine: Hex Whisper large-v3-turbo
  → fallback), Custom vocabulary (add/remove words: names that must
  be spelled exactly — fed to STT biasing/prompt where the engine
  supports it, else post-correction dictionary), TTS voice status.
- Camera & Privacy: Enroll/Re-enroll my face, Forget my face,
  recognition threshold + last-match score (dev-friendly honesty),
  "Camera check" pause, permission re-request buttons, and the
  plain-English privacy lines from 9.2/9.4.
- Memory / Automation / History: reuse the existing REST-backed data
  (facts, episodic messages, automation task records, safety mode
  supervised/autopilot/lockdown picker) presented as quiet lists —
  delete entry actions included. No new backend features beyond what
  enrollment needs.
- Status: backend/Ollama/WS/companion health as simple rows with
  green/red dots (this replaces the old "Local Compute / Neural Link"
  overlay on the chat screen).

Reachability from the main screen: ONE tiny affordance only — the
"DONNA" wordmark top-left (opens Settings) and/or a 28px gear icon
top-right at 40% opacity. No sidebar, no header bar.

### 10.2 Landing/marketing page (Video 1 homage, functional)
If `/` remains a landing page, restyle it as: black screen, the oval
(real, animated, blinking, following the cursor) centred, one huge
white line in Hex's spirit adapted to DONNA (e.g. "Bolo. DONNA samjhega."
or keep a two-beat headline), one quiet grey subline, one white pill
button "DONNA kholo" → `/chat` (the oval screen). Floating dark glass
cards around the oval are allowed HERE (marketing only) and should
be real DONNA capabilities (memory saved, terminal run, search done,
mail drafted) — reuse the Video-1 card choreography (cards drift in
around the oval) with framer-motion, tasteful, no fire-monster
explosion as DONNA's default personality. This page must not be a
dead end: the oval on it should already be the same component.

## 11. FILES — EXPECTED CHANGES (adapt names sensibly, keep coverage)

- DELETE/REPLACE presentation in:
  `frontend/src/app/(app)/chat/page.tsx` (extract voice/STT/TTS/WS
  logic into hooks — e.g. `src/hooks/useDonnaVoice.ts`,
  `useDonnaSocket.ts` — keep behaviour identical, change the JSX to
  oval+pill+captions only),
  `frontend/src/app/(app)/layout.tsx` (remove sidebar/header/text-focus
  plumbing; keep `DonnaVoicePlayer` mount + safety-mode application),
  `frontend/src/components/avatar/DonnaAvatar.tsx` + `AvatarScene.tsx`
  (new oval), `frontend/src/app/page.tsx` (restyle per 10.2),
  `frontend/src/app/globals.css` (remove chat-bubble/textarea styles
  from the main flow; keep the black design tokens).
- ADD:
  `frontend/src/components/oval/DonnaOval.tsx` (or rebuild in place),
  `.../oval/DictationPill.tsx`, `.../oval/CaptionLine.tsx`,
  `.../oval/ApprovalChip.tsx` (voice-first approval),
  `frontend/src/lib/faceLock.ts` (camera stream, detection loop,
  enrollment, matching, lock state machine) + a tiny React hook
  `useOwnerLock.ts` writing into `behaviorStore` (`LOCKED` etc.),
  model assets under `frontend/public/models/` (pinned, local),
  enrollment storage endpoint/file (Section 9.2; update `.gitignore`),
  Settings rework under `frontend/src/app/(app)/settings/page.tsx`
  (+ Memory/Automation/History folded in or linked as list pages in
  the same visual language).
- ADD `companion/` (Section 7.3): Swift macOS menu-bar app +
  README with build/run/permission steps. If incomplete, README must
  state precisely what remains — no silent stubbing.
- TOUCH MINIMALLY backend: owner-face storage route if server-side
  storage is chosen; vocabulary handling in STT path if supported.
  Everything else in `backend/` stays as-is. New env vars (if any)
  go in `.env.example` and README.
- Update `README.md`: verified status table gains rows for oval UI,
  global dictation, camera owner-lock (with honest limitations:
  liveness level, companion permission needs, browser-only fallback).

## 12. ACCEPTANCE TESTS — ALL MUST PASS, DEMONSTRATED, NOT ASSERTED

Run the app (`start_all.py` path or the documented dev flow), put
each result in your final report with how you verified it:

1. **No-typing screen:** main screen screenshot shows only the oval
   (+pill when active, +one caption line). DevTools confirms no
   textarea in the main-screen DOM (fallback toggle OFF).
2. **Oval fidelity:** side-by-side screenshot vs Video-1 frames —
   glossy black vertical oval, white highlight, eyes/brows/mouth —
   reviewed by eye. Blink, gaze-follow (cursor AND camera face),
   and all 9 states in 5.5 demonstrated (screen-record or describe
   timestamps).
3. **Dictation into another app:** with Chrome focused on a Google
   search box (Video-2 scenario), hold Option, speak Hinglish,
   release → exact text appears in the search box; repeat into a
   Mail/chat compose box. DONNA itself says nothing during dictation.
   (Browser-only fallback level must be reported honestly if the
   companion is not finished — see 7.3.)
4. **Talk mode end-to-end:** tap oval → speak a real task (e.g.
   "DONNA, ek chhoti si file bana ke dikhao / search karo X") →
   DONNA thinks (face state), executes via the real tool registry,
   replies aloud in Donna Hinglish with synced mouth + captions.
   Barge-in mid-reply: speak over it → it stops within ~150ms and
   listens.
5. **Owner-lock positive:** enrolled owner in frame → `IDLE`, talk
   mode works as in (4). Owner leaves frame mid-listen → utterance
   discarded, nothing executes, oval → `LOCKED`.
6. **Owner-lock negative (the point of the feature):** a different
   person (or a photo + a real second person) speaks commands →
   `UNRECOGNIZED`, no spoken reply, no execution, no clipboard paste
   from a lingering dictation window. Report your measured match
   scores for owner vs stranger during testing.
7. **Approvals by voice:** trigger a supervised-mode dangerous tool
   → DONNA speaks action+risk → "haan karo" executes the stored tool;
   repeat with "nahi" → nothing runs. Backend approval contract
   unchanged (tests still green).
8. **Degraded paths:** camera denied, mic denied, backend stopped —
   each shows the calm one-line guidance from 7.4, never a stack
   trace or dead black screen.
9. **No regressions:** `backend/tests/` (22 tests) pass; frontend
   `next build` + TypeScript clean; mobile still exports/bundles if
   touched. Report exact outputs.
10. **Performance/feel:** 60fps oval animation on the target Mac
    (DevTools performance or FPS meter screenshot), state transitions
    spring-smooth in a screen recording, no layout shift when the
    pill/captions appear.

Policy on honesty: any item you cannot complete (most likely: fully
finished companion or wake-word) must be reported as partial with the
exact remaining step. A working browser-level version of (3) honestly
labelled beats a faked "global paste" claim every time.

## 13. EXECUTION ORDER — DO NOT STOP UNTIL DONE

Phase 0 — Baseline: run backend tests + `next build`; start the app;
screenshot the current chat UI (your "before"). Read Section 3 files
and both videos. Write down (in your report) which STT/TTS/WS pieces
you are extracting unchanged.

Phase 1 — Oval character (5.x) on a black screen at `/chat`: body,
face, blink/gaze/mouth hooks wired to `behaviorStore` + cursor,
all states except lock. Screenshot vs reference; iterate the material
until it matches. Delete sidebar/bubbles/textarea from this screen
in the same phase (logic moved to hooks, behaviour preserved).

Phase 2 — Voice loop fluency (8.x): persistent mic + VAD, interim
captions, tap/hold-oval talk mode, barge-in, voice-first approvals,
pill with live waveform. Test (4) and (7) of Section 12.

Phase 3 — Owner-lock (9.x): enrollment flow, matching loop, `LOCKED`
/ `UNRECOGNIZED` states + behaviour, privacy indicators, Settings →
Camera & Privacy. Test (5), (6), (8-camera part).

Phase 4 — Global dictation (7.1/7.3): macOS companion (menu-bar app,
Option hold/double-tap, floating pill `NSPanel`, paste-at-cursor,
vocabulary), wired to existing `/stt` + agent WS. Test (3). If time
forces a cut, ship the honest browser fallback + companion scaffold
per 7.3 — but try hard to finish the companion; it is core to "like Hex".

Phase 5 — Surrounding surfaces (10.x): Hex-style Settings/Memory/
Automation/History/Status, landing page homage, README status-table
update, final acceptance pass (Section 12 all items), final report.

Final report must contain: before/after screenshots, acceptance-test
evidence (Section 12, item by item), files changed/added/deleted,
the one-paragraph avatar-tech justification (5.6), measured face-match
scores, fps evidence, test/build outputs, and an honest limitations
list. Do not declare victory on any item you did not demonstrate.

## 14. VOICE & PERSONA REMINDERS (do not regress these)

- DONNA is **Donna** (female), **Hinglish only**, fixed — no pickers.
- Spoken replies are short, natural Hinglish acknowledgements +
  answers; the digitised confidence comes from doing the task, not
  from long monologues. Captions show the same words DONNA speaks.
- Error/clarification lines are spoken Hinglish, warm and brief
  ("Ek baar aur bolo?", "Ye wala main bina tumhari permission ke
  nahi karunga — bolo, karoon?") — never English system strings.
- Name in UI: Donna / DONNA. The oval is DONNA. No new mascot name,
  no "Hex" branding anywhere in the shipped UI (Hex is the reference,
  not the brand).

---

End of prompt. Attach both videos again when you send this, run it in
the Donna repo, and do not stop until Section 12 passes.
