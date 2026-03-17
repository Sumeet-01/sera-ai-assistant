"""
S.E.R.A — Main FastAPI Application
All routes, WebSocket hub, and lifecycle management.

Endpoints:
  POST  /api/chat              — Text chat (streaming SSE)
  POST  /api/audio/transcribe  — Upload audio → transcribed text
  POST  /api/audio/speak       — Text → WAV audio (streaming)
  GET   /api/health/latest     — Latest biometric snapshot
  GET   /api/system/metrics    — CPU / RAM / disk
  POST  /api/voice/switch      — Switch active voice profile
  POST  /api/language/switch   — Switch language mode
  WS    /ws/{session_id}       — Bidirectional real-time channel
  POST  /telecom/sms           — Android SMS webhook (see telecom_bridge.py)
  POST  /telecom/call          — Android call webhook
"""

from __future__ import annotations
import asyncio
import base64
import json
import uuid
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, JSONResponse
from loguru import logger
from pydantic import BaseModel

from backend.config import settings
from backend import memory_manager
from backend.agent_core import agent
from backend.audio_engine import transcribe_audio, synthesise_speech, stream_speech, voice_display_name
from backend.health_monitor import health_monitor, analyse_speech_energy
from backend.device_manager import get_system_metrics, take_screenshot
from backend.persona_engine import persona_engine
from backend.telecom_bridge import router as telecom_router


# ── WebSocket connection manager ──────────────────────────────────────────────

class ConnectionManager:
    def __init__(self) -> None:
        self._sockets: dict[str, WebSocket] = {}

    async def connect(self, session_id: str, ws: WebSocket) -> None:
        await ws.accept()
        self._sockets[session_id] = ws
        logger.info("WS connected: {}", session_id)

    def disconnect(self, session_id: str) -> None:
        self._sockets.pop(session_id, None)
        logger.info("WS disconnected: {}", session_id)

    async def send(self, session_id: str, data: dict) -> None:
        ws = self._sockets.get(session_id)
        if ws:
            try:
                await ws.send_json(data)
            except Exception:
                self.disconnect(session_id)

    async def broadcast(self, data: dict) -> None:
        dead: list[str] = []
        for sid, ws in list(self._sockets.items()):
            try:
                await ws.send_json(data)
            except Exception:
                dead.append(sid)
        for sid in dead:
            self.disconnect(sid)


ws_manager = ConnectionManager()


# ── Health broadcast task ─────────────────────────────────────────────────────

async def _health_broadcast_loop() -> None:
    """Push health snapshots to all connected WebSocket clients every second."""
    q = health_monitor.subscribe()
    try:
        while True:
            try:
                snap = await asyncio.wait_for(q.get(), timeout=2.0)
                await ws_manager.broadcast({"event": "health_update", "data": snap})
            except asyncio.TimeoutError:
                pass
    finally:
        health_monitor.unsubscribe(q)


# ── App lifespan ──────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    await memory_manager.init_db()
    health_monitor.start()
    asyncio.create_task(_health_broadcast_loop())
    logger.success("S.E.R.A v{} online.", settings.app_version)
    yield
    # Shutdown
    health_monitor.stop()
    from backend.search_engine import search_engine
    await search_engine.close()
    from backend.agent_core import ollama_client
    await ollama_client.close()
    logger.info("S.E.R.A offline.")


# ── FastAPI app ───────────────────────────────────────────────────────────────

app = FastAPI(
    title="S.E.R.A",
    version=settings.app_version,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_url, "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(telecom_router)


# ── Pydantic payload models ───────────────────────────────────────────────────

class ChatRequest(BaseModel):
    message: str
    session_id: str = ""
    language: str = ""
    voice: str = ""


class VoiceSwitchRequest(BaseModel):
    voice: str            # jarvis | edith | donna


class LanguageSwitchRequest(BaseModel):
    language: str         # english | hindi | hinglish


# ── REST endpoints ────────────────────────────────────────────────────────────

@app.post("/api/chat")
async def chat(req: ChatRequest):
    """
    Streaming text chat.
    Returns Server-Sent Events: data: <token>\n\n
    """
    session_id = req.session_id or str(uuid.uuid4())
    language   = req.language or settings.default_language
    health     = health_monitor.latest

    async def event_stream():
        async for token in agent.run(
            user_input=req.message,
            session_id=session_id,
            language=language,
            voice=req.voice or settings.default_voice,
            health_data=health,
            stream=True,
        ):
            yield f"data: {json.dumps({'token': token})}\n\n"
        yield f"data: {json.dumps({'event': 'done'})}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@app.post("/api/audio/transcribe")
async def transcribe(file: UploadFile = File(...)):
    """
    Upload a WAV/WebM audio file → JSON with transcribed text.
    The frontend streams audio in WebM; we accept both formats.
    """
    audio_bytes = await file.read()
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="Empty audio file")

    result = await transcribe_audio(audio_bytes)
    # Also analyse speech energy for health monitor context
    energy = analyse_speech_energy(audio_bytes)
    result["speech_energy"] = energy
    return JSONResponse(result)


@app.post("/api/audio/speak")
async def speak(req: ChatRequest):
    """
    Text → streaming PCM audio (float32, 24 kHz, mono).
    Frontend receives binary chunks and feeds them to the WebAudio API.
    """
    voice = req.voice or settings.default_voice

    async def audio_stream():
        async for chunk in stream_speech(req.message, voice=voice):
            yield chunk

    return StreamingResponse(audio_stream(), media_type="audio/pcm")


@app.post("/api/audio/speak/wav")
async def speak_wav(req: ChatRequest):
    """
    Text → complete WAV file (used for download / non-streaming contexts).
    """
    voice = req.voice or settings.default_voice
    wav = await synthesise_speech(req.message, voice=voice)
    return StreamingResponse(
        iter([wav]),
        media_type="audio/wav",
        headers={"Content-Disposition": "inline; filename=sera.wav"},
    )


@app.get("/api/health/latest")
async def health_latest():
    return JSONResponse(health_monitor.latest)


@app.get("/api/system/metrics")
async def system_metrics():
    return JSONResponse(get_system_metrics())


@app.post("/api/voice/switch")
async def switch_voice(req: VoiceSwitchRequest):
    allowed = ("jarvis", "edith", "donna")
    if req.voice not in allowed:
        raise HTTPException(status_code=400, detail=f"Voice must be one of {allowed}")
    settings.default_voice = req.voice
    # Broadcast to all WS clients
    await ws_manager.broadcast({
        "event": "voice_changed",
        "data": {"voice": req.voice, "display": voice_display_name(req.voice)},
    })
    return {"voice": req.voice, "display": voice_display_name(req.voice)}


@app.post("/api/language/switch")
async def switch_language(req: LanguageSwitchRequest):
    allowed = ("english", "hindi", "hinglish")
    if req.language not in allowed:
        raise HTTPException(status_code=400, detail=f"Language must be one of {allowed}")
    persona_engine.set_language(req.language)
    settings.default_language = req.language
    return {"language": req.language}


@app.get("/api/screenshot")
async def screenshot():
    b64 = take_screenshot()
    return {"image": b64}


@app.get("/api/memory/notes")
async def list_notes():
    return {"notes": memory_manager.list_notes()}


@app.get("/api/memory/notes/{filename}")
async def get_note(filename: str):
    content = memory_manager.load_note(filename)
    if not content:
        raise HTTPException(status_code=404, detail="Note not found")
    return {"filename": filename, "content": content}


# ── WebSocket ─────────────────────────────────────────────────────────────────

@app.websocket("/ws/{session_id}")
async def websocket_endpoint(websocket: WebSocket, session_id: str):
    await ws_manager.connect(session_id, websocket)

    # ── Send greeting immediately on connect ──────────────────────────────
    try:
        greeting_voice = settings.default_voice
        greeting_text  = persona_engine.get_greeting()
        await ws_manager.send(session_id, {"event": "token", "data": greeting_text})
        await ws_manager.send(session_id, {"event": "response_done", "data": greeting_text})
        wav = await synthesise_speech(greeting_text, voice=greeting_voice)
        b64 = base64.b64encode(wav).decode()
        await ws_manager.send(session_id, {"event": "audio", "data": b64})
    except Exception as _e:
        logger.warning("Greeting failed: {}", _e)

    try:
        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                await ws_manager.send(session_id, {"error": "Invalid JSON"})
                continue

            msg_type = msg.get("type", "chat")

            # ── Text chat ──────────────────────────────────────────────────
            if msg_type == "chat":
                text    = msg.get("text", "").strip()
                lang    = msg.get("language", settings.default_language)
                voice   = msg.get("voice", settings.default_voice)
                health  = health_monitor.latest

                if not text:
                    continue

                # Stream tokens back
                full_response: list[str] = []
                async for token in agent.run(
                    user_input=text,
                    session_id=session_id,
                    language=lang,
                    voice=voice,
                    health_data=health,
                    stream=True,
                ):
                    full_response.append(token)
                    await ws_manager.send(session_id, {"event": "token", "data": token})

                response_text = "".join(full_response).strip()
                await ws_manager.send(session_id, {"event": "response_done", "data": response_text})

                # Synthesise TTS and send audio
                if response_text:
                    wav = await synthesise_speech(response_text, voice=voice)
                    b64 = base64.b64encode(wav).decode()
                    await ws_manager.send(session_id, {"event": "audio", "data": b64})

            # ── Voice input (audio bytes as base64) ─────────────────────────
            elif msg_type == "voice_input":
                audio_b64 = msg.get("audio", "")
                if not audio_b64:
                    continue
                audio_bytes = base64.b64decode(audio_b64)
                stt_result  = await transcribe_audio(audio_bytes)
                transcript  = stt_result.get("text", "")

                await ws_manager.send(session_id, {"event": "transcription", "data": transcript})

                if transcript:
                    lang  = msg.get("language", settings.default_language)
                    voice = msg.get("voice", settings.default_voice)
                    await ws_manager.send(session_id, {"event": "thinking"})

                    full_response: list[str] = []
                    async for token in agent.run(
                        user_input=transcript,
                        session_id=session_id,
                        language=lang,
                        voice=voice,
                        health_data=health_monitor.latest,
                        stream=True,
                    ):
                        full_response.append(token)
                        await ws_manager.send(session_id, {"event": "token", "data": token})

                    response_text = "".join(full_response).strip()
                    await ws_manager.send(session_id, {"event": "response_done", "data": response_text})

                    if response_text:
                        wav = await synthesise_speech(response_text, voice=voice)
                        b64_audio = base64.b64encode(wav).decode()
                        await ws_manager.send(session_id, {"event": "audio", "data": b64_audio})

            # ── Ping / keepalive ─────────────────────────────────────────────
            elif msg_type == "ping":
                await ws_manager.send(session_id, {"event": "pong"})

    except WebSocketDisconnect:
        ws_manager.disconnect(session_id)


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "backend.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.debug,
        log_level="info",
    )
