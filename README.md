# Donna OS — Synthetic Executive & Responsive Assistant
### Version 3.2.0 — Local-First Agent Edition

> **Verified status (Dec 2026):** `backend/tests/` (67 tests) passes against
> the real Docker stack (Postgres/Redis/Qdrant). The frontend production
> build (`next build`), TypeScript checks, and an end-to-end WebSocket
> approval test (chat → approval dialog → approved terminal execution)
> were also verified. See "Known Limitations".
>
> **Personality:** DONNA's canonical executive personality (Sumeet-first
> relationship, Romanized Hinglish, identity-driven tum/aap policy,
> honesty guardrails) lives in `backend/core/personality.py` and is
> applied identically across Ollama/Gemini/Anthropic, streaming and
> non-streaming. See `docs/PERSONALITY.md`.
>
> **Cognitive layer:** hybrid turn detection, deterministic fast paths
> (greeting WS path 1071ms → 4.1ms measured), async multi-layer memory
> extraction/retrieval, pronunciation learning, behavioural patterns,
> feedback-driven preferences, expiring emotional context, and
> percentile latency diagnostics at `/health/perf`.
> See `docs/COGNITIVE.md`. Benchmark: `scripts/benchmark_conversation.py`.

---

## 1. Executive Summary
Donna (Synthetic Executive & Responsive Assistant) is a sovereign, local-first AI operating system and embodied companion. Unlike traditional chatbots, Donna is designed to exist as a persistent layer on top of the host operating system, capable of seeing the screen, executing terminal commands, automating desktop/browser workflows, and interacting through a high-fidelity 3D avatar with synchronized voice and emotional presence.

**Key Architecture**:
- **Backend**: FastAPI (Python 3.12)
- **Frontend**: Next.js 14 (App Router) with Three.js (React Three Fiber)
- **Mobile**: Expo React Native (NativeWind)
- **Primary AI**: Google Gemini (`GEMINI_API_KEY`, default `gemini-2.5-flash`) when configured — chat, intent, tool-calling, vision, skills, embeddings — with local Ollama as automatic fallback. STT: Hex local models → faster-whisper. TTS: Edge Neural (female) → macOS Lekha → Kokoro-ONNX
- **Database**: PostgreSQL (State), Qdrant (Memory), Redis (Cache)

---

## 2. Full Project Structure

```text
Donna/
├── backend/                       # CORE LOGIC & AI PIPELINES
│   ├── main.py                    # API Entry point, WebSocket manager
│   ├── agents/                    # AGENT INTELLIGENCE
│   │   ├── donna_agent.py          # Main Agent Loop (Intent -> Execute)
│   │   ├── planner.py             # Task breakdown & sequencing
│   │   ├── executor.py            # Tool execution & verification
│   │   └── tools/                 # AGENT TOOLSET
│   │       ├── browser_tools.py   # Web automation (Playwright)
│   │       ├── code_tools.py      # Python execution
│   │       ├── memory_tools.py    # Semantic memory access
│   │       └── web_search.py      # Tavily/DuckDuckGo integration
│   ├── api/                       # REST ENDPOINTS
│   │   ├── routes/                # Endpoint definitions
│   │   └── middleware.py          # CORS & Security headers
│   ├── automation/                # SYSTEM CONTROL
│   │   ├── desktop.py             # PyAutoGUI controls
│   │   ├── browser.py             # Playwright browser instance
│   │   ├── terminal.py            # Zsh/Cmd execution & safety
│   │   └── macro.py               # Skill compiler (Vision -> Python)
│   ├── core/                      # INFRASTRUCTURE
│   │   ├── config.py              # Environment variables & Settings
│   │   ├── safety.py              # Risk assessment & Permissions
│   │   ├── postgres.py            # Message persistence
│   │   ├── ollama_client.py       # Local LLM interface
│   │   └── redis_client.py        # Volatile state management
│   ├── memory/                    # LONG-TERM KNOWLEDGE
│   │   ├── semantic.py            # Qdrant Vector store
│   │   ├── episodic.py            # Conversation history
│   │   └── consolidation.py       # Fact extraction background task
│   ├── perception/                # SENSORY INPUT
│   │   ├── vision.py              # Screenshot analysis (MiniCPM-V)
│   │   ├── ocr.py                 # Tesseract/Vision text extraction
│   │   ├── voice.py               # Whisper STT & Kokoro TTS
│   │   └── lipsync.py             # Rhubarb & RMS animation sync
│   └── skills/                    # GENERATED MACROS (.py files)
├── frontend/                      # USER INTERFACE (WEB)
│   ├── src/app/                   # Next.js Pages
│   │   ├── (app)/chat/            # Main 3D Chat Interface
│   │   ├── (app)/automation/      # Automation Hub (task records)
│   │   ├── (app)/memory/          # Memory Explorer (facts/episodic)
│   │   ├── (app)/settings/        # Safety mode + backend status
│   │   └── (auth)/login/          # Access page (optional API token)
│   ├── src/components/            # REACT COMPONENTS
│   │   ├── avatar/                # 3D Orb Avatar (React Three Fiber)
│   │   └── voice/                 # Audio & Sync logic
│   ├── src/lib/api.ts             # REST client + optional token auth
│   └── src/store/                 # Zustand behavior/avatar stores
├── mobile/                        # REMOTE CONTROL (MOBILE)
│   ├── src/hooks/                 # useDonnaSocket logic
│   ├── .env.example               # EXPO_PUBLIC_API_URL (LAN) for devices
│   └── App.tsx                    # Mobile UI entry
├── docker-compose.yml             # Postgres + Redis + Qdrant (repo root)
├── migrations/                    # CANONICAL SQL migrations (001_core, 002_memory_layers)
└── infrastructure/                # SCHEMAS & SCRIPTS
    ├── supabase/migrations/       # pointer README only (moved to /migrations)
    └── qdrant/collections.py      # Qdrant init (768-dim, matches runtime)
```

---

## 3. Comprehensive File & Function Registry

### A. Backend Core & API
#### `backend/main.py`
- **Role**: Application entry point and WebSocket orchestrator.
- **Key Functions**:
    - `lifespan(app)`: Handles startup/shutdown of DBs and service health checks.
    - `websocket_endpoint(ws, user_id)`: Manages real-time bidirectional chat, thinking indicators, and token streaming.
    - `ConnectionManager`: Tracks active WebSocket connections.

#### `backend/core/safety.py`
- **Role**: The "Conscience" of Donna Prevents destructive actions.
- **Key Functions**:
    - `SafetyManager.assess_risk(action)`: Maps actions to LOW, MEDIUM, HIGH, or CRITICAL risk.
    - `requires_approval(action)`: Checks if the current `ExecutionMode` requires a user prompt.
    - `request_approval(action, detail)`: Creates a pending request for the UI.

#### `backend/core/ollama_client.py`
- **Role**: Interface for local model inference.
- **Key Functions**:
    - `chat(model, messages)`: Standard non-streaming LLM interaction.
    - `chat_stream(model, messages)`: Token-by-token streaming for the UI.
    - `embed(model, text)`: Generates vectors for semantic memory.

#### `backend/core/postgres.py` & `redis_client.py`
- **Role**: Persistent and volatile storage.
- **Key Functions**:
    - `get_db()`: Async connection pool for PostgreSQL.
    - `get_redis()`: Cache access with in-memory fallback.

---

### B. Agent Intelligence & Tools
#### `backend/agents/donna_agent.py`
- **Role**: High-level brain that coordinates reasoning and tool usage.
- **Key Functions**:
    - `classify_intent(message)`: Uses `gemma:2b` to determine if the user wants to chat, automate, or search.
    - `retrieve_context(state)`: Pulls semantic facts and recent episodic memory.
    - `run_agent(...)`: Orchestrates the full pipeline.

#### `backend/automation/macro.py`
- **Role**: Compiles natural language into functional code.
- **Key Functions**:
    - `SkillCompiler.compile_skill(request, vision_context)`: Uses `deepseek-coder` to write PyAutoGUI/Playwright scripts based on screen content.
    - `execute_skill(skill_name)`: Dynamically imports and runs the generated Python script.

#### `backend/automation/terminal.py`
- **Role**: Native shell execution.
- **Key Functions**:
    - `execute_command(command)`: Runs shell commands with safety filters.
    - `system_control(action)`: High-level OS controls (Volume, Sleep, App Launch).

---

### C. Perception & Sensory Layer
#### `backend/perception/voice.py`
- **Role**: Audio processing.
- **Key Functions**:
    - `transcribe_audio(file)`: Local transcription using `faster-whisper`.
    - `generate_speech(text)`: High-fidelity TTS using `kokoro-onnx`.

#### `backend/perception/lipsync.py`
- **Role**: Synchronizes audio with 3D animation.
- **Key Functions**:
    - `generate_visemes(audio)`: Runs Rhubarb binary to create a timestamped mouth-shape map.
    - `generate_fallback_visemes(audio)`: RMS energy-based fallback if Rhubarb is unavailable.

#### `backend/perception/vision.py`
- **Role**: Donna's "Eyes".
- **Key Functions**:
    - `analyze_screenshot(question)`: Uses `minicpm-v` to describe the user's screen or find UI elements.

---

### D. Frontend 3D & Presence
#### `frontend/src/components/avatar/DonnaModel.tsx`
- **Role**: The embodied presence.
- **Logic Subsystems**:
    - **Procedural Breathing**: Sine-wave based chest/shoulder scaling.
    - **Gaze Tracking**: lerp-based rotation of `Head` and `Neck` bones to follow the mouse/cursor.
    - **Blinking**: Randomized interval updates for `EyeOpen` blendshapes.
    - **Lip Sync Animation**: Real-time mouth bone scaling based on `currentViseme` from the store.
    - **State Sways**: Specific idle loops for `THINKING` (looking away) vs `LISTENING` (leaning in).

#### `frontend/src/components/voice/DonnaVoicePlayer.tsx`
- **Role**: Audio/Visual sync manager.
- **Key Functions**:
    - `playSyncAudio(payload)`: Decodes base64 audio and initializes the viseme timeline.
    - `syncLoop`: `requestAnimationFrame` that updates the `behaviorStore` viseme based on audio `currentTime`.

---

## 4. Verified Capabilities (tested Dec 2026)

| Feature | Status | Evidence |
| :--- | :--- | :--- |
| **Chat (streaming WS + HTTP)** | ✅ WORKING | `backend/main.py` WS `/ws/{user_id}`, `frontend/.../chat/page.tsx` |
| **Agent loop (decide → tool → observe → verify)** | ✅ WORKING | `backend/agents/donna_agent.py` `run_agent_loop`, WS `executing` event, `tools_used` metadata |
| **Tool registry (17 tools, envelopes, timeouts)** | ✅ WORKING | `backend/agents/tool_registry.py`, `backend/tests/test_sera.py` (22 tests) |
| **Web search** | ✅ WORKING | Tavily → DuckDuckGo fallback |
| **Semantic memory (Ollama embed → Qdrant)** | ✅ WORKING | `backend/memory/embeddings.py` + `semantic.py`; REST create→search→delete verified live |
| **Episodic memory (Postgres)** | ✅ WORKING | `persist_conversation`; sessions/messages REST + chat restore on reload |
| **Working memory (Redis)** | ⚠️ CODE ONLY | `backend/memory/working.py` exists but is not wired into the agent loop |
| **Safety gating + approval modal** | ✅ WORKING | Dedicated WS `approval_required` event (full UUID) → approve consumes it and **executes the stored tool**, verified end-to-end with a terminal command |
| **Macro safety (allowlist + gate)** | ✅ WORKING | `backend/automation/macro.py`, `test_skill_safety_blocks_dangerous` |
| **Terminal / files / browser / desktop tools** | ✅ WORKING | `backend/automation/*`, tool tests; terminal allowlist blocks shell chaining + secret paths |
| **Vision (screenshot → MiniCPM-V)** | ✅ WIRED | `images=` passthrough; `setup.sh` now pulls `minicpm-v` |
| **Voice STT/TTS** | ✅ WORKING | STT: Hex local models (`hex transcribe`, whisper-large-v3-turbo) → faster-whisper fallback. TTS: Edge Neural female → macOS Lekha → Kokoro fallback chain |
| **Oval character UI (Hex-style)** | ✅ WORKING | `frontend/src/components/oval/DonnaOval.tsx` — glossy black vertical oval, gaze/blink/viseme mouth, 9 face states; main screen has no chat bubbles/textarea (60fps measured in headless Chromium) |
| **Camera identity lock** | ✅ WORKING (enrollment needs your real face) | Multi-user identity registry (`backend/identity/store.py`, `data/identities.json`, migrated from legacy `data/owner_face.json` which is preserved) + on-device face-api (`frontend/src/lib/faceLock.ts` + `useOwnerLock`) — embeddings only, frames never leave the browser. Transactional multi-sample enrollment with verify-after-save; recognition failure never demands re-enrollment (see `docs/IDENTITY.md`). Legacy `/api/v1/owner-face` endpoints preserved for the companion. Light presence-based liveness only — not bank-grade PAD |
| **Voiceprint (speaker check)** | ✅ WORKING (enroll once in Settings → Voice / Identity & Access) | `backend/perception/voiceprint.py` — local mel-MFCC+pitch template in the identity registry (embeddings only), `/api/v1/voiceprint` + `/api/v1/identities/{id}/voice` (transactional multi-sample). Calibrated same-voice ~0.99 vs other voices ≤0.87 at threshold 0.88. Speaker gate is scoped to the face-recognized user: another person's voice is rejected even under the owner's face (voice alone never unlocks an unknown face) |
| **Multi-user identities** | ✅ WORKING | Settings → Identity & Access: add trusted/guest users (owner-gated), per-user face+voice enrollment, disable/revoke/delete, presence-lock grace, guest policy (off by default). Chat/memory scoped by recognized `user_id` end-to-end (WS identity validated against the registry; Postgres sessions/messages + Qdrant filter by user) |
| **Global ⌥ dictation (macOS companion)** | ✅ BUILDS as .app (needs Accessibility grant) | `companion/build-app.sh` → signed `DonnaCompanion.app`: default ⌥ press→speak→release sends command straight to DONNA (cached owner check = instant), menu toggle switches to dictate-paste-at-cursor mode. Browser ⌥ (tab focused) is also push-to-talk to DONNA, mic pre-warmed after face recognition |
| **Custom vocabulary** | ✅ WORKING | `backend/perception/voice.py` post-correction + `/api/v1/perception/vocabulary`, Settings → Voice |
| **3D avatar (procedural orb)** | ♻️ REPLACED | Old cyan aurora sphere removed; see oval row above (Three.js deps uninstalled) |
| **Viseme lip-sync** | ✅ WORKING | `tts/sync` mouthCues → `avatarStore` → orb energy/glow |
| **Emotion + gesture events** | ✅ WORKING | `emotion_update`/`gesture_hint` → avatar tints |
| **Memory lifecycle (save/update/delete)** | ✅ WORKING | `test_memory_lifecycle_postgres` + Memory Explorer UI wired to REST |
| **Auth** | ⚠️ DEV MODE | No accounts (single local user). Optional `DONNA_API_TOKEN` requires Bearer/`?token=` on REST/WS; unset = loopback dev mode |
| **Mobile app** | ⚠️ SIMULATOR OK | Bundles/exports cleanly (expo-av + babel-preset-expo fixed); physical device needs `EXPO_PUBLIC_API_URL` LAN address (see `mobile/.env.example`) |
| **Automation Hub UI** | ⚠️ RECORDS ONLY | Task CRUD wired to Postgres; no background scheduler executes tasks yet |

## 5. Known Limitations

- **No GLB avatar model**: the avatar is now a DOM/CSS glossy oval character
  (Hex-style), not a 3D mesh. Face recognition runs on-device (face-api,
  CPU backend, local weights); liveness is blink/movement-grade convenience
  locking, not banking-grade. Enrollment + stranger rejection must be
  confirmed with real faces on the target machine (cannot be exercised
  headless). The macOS companion needs a one-time Accessibility grant for
  global ⌥ + paste; the browser-only dictation fallback works without it.
  Wake-word ("Hey Donna") is not implemented — tap oval / double-tap ⌥ instead.
- **Approvals are single-use**: approving in the dialog executes the stored
  tool call once and returns the result in chat. Denying discards it.
- **No accounts**: default mode has no authentication (single local user,
  loopback bind). Set `DONNA_API_TOKEN` before exposing the backend on a LAN.
- **HF embedding fallback is heavy**: primary path is Ollama `nomic-embed-text`
  (768-dim). The sentence-transformers fallback downloads ~420MB on first use.
- **Ollama must be running**: `ollama serve` + `ollama pull qwen2.5:7b gemma:2b
  deepseek-coder:6.7b phi3:mini nomic-embed-text minicpm-v`.
- **Docker must be running**: Postgres + Redis + Qdrant via `docker compose up -d`.
- **Mobile app**: bundles and exports (iOS verified via `expo export`), but
  a physical phone still needs `EXPO_PUBLIC_API_URL` set to the Mac's LAN IP
  and the backend bound beyond loopback (with `DONNA_API_TOKEN`).
- **Automation scheduler**: tasks are stored/approved/cancelled, but no
  background engine executes them on a schedule yet.
- **Wake-word / OS overlay / proactivity**: future work, not implemented.

---

## 6. Technical Stack & Hardware Requirements

**Target Machine**: MacBook Air M5 (16GB Unified Memory / 1TB SSD)
- **GPU**: Utilizes Apple Silicon Metal for Three.js and MLX/MPS for Ollama.
- **Thermal Strategy**: Frame-skipping and adaptive resolution for the 3D scene; quantized GGUF/ONNX models for AI.

**Environment Variables (.env)**:
- `OLLAMA_BASE_URL`: http://localhost:11434
- `POSTGRES_URL`: Local storage path.
- `REDIS_URL`: Cache path.
- `EXECUTION_MODE`: `supervised` (Default for safety).

---

## 7. Roadmap & Future Evolution

### Phase 6: Multi-Monitor & OS Overlay
- Implementation of a transparent OS-level overlay for the avatar.
- Support for multi-monitor gaze tracking.

### Phase 7: Real-Time Wake-Word
- Always-listening wake-word ("Hey Donna") using local Porcupine or Snowboy.

### Phase 8: Autonomous Proactivity
- Background "Observation" mode where Donna suggests automations based on detected user patterns.

---

<p align="center">
  <em>Donna — A persistent intelligent companion and autonomous operating layer.</em>
</p>
