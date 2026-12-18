"""
Donna OS — Chat Routes
Non-streaming HTTP chat + voices + session history.

Streaming lives on the WebSocket in backend/main.py. Persistence is
local PostgreSQL (the same store the agent writes via
persist_conversation) — there is no second Supabase/Mock copy.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from loguru import logger
from pydantic import BaseModel

from backend.api.middleware import get_current_user
from backend.core.postgres import ensure_profile, get_db
from backend.utils.security import detect_prompt_injection, parse_uuid, sanitize_input

router = APIRouter(tags=["chat"])


class ChatRequest(BaseModel):
    message: str
    session_id: str | None = None
    metadata: dict | None = None
    user_id: str | None = None  # For HTTP fallback in dev mode
    persona: str = "donna"
    language: str = "hinglish"


class ChatResponse(BaseModel):
    response: str
    session_id: str
    metadata: dict


# ── Chat Endpoint (Non-streaming) ────────────────────────────────────────────

@router.post("/chat")
async def chat(req: ChatRequest, user: dict = Depends(get_current_user)):
    """Non-streaming chat endpoint. Returns full response.

    Persistence is handled by run_agent → persist_conversation
    (Postgres), the same path the WebSocket uses.
    """
    # Recognized identity (validated against the registry) wins so the
    # HTTP fallback shares memory isolation with the WebSocket path.
    user_id = _scoped_user_id(req.user_id, user) if user else req.user_id
    if not user_id:
        raise HTTPException(status_code=401, detail="User identity required")
    session_id = req.session_id or str(uuid.uuid4())

    message = sanitize_input(req.message)
    if not message:
        raise HTTPException(status_code=400, detail="Empty message")

    if detect_prompt_injection(message):
        logger.warning("Prompt injection detected from user={}", str(user_id)[:8])
        # Log-only: the LLM system prompt is the defence layer; the
        # safety gate still controls every tool execution.

    try:
        from backend.agents.donna_agent import run_agent
        result = await run_agent(
            user_id=user_id,
            session_id=session_id,
            message=message,
            persona=req.persona,
            language=req.language,
        )
        return ChatResponse(
            response=result["response"],
            session_id=session_id,
            metadata=result.get("metadata", {}),
        )
    except Exception as e:
        logger.error("Agent error: {}", e)
        raise HTTPException(status_code=500, detail=f"Agent error: {e}")


# ── Voices & Languages ─────────────────────────────────────────────────────

@router.get("/voices")
async def list_voices(user: dict = Depends(get_current_user)):
    """List available voice personas and languages for the frontend switchers."""
    from backend.core.personas import LANGUAGES, PERSONAS
    return {
        "voices": [
            {"id": vid, "label": p["label"], "tts_voice": p["tts_voice"]}
            for vid, p in PERSONAS.items()
        ],
        "languages": [
            {"id": lid, "label": l["label"]}
            for lid, l in LANGUAGES.items()
        ],
    }


# ── Session Management ───────────────────────────────────────────────────────

def _scoped_user_id(requested: str | None, auth_user: dict) -> str:
    """Resolve which user's sessions may be listed/read.

    The recognized biometric identity (client-supplied ``user_id``) is
    honored only when it is the dev identity or an active registry
    identity; anything else falls back to the authenticated user, so
    session history can never be read across identities by guessing IDs
    outside the registry.
    """
    if requested:
        try:
            from backend.identity.store import validate_ws_user
            if validate_ws_user(requested):
                return requested
        except Exception:
            pass
    return auth_user["id"]


@router.get("/sessions")
async def list_sessions(user_id: str | None = None,
                        user: dict = Depends(get_current_user)):
    """List the (recognized) user's chat sessions, most recently updated first."""
    db = await get_db()
    try:
        rows = await db.fetch(
            "SELECT * FROM sessions WHERE user_id = $1 ORDER BY updated_at DESC LIMIT 50",
            parse_uuid(_scoped_user_id(user_id, user)),
        )
        return {"sessions": rows}
    except Exception as e:
        logger.debug("list_sessions failed: {}", e)
        return {"sessions": []}


@router.post("/sessions")
async def create_session(user: dict = Depends(get_current_user)):
    """Create a new chat session."""
    db = await get_db()
    session_id = uuid.uuid4()
    try:
        user_uuid = parse_uuid(user["id"])
        await ensure_profile(db, user_uuid, user.get("email", "dev@donna.local"))
        row = await db.fetchrow(
            "INSERT INTO sessions (id, user_id, title) VALUES ($1, $2, $3) RETURNING *",
            session_id, user_uuid, "New Conversation",
        )
        if row is None:
            row = {"id": str(session_id), "user_id": str(user_uuid),
                   "title": "New Conversation", "metadata": {}}
        return {"session": row}
    except Exception as e:
        logger.error("Failed to create session: {}", e)
        return {"session": {"id": str(session_id), "title": "New Conversation"}}


@router.get("/sessions/{session_id}/messages")
async def get_messages(
    session_id: str,
    limit: int = 50,
    user_id: str | None = None,
    user: dict = Depends(get_current_user),
):
    """Get messages for a session (scoped to the recognized user), oldest first."""
    db = await get_db()
    try:
        rows = await db.fetch(
            "SELECT * FROM messages WHERE session_id = $1 AND user_id = $2 "
            "ORDER BY created_at ASC LIMIT $3",
            parse_uuid(session_id), parse_uuid(_scoped_user_id(user_id, user)), limit,
        )
        return {"messages": rows}
    except Exception as e:
        logger.debug("get_messages failed: {}", e)
        return {"messages": []}
