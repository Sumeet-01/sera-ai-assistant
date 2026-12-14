"""
S.E.R.A. OS — Local PostgreSQL Client
Async PostgreSQL access using asyncpg.
Falls back to in-memory mock if unavailable.
"""

from __future__ import annotations

from typing import Any, Optional
import json

from loguru import logger

from backend.core.config import settings


# ── Async PostgreSQL Pool ────────────────────────────────────────────────────

_pool = None


async def get_pg_pool():
    """Get or create the asyncpg connection pool."""
    global _pool
    if _pool is not None:
        return _pool

    try:
        import asyncpg
        _pool = await asyncpg.create_pool(
            dsn=settings.postgres_url,
            min_size=2,
            max_size=10,
            command_timeout=30,
        )
        logger.success("PostgreSQL connected: {}", settings.postgres_url.split("@")[-1] if "@" in settings.postgres_url else "localhost")
        return _pool
    except Exception as e:
        logger.warning("PostgreSQL unavailable ({}), using in-memory fallback", e)
        return None


async def close_pg_pool():
    """Close the connection pool."""
    global _pool
    if _pool:
        await _pool.close()
        _pool = None


# ── Simple Query Interface ───────────────────────────────────────────────────

class PostgresDB:
    """Simplified interface for database operations."""

    def __init__(self, pool):
        self._pool = pool

    async def fetch(self, query: str, *args) -> list[dict]:
        """Execute a query and return rows as dicts."""
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(query, *args)
            return [dict(row) for row in rows]

    async def fetchrow(self, query: str, *args) -> dict | None:
        """Execute a query and return a single row as dict."""
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(query, *args)
            return dict(row) if row else None

    async def fetchval(self, query: str, *args) -> Any:
        """Execute a query and return a single value."""
        async with self._pool.acquire() as conn:
            return await conn.fetchval(query, *args)

    async def execute(self, query: str, *args) -> str:
        """Execute a query without returning rows."""
        async with self._pool.acquire() as conn:
            return await conn.execute(query, *args)

    async def insert(self, table: str, data: dict) -> dict | None:
        """Insert a row and return it."""
        columns = ", ".join(data.keys())
        placeholders = ", ".join(f"${i+1}" for i in range(len(data)))
        query = f"INSERT INTO {table} ({columns}) VALUES ({placeholders}) RETURNING *"
        return await self.fetchrow(query, *data.values())

    async def insert_many(self, table: str, rows: list[dict]) -> int:
        """Insert multiple rows."""
        if not rows:
            return 0
        columns = ", ".join(rows[0].keys())
        placeholders = ", ".join(f"${i+1}" for i in range(len(rows[0])))
        query = f"INSERT INTO {table} ({columns}) VALUES ({placeholders})"
        async with self._pool.acquire() as conn:
            await conn.executemany(query, [tuple(r.values()) for r in rows])
        return len(rows)


# ── In-Memory Fallback ───────────────────────────────────────────────────────

class MockPostgresDB:
    """In-memory fallback when PostgreSQL is unavailable."""

    def __init__(self):
        self._store: dict[str, list[dict]] = {}
        logger.info("Using in-memory database fallback")

    async def fetch(self, query: str, *args) -> list[dict]:
        return []

    async def fetchrow(self, query: str, *args) -> dict | None:
        return None

    async def fetchval(self, query: str, *args) -> Any:
        return None

    async def execute(self, query: str, *args) -> str:
        return "OK"

    async def insert(self, table: str, data: dict) -> dict | None:
        if table not in self._store:
            self._store[table] = []
        self._store[table].append(data)
        return data

    async def insert_many(self, table: str, rows: list[dict]) -> int:
        if table not in self._store:
            self._store[table] = []
        self._store[table].extend(rows)
        return len(rows)


# ── Factory ──────────────────────────────────────────────────────────────────

_db_instance: PostgresDB | MockPostgresDB | None = None


async def ensure_profile(db, user_id, email: str = "dev@sera.local",
                         display_name: str = "SERA User") -> None:
    """Idempotently create the profile row FK targets point at."""
    await db.execute(
        "INSERT INTO profiles (id, display_name, email) VALUES ($1, $2, $3) "
        "ON CONFLICT (id) DO NOTHING",
        user_id, display_name, email,
    )


async def get_db() -> PostgresDB | MockPostgresDB:
    """Get database instance. Creates pool on first call."""
    global _db_instance
    if _db_instance is not None:
        return _db_instance

    pool = await get_pg_pool()
    if pool:
        _db_instance = PostgresDB(pool)
    else:
        _db_instance = MockPostgresDB()
    return _db_instance
