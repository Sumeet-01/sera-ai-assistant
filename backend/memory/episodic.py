"""
S.E.R.A. OS — Episodic Memory
PostgreSQL (Supabase) episodic log for message history.
"""

from __future__ import annotations

from loguru import logger

from backend.core.database import get_database


async def save_episode(
    user_id: str,
    session_id: str,
    role: str,
    content: str,
    metadata: dict = None,
) -> None:
    """Save a message to episodic memory."""
    db = get_database()
    try:
        db.table("messages").insert({
            "session_id": session_id,
            "user_id": user_id,
            "role": role,
            "content": content,
            "metadata": metadata or {},
        }).execute()
    except Exception as e:
        logger.error("Failed to save episode: {}", e)


async def get_recent_episodes(
    user_id: str,
    session_id: str = None,
    limit: int = 20,
) -> list[dict]:
    """Retrieve recent episodes (messages) for context."""
    db = get_database()
    try:
        query = db.table("messages").select("*").eq("user_id", user_id)
        if session_id:
            query = query.eq("session_id", session_id)
        result = query.order("created_at", desc=True).limit(limit).execute()
        return list(reversed(result.data)) if result.data else []
    except Exception as e:
        logger.error("Failed to get episodes: {}", e)
        return []


async def get_session_summary(user_id: str, session_id: str) -> str:
    """Get a summary of a session's messages."""
    episodes = await get_recent_episodes(user_id, session_id, limit=50)
    if not episodes:
        return "No messages in this session."

    messages = [f"[{e.get('role', 'unknown')}]: {e.get('content', '')[:100]}" for e in episodes]
    return "\n".join(messages)
