"""
Donna OS — Backend Test Suite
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
    from backend.agents.donna_agent import _parse_uuid
    assert str(_parse_uuid("00000000-0000-0000-0000-000000000001")) == "00000000-0000-0000-0000-000000000001"
    assert str(_parse_uuid("not-a-uuid")) == "00000000-0000-0000-0000-000000000000"
    assert str(_parse_uuid("dev-user")) == "00000000-0000-0000-0000-000000000000"


def test_build_prompt_unified():
    from backend.agents.donna_agent import DonnaState, build_prompt
    state = DonnaState(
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
    from backend.agents.donna_agent import select_model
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


# ── Approval resume (audit fix) ─────────────────────────────────────────────

@pytest.mark.asyncio
async def test_approval_resume_executes_tool():
    """Gated tool → full-UUID approval → consume → forced run executes."""
    from backend.agents.tool_registry import run_tool
    safety_manager.set_mode(ExecutionMode.SUPERVISED)
    try:
        gated = await run_tool("terminal_command", {"command": "echo approved-ok"},
                               "00000000-0000-0000-0000-000000000001")
        assert gated.needs_approval is True
        assert gated.approval_id and len(gated.approval_id) == 36  # full UUID, not truncated
        assert gated.approval["id"] == gated.approval_id
        assert safety_manager.get_approval(gated.approval_id) is not None

        consumed = safety_manager.consume_approval(gated.approval_id, "approved")
        assert consumed is not None
        assert consumed["action_type"] == "terminal_command"
        # Single-use: the same id cannot be consumed twice.
        assert safety_manager.consume_approval(gated.approval_id, "approved") is None

        ran = await run_tool("terminal_command", consumed["action_detail"],
                             "00000000-0000-0000-0000-000000000001",
                             approval_granted=True)
        assert ran.ok is True
        assert "approved-ok" in str(ran.data)
    finally:
        safety_manager.set_mode(ExecutionMode.SUPERVISED)


@pytest.mark.asyncio
async def test_approval_deny_discards_pending():
    from backend.agents.tool_registry import run_tool
    safety_manager.set_mode(ExecutionMode.SUPERVISED)
    gated = await run_tool("terminal_command", {"command": "echo nope"},
                           "00000000-0000-0000-0000-000000000001")
    assert gated.needs_approval is True
    consumed = safety_manager.consume_approval(gated.approval_id, "denied")
    assert consumed is not None
    assert safety_manager.get_approval(gated.approval_id) is None
    assert safety_manager.consume_approval(gated.approval_id, "approved") is None


def test_terminal_safety_metachars_and_secrets():
    from backend.automation.terminal import is_command_safe
    assert is_command_safe("ls -la") is True
    assert is_command_safe("ls; echo pwned") is False       # chained command
    assert is_command_safe("ls | head") is False           # pipe
    assert is_command_safe("cat ~/.env") is False          # secret file
    assert is_command_safe("env") is False                 # would leak keys
    assert is_command_safe("echo $(whoami)") is False      # substitution


# ── Optional API token auth ─────────────────────────────────────────────────

def test_api_token_required_when_configured():
    from fastapi.testclient import TestClient
    from backend.core.config import settings
    from backend.main import app

    settings.donna_api_token = "test-token-123"
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            assert client.get("/api/v1/voices").status_code == 401
            assert client.get(
                "/api/v1/voices", headers={"Authorization": "Bearer wrong"}
            ).status_code == 401
            assert client.get(
                "/api/v1/voices", headers={"Authorization": "Bearer test-token-123"}
            ).status_code == 200
            assert client.get("/api/v1/memory/facts").status_code == 401
    finally:
        settings.donna_api_token = ""


# ── Single persona (Donna) + Hinglish only ──────────────────────────────────

def test_single_persona_hinglish_only():
    from backend.core.personas import (
        LANGUAGES, PERSONAS, get_language, get_persona, resolve_voice,
    )
    assert list(PERSONAS) == ["donna"]
    assert list(LANGUAGES) == ["hinglish"]
    # Any legacy/other selection collapses to Donna + Hinglish.
    assert get_persona("jarvis")["label"] == "DONNA"
    assert get_persona("edith")["label"] == "DONNA"
    assert get_language("english")["label"] == "Hinglish"
    assert get_language("hindi")["label"] == "Hinglish"
    assert resolve_voice("jarvis", "english") == ("hf_beta", "hi", 1.0)
    assert resolve_voice(None, None) == ("hf_beta", "hi", 1.0)


def test_hinglish_transliteration_for_tts():
    from backend.perception.hinglish import hinglish_to_devanagari
    assert hinglish_to_devanagari("Namaste, mera naam Sumeet hai.") == \
        "नमस्ते, मेरा नाम सुमीत है."
    assert hinglish_to_devanagari("Sundar rang dekho") == "सुंदर रंग देखो"
    assert hinglish_to_devanagari("Mera number 5 hai") == "मेरा नंबर पाँच है"
    assert hinglish_to_devanagari("Thank you so much") == "थैंक यू सो मच"
    assert hinglish_to_devanagari("Mujhe chai chahiye") == "मुझे चाय चाहिए"
    # Existing Devanagari passes through untouched.
    assert hinglish_to_devanagari("नमस्ते दुनिया") == "नमस्ते दुनिया"


def test_voices_endpoint_single_persona():
    from fastapi.testclient import TestClient
    from backend.main import app
    with TestClient(app) as client:
        d = client.get("/api/v1/voices").json()
        assert [v["id"] for v in d["voices"]] == ["donna"]
        assert [l["id"] for l in d["languages"]] == ["hinglish"]


# ── Hindi TTS engine priority (Lekha > Kokoro on macOS) + cache ─────────────

def _fake_tone_wav() -> bytes:
    import io
    import numpy as np
    import soundfile as sf
    buf = io.BytesIO()
    sf.write(buf, (np.sin(np.arange(11025) * 0.05) * 0.3).astype("float32"), 22050, format="WAV")
    return buf.getvalue()


def _edge_down(monkeypatch, v):
    async def _raise(text, lang="hi", **kw):
        raise RuntimeError("edge unavailable (stubbed)")
    monkeypatch.setattr(v, "generate_edge_speech", _raise)
    monkeypatch.setattr(v, "edge_is_blocked", lambda: False)
    monkeypatch.setattr(v, "block_edge", lambda seconds=60: None)
    monkeypatch.setattr(v.settings, "tts_engine", "auto", raising=False)
    monkeypatch.setattr(v.settings, "donna_production_mode", True, raising=False)


def test_hindi_tts_prefers_macos_lekha_and_caches(monkeypatch):
    import asyncio
    from backend.perception import voice as v

    _edge_down(monkeypatch, v)
    fake = _fake_tone_wav()
    calls = []
    monkeypatch.setattr(v, "_macos_say_fallback",
                        lambda text, lang="en-us": calls.append(text) or fake)
    monkeypatch.setattr(v.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(v, "get_tts_model",
                        lambda: (_ for _ in ()).throw(AssertionError("Kokoro must not run")))
    v._phrase_cache.clear()

    out = asyncio.run(v.generate_speech("नमस्ते सुमीत", voice="hf_beta", lang="hi"))
    assert out == fake and len(calls) == 1
    # Second identical phrase is served from cache — no re-synthesis.
    out2 = asyncio.run(v.generate_speech("नमस्ते सुमीत", voice="hf_beta", lang="hi"))
    assert out2 == fake and len(calls) == 1


def test_hindi_tts_falls_back_to_kokoro_when_lekha_silent(monkeypatch):
    import asyncio
    import numpy as np
    from backend.perception import voice as v

    _edge_down(monkeypatch, v)
    monkeypatch.setattr(v, "_macos_say_fallback",
                        lambda text, lang="en-us": v._silence_wav(0.5))
    monkeypatch.setattr(v.platform, "system", lambda: "Darwin")

    class FakeKokoro:
        def create(self, text, voice="hf_beta", speed=1.0, lang="hi"):
            return (np.sin(np.arange(22050) * 0.05) * 0.3).astype("float32"), 22050

    monkeypatch.setattr(v, "get_tts_model", lambda: FakeKokoro())
    v._phrase_cache.clear()
    out = asyncio.run(v.generate_speech("धन्यवाद", voice="hf_beta", lang="hi"))
    assert not v._wav_is_silence(out)


def test_edge_neural_preferred_for_hindi(monkeypatch):
    """Donna's voice: Edge Neural female (Swara) is tried first."""
    import asyncio
    from backend.perception import voice as v

    fake = _fake_tone_wav()
    calls = []

    async def fake_edge(text, lang="hi", **kw):
        calls.append((text, lang))
        return fake

    monkeypatch.setattr(v, "generate_edge_speech", fake_edge)
    monkeypatch.setattr(v, "edge_is_blocked", lambda: False)
    monkeypatch.setattr(v.settings, "tts_engine", "auto", raising=False)
    monkeypatch.setattr(v.settings, "donna_production_mode", True, raising=False)
    monkeypatch.setattr(v, "_macos_say_fallback",
                        lambda text, lang="en-us": (_ for _ in ()).throw(AssertionError("Lekha must not run")))
    v._phrase_cache.clear()

    out = asyncio.run(v.generate_speech("नमस्ते सुमीत", voice="hf_beta", lang="hi"))
    assert out == fake
    assert calls == [("नमस्ते सुमीत", "hi")]


def test_edge_failure_blocks_circuit_and_falls_back(monkeypatch):
    import asyncio
    from backend.perception import voice as v

    fake = _fake_tone_wav()
    blocked: list[float] = []

    async def raising_edge(text, lang="hi", **kw):
        raise RuntimeError("edge down")

    monkeypatch.setattr(v, "generate_edge_speech", raising_edge)
    monkeypatch.setattr(v, "edge_is_blocked", lambda: False)
    monkeypatch.setattr(v, "block_edge", lambda seconds=60: blocked.append(seconds))
    monkeypatch.setattr(v.settings, "tts_engine", "auto", raising=False)
    monkeypatch.setattr(v.settings, "donna_production_mode", True, raising=False)
    monkeypatch.setattr(v, "_macos_say_fallback", lambda text, lang="en-us": fake)
    monkeypatch.setattr(v.platform, "system", lambda: "Darwin")
    v._phrase_cache.clear()

    out = asyncio.run(v.generate_speech("धन्यवाद", voice="hf_beta", lang="hi"))
    assert out == fake
    assert blocked == [60]


# ── Hex STT engine (preferred, faster-whisper fallback) ─────────────────────

def test_hex_stt_preferred(monkeypatch):
    import asyncio
    from backend.perception import voice as v

    monkeypatch.setattr(v.settings, "stt_engine", "hex", raising=False)
    monkeypatch.setattr(v, "_transcribe_with_hex", lambda data, lang: "नमस्ते दुनिया")
    monkeypatch.setattr(v, "get_stt_model",
                        lambda: (_ for _ in ()).throw(AssertionError("whisper must not run")))
    out = asyncio.run(v.transcribe_audio(b"fake-audio", "hi"))
    assert out["status"] == "ok"
    assert out["text"] == "नमस्ते दुनिया"
    assert out["engine"] == "hex"


def test_hex_stt_fallback_to_whisper(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from backend.perception import voice as v

    monkeypatch.setattr(v.settings, "stt_engine", "hex", raising=False)

    def boom(data, lang):
        raise RuntimeError("hex unavailable")

    monkeypatch.setattr(v, "_transcribe_with_hex", boom)

    class FakeWhisper:
        def transcribe(self, audio_io, beam_size=5, language=None):
            return ([SimpleNamespace(text=" fallback hi ")],
                    SimpleNamespace(language="hi", language_probability=0.99))

    monkeypatch.setattr(v, "get_stt_model", lambda: FakeWhisper())
    out = asyncio.run(v.transcribe_audio(b"fake-audio", "hi"))
    assert out["status"] == "ok"
    assert out["text"] == "fallback hi"
    assert out["engine"] == "faster-whisper"


def test_hex_output_parsing(monkeypatch):
    import json
    import subprocess as _sp
    from backend.perception import voice as v

    monkeypatch.setattr(v.shutil, "which", lambda name: "/opt/homebrew/bin/hex")

    def fake_run(args, **kw):
        assert args[1] == "transcribe" and "--json" in args
        return _sp.CompletedProcess(args, 0, stdout=json.dumps({"text": " हेलो दुनिया "}), stderr="")

    monkeypatch.setattr(v.subprocess, "run", fake_run)
    assert v._transcribe_with_hex(b"RIFFxxxx", "hi") == "हेलो दुनिया"
    # Plain-text stdout also accepted.
    monkeypatch.setattr(v.subprocess, "run",
                        lambda args, **kw: _sp.CompletedProcess(args, 0, stdout="plain text", stderr=""))
    assert v._transcribe_with_hex(b"RIFFxxxx", "hi") == "plain text"


# ── Output safety: profanity guard, feminine grammar, greetings, search ────

def test_profanity_filter():
    from backend.utils.security import contains_profanity, remove_profanity
    assert contains_profanity("Kaise madarchod hain aaj?")
    assert contains_profanity("you motherfucker")
    assert contains_profanity("bhenchod")
    assert remove_profanity("Kaise madarchod hain aaj?") == "Kaise *** hain aaj?"
    assert remove_profanity("Namaste Sumeet, aap kaise hain?") == "Namaste Sumeet, aap kaise hain?"
    # Word boundaries: innocent substrings survive.
    assert not contains_profanity("classroom mein padhai hoti hai")


def test_feminine_self_grammar_and_clean_final():
    from backend.agents.donna_agent import clean_final_response
    out = clean_final_response("Main Google par search karta hoon aur bata sakta hoon.")
    assert "karti hoon" in out and "sakti hoon" in out
    out2 = clean_final_response("Namaste Sumeet, kaise madarchod ho?")
    assert "madarchod" not in out2.lower()


def test_greeting_fast_path():
    from backend.agents.donna_agent import _greeting_reply
    g = _greeting_reply("kya hal chal")
    assert g is not None
    # Owner default: tum-form, warm, no generic 'help kar sakti hoon' closer.
    assert "aap" not in g.lower()
    assert "kya kar sakti hoon" not in g.lower()
    assert _greeting_reply("namaste donna") is not None
    # Memory questions still go to the LLM (needs retrieved context).
    assert _greeting_reply("namaste donna mera naam kya hai") is None
    assert _greeting_reply("aaj mausam kaisa hai") is None


def test_explicit_search_detection():
    from backend.agents.donna_agent import _explicit_search_query
    assert _explicit_search_query("Aaj mausam kaisa hai, search karke batao?") is not None
    assert "weather" in _explicit_search_query("aaj ka mausam kaisa hai")
    assert _explicit_search_query("tum kaun ho") is None
    assert _explicit_search_query("mera naam kya hai") is None


# ── Gemini brain (primary LLM when GEMINI_API_KEY set) ──────────────────────

def test_gemini_conversions_and_chat():
    import asyncio
    import json as _json

    import httpx

    from backend.core.gemini_client import (
        GeminiClient, parse_gemini_response, to_gemini_contents, tools_to_gemini,
    )

    contents = to_gemini_contents([
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "yo"},
    ])
    assert contents == [
        {"role": "user", "parts": [{"text": "hi"}]},
        {"role": "model", "parts": [{"text": "yo"}]},
    ]

    decl = tools_to_gemini([{"type": "function", "function": {
        "name": "web_search", "description": "d",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}},
    }}])
    assert decl[0]["functionDeclarations"][0]["parameters"]["type"] == "OBJECT"

    parsed = parse_gemini_response({"candidates": [{"content": {"parts": [
        {"functionCall": {"name": "web_search", "args": {"query": "mausam"}}},
    ]}}]})
    tc = parsed["message"]["tool_calls"][0]["function"]
    assert tc["name"] == "web_search" and tc["arguments"] == {"query": "mausam"}

    def handler(request):
        body = _json.loads(request.content)
        assert body["contents"][0]["parts"][0]["text"] == "hi"
        assert request.headers.get("x-goog-api-key") == "test-key"
        return httpx.Response(200, json={"candidates": [
            {"content": {"parts": [{"text": "Namaste Sumeet"}]}}
        ]})

    client = GeminiClient(api_key="test-key", transport=httpx.MockTransport(handler))
    out = asyncio.run(client.chat(model="qwen2.5:7b", messages=[{"role": "user", "content": "hi"}]))
    assert out["message"]["content"] == "Namaste Sumeet"
    asyncio.run(client.close())


def test_factory_selects_gemini_when_key_set(monkeypatch):
    import backend.core.ollama_client as oc

    monkeypatch.setattr(oc, "_ollama_client", None)
    monkeypatch.setattr(oc.settings, "gemini_api_key", "test-key", raising=False)
    client = oc.get_ollama()
    assert type(client).__name__ == "GeminiClient"


def test_roman_script_rule_prompt_and_enforcement():
    """Owner rule: Hindi words always in Romanized English script,
    never Devanagari — in the prompt AND enforced deterministically."""
    import re

    from backend.agents.donna_agent import clean_final_response
    from backend.core.personas import LANGUAGES, PERSONAS
    from backend.perception.hinglish import devanagari_to_roman

    assert "Romanized English script" in PERSONAS["donna"]["style"]
    assert "never in Devanagari" in PERSONAS["donna"]["style"]
    assert "Romanized English script" in LANGUAGES["hinglish"]["instruction"]

    assert devanagari_to_roman("मेरा नाम सुमीत है") == "mera naam sumeet hai"
    assert devanagari_to_roman("ठीक है, मैं रिमाइंड कर दूंगी") == \
        "theek hai, main remind kar doongi"
    assert devanagari_to_roman("already roman text") == "already roman text"

    cleaned = clean_final_response("ठीक है सुमीत, मैं रिमाइंड कर दूंगी।")
    assert not re.search(r"[\u0900-\u097F]", cleaned)
    assert cleaned.startswith("theek hai sumeet")


def test_memory_facts_routes_respond():
    """REST memory routes are served by the unified Postgres layer
    (empty-but-well-formed when Postgres is unavailable)."""
    from fastapi.testclient import TestClient
    from backend.main import app
    with TestClient(app) as client:
        r = client.get("/api/v1/memory/facts")
        assert r.status_code == 200
        assert "facts" in r.json() and "count" in r.json()
        r = client.post("/api/v1/memory/facts", json={"category": "fact", "content": ""})
        assert r.status_code == 400
        r = client.post("/api/v1/memory/search", json={"query": "anything"})
        assert r.status_code == 200
        assert "results" in r.json()
