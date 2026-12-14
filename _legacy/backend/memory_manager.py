"""
S.E.R.A — Memory Manager
Handles persistent memory using SQLite (async) + local markdown files.
Stores: conversation history, user preferences, health baselines, task logs.
"""

from __future__ import annotations
import aiosqlite
import json
import os
import asyncio
from datetime import datetime
from pathlib import Path
from loguru import logger
from backend.config import settings


DB_PATH = Path(settings.db_path)
MEMORY_DIR = Path(settings.memory_dir)


async def init_db() -> None:
    """Create all tables if they don't exist."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    MEMORY_DIR.mkdir(parents=True, exist_ok=True)

    async with aiosqlite.connect(DB_PATH) as db:
        await db.executescript("""
            CREATE TABLE IF NOT EXISTS conversations (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id  TEXT    NOT NULL,
                role        TEXT    NOT NULL,
                content     TEXT    NOT NULL,
                language    TEXT    DEFAULT 'hinglish',
                timestamp   TEXT    NOT NULL
            );

            CREATE TABLE IF NOT EXISTS health_log (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp       TEXT NOT NULL,
                emotion         TEXT,
                emotion_conf    REAL,
                heart_rate      INTEGER,
                eye_fatigue     REAL,
                stress_level    REAL,
                speech_energy   TEXT
            );

            CREATE TABLE IF NOT EXISTS task_log (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp   TEXT NOT NULL,
                task_type   TEXT NOT NULL,
                description TEXT,
                status      TEXT DEFAULT 'pending',
                result      TEXT
            );

            CREATE TABLE IF NOT EXISTS user_preferences (
                key     TEXT PRIMARY KEY,
                value   TEXT NOT NULL,
                updated TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_conv_session ON conversations (session_id);
            CREATE INDEX IF NOT EXISTS idx_health_ts    ON health_log (timestamp);
        """)
        await db.commit()
    logger.info("Database initialised at {}", DB_PATH)


# ── Conversation ──────────────────────────────────────────────────────────────

async def save_message(session_id: str, role: str, content: str, language: str = "hinglish") -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO conversations (session_id, role, content, language, timestamp) VALUES (?,?,?,?,?)",
            (session_id, role, content, language, datetime.utcnow().isoformat()),
        )
        await db.commit()


async def get_history(session_id: str, limit: int = 20) -> list[dict]:
    """Return last N messages for the session (oldest first)."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """SELECT role, content FROM conversations
               WHERE session_id = ?
               ORDER BY id DESC LIMIT ?""",
            (session_id, limit),
        )
        rows = await cursor.fetchall()
    return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]


async def clear_session(session_id: str) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM conversations WHERE session_id = ?", (session_id,))
        await db.commit()


# ── Health log ────────────────────────────────────────────────────────────────

async def save_health_snapshot(data: dict) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """INSERT INTO health_log
               (timestamp, emotion, emotion_conf, heart_rate, eye_fatigue, stress_level, speech_energy)
               VALUES (?,?,?,?,?,?,?)""",
            (
                datetime.utcnow().isoformat(),
                data.get("emotion", "neutral"),
                data.get("emotion_confidence", 0.0),
                data.get("heart_rate", 0),
                data.get("eye_fatigue", 0.0),
                data.get("stress_level", 0.0),
                data.get("speech_energy", "low"),
            ),
        )
        await db.commit()


async def get_health_trend(hours: int = 1) -> list[dict]:
    from datetime import timedelta
    cutoff = (datetime.utcnow() - timedelta(hours=hours)).isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM health_log WHERE timestamp > ? ORDER BY timestamp DESC",
            (cutoff,),
        )
        rows = await cur.fetchall()
    return [dict(r) for r in rows]


# ── User preferences ──────────────────────────────────────────────────────────

async def set_preference(key: str, value) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR REPLACE INTO user_preferences (key, value, updated) VALUES (?,?,?)",
            (key, json.dumps(value), datetime.utcnow().isoformat()),
        )
        await db.commit()


async def get_preference(key: str, default=None):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT value FROM user_preferences WHERE key = ?", (key,))
        row = await cur.fetchone()
    if row:
        return json.loads(row["value"])
    return default


# ── Task log ─────────────────────────────────────────────────────────────────

async def log_task(task_type: str, description: str, status: str = "pending", result: str = "") -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT INTO task_log (timestamp, task_type, description, status, result) VALUES (?,?,?,?,?)",
            (datetime.utcnow().isoformat(), task_type, description, status, result),
        )
        await db.commit()
        return cur.lastrowid


async def update_task(task_id: int, status: str, result: str = "") -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE task_log SET status = ?, result = ? WHERE id = ?",
            (status, result, task_id),
        )
        await db.commit()


# ── Markdown long-term memory ─────────────────────────────────────────────────

def save_note(filename: str, content: str) -> None:
    """Persist a Markdown note to the memory directory (long-term)."""
    path = MEMORY_DIR / filename
    path.write_text(content, encoding="utf-8")


def load_note(filename: str) -> str:
    path = MEMORY_DIR / filename
    if path.exists():
        return path.read_text(encoding="utf-8")
    return ""


def list_notes() -> list[str]:
    return [p.name for p in MEMORY_DIR.glob("*.md")]
