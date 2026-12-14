"""
S.E.R.A. OS — FastAPI Backend (Local-First)
Primary runtime: Ollama (local) | PostgreSQL | Qdrant | Redis
Cloud enhancement: Anthropic (optional)
"""

from __future__ import annotations

import asyncio
import json
import secrets
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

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


# ── Rate limiting (in-memory, per client IP + path group) ───────────────────
@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next):
    if request.url.path.startswith("/api/"):
        from backend.api.middleware import rate_limiter

        if request.url.path.startswith("/api/v1/perception"):
            limit_str = settings.rate_limit_perception
            bucket = "perception"
        elif request.url.path.startswith("/api/v1/automation"):
            limit_str = settings.rate_limit_automation
            bucket = "automation"
        elif request.url.path.startswith("/api/v1/chat"):
            limit_str = settings.rate_limit_chat
            bucket = "chat"
        else:
            limit_str = settings.rate_limit_default
            bucket = "default"
        client_id = request.client.host if request.client else "unknown"
        if not rate_limiter.check(client_id, bucket, limit_str):
            return JSONResponse(
                status_code=429,
                content={"detail": "Rate limit exceeded — slow down and retry shortly."},
            )
    return await call_next(request)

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
async def websocket_endpoint(ws: WebSocket, user_id: str,
                             token: str | None = Query(default=None)):
    # Optional shared-token auth (SERA_API_TOKEN). Browsers can't set
    # headers on WebSocket handshakes, so the client passes ?token=.
    if settings.sera_api_token:
        auth_header = ws.headers.get("authorization", "")
        header_token = auth_header[7:] if auth_header.lower().startswith("bearer ") else ""
        provided = token or header_token
        if not provided or not secrets.compare_digest(provided, settings.sera_api_token):
            await ws.close(code=4401)
            return
    await ws_manager.connect(user_id, ws)
    try:
        while True:
            data = await ws.receive_json()

            if data.get("type") == "chat":
                text = data.get("text", "").strip()
                session_id = data.get("session_id", str(uuid.uuid4()))
                persona = data.get("persona", "donna")
                language = data.get("language", "hinglish")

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
                    from backend.perception.hinglish import devanagari_to_roman
                    from backend.utils.security import remove_profanity, sanitize_input

                    ollama = get_ollama()
                    if await ollama.is_healthy():
                        state = SeraState(user_id=user_id, session_id=session_id,
                                          message=sanitize_input(text),
                                          persona=persona, language=language)
                        # Run concurrently: first token arrives after the
                        # slower of the two, not their sum.
                        state.intent, state.retrieved_context = await asyncio.gather(
                            classify_intent(state), retrieve_context(state),
                        )

                        # Tool-capable path: run the agent loop (non-streaming),
                        # surface EXECUTING state, persist, and return.
                        if state.intent != "chat" or await _classify_needs_tools(state.message):
                            await ws.send_json({"event": "executing", "data": "Using tools..."})
                            full_response = await execute_with_ollama(state)
                            state.final_response = full_response
                            await persist_conversation(state)
                        else:
                            # Stream through a profanity holdback filter:
                            # emit only complete words older than a 24-char
                            # tail, so an abusive word split across tokens
                            # is still caught before display/TTS.
                            full_response = ""
                            _pending = ""
                            async for token in stream_response(state):
                                _pending += token
                                while len(_pending) > 24:
                                    _cut = _pending.rfind(" ", 0, len(_pending) - 24)
                                    if _cut <= 0:
                                        break
                                    _chunk = remove_profanity(devanagari_to_roman(_pending[:_cut + 1]))
                                    _pending = _pending[_cut + 1:]
                                    full_response += _chunk
                                    await ws.send_json({"event": "token", "data": _chunk})
                            if _pending:
                                _chunk = remove_profanity(devanagari_to_roman(_pending))
                                full_response += _chunk
                                await ws.send_json({"event": "token", "data": _chunk})
                            state.final_response = full_response
                            await persist_conversation(state)

                        _resp_metadata = {
                            "intent": state.intent,
                            "provider": "gemini" if settings.gemini_api_key else "ollama",
                            "model": state.metadata.get("model", settings.model_reasoning),
                            "tools_used": [t.get("tool", "") for t in state.tool_results],
                            "persona": state.persona,
                            "language": state.language,
                        }
                        if state.pending_approval:
                            _resp_metadata["approval_required"] = state.pending_approval
                            await ws.send_json({
                                "event": "approval_required",
                                "data": state.pending_approval,
                            })

                        await ws.send_json({
                            "event": "response_done",
                            "data": full_response,
                            "metadata": _resp_metadata,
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

                _fb_approval = result.get("metadata", {}).get("approval_required")
                if _fb_approval:
                    await ws.send_json({"event": "approval_required", "data": _fb_approval})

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
                # Consume the single-use approval and actually EXECUTE
                # the stored tool call, then summarize the outcome.
                from backend.core.safety import safety_manager
                request_id = data.get("request_id", "")
                approval = safety_manager.consume_approval(request_id, "approved")
                if approval is None:
                    await ws.send_json({"event": "approval_failed", "data": request_id})
                    continue

                tool_name = approval["action_type"]
                tool_args = approval.get("action_detail") or {}
                ctx = approval.get("context") or {}

                await ws.send_json({"event": "thinking", "data": "Approved — running..."})
                await ws.send_json({"event": "executing", "data": f"Running {tool_name}..."})

                from backend.agents.tool_registry import run_tool
                tool_result = await run_tool(
                    tool_name, tool_args, user_id,
                    approval_granted=True, context=ctx,
                )

                from backend.agents.sera_agent import (
                    SeraState, persist_conversation, summarize_approved_tool,
                )
                resume_state = SeraState(
                    user_id=user_id,
                    session_id=ctx.get("session_id") or str(uuid.uuid4()),
                    message=ctx.get("message") or f"Approved action: {tool_name}",
                    persona=ctx.get("persona", "donna"),
                    language=ctx.get("language", "hinglish"),
                )
                resume_state.intent = ctx.get("intent", "task")
                summary = await summarize_approved_tool(
                    resume_state, tool_name, tool_result.ok,
                    tool_result.data if tool_result.ok else tool_result.error,
                )
                resume_state.final_response = summary
                resume_state.tool_results.append({
                    "tool": tool_name,
                    "result": str(tool_result.data)[:500] if tool_result.ok else tool_result.error,
                })
                resume_state.metadata["approved"] = True
                await persist_conversation(resume_state)

                await ws.send_json({
                    "event": "approval_executed",
                    "data": {"id": request_id, "tool": tool_name, "ok": tool_result.ok},
                })
                await ws.send_json({
                    "event": "response_done",
                    "data": summary,
                    "metadata": {
                        "intent": resume_state.intent,
                        "provider": "gemini" if settings.gemini_api_key else "ollama",
                        "model": resume_state.metadata.get("model", settings.model_reasoning),
                        "tools_used": [tool_name],
                        "persona": resume_state.persona,
                        "language": resume_state.language,
                        "approved": True,
                    },
                })

            elif data.get("type") == "deny":
                # Consume (discard) the pending action — it will not run.
                from backend.core.safety import safety_manager
                request_id = data.get("request_id", "")
                consumed = safety_manager.consume_approval(request_id, "denied")
                await ws.send_json({
                    "event": "denied" if consumed else "approval_failed",
                    "data": request_id,
                })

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
