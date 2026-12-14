"""
S.E.R.A. OS — FastAPI Backend (Local-First)
Primary runtime: Ollama (local) | PostgreSQL | Qdrant | Redis
Cloud enhancement: Anthropic (optional)
"""

from __future__ import annotations

import json
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from loguru import logger as _loguru_logger

from backend.core.config import settings
from backend.utils.logger import setup_logging

setup_logging()
logger = _loguru_logger


# ── Lifespan (startup / shutdown) ────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifecycle management."""
    settings.print_service_status()

    # Initialize Redis
    from backend.core.redis_client import get_redis
    await get_redis()

    # Initialize PostgreSQL
    from backend.core.postgres import get_db
    await get_db()

    # Initialize Qdrant collections
    try:
        from backend.memory.semantic import init_collections
        await init_collections()
    except Exception as e:
        logger.warning("Qdrant init skipped: {}", e)

    # Check Ollama
    from backend.core.ollama_client import get_ollama
    ollama = get_ollama()
    if await ollama.is_healthy():
        models = await ollama.list_models()
        logger.success("Ollama connected — {} models available", len(models))
        if models:
            logger.info("Models: {}", ", ".join(models[:10]))
    else:
        logger.warning("Ollama not running at {}. Start with: ollama serve", settings.ollama_base_url)

    # Initialize safety manager
    from backend.core.safety import safety_manager, ExecutionMode
    mode_map = {
        "supervised": ExecutionMode.SUPERVISED,
        "autopilot": ExecutionMode.AUTOPILOT,
        "lockdown": ExecutionMode.LOCKDOWN,
    }
    safety_manager.set_mode(mode_map.get(settings.execution_mode, ExecutionMode.SUPERVISED))

    logger.success("S.E.R.A. OS v{} online ✨ (local-first)", settings.app_version)
    yield

    # Cleanup
    from backend.core.postgres import close_pg_pool
    await close_pg_pool()
    await ollama.close()
    logger.info("S.E.R.A. OS shutdown complete")


# ── App ──────────────────────────────────────────────────────────────────────

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Sovereign AI operating system — local-first, cloud-optional",
    lifespan=lifespan,
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Route Registration ───────────────────────────────────────────────────────

from backend.api.routes.health import router as health_router
from backend.api.routes.auth import router as auth_router
from backend.api.routes.chat import router as chat_router
from backend.api.routes.memory import router as memory_router
from backend.api.routes.perception import router as perception_router
from backend.api.routes.automation import router as automation_router

app.include_router(health_router, tags=["Health"])
app.include_router(auth_router, prefix="/api/v1/auth", tags=["Auth"])
app.include_router(chat_router, prefix="/api/v1", tags=["Chat"])
app.include_router(memory_router, prefix="/api/v1/memory", tags=["Memory"])
app.include_router(perception_router, prefix="/api/v1/perception", tags=["Perception"])
app.include_router(automation_router, prefix="/api/v1/automation", tags=["Automation"])


# ── WebSocket ────────────────────────────────────────────────────────────────

class ConnectionManager:
    def __init__(self):
        self.active: dict[str, WebSocket] = {}

    async def connect(self, user_id: str, ws: WebSocket):
        await ws.accept()
        self.active[user_id] = ws
        logger.info("WS connected: {}", user_id[:16])

    def disconnect(self, user_id: str):
        self.active.pop(user_id, None)
        logger.info("WS disconnected: {}", user_id[:16])


ws_manager = ConnectionManager()


@app.websocket("/ws/{user_id}")
async def websocket_endpoint(ws: WebSocket, user_id: str):
    await ws_manager.connect(user_id, ws)
    try:
        while True:
            data = await ws.receive_json()

            if data.get("type") == "chat":
                text = data.get("text", "").strip()
                session_id = data.get("session_id", str(uuid.uuid4()))
                persona = data.get("persona", "donna")
                language = data.get("language", "english")

                if not text:
                    continue

                # Send thinking indicator + gesture hint
                await ws.send_json({"event": "thinking", "data": "Processing..."})
                await ws.send_json({"event": "gesture_hint", "data": {"gesture": "THINK_TILT"}})

                # Try streaming first
                try:
                    from backend.agents.sera_agent import (
                        SeraState, _classify_needs_tools, classify_intent,
                        execute_with_ollama, persist_conversation,
                        retrieve_context, run_agent, stream_response,
                    )
                    from backend.core.ollama_client import get_ollama
                    from backend.utils.security import sanitize_input

                    ollama = get_ollama()
                    if await ollama.is_healthy():
                        state = SeraState(user_id=user_id, session_id=session_id,
                                          message=sanitize_input(text),
                                          persona=persona, language=language)
                        state.intent = await classify_intent(state)
                        state.retrieved_context = await retrieve_context(state)

                        # Tool-capable path: run the agent loop (non-streaming),
                        # surface EXECUTING state, persist, and return.
                        if state.intent != "chat" or await _classify_needs_tools(state.message):
                            await ws.send_json({"event": "executing", "data": "Using tools..."})
                            full_response = await execute_with_ollama(state)
                            await persist_conversation(state)
                        else:
                            full_response = ""
                            async for token in stream_response(state):
                                full_response += token
                                await ws.send_json({"event": "token", "data": token})
                            state.final_response = full_response
                            await persist_conversation(state)

                        await ws.send_json({
                            "event": "response_done",
                            "data": full_response,
                            "metadata": {
                                "intent": state.intent,
                                "provider": "ollama",
                                "model": state.metadata.get("model", settings.model_reasoning),
                                "tools_used": [t.get("tool", "") for t in state.tool_results],
                                "persona": state.persona,
                                "language": state.language,
                            },
                        })

                        # ── Phase 5C: Emotion + Phase 5D: Gesture hint ──────────────
                        try:
                            from backend.emotion.senticore import get_senticore
                            emotion = get_senticore().classify(
                                user_message=text,
                                agent_response=full_response,
                                session_id=session_id,
                            )
                            await ws.send_json({
                                "event": "emotion_update",
                                "data": {"emotion": emotion},
                            })
                            # Derive gesture from emotion
                            _EMOTION_GESTURE = {
                                "JOY":      "JOY_LIFT",
                                "CONCERN":  "CONCERN_LEAN",
                                "THINKING": "THINK_TILT",
                                "FOCUSED":  "SPEAK_EMPHASIS",
                                "WARM":     "IDLE_NOD",
                            }
                            gesture = _EMOTION_GESTURE.get(emotion)
                            if gesture:
                                await ws.send_json({
                                    "event": "gesture_hint",
                                    "data": {"gesture": gesture},
                                })
                        except Exception as _e:
                            logger.debug("SentiCore skipped: {}", _e)

                        continue
                except Exception as e:
                    logger.debug("Stream fallback: {}", e)

                # Non-streaming fallback
                from backend.agents.sera_agent import run_agent
                result = await run_agent(
                    user_id=user_id,
                    session_id=session_id,
                    message=text,
                )

                await ws.send_json({
                    "event": "response_done",
                    "data": result["response"],
                    "metadata": result.get("metadata", {}),
                })

                # ── Phase 5C: Emotion + Phase 5D: Gesture hint (fallback path) ─
                try:
                    from backend.emotion.senticore import get_senticore
                    emotion = get_senticore().classify(
                        user_message=text,
                        agent_response=result["response"],
                        session_id=session_id,
                    )
                    await ws.send_json({
                        "event": "emotion_update",
                        "data": {"emotion": emotion},
                    })
                    _EMOTION_GESTURE = {
                        "JOY":      "JOY_LIFT",
                        "CONCERN":  "CONCERN_LEAN",
                        "THINKING": "THINK_TILT",
                        "FOCUSED":  "SPEAK_EMPHASIS",
                        "WARM":     "IDLE_NOD",
                    }
                    gesture = _EMOTION_GESTURE.get(emotion)
                    if gesture:
                        await ws.send_json({
                            "event": "gesture_hint",
                            "data": {"gesture": gesture},
                        })
                except Exception as _e:
                    logger.debug("SentiCore skipped: {}", _e)

            elif data.get("type") == "approve":
                # Handle safety approval
                from backend.core.safety import safety_manager
                request_id = data.get("request_id", "")
                ok = safety_manager.approve(request_id)
                await ws.send_json({"event": "approved" if ok else "approval_failed", "data": request_id})

            elif data.get("type") == "deny":
                # Handle safety denial
                from backend.core.safety import safety_manager
                request_id = data.get("request_id", "")
                ok = safety_manager.deny(request_id)
                await ws.send_json({"event": "denied" if ok else "approval_failed", "data": request_id})

            elif data.get("type") == "set_mode":
                from backend.core.safety import safety_manager, ExecutionMode
                mode = data.get("mode", "supervised")
                mode_map = {
                    "supervised": ExecutionMode.SUPERVISED,
                    "autopilot": ExecutionMode.AUTOPILOT,
                    "lockdown": ExecutionMode.LOCKDOWN,
                }
                if mode in mode_map:
                    safety_manager.set_mode(mode_map[mode])
                    await ws.send_json({"event": "mode_changed", "data": mode})

    except WebSocketDisconnect:
        ws_manager.disconnect(user_id)
    except Exception as e:
        logger.error("WS error: {}", e)
        ws_manager.disconnect(user_id)
