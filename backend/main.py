"""
Donna OS — FastAPI Backend (Local-First)
Primary runtime: Ollama (local) | PostgreSQL | Qdrant | Redis
Cloud enhancement: Anthropic (optional)
"""

from __future__ import annotations

import asyncio
import json
import secrets
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Query, Request, WebSocket, WebSocketDisconnect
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
    if not settings.donna_api_token:
        logger.warning(
            "DONNA_API_TOKEN is not set — dev mode (loopback trust). "
            "Biometric endpoints are loopback-only in this mode; set "
            "DONNA_API_TOKEN before binding beyond 127.0.0.1.")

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

    logger.success("Donna OS v{} online ✨ (local-first)", settings.app_version)

    # Periodic memory consolidation (background; never on conversational path)
    _consolidation_task = None
    if settings.donna_memory_enabled:
        try:
            from backend.memory.consolidation import run_consolidation_loop
            _consolidation_task = asyncio.create_task(run_consolidation_loop())
        except Exception as e:
            logger.warning("Consolidation loop not started: {}", e)
    yield

    if _consolidation_task is not None:
        _consolidation_task.cancel()
        # gather(return_exceptions=True): awaiting a cancelled task directly
        # would poison this lifespan task's cancelling count (py3.11+) and
        # surface as a spurious CancelledError to TestClient/production.
        await asyncio.gather(_consolidation_task, return_exceptions=True)
        _cur = asyncio.current_task()
        if _cur is not None and _cur.cancelling():
            _cur.uncancel()

    # Cleanup
    from backend.core.postgres import close_pg_pool
    await close_pg_pool()
    await ollama.close()
    logger.info("Donna OS shutdown complete")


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
        elif request.url.path.startswith(("/api/v1/voiceprint", "/api/v1/identities", "/api/v1/owner-face")):
            # Biometric verify/enroll: tighter bucket blunts match probing.
            limit_str = settings.rate_limit_biometric
            bucket = "biometric"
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
from backend.api.routes.owner_face import router as owner_face_router
from backend.api.routes.voiceprint import router as voiceprint_router
from backend.api.routes.identities import router as identities_router

app.include_router(health_router, tags=["Health"])
app.include_router(auth_router, prefix="/api/v1/auth", tags=["Auth"])
app.include_router(chat_router, prefix="/api/v1", tags=["Chat"])
app.include_router(memory_router, prefix="/api/v1/memory", tags=["Memory"])
app.include_router(perception_router, prefix="/api/v1/perception", tags=["Perception"])
app.include_router(automation_router, prefix="/api/v1/automation", tags=["Automation"])
from backend.api.middleware import require_local_or_token

_biometric_guard = [Depends(require_local_or_token)]
app.include_router(owner_face_router, prefix="/api/v1/owner-face", tags=["OwnerFace"], dependencies=_biometric_guard)
app.include_router(voiceprint_router, prefix="/api/v1/voiceprint", tags=["Voiceprint"], dependencies=_biometric_guard)
app.include_router(identities_router, prefix="/api/v1/identities", tags=["Identities"], dependencies=_biometric_guard)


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
    # Optional shared-token auth (DONNA_API_TOKEN). Browsers can't set
    # headers on WebSocket handshakes, so the client passes ?token=.
    if settings.donna_api_token:
        auth_header = ws.headers.get("authorization", "")
        header_token = auth_header[7:] if auth_header.lower().startswith("bearer ") else ""
        provided = token or header_token
        if not provided or not secrets.compare_digest(provided, settings.donna_api_token):
            await ws.close(code=4401)
            return
    # Multi-user memory isolation (defense in depth): a WS identity other
    # than the fixed dev identity must be an active enrolled identity, so
    # a client cannot open arbitrary memory namespaces. Face/voice remain
    # the interactive layer; DONNA_API_TOKEN remains the real credential.
    try:
        from backend.identity.store import validate_ws_user
        if not validate_ws_user(user_id):
            await ws.close(code=4403)
            return
    except Exception as e:
        logger.debug("WS identity validation skipped: {}", e)
    # Effective permissions for this identity (face/voice recognition by
    # the client never widens these; the registry is authoritative).
    try:
        from backend.identity.store import DEV_USER_ID as _DEV_ID, ws_permissions
        _perms = ws_permissions(user_id)
    except Exception:
        _DEV = "00000000-0000-0000-0000-000000000001"
        _perms = {"chat": True, "tools": user_id == _DEV, "approve": user_id == _DEV}
    logger.debug("WS perms for {}: {}", user_id[:8], _perms)
    await ws_manager.connect(user_id, ws)

    # Proactive surfacing (§42/§43): only real, dated prospective
    # memories for THIS verified user, cooldown-gated server-side.
    try:
        from backend.memory.extraction import get_due_prospective
        for item in await get_due_prospective(user_id):
            await ws.send_json({
                "event": "proactive_suggestion",
                "data": {"id": item["id"], "content": item["content"],
                         "due": item["expiration_date"]},
            })
    except Exception as _e:
        logger.debug("Proactive check skipped: {}", _e)

    # Receiver pump (§10): a concurrent reader feeds _recv_q so an
    # "interrupt" arriving MID-STREAM can cancel server generation —
    # previously the sequential loop couldn't see it until the turn
    # finished (client-side stop + response_id drop were the only
    # protections). Non-interrupt messages arriving mid-stream are
    # stashed and processed by the main loop right after.
    _recv_q: asyncio.Queue = asyncio.Queue()
    _pending_msgs: list = []
    _interrupt_msgs: list = []

    async def _pump():
        try:
            while True:
                _d = await ws.receive_json()
                await _recv_q.put(_d)
        except Exception:
            await _recv_q.put(None)

    _pump_task = asyncio.create_task(_pump())

    async def _record_interrupt(_data):
        try:
            from backend.memory.working import get_session_context, set_session_context
            _sid = _data.get("session_id") or ""
            if _sid:
                _ctx = await get_session_context(user_id, _sid) or {}
                _ctx["interrupted_response"] = str(_data.get("played_text", ""))[:300]
                _ctx["interrupted_at"] = __import__("time").time()
                await set_session_context(user_id, _sid, _ctx)
        except Exception as _e:
            logger.debug("Interrupt context skipped: {}", _e)

    def _drain_incoming() -> bool:
        found = False
        while True:
            try:
                _m = _recv_q.get_nowait()
            except asyncio.QueueEmpty:
                break
            if _m is None:
                _pending_msgs.append(None)
                break
            if isinstance(_m, dict) and _m.get("type") == "interrupt":
                found = True
                _interrupt_msgs.append(_m)
            else:
                _pending_msgs.append(_m)
        return found

    try:
        while True:
            if _pending_msgs:
                data = _pending_msgs.pop(0)
            else:
                data = await _recv_q.get()
            if data is None:
                break

            if data.get("type") == "interrupt":
                # Barge-in between turns: record what was actually
                # played so follow-ups don't assume unplayed text was
                # heard (§10). Mid-stream interrupts are handled by
                # _drain_incoming() cancelling generation below.
                await _record_interrupt(data)
                continue

            if data.get("type") == "chat":
                text = data.get("text", "").strip()
                session_id = data.get("session_id", str(uuid.uuid4()))
                persona = data.get("persona", "donna")
                language = data.get("language", "hinglish")
                # Stale-response rejection (§10/§11): client-generated
                # per-turn id echoed on every event of this turn; after
                # barge-in the client clears its active id and late
                # tokens from the cancelled turn are dropped.
                response_id = data.get("response_id") or str(uuid.uuid4())
                _turn_t0 = __import__("time").perf_counter()
                _first_token_done = False

                if not text:
                    continue

                # Send thinking indicator + gesture hint
                await ws.send_json({"event": "thinking", "data": "Processing..."})
                await ws.send_json({"event": "gesture_hint", "data": {"gesture": "THINK_TILT"}})

                # Try streaming first
                try:
                    from backend.agents.donna_agent import (
                        DonnaState, _classify_needs_tools, _deterministic_reply,
                        classify_intent, execute_with_ollama, persist_conversation,
                        retrieve_context, run_agent, stream_response,
                    )
                    from backend.core.ollama_client import get_ollama
                    from backend.perception.hinglish import devanagari_to_roman
                    from backend.utils.security import remove_profanity, sanitize_input

                    ollama = get_ollama()
                    if await ollama.is_healthy():
                        state = DonnaState(user_id=user_id, session_id=session_id,
                                          message=sanitize_input(text),
                                          persona=persona, language=language)
                        try:
                            from backend.emotion.context import analyze_emotional_context
                            state.emotional_context = analyze_emotional_context(state.message, session_id)
                        except Exception:
                            state.emotional_context = None

                        # Deterministic replies FIRST (latency): greetings/
                        # returns/privacy guard skip classify+retrieve.
                        _deterministic = _deterministic_reply(state)
                        if _deterministic is None:
                            # Run concurrently: first token arrives after the
                            # slower of the two, not their sum.
                            state.intent, state.retrieved_context = await asyncio.gather(
                                classify_intent(state), retrieve_context(state),
                            )
                        if _deterministic is not None:
                            state.metadata["model"] = settings.model_fast
                            full_response = _deterministic
                            state.final_response = full_response
                            await persist_conversation(state)
                        # Tool-capable path: run the agent loop (non-streaming),
                        # surface EXECUTING state, persist, and return.
                        elif _perms["tools"] and (state.intent != "chat" or await _classify_needs_tools(state.message)):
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
                                # Server-side barge-in cancellation (§10):
                                # an interrupt queued mid-stream stops
                                # generation now; the partial reply is
                                # persisted flagged interrupted, and the
                                # client drops its remaining tokens by id.
                                if _drain_incoming():
                                    for _im in _interrupt_msgs:
                                        await _record_interrupt(_im)
                                    _interrupt_msgs.clear()
                                    state.metadata["interrupted"] = True
                                    logger.info("Generation cancelled by interrupt (user {})", user_id[:8])
                                    break
                                _pending += token
                                while len(_pending) > 24:
                                    _cut = _pending.rfind(" ", 0, len(_pending) - 24)
                                    if _cut <= 0:
                                        break
                                    _chunk = remove_profanity(devanagari_to_roman(_pending[:_cut + 1]))
                                    _pending = _pending[_cut + 1:]
                                    full_response += _chunk
                                    if not _first_token_done:
                                        _first_token_done = True
                                        try:
                                            from backend.core.perf import get_perf as _gp
                                            _gp().record("ws_first_token_ms", (__import__("time").perf_counter() - _turn_t0) * 1000)
                                        except Exception:
                                            pass
                                    await ws.send_json({"event": "token", "data": _chunk, "response_id": response_id})
                            if _pending:
                                _chunk = remove_profanity(devanagari_to_roman(_pending))
                                full_response += _chunk
                                await ws.send_json({"event": "token", "data": _chunk, "response_id": response_id})
                            state.final_response = full_response
                            await persist_conversation(state)

                        _resp_metadata = {
                            "intent": state.intent,
                            "provider": state.metadata.get(
                                "provider",
                                "gemini" if settings.gemini_api_key else "ollama"),
                            "model": state.metadata.get("model", settings.model_reasoning),
                            "tools_used": [t.get("tool", "") for t in state.tool_results],
                            "persona": state.persona,
                            "language": state.language,
                            "personality_version": state.metadata.get("personality_version"),
                            "identity_role": state.identity.role,
                            "address_form": state.identity.address_form,
                            "language_mode": state.language_mode,
                            "interrupted": bool(state.metadata.get("interrupted")),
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
                            "response_id": response_id,
                        })
                        try:
                            from backend.core.perf import get_perf as _gp2
                            _gp2().record("ws_turn_ms", (__import__("time").perf_counter() - _turn_t0) * 1000)
                            from backend.agents.donna_agent import _schedule_background_learning as _sbl
                            _sbl(state)
                        except Exception:
                            pass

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
                if not _perms["tools"]:
                    await ws.send_json({
                        "event": "response_done",
                        "data": "Is identity ko tools ki permission nahi hai — sirf baat-cheet allowed hai.",
                        "metadata": {"intent": "chat"},
                    })
                    continue
                from backend.agents.donna_agent import run_agent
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
                if not _perms.get("approve"):
                    await ws.send_json({"event": "approval_failed", "data": request_id})
                    continue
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

                from backend.agents.donna_agent import (
                    DonnaState, persist_conversation, summarize_approved_tool,
                )
                resume_state = DonnaState(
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
                        "provider": resume_state.metadata.get(
                            "provider",
                            "gemini" if settings.gemini_api_key else "ollama"),
                        "model": resume_state.metadata.get("model", settings.model_reasoning),
                        "tools_used": [tool_name],
                        "persona": resume_state.persona,
                        "language": resume_state.language,
                        "personality_version": resume_state.metadata.get("personality_version"),
                        "identity_role": resume_state.identity.role,
                        "address_form": resume_state.identity.address_form,
                        "language_mode": resume_state.language_mode,
                        "approved": True,
                    },
                })

            elif data.get("type") == "deny":
                # Consume (discard) the pending action — it will not run.
                from backend.core.safety import safety_manager
                request_id = data.get("request_id", "")
                if not _perms.get("approve"):
                    await ws.send_json({"event": "approval_failed", "data": request_id})
                    continue
                consumed = safety_manager.consume_approval(request_id, "denied")
                await ws.send_json({
                    "event": "denied" if consumed else "approval_failed",
                    "data": request_id,
                })

            elif data.get("type") == "set_mode":
                if not _perms.get("approve"):
                    continue  # only approvers may change the global safety mode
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
    finally:
        _pump_task.cancel()
        await asyncio.gather(_pump_task, return_exceptions=True)
        ws_manager.disconnect(user_id)
