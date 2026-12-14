"""
S.E.R.A. OS — Memory Tools
Tool definitions for reading and writing agent memory.
"""

from __future__ import annotations

from loguru import logger


async def read_memory(user_id: str, query: str, memory_type: str = "semantic") -> list[dict]:
    """Read from SERA's memory stores."""
    try:
        if memory_type == "semantic":
            from backend.memory.semantic import search_semantic_memory
            return await search_semantic_memory(user_id=user_id, query=query, top_k=5)
        elif memory_type == "episodic":
            from backend.memory.episodic import get_recent_episodes
            return await get_recent_episodes(user_id=user_id, limit=5)
        else:
            return []
    except Exception as e:
        logger.error("Memory read error: {}", e)
        return []


async def write_memory(user_id: str, content: str, category: str) -> str:
    """Write a fact to SERA's semantic memory."""
    try:
        from backend.core.database import get_database
        db = get_database()
        db.table("memory_facts").insert({
            "user_id": user_id,
            "category": category,
            "content": content,
            "confidence": 1.0,
        }).execute()
        return f"Remembered: {content[:100]}"
    except Exception as e:
        logger.error("Memory write error: {}", e)
        return f"Failed to save memory: {e}"
