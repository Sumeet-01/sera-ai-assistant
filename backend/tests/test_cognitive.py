"""Advanced cognitive/memory/perf tests (spec Parts A–K).

Simulated level: fast paths must not call the LLM, extraction/feedback
detectors, preference + pattern learning, pronunciation pipeline
(dataset-driven), emotional context, proactive due lookup, working
memory, and perf percentiles. Live audio/GUI latency remains manual.
"""

import json
import uuid
from datetime import datetime, timedelta

import pytest

from backend.identity.store import DEV_USER_ID


@pytest.fixture(autouse=True)
def _reset_loop_singletons():
    """The TestClient perf test creates loop-bound httpx clients;
    drop the singleton so the next file recreates it in its own loop
    (mirrors test_donna's fixture)."""
    yield
    import backend.core.ollama_client as oc
    client = oc._ollama_client
    oc._ollama_client = None
    if client is not None:
        import asyncio

        async def _close():
            try:
                await client.close()
            except Exception:
                pass
        try:
            asyncio.run(_close())
        except Exception:
            pass


def _state(message="hello", user_id=DEV_USER_ID):
    from backend.agents.donna_agent import DonnaState
    return DonnaState(user_id=user_id, session_id=str(uuid.uuid4()), message=message)


# ── latency: deterministic fast path + heuristic intent ───────────────────────

async def test_greeting_skips_classify_and_retrieve(monkeypatch):
    """Baseline waste: a greeting previously paid LLM classify + semantic
    retrieval (~1.07s). Deterministic-first must skip both."""
    import backend.agents.donna_agent as da

    async def boom(*a, **k):
        raise AssertionError("must not be called for deterministic replies")

    monkeypatch.setattr(da, "classify_intent", boom)
    monkeypatch.setattr(da, "retrieve_context", boom)

    async def fake_persist(state):
        return None
    monkeypatch.setattr(da, "persist_conversation", fake_persist)

    r = await da.run_agent(DEV_USER_ID, str(uuid.uuid4()), "Hey Donna")
    assert "Sumeet" in r["response"]
    assert r["metadata"]["provider"] == "deterministic-greeting"


async def test_plain_chat_intent_skips_llm(monkeypatch):
    import backend.agents.donna_agent as da

    def no_llm():
        raise AssertionError("heuristic chat path must not load the LLM client")
    monkeypatch.setattr(da, "get_ollama", no_llm)
    assert await da.classify_intent(_state("tum kaisi ho, kya chal raha hai")) == "chat"


async def test_tool_plausible_intent_still_uses_llm(monkeypatch):
    import backend.agents.donna_agent as da

    class FakeOllama:
        async def generate(self, **kw):
            return "task"
    monkeypatch.setattr(da, "get_ollama", lambda: FakeOllama())
    assert await da.classify_intent(_state("web search karke mausam batao")) == "task"


def test_perf_percentiles_and_span():
    from backend.core.perf import PerfMonitor
    p = PerfMonitor()
    for v in [10, 20, 30, 40, 100]:
        p.record("x_ms", v)
    snap = p.snapshot()["x_ms"]
    assert snap["count"] == 5 and snap["p50_ms"] == 30 and snap["p95_ms"] == 100
    with p.span("y_ms"):
        pass
    assert p.snapshot()["y_ms"]["count"] == 1


# ── emotional context ─────────────────────────────────────────────────────────

def test_emotional_context_frustrated_and_neutral():
    from backend.emotion.context import analyze_emotional_context
    sid = str(uuid.uuid4())
    ctx = analyze_emotional_context("main bahut pareshan hoon, samajh nahi aa raha kya karun", sid)
    assert ctx["label"] == "frustrated" and ctx["guidance"]
    ctx2 = analyze_emotional_context("hello donna kaisi ho", str(uuid.uuid4()))
    assert ctx2["label"] == "neutral" and ctx2["guidance"] == ""


# ── preferences / patterns / graph ────────────────────────────────────────────

def test_bayesian_length_preference_and_rollback(tmp_path, monkeypatch):
    from backend.memory import preferences as prefs
    monkeypatch.setattr(prefs, "_PATH", tmp_path / "prefs.json")
    uid = str(uuid.uuid4())
    assert prefs.get_length_preference(uid)["preference"] == "balanced"
    prefs.update_length_feedback(uid, "shorter")
    out = prefs.update_length_feedback(uid, "shorter")
    assert out["preference"] == "shorter"
    assert prefs.rollback_last(uid) is True
    assert prefs.rollback_last(uid) is True
    assert prefs.get_length_preference(uid)["preference"] == "balanced"
    assert prefs.rollback_last(uid) is False


def test_patterns_require_three_observations(tmp_path, monkeypatch):
    from backend.memory import patterns as pats
    monkeypatch.setattr(pats, "_PATH", tmp_path / "patterns.json")
    uid = str(uuid.uuid4())
    pats.record_observation(uid, "late_night_work", 1.0, note="coding at 1am")
    pats.record_observation(uid, "late_night_work", 1.0, note="debug at 2am")
    assert pats.summarize_patterns(uid) == []          # 2 obs is not a habit
    pats.record_observation(uid, "late_night_work", 1.0, note="deploy at midnight")
    found = pats.summarize_patterns(uid)
    assert len(found) == 1 and found[0]["observations"] == 3
    assert found[0]["confidence"] > 0


def test_knowledge_graph_upsert_dedups_and_strengthens(tmp_path, monkeypatch):
    from backend.memory import graph
    monkeypatch.setattr(graph, "_PATH", tmp_path / "graph.json")
    uid = str(uuid.uuid4())
    e1 = graph.upsert_edge(uid, "Sumeet", "works_on", "DONNA OS", confidence=0.8)
    e2 = graph.upsert_edge(uid, "Sumeet", "works_on", "donna os", confidence=0.8)
    assert e2["confidence"] > e1["confidence"]
    assert len(graph.edges_for(uid)) == 1
    assert graph.related_for_query(uid, "DONNA OS ka status kya hai")
    assert graph.related_for_query(uid, "mausam kaisa hai") == []


# ── pronunciation ─────────────────────────────────────────────────────────────

def test_pronunciation_dataset():
    from backend.perception.pronunciation import full_speech_text_v2
    data = json.loads((__import__("pathlib").Path(__file__).resolve().parents[2]
                       / "docs" / "pronunciation-evaluation.json").read_text())
    for case in data["cases"]:
        spoken = full_speech_text_v2(case["input"], "devanagari")
        for frag in case["must_contain_devanagari"]:
            assert frag in spoken, (case["input"], spoken)


def test_segmented_speech_never_transliterates_english():
    """Regression (user-reported): 'code' must NOT become चोदे."""
    from backend.perception.pronunciation import classify_word, full_speech_text_v2
    out = full_speech_text_v2("tumhara code galat hai, debug karo", "devanagari")
    assert "code" in out and "debug" in out
    assert "चोदे" not in out and "देबुग" not in out
    assert "तुम्हारा" in out and "ग़लत" in out and "करो" in out
    assert classify_word("code") == "english"
    assert classify_word("authentication") == "english"
    assert classify_word("karo") == "hindi"
    assert classify_word("samajh") == "hindi"


def test_pronunciation_correction_persists(tmp_path, monkeypatch):
    from backend.perception import pronunciation as pron
    monkeypatch.setattr(pron, "_PATH", tmp_path / "pron.json")
    r = pron.upsert_correction("Donna", "Donaa")
    assert r["spoken_devanagari"] != pron.BUILTIN["donna"]
    assert r["spoken_devanagari"] in pron.full_speech_text("Donna preshan hai")


# ── memory extraction ─────────────────────────────────────────────────────────

def test_deterministic_extraction_preference_and_guards():
    from backend.memory.extraction import deterministic_extract
    cands = deterministic_extract("Mujhe dark emerald green color bahut pasand hai.")
    assert any(c["category"] == "preference" and "emerald" in c["normalized_value"] for c in cands)
    # Hypotheticals/jokes are never facts.
    assert deterministic_extract("Agar main bolun mujhe cricket pasand hai, suppose karo") == []
    # Sensitive-looking content is never auto-stored.
    assert deterministic_extract("Mujhe mera password bahut pasand hai, secrettoken1234567890") == []


def test_prospective_due_parsing():
    from backend.memory.extraction import deterministic_extract
    cands = deterministic_extract("Kal project submit karna hai")
    assert cands and cands[0]["category"] == "prospective"
    assert cands[0]["expiration_date"] is not None
    tomorrow = (datetime.now().date() + timedelta(days=1)).isoformat()
    assert cands[0]["expiration_date"].startswith(tomorrow)


def test_feedback_detection():
    from backend.memory.extraction import detect_feedback
    fbs = detect_feedback("Donna, itna explain mat karo, short mein batao")
    assert any(f["action"] == "shorter" for f in fbs)
    fbs2 = detect_feedback("Aisha ko Ayesha bolo, aise pronounce karo")
    assert any(f.get("term") == "Aisha" and f.get("spoken_roman") == "Ayesha" for f in fbs2)


def test_supersede_detection_on_preference_flip():
    from backend.memory.extraction import find_superseded
    existing = [{"id": "1", "content": "Pasand hai: dark emerald green color"}]
    out = find_superseded(existing, "Na-Pasand: dark emerald green color bilkul nahi", "preference")
    assert [r["id"] for r in out] == ["1"]


async def test_llm_extractor_validates_output(monkeypatch):
    import backend.core.ollama_client as oc
    from backend.memory import extraction

    class Fake:
        async def generate(self, **kw):
            return json.dumps([
                {"category": "preference", "content": "Likes filter coffee in the morning", "confidence": 0.9},
                {"category": "nonsense", "content": "should be dropped by allowlist", "confidence": 0.9},
                {"category": "fact", "content": "my password is secret1234567890", "confidence": 0.9},
            ])
    monkeypatch.setattr(oc, "get_ollama", lambda: Fake())
    out = await extraction._llm_extract("some long enough message " * 5)
    assert len(out) == 1 and out[0]["category"] == "preference"
    assert out[0]["confidence"] <= 0.85  # inferred cap


class _MockDB:
    def __init__(self):
        self.inserted = []

    async def fetch(self, q, *a):
        return []

    async def fetchrow(self, q, *a):
        return None

    async def execute(self, q, *a):
        return "OK"

    async def insert(self, table, data):
        self.inserted.append((table, dict(data)))
        return {**data, "id": str(uuid.uuid4())}


async def test_extract_and_store_with_mock_db(monkeypatch):
    import backend.memory.extraction as ext
    import backend.core.postgres as pg
    from backend.core.personality import resolve_identity

    mock = _MockDB()

    async def fake_get_db():
        return mock
    monkeypatch.setattr(pg, "get_db", fake_get_db)

    async def fake_embed(text):
        return [0.1] * 768
    import backend.memory.embeddings as emb
    monkeypatch.setattr(emb, "embed_text", fake_embed)

    async def fake_upsert(*a, **k):
        return True
    import backend.memory.semantic as sem
    monkeypatch.setattr(sem, "upsert_semantic_fact", fake_upsert)

    monkeypatch.setattr(ext.settings, "donna_memory_enabled", True, raising=False)
    summary = await ext.extract_and_store_memories(
        user_id=DEV_USER_ID, session_id=str(uuid.uuid4()),
        user_message="Mujhe dark emerald green color bahut pasand hai.",
        identity=resolve_identity(DEV_USER_ID),
    )
    assert summary["memories"] >= 1
    assert any(t == "memory_facts" for t, _ in mock.inserted)


async def test_memory_disabled_skips_extraction(monkeypatch):
    import backend.memory.extraction as ext
    from backend.core.personality import resolve_identity
    monkeypatch.setattr(ext.settings, "donna_memory_enabled", False, raising=False)
    summary = await ext.extract_and_store_memories(
        user_id=DEV_USER_ID, session_id=str(uuid.uuid4()),
        user_message="Mujhe dark emerald green color bahut pasand hai.",
        identity=resolve_identity(DEV_USER_ID),
    )
    assert summary["skipped"] is True and summary["memories"] == 0


# ── hybrid retrieval ranking ──────────────────────────────────────────────────

def test_rerank_prefers_keyword_and_preference_hits():
    from backend.memory.retrieval import rerank_memories
    items = [
        {"type": "semantic", "category": "fact", "content": "User likes cricket", "score": 0.9},
        {"type": "semantic", "category": "preference", "content": "Pasand hai: dark emerald green color", "score": 0.5},
    ]
    out = rerank_memories(items, "mera dark emerald green color kya pasand hai")
    assert out[0]["content"].startswith("Pasand hai")


# ── working memory ────────────────────────────────────────────────────────────

async def test_working_memory_roundtrip():
    from backend.memory.working import get_session_context, set_session_context
    uid, sid = str(uuid.uuid4()), str(uuid.uuid4())
    await set_session_context(uid, sid, {"last_intent": "chat", "topic": "backend"})
    got = await get_session_context(uid, sid)
    assert got and got["topic"] == "backend"


# ── proactive due lookup + cooldown ───────────────────────────────────────────

async def test_proactive_due_lookup_and_cooldown(monkeypatch):
    import backend.memory.extraction as ext
    import backend.core.postgres as pg

    fixed_id = str(uuid.uuid4())

    class FakeDB:
        async def fetch(self, q, *a):
            return [{"id": fixed_id, "content": "Karne ka irada: submit project",
                     "expiration_date": "2026-12-19 10:00:00"}]
    async def fake_get_db():
        return FakeDB()
    monkeypatch.setattr(pg, "get_db", fake_get_db)
    monkeypatch.setattr(ext.settings, "donna_proactive_enabled", True, raising=False)
    ext._proactive_cooldown.clear()
    first = await ext.get_due_prospective(DEV_USER_ID)
    assert len(first) == 1
    second = await ext.get_due_prospective(DEV_USER_ID)
    assert second == []  # cooldown: don't nag


# ── perf endpoint ─────────────────────────────────────────────────────────────

def test_perf_endpoint_shape():
    from fastapi.testclient import TestClient
    from backend.main import app
    with TestClient(app, raise_server_exceptions=False) as client:
        r = client.get("/health/perf")
        assert r.status_code == 200
        body = r.json()
        assert "perf" in body and isinstance(body["perf"], dict)
