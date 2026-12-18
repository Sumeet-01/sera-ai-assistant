"""
S.E.R.A. OS — Working Memory
Redis-backed session context and active task state.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from loguru import logger

from backend.core.redis_client import get_redis


async def set_working_memory(user_id: str, key: str, value: Any, ttl: int = 3600) -> None:
    """Store a value in working memory (expires after TTL)."""
    redis = await get_redis()
    full_key = f"sera:working:{user_id}:{key}"
    await redis.set(full_key, json.dumps(value), ex=ttl)


async def get_working_memory(user_id: str, key: str) -> Optional[Any]:
    """Retrieve a value from working memory."""
    redis = await get_redis()
    full_key = f"sera:working:{user_id}:{key}"
    data = await redis.get(full_key)
    if data:
        return json.loads(data)
    return None


async def clear_working_memory(user_id: str) -> None:
    """Clear all working memory for a user."""
    redis = await get_redis()
    keys = await redis.keys(f"sera:working:{user_id}:*")
    for key in keys:
        await redis.delete(key)


async def set_session_context(user_id: str, session_id: str, context: dict) -> None:
    """Store the current session context."""
    await set_working_memory(user_id, f"session:{session_id}", context, ttl=7200)


async def get_session_context(user_id: str, session_id: str) -> Optional[dict]:
    """Retrieve the current session context."""
    return await get_working_memory(user_id, f"session:{session_id}")
