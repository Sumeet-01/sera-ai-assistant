"""
S.E.R.A. OS — Chat Routes
Streaming chat via WebSocket and non-streaming POST endpoint.
"""

from __future__ import annotations

import json
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel
from loguru import logger

from backend.api.middleware import get_current_user
from backend.core.config import settings
from backend.core.database import get_database
from backend.utils.security import sanitize_input, detect_prompt_injection, error_response

router = APIRouter(tags=["chat"])


class ChatRequest(BaseModel):
    message: str
    session_id: str | None = None
    metadata: dict | None = None
    user_id: str | None = None  # For HTTP fallback in dev mode
    persona: str = "donna"
    language: str = "english"


class ChatResponse(BaseModel):
    response: str
    session_id: str
    metadata: dict


# ── WebSocket Connection Manager ─────────────────────────────────────────────

class ConnectionManager:
    """Manages WebSocket connections per user."""

    def __init__(self):
        self._connections: dict[str, WebSocket] = {}

    async def connect(self, user_id: str, ws: WebSocket) -> None:
        await ws.accept()
        self._connections[user_id] = ws
        logger.info("WebSocket connected: user={}", user_id[:8])

    def disconnect(self, user_id: str) -> None:
        self._connections.pop(user_id, None)
        logger.info("WebSocket disconnected: user={}", user_id[:8])

    async def send(self, user_id: str, data: dict) -> None:
        ws = self._connections.get(user_id)
        if ws:
            try:
                await ws.send_json(data)
            except Exception:
                self.disconnect(user_id)

    def get_connection(self, user_id: str) -> Optional[WebSocket]:
        return self._connections.get(user_id)


ws_manager = ConnectionManager()


# ── Chat Endpoint (Non-streaming) ────────────────────────────────────────────

@router.post("/chat")
async def chat(req: ChatRequest, user: dict = Depends(get_current_user)):
    """Non-streaming chat endpoint. Returns full response."""
    # Use user from auth, or fallback to request user_id (for dev HTTP fallback)
    user_id = user.get("id") if user else req.user_id
    if not user_id:
        raise HTTPException(status_code=401, detail="User identity required")
    session_id = req.session_id or str(uuid.uuid4())

    # Sanitize input
    message = sanitize_input(req.message)
    if not message:
        raise HTTPException(status_code=400, detail="Empty message")

    # Check for prompt injection
    if detect_prompt_injection(message):
        logger.warning("Prompt injection detected from user={}", user_id[:8])
        # Don't block, but log it — the LLM's system prompt handles defense

    # Save user message to database
    db = get_database()
    try:
        db.table("messages").insert({
            "session_id": session_id,
            "user_id": user_id,
            "role": "user",
            "content": message,
            "metadata": req.metadata or {},
        }).execute()
    except Exception as e:
        logger.error("Failed to save user message: {}", e)

    # Run through agent
    try:
        from backend.agents.sera_agent import run_agent
        result = await run_agent(
            user_id=user_id,
            session_id=session_id,
            message=message,
            persona=req.persona,
            language=req.language,
        )

        # Save assistant response
        try:
            db.table("messages").insert({
                "session_id": session_id,
                "user_id": user_id,
                "role": "assistant",
                "content": result["response"],
                "metadata": result.get("metadata", {}),
            }).execute()
        except Exception as e:
            logger.error("Failed to save assistant message: {}", e)

        return ChatResponse(
            response=result["response"],
            session_id=session_id,
            metadata=result.get("metadata", {}),
        )
    except Exception as e:
        logger.error("Agent error: {}", e)
        raise HTTPException(
            status_code=500,
            detail=error_response("AGENT_ERROR", str(e)),
        )


# ── Voices & Languages ─────────────────────────────────────────────────────

@router.get("/voices")
async def list_voices():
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

@router.get("/sessions")
async def list_sessions(user: dict = Depends(get_current_user)):
    """List user's chat sessions."""
    db = get_database()
    try:
        result = (
            db.table("sessions")
            .select("*")
            .eq("user_id", user["id"])
            .order("updated_at", desc=True)
            .limit(50)
            .execute()
        )
        return {"sessions": result.data}
    except Exception as e:
        return {"sessions": []}


@router.post("/sessions")
async def create_session(user: dict = Depends(get_current_user)):
    """Create a new chat session."""
    db = get_database()
    session_id = str(uuid.uuid4())
    try:
        session = {
            "id": session_id,
            "user_id": user["id"],
            "title": "New Conversation",
            "metadata": {},
        }
        db.table("sessions").insert(session).execute()
        return {"session": session}
    except Exception as e:
        logger.error("Failed to create session: {}", e)
        return {"session": {"id": session_id, "title": "New Conversation"}}


@router.get("/sessions/{session_id}/messages")
async def get_messages(
    session_id: str,
    limit: int = 50,
    user: dict = Depends(get_current_user),
):
    """Get messages for a session."""
    db = get_database()
    try:
        result = (
            db.table("messages")
            .select("*")
            .eq("session_id", session_id)
            .eq("user_id", user["id"])
            .order("created_at")
            .limit(limit)
            .execute()
        )
        return {"messages": result.data}
    except Exception as e:
        return {"messages": []}
