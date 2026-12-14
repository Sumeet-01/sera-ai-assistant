"""
S.E.R.A. OS — Supabase Database Client
Async Supabase client initialization with graceful fallback.
"""

from __future__ import annotations

from typing import Optional

from loguru import logger

from backend.core.config import settings


_supabase_client = None
_supabase_admin = None


def get_supabase_client():
    """Get the Supabase client (anon key — for user-scoped operations)."""
    global _supabase_client
    if _supabase_client is not None:
        return _supabase_client

    if not settings.supabase_url or not settings.supabase_anon_key:
        logger.warning("Supabase not configured — database operations will be mocked")
        return None

    try:
        from supabase import create_client
        _supabase_client = create_client(settings.supabase_url, settings.supabase_anon_key)
        logger.success("Supabase client initialized")
        return _supabase_client
    except Exception as e:
        logger.error("Failed to initialize Supabase client: {}", e)
        return None


def get_supabase_admin():
    """Get the Supabase admin client (service role key — for server-side operations)."""
    global _supabase_admin
    if _supabase_admin is not None:
        return _supabase_admin

    if not settings.supabase_url or not settings.supabase_service_role_key:
        logger.warning("Supabase admin not configured — using anon client fallback")
        return get_supabase_client()

    try:
        from supabase import create_client
        _supabase_admin = create_client(settings.supabase_url, settings.supabase_service_role_key)
        logger.success("Supabase admin client initialized")
        return _supabase_admin
    except Exception as e:
        logger.error("Failed to initialize Supabase admin client: {}", e)
        return None


class MockDatabase:
    """In-memory mock database for development without Supabase."""

    def __init__(self):
        self._tables: dict[str, list[dict]] = {
            "profiles": [],
            "sessions": [],
            "messages": [],
            "memory_facts": [],
            "procedures": [],
            "tasks": [],
        }
        logger.info("MockDatabase initialized — data will not persist across restarts")

    def table(self, name: str):
        return MockTable(self._tables.setdefault(name, []))


class MockTable:
    """Mock Supabase table for development."""

    def __init__(self, data: list[dict]):
        self._data = data
        self._filters: list[tuple] = []
        self._order_col: Optional[str] = None
        self._order_desc: bool = False
        self._limit_val: Optional[int] = None

    def select(self, columns: str = "*"):
        return self

    def insert(self, row: dict):
        import uuid
        if "id" not in row:
            row["id"] = str(uuid.uuid4())
        self._data.append(row)
        return self

    def update(self, values: dict):
        self._pending_update = values
        return self

    def delete(self):
        self._delete = True
        return self

    def eq(self, column: str, value):
        self._filters.append((column, value))
        return self

    def order(self, column: str, desc: bool = False):
        self._order_col = column
        self._order_desc = desc
        return self

    def limit(self, count: int):
        self._limit_val = count
        return self

    def execute(self):
        filtered = self._data
        for col, val in self._filters:
            filtered = [r for r in filtered if r.get(col) == val]

        if self._order_col:
            filtered.sort(key=lambda r: r.get(self._order_col, ""), reverse=self._order_desc)

        if self._limit_val:
            filtered = filtered[:self._limit_val]

        return type("Response", (), {"data": filtered, "count": len(filtered)})()


_mock_db: Optional[MockDatabase] = None


def get_database():
    """Get database client — real Supabase or mock fallback."""
    global _mock_db
    client = get_supabase_client()
    if client is not None:
        return client

    if _mock_db is None:
        _mock_db = MockDatabase()
    return _mock_db
