"""
S.E.R.A. OS — Backend Test Suite
Unit + integration tests for safety, tools, memory, agent, API.
Run: ./backend/.venv/bin/python -m pytest backend/tests/ -q
Requires: Postgres, Redis, Qdrant, Ollama running (integration tests
skip gracefully when unavailable).
"""

from __future__ import annotations

import uuid

import pytest

from backend.core.safety import (
    ACTION_RISK_MAP,
    ExecutionMode,
    RiskLevel,
    SafetyManager,
    safety_manager,
)


@pytest.fixture(autouse=True)
def _reset_singletons():
    """Reset loop-bound singletons so each test gets a fresh event loop."""
    import asyncio
    yield
    async def _close():
        import backend.core.postgres as pg
        try:
            await pg.close_pg_pool()
        except Exception:
            pass
        finally:
            pg._pool = None
            pg._db_instance = None
        try:
            import backend.core.redis_client as rc
            await rc.close_redis()
        except Exception:
            pass
        finally:
            rc._redis_client = None
        try:
            import backend.memory.semantic as sem
            sem._qdrant_client = None
        except Exception:
            pass
    try:
        asyncio.run(_close())
    except RuntimeError:
        import backend.core.postgres as pg
        pg._pool = None
        pg._db_instance = None


# ── Safety ────────────────────────────────────────────────────────────────

def test_risk_map_covers_registry_tools():
    from backend.agents.tool_registry import TOOLS
    for name in TOOLS:
        assert name in ACTION_RISK_MAP, f"tool '{name}' missing risk classification"


def test_requires_approval_supervised():
    m = SafetyManager()
    m.set_mode(ExecutionMode.SUPERVISED)
    assert m.requires_approval("terminal_command") is True
    assert m.requires_approval("execute_skill") is True
    assert m.requires_approval("web_search") is False
    assert m.requires_approval("read_file") is False


def test_requires_approval_autopilot_and_lockdown():
    m = SafetyManager()
    m.set_mode(ExecutionMode.AUTOPILOT)
    assert m.requires_approval("terminal_command") is False
    assert m.requires_approval("execute_skill") is True  # critical always gates
    m.set_mode(ExecutionMode.LOCKDOWN)
    assert m.requires_approval("web_search") is True


def test_approval_lifecycle():
    m = SafetyManager()
    a = m.request_approval("terminal_command", {"command": "ls"}, "list files")
    assert a["status"] == "pending"
    assert m.approve(a["id"]) is True
    assert m.get_pending_approvals() == []
    b = m.request_approval("terminal_command", {"command": "ls"}, "list files")
    assert m.deny(b["id"]) is True
    assert m.get_pending_approvals() == []


def test_macro_always_gated():
    m = SafetyManager()
    for mode in (ExecutionMode.SUPERVISED, ExecutionMode.AUTOPILOT):
        m.set_mode(mode)
        assert m.requires_approval("execute_skill") is True


# ── Tool registry ─────────────────────────────────────────────────────────

def test_registry_schemas_valid():
    from backend.agents.tool_registry import list_tools
    schemas = list_tools()
    assert len(schemas) >= 10
    for s in schemas:
        fn = s["function"]
        assert fn["name"]
        assert fn["description"]
        assert fn["parameters"].get("type") == "object"


@pytest.mark.asyncio
async def test_unknown_tool_envelope():
    from backend.agents.tool_registry import run_tool
    r = await run_tool("no_such_tool", {}, "00000000-0000-0000-0000-000000000001")
    assert r.ok is False
    assert "Unknown tool" in (r.error or "")


@pytest.mark.asyncio
async def test_high_risk_tool_needs_approval():
    from backend.agents.tool_registry import run_tool
    safety_manager.set_mode(ExecutionMode.SUPERVISED)
    r = await run_tool("terminal_command", {"command": "echo hi"},
                       "00000000-0000-0000-0000-000000000001")
    assert r.ok is False
    assert r.needs_approval is True
    assert r.approval_id


@pytest.mark.asyncio
async def test_low_risk_tool_executes():
    from backend.agents.tool_registry import run_tool
    r = await run_tool("list_directory", {"path": "backend/agents"},
                       "00000000-0000-0000-0000-000000000001")
    assert r.ok is True
    assert r.elapsed_ms >= 0


@pytest.mark.asyncio
async def test_forget_memory_tool():
    from backend.agents.tool_registry import run_tool
    from backend.core.postgres import get_db
    # Isolated user so the test never touches real dev-user facts.
    uid = str(uuid.uuid4())
    marker = f"forget-me-{uuid.uuid4()}"
    from backend.core.postgres import get_db as _gdb
    _db = await _gdb()
    await _db.execute(
        "INSERT INTO profiles (id, display_name) VALUES ($1, $2) ON CONFLICT (id) DO NOTHING",
        uid, "test",
    )
    r = await run_tool("write_memory", {"content": marker, "category": "fact"}, uid)
    assert r.ok is True
    r = await run_tool("delete_memory", {"query": marker}, uid)
    assert r.ok is True
    assert "Forgot" in str(r.data)
    db = await get_db()
    rows = await db.fetch(
        "SELECT content FROM memory_facts WHERE user_id = $1 AND content = $2", uid, marker,
    )
    assert rows == []


# ── Macro safety ──────────────────────────────────────────────────────────

def test_skill_safety_blocks_dangerous():
    from backend.automation.macro import _check_skill_safety
    bad = "import os\ndef execute():\n    os.system('rm -rf /')"
    assert _check_skill_safety(bad) is not None
    bad2 = "import socket\ndef execute():\n    pass"
    assert _check_skill_safety(bad2) is not None
    good = "import pyautogui\ndef execute():\n    pyautogui.moveTo(10, 10)"
    assert _check_skill_safety(good) is None


# ── Agent helpers ─────────────────────────────────────────────────────────

def test_parse_uuid_fallback():
    from backend.agents.sera_agent import _parse_uuid
    assert str(_parse_uuid("00000000-0000-0000-0000-000000000001")) == "00000000-0000-0000-0000-000000000001"
    assert str(_parse_uuid("not-a-uuid")) == "00000000-0000-0000-0000-000000000000"
    assert str(_parse_uuid("dev-user")) == "00000000-0000-0000-0000-000000000000"


def test_build_prompt_unified():
    from backend.agents.sera_agent import SeraState, build_prompt
    state = SeraState(
        user_id="00000000-0000-0000-0000-000000000001",
        session_id="00000000-0000-0000-0000-000000000002",
        message="hello",
    )
    state.retrieved_context = [
        {"type": "semantic", "content": "User likes Finucity"},
        {"type": "episodic", "role": "user", "content": "hi"},
        {"type": "episodic", "role": "assistant", "content": "hello"},
    ]
    system, messages = build_prompt(state)
    assert "Finucity" in system
    assert messages[-1] == {"role": "user", "content": "hello"}
    assert len(messages) == 3


def test_select_model_covers_intents():
    from backend.agents.sera_agent import select_model
    for intent in ("chat", "task", "memory_query", "code", "automation", "perception", "unknown"):
        assert select_model(intent)


# ── Memory ────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_memory_lifecycle_postgres():
    """SAVE → RETRIEVE → DELETE → VERIFY ABSENT via Postgres memory_facts."""
    from backend.core.postgres import get_db
    db = await get_db()
    # Isolated user so the test never touches real dev-user facts.
    uid = str(uuid.uuid4())
    await db.execute(
        "INSERT INTO profiles (id, display_name) VALUES ($1, $2) ON CONFLICT (id) DO NOTHING",
        uid, "test",
    )
    content = f"test-fact-{uuid.uuid4()}"
    row = await db.insert("memory_facts", {
        "user_id": uid, "category": "fact", "content": content, "confidence": 1.0,
    })
    assert row is not None
    rows = await db.fetch(
        "SELECT content FROM memory_facts WHERE user_id = $1 AND content = $2", uid, content,
    )
    assert any(r["content"] == content for r in rows)
    await db.execute("DELETE FROM memory_facts WHERE user_id = $1 AND content = $2", uid, content)
    rows = await db.fetch(
        "SELECT content FROM memory_facts WHERE user_id = $1 AND content = $2", uid, content,
    )
    assert rows == []


# ── API ───────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_health_endpoint():
    from fastapi.testclient import TestClient
    from backend.main import app
    with TestClient(app) as client:
        r = client.get("/health")
        assert r.status_code == 200
        data = r.json()
        assert data["status"] == "ok"
        assert "services" in data


@pytest.mark.asyncio
async def test_chat_validation():
    from fastapi.testclient import TestClient
    from backend.main import app
    with TestClient(app) as client:
        r = client.post("/api/v1/chat", json={"message": "", "session_id": str(uuid.uuid4())})
        assert r.status_code in (400, 401, 422)
