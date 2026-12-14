"""
S.E.R.A. OS — Redis Client
Working memory and session state via Redis with in-memory fallback.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from loguru import logger

from backend.core.config import settings


_redis_client = None
_fallback_store: Optional[dict] = None


async def get_redis():
    """Get Redis client with graceful fallback to in-memory dict."""
    global _redis_client, _fallback_store

    if _redis_client is not None:
        return _redis_client

    if not settings.redis_url:
        return _get_fallback()

    try:
        import redis.asyncio as aioredis
        _redis_client = aioredis.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=5,
        )
        # Test connection
        await _redis_client.ping()
        logger.success("Redis connected at {}", settings.redis_url)
        return _redis_client
    except Exception as e:
        logger.warning("Redis unavailable ({}), using in-memory fallback", e)
        _redis_client = None
        return _get_fallback()


def _get_fallback():
    """Get in-memory fallback store."""
    global _fallback_store
    if _fallback_store is None:
        _fallback_store = {}
        logger.info("In-memory fallback store initialized")
    return InMemoryRedis(_fallback_store)


class InMemoryRedis:
    """In-memory Redis-compatible interface for development."""

    def __init__(self, store: dict):
        self._store = store

    async def get(self, key: str) -> Optional[str]:
        return self._store.get(key)

    async def set(self, key: str, value: str, ex: int = None) -> None:
        self._store[key] = value

    async def delete(self, key: str) -> None:
        self._store.pop(key, None)

    async def exists(self, key: str) -> bool:
        return key in self._store

    async def keys(self, pattern: str = "*") -> list[str]:
        if pattern == "*":
            return list(self._store.keys())
        import fnmatch
        return [k for k in self._store.keys() if fnmatch.fnmatch(k, pattern)]

    async def hset(self, name: str, key: str = None, value: str = None, mapping: dict = None) -> None:
        if name not in self._store:
            self._store[name] = {}
        if mapping:
            self._store[name].update(mapping)
        elif key is not None:
            self._store[name][key] = value

    async def hget(self, name: str, key: str) -> Optional[str]:
        return self._store.get(name, {}).get(key)

    async def hgetall(self, name: str) -> dict:
        return self._store.get(name, {})

    async def hdel(self, name: str, *keys: str) -> None:
        if name in self._store:
            for k in keys:
                self._store[name].pop(k, None)

    async def expire(self, key: str, seconds: int) -> None:
        pass  # TTL not implemented in fallback

    async def ping(self) -> bool:
        return True

    async def close(self) -> None:
        pass


async def close_redis():
    """Close Redis connection."""
    global _redis_client
    if _redis_client is not None:
        try:
            await _redis_client.close()
        except Exception:
            pass
        _redis_client = None
