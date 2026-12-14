# S.E.R.A. OS — Synthetic Executive & Responsive Assistant
### Version 3.2.0 — Local-First Agent Edition

> **Verified status (Sept 2026):** every feature below was tested against the
> running system. `backend/tests/` (16 tests) passes. See "Known Limitations".

---

## 1. Executive Summary
S.E.R.A. (Synthetic Executive & Responsive Assistant) is a sovereign, local-first AI operating system and embodied companion. Unlike traditional chatbots, S.E.R.A. is designed to exist as a persistent layer on top of the host operating system, capable of seeing the screen, executing terminal commands, automating desktop/browser workflows, and interacting through a high-fidelity 3D avatar with synchronized voice and emotional presence.

**Key Architecture**:
- **Backend**: FastAPI (Python 3.12)
- **Frontend**: Next.js 14 (App Router) with Three.js (React Three Fiber)
- **Mobile**: Expo React Native (NativeWind)
- **Primary AI**: Ollama (Local LLM), Faster-Whisper (Local STT), Kokoro-ONNX (Local TTS)
- **Database**: PostgreSQL (State), Qdrant (Memory), Redis (Cache)

---

## 2. Full Project Structure

```text
S.E.R.A/
├── backend/                       # CORE LOGIC & AI PIPELINES
│   ├── main.py                    # API Entry point, WebSocket manager
│   ├── agents/                    # AGENT INTELLIGENCE
│   │   ├── sera_agent.py          # Main Agent Loop (Intent -> Execute)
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
│   │   ├── chat/                  # Main 3D Chat Interface
│   │   ├── automation/            # Workflow Dashboard
│   │   └── memory/                # Knowledge Explorer
│   ├── src/components/            # REACT COMPONENTS
│   │   ├── avatar/                # 3D Avatar (React Three Fiber)
│   │   └── voice/                 # Audio & Sync logic
│   └── public/models/             # 3D Assets (GLB/GLTF)
├── mobile/                        # REMOTE CONTROL (MOBILE)
│   ├── src/hooks/                 # useSeraSocket logic
│   └── App.tsx                    # Mobile UI entry
└── infrastructure/                # DEPLOYMENT & CONTAINERS
    ├── docker-compose.yml         # Dev Environment
    └── qdrant/                    # Vector DB Schema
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
- **Role**: The "Conscience" of S.E.R.A. Prevents destructive actions.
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
#### `backend/agents/sera_agent.py`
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
- **Role**: S.E.R.A.'s "Eyes".
- **Key Functions**:
    - `analyze_screenshot(question)`: Uses `minicpm-v` to describe the user's screen or find UI elements.

---

### D. Frontend 3D & Presence
#### `frontend/src/components/avatar/SeraModel.tsx`
- **Role**: The embodied presence.
- **Logic Subsystems**:
    - **Procedural Breathing**: Sine-wave based chest/shoulder scaling.
    - **Gaze Tracking**: lerp-based rotation of `Head` and `Neck` bones to follow the mouse/cursor.
    - **Blinking**: Randomized interval updates for `EyeOpen` blendshapes.
    - **Lip Sync Animation**: Real-time mouth bone scaling based on `currentViseme` from the store.
    - **State Sways**: Specific idle loops for `THINKING` (looking away) vs `LISTENING` (leaning in).

#### `frontend/src/components/voice/SeraVoicePlayer.tsx`
- **Role**: Audio/Visual sync manager.
- **Key Functions**:
    - `playSyncAudio(payload)`: Decodes base64 audio and initializes the viseme timeline.
    - `syncLoop`: `requestAnimationFrame` that updates the `behaviorStore` viseme based on audio `currentTime`.

---

## 4. Verified Capabilities (tested Sept 2026)

| Feature | Status | Evidence |
| :--- | :--- | :--- |
| **Chat (streaming WS + HTTP)** | ✅ WORKING | `backend/main.py` WS `/ws/{user_id}`, `frontend/.../chat/page.tsx`, Playwright E2E |
| **Agent loop (decide → tool → observe → verify)** | ✅ WORKING | `backend/agents/sera_agent.py` `run_agent_loop`, WS `executing` event, `tools_used` metadata |
| **Tool registry (16 tools, envelopes, timeouts)** | ✅ WORKING | `backend/agents/tool_registry.py`, `backend/tests/test_sera.py` |
| **Web search** | ✅ WORKING | Tavily → DuckDuckGo fallback, verified "capital of Japan" via WS |
| **Semantic memory (Ollama embed → Qdrant)** | ✅ WORKING | `backend/memory/embeddings.py` + `semantic.py`, recall verified |
| **Episodic memory (Postgres)** | ✅ WORKING | `persist_conversation`, save/retrieve verified |
| **Working memory (Redis)** | ✅ WORKING | `backend/memory/working.py`, health check connected |
| **Safety gating + approval modal** | ✅ WORKING | `backend/core/safety.py`, chat approval modal, WS approve/deny |
| **Macro safety (allowlist + gate)** | ✅ WORKING | `backend/automation/macro.py`, `test_skill_safety_blocks_dangerous` |
| **Terminal / files / browser / desktop tools** | ✅ WORKING | `backend/automation/*`, tool tests |
| **Vision (screenshot → MiniCPM-V)** | ✅ WIRED | `images=` passthrough fixed; needs `minicpm-v` pulled (present) |
| **Voice STT/TTS** | ✅ WORKING | Whisper + Kokoro → macOS `say` → silence fallback chain |
| **3D avatar (procedural orb)** | ✅ WORKING | `frontend/src/components/avatar/*`, breathing/blink/gaze/rings/particles |
| **Viseme lip-sync** | ✅ WORKING | `tts/sync` mouthCues → `avatarStore` timeline → mouth ring |
| **Emotion + gesture events** | ✅ WORKING | `emotion_update`/`gesture_hint` → avatar poses |
| **Memory lifecycle (save/update/delete)** | ✅ WORKING | `test_memory_lifecycle_postgres` |
| **Mobile app** | ⚠️ UNVERIFIED | Exists; `expo-av` dep + LAN URL fixes not applied |

## 5. Known Limitations

- **No GLB avatar model**: the 3D avatar is a high-quality procedural construct
  (core + shell + rings + eyes + viseme mouth + particles), not a humanoid mesh.
  Drop a `.glb` into `frontend/public/models/` to extend it.
- **Approval resume is manual**: after approving a gated tool in the modal,
  re-send or say "continue" — the loop does not auto-resume mid-turn.
- **HF embedding fallback is heavy**: primary path is Ollama `nomic-embed-text`
  (768-dim). The sentence-transformers fallback downloads ~420MB on first use.
- **Ollama must be running**: `ollama serve` + `ollama pull qwen2.5:7b gemma:2b
  deepseek-coder:6.7b phi3:mini nomic-embed-text minicpm-v`.
- **Docker must be running**: Postgres + Redis + Qdrant via `docker compose up -d`.
- **Mobile app unverified**: not built/tested in this pass.
- **Wake-word / OS overlay / proactivity**: future work, not implemented.

---

## 5. Technical Stack & Hardware Requirements

**Target Machine**: MacBook Air M5 (16GB Unified Memory / 1TB SSD)
- **GPU**: Utilizes Apple Silicon Metal for Three.js and MLX/MPS for Ollama.
- **Thermal Strategy**: Frame-skipping and adaptive resolution for the 3D scene; quantized GGUF/ONNX models for AI.

**Environment Variables (.env)**:
- `OLLAMA_BASE_URL`: http://localhost:11434
- `POSTGRES_URL`: Local storage path.
- `REDIS_URL`: Cache path.
- `EXECUTION_MODE`: `supervised` (Default for safety).

---

## 6. Roadmap & Future Evolution

### Phase 6: Multi-Monitor & OS Overlay
- Implementation of a transparent OS-level overlay for the avatar.
- Support for multi-monitor gaze tracking.

### Phase 7: Real-Time Wake-Word
- Always-listening wake-word ("Hey Sera") using local Porcupine or Snowboy.

### Phase 8: Autonomous Proactivity
- Background "Observation" mode where S.E.R.A. suggests automations based on detected user patterns.

---

<p align="center">
  <em>S.E.R.A. — A persistent intelligent companion and autonomous operating layer.</em>
</p>
