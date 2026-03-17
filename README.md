# S.E.R.A — Synthetic Executive & Responsive Assistant

> **Sovereign. Zero-Cost. Holographic.**  
> A fully local, privacy-first AI assistant with a 3D glassmorphic holographic UI, real-time health monitoring, multilingual Hinglish support, multiple iconic voice profiles, and autonomous task execution.

---

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────────┐
│  FRONTEND  (Next.js 14 + React Three Fiber + Tailwind)          │
│  ┌──────────────────────┐  ┌──────────────────────────────────┐ │
│  │  3D VRM Avatar Scene │  │  Holographic HUD (Glassmorphism) │ │
│  │  Lip-Sync (WebAudio) │  │  Health / Emotion panels         │ │
│  │  Post-FX (Bloom/CA)  │  │  Chat + Voice Interface          │ │
│  └──────────────────────┘  └──────────────────────────────────┘ │
└────────────────────────┬────────────────────────────────────────┘
                  WebSocket / REST
┌────────────────────────▼────────────────────────────────────────┐
│  BACKEND  (FastAPI + Python 3.11)                               │
│  ┌────────────┐  ┌──────────────┐  ┌─────────────────────────┐  │
│  │ Agent Core │  │ Audio Engine │  │   Health Monitor        │  │
│  │ (Ollama +  │  │ Whisper STT  │  │ OpenCV + MediaPipe      │  │
│  │  Tools)    │  │ Kokoro TTS   │  │ DeepFace emotion        │  │
│  └────────────┘  └──────────────┘  │ rPPG heart rate         │  │
│  ┌────────────┐  ┌──────────────┐  └─────────────────────────┘  │
│  │  Telecom   │  │    Web       │  ┌─────────────────────────┐  │
│  │  Bridge    │  │  Automation  │  │   Device Manager        │  │
│  │ SMS / Call │  │ Browser-Use  │  │ System + ADB + Files    │  │
│  └────────────┘  └──────────────┘  └─────────────────────────┘  │
└──────────────────┬──────────────────────────────────────────────┘
         Docker (local infra)
┌──────────────────▼─────────────────────────────────────────────┐
│  Ollama (DeepSeek-R1 / Qwen2.5)  │  SearXNG  │  Redis          │
└────────────────────────────────────────────────────────────────┘
```

---

## Features

| Category | Capability |
|---|---|
| **AI Brain** | DeepSeek-R1:8b / Qwen2.5:7b via Ollama — fully local, zero API cost |
| **Speech-to-Text** | Whisper Large-V3-Turbo — 99+ languages, near-realtime |
| **Text-to-Speech** | Kokoro-82M — 3 voice profiles, JARVIS / EDITH / Donna |
| **Health Monitor** | Camera: emotion (7 classes), rPPG heart rate, eye fatigue, stress |
| **Language Mode** | English / Hindi / Hinglish — auto-detected or manually switched |
| **3D Avatar** | React Three Fiber + VRM model + real-time lip sync (WebAudio FFT) |
| **Holographic UI** | Glassmorphism HUD, SVG liquid-glass filters, ambient HUD panels |
| **Web Search** | Local SearXNG — real-time intelligence with RAG injection |
| **Ride Booking** | Browser-Use + Playwright autopilot for Uber / Ola |
| **Telecom** | Android SMS & call intercept via webhook + ADB |
| **Device Access** | System metrics, clipboard, screenshots, shell, ADB |
| **Memory** | SQLite persistent memory + Markdown long-term notes |

---

## Prerequisites

| Tool | Version | Notes |
|---|---|---|
| Python | 3.11+ | Backend |
| Node.js | 20+ | Frontend |
| Docker Desktop | Latest | Ollama / SearXNG / Redis |
| NVIDIA GPU | 6 GB+ VRAM | Recommended (CPU fallback available) |
| CUDA Toolkit | 12+ | Only for GPU acceleration |

---

## Quick Start

### 1. Clone & install Python deps

```bash
cd "D:\Startup\S.E.R.A"
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium
```

### 2. Copy environment config

```bash
copy .env.example .env
# Edit .env with your settings (webhook token, camera index, etc.)
```

### 3. Run the first-time setup (pulls AI models)

```bash
python setup.py
```

This will:
- Pull all Ollama models (DeepSeek, Qwen2.5)
- Start Docker services (Ollama, SearXNG, Redis)
- Install Playwright Chromium

### 4. Start everything

**Option A — Batch launcher (Windows)**
```
start.bat
```

**Option B — Manual**
```bash
# Terminal 1: Backend
python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload

# Terminal 2: Frontend
cd frontend
npm install
npm run dev
```

Open **http://localhost:3000** in your browser.

---

## Voice Profiles

| Profile | Speaker | Kokoro ID | Personality |
|---|---|---|---|
| **J.A.R.V.I.S** | British Male | `bm_george` | Precise, authoritative, dry wit |
| **E.D.I.T.H** | American Female | `af_sky` | Confident, sharp, youthful |
| **Donna** | Warm American Female | `af_bella` | Witty, warm, hyper-competent |

Switch voices at runtime via the left-panel UI or:
```bash
curl -X POST http://localhost:8000/api/voice/switch \
  -H "Content-Type: application/json" \
  -d '{"voice": "jarvis"}'
```

---

## Adding Your 3D Avatar

1. Create a free VRM model at [VRoid Studio](https://vroid.com/studio) or download from [VRoid Hub](https://hub.vroid.com/)
2. Place the `.vrm` file at `frontend/public/models/avatar.vrm`
3. In [frontend/src/app/page.tsx](frontend/src/app/page.tsx) change:
   ```tsx
   vrmUrl={undefined}
   ```
   to:
   ```tsx
   vrmUrl="/models/avatar.vrm"
   ```

---

## Android Telecom Gateway

1. Install [Termux](https://termux.dev/) on your Android phone
2. Set up [SMS-Gate](https://github.com/capcom6/android-sms-gateway) inside Termux
3. Configure your phone's IP in `.env`:
   ```
   ANDROID_DEVICE_IP=192.168.1.xxx
   ANDROID_WEBHOOK_TOKEN=your_strong_secret
   ```
4. Point SMS-Gate webhook to: `http://<your-pc-ip>:8000/telecom/sms`

---

## Language Modes

| Mode | Description |
|---|---|
| `hinglish` | Natural Hindi-English code-switching (default) |
| `english` | British-inflected English |
| `hindi` | Transliterated Roman Hindi |

Change via UI buttons or:
```bash
curl -X POST http://localhost:8000/api/language/switch \
  -d '{"language": "hinglish"}'
```

---

## CPU-only Mode (no GPU)

In `.env`, change:
```
WHISPER_DEVICE=cpu
WHISPER_COMPUTE_TYPE=int8
WHISPER_MODEL=base
```
> Note: Use `deepseek-r1:1.5b` or `qwen2.5:3b` for LLM on CPU.

---

## Project Structure

```
S.E.R.A/
├── backend/
│   ├── main.py           # FastAPI app, WebSocket hub, all routes
│   ├── agent_core.py     # Ollama LLM + tool-calling orchestrator
│   ├── audio_engine.py   # Whisper STT + Kokoro TTS (3 voices)
│   ├── health_monitor.py # Camera: emotion, heart rate, eye fatigue
│   ├── persona_engine.py # Donna/JARVIS personality + Hinglish mode
│   ├── memory_manager.py # SQLite async storage
│   ├── search_engine.py  # SearXNG local RAG
│   ├── telecom_bridge.py # SMS/call webhook handlers
│   ├── web_automation.py # Browser-Use ride booking
│   ├── device_manager.py # System, clipboard, ADB
│   └── config.py         # Pydantic settings
├── frontend/
│   └── src/
│       ├── app/page.tsx          # Root page (orchestrator)
│       ├── components/
│       │   ├── Scene.tsx         # Three.js VRM avatar + post-FX
│       │   ├── HolographicHUD.tsx # Glassmorphism overlay panels
│       │   ├── ChatInterface.tsx  # Chat + voice PTT
│       │   ├── VoiceSelector.tsx  # JARVIS/EDITH/Donna switcher
│       │   ├── AudioVisualizer.tsx# Realtime waveform bars
│       │   └── IncomingCall.tsx   # Call intercept overlay
│       ├── lib/
│       │   ├── LipSyncEngine.ts  # WebAudio FFT → VRM visemes
│       │   ├── wsClient.ts       # Auto-reconnecting WS client
│       │   └── api.ts            # REST API wrappers
│       └── hooks/
│           ├── useWebSocket.ts
│           ├── useAudioCapture.ts
│           └── useHealthMonitor.ts
├── data/                  # SQLite DB + screenshots
├── memory/                # Long-term Markdown notes
├── docker-compose.yml     # Ollama + SearXNG + Redis
├── requirements.txt       # Python dependencies
├── setup.py               # First-time setup script
├── start.bat              # Windows quick-start
└── .env.example           # Environment template
```

---

## API Reference

| Endpoint | Method | Description |
|---|---|---|
| `/api/chat` | POST (SSE) | Streaming text chat |
| `/api/audio/transcribe` | POST | Upload audio → text |
| `/api/audio/speak` | POST | Text → streaming PCM |
| `/api/audio/speak/wav` | POST | Text → WAV download |
| `/api/health/latest` | GET | Latest biometric data |
| `/api/system/metrics` | GET | CPU/RAM/disk/battery |
| `/api/voice/switch` | POST | Switch voice profile |
| `/api/language/switch` | POST | Switch language mode |
| `/api/screenshot` | GET | Capture screen (base64) |
| `/telecom/sms` | POST | Android SMS webhook |
| `/telecom/call` | POST | Android call webhook |
| `/ws/{session_id}` | WS | Bidirectional realtime |
| `/docs` | GET | Swagger API docs |

---

> *"I'm sorry I don't have a photographic memory, but my brain is too busy being awesome."*  
> — S.E.R.A (Donna mode)
