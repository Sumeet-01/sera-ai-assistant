"""Remaining-steps tests: consolidation, critical evaluation routing,
memory retrieval evaluation, fine-tune dataset curation, and
anti-sycophancy scenario prompt checks (spec §24/§33/§39/§40/§54/§56).
Simulated level — no live LLM judgements are asserted here.
"""

import uuid

import pytest

from backend.identity.store import DEV_USER_ID


@pytest.fixture(autouse=True)
def _reset_loop_singletons():
    # Pre-clean loop-bound singletons left by earlier files' TestClients.
    import backend.core.ollama_client as oc
    oc._ollama_client = None
    try:
        import backend.core.postgres as pg
        pg._pool = None
        pg._db_instance = None
    except Exception:
        pass
    try:
        import backend.core.redis_client as rc
        rc._redis_client = None
    except Exception:
        pass
    yield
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


def _state(message):
    from backend.agents.donna_agent import DonnaState
    return DonnaState(user_id=DEV_USER_ID, session_id=str(uuid.uuid4()), message=message)


# ── consolidation (§24) ───────────────────────────────────────────────────────

def test_duplicate_grouping_keeps_highest_confidence():
    from backend.memory.consolidation import duplicate_ids_to_supersede
    rows = [
        {"id": "a", "content": "Pasand hai: green tea", "confidence": 0.7, "created_at": "2026-01-01"},
        {"id": "b", "content": "pasand hai green tea", "confidence": 0.9, "created_at": "2026-02-01"},
        {"id": "c", "content": "Likes cricket", "confidence": 0.8, "created_at": "2026-01-03"},
    ]
    doomed = duplicate_ids_to_supersede(rows)
    assert doomed == ["a"]  # b kept (higher confidence), a superseded


class _ConsDB:
    def __init__(self):
        self.updates = []

    async def fetch(self, query, *args):
        if "category='prospective'" in query:
            return [{"id": "overdue-1"}]
        if "metadata->>" in query:
            return []
        return [
            {"id": "dup-1", "category": "preference", "content": "Pasand hai: chai",
             "normalized_value": "pasand hai chai", "confidence": 0.8, "created_at": "2026-01-01"},
            {"id": "dup-2", "category": "preference", "content": "Pasand hai: chai",
             "normalized_value": "pasand hai chai", "confidence": 0.6, "created_at": "2026-01-02"},
        ]

    async def execute(self, query, *args):
        self.updates.append((query, args))
        return "UPDATE 1"


async def test_consolidate_memories_with_mock_db(monkeypatch):
    import backend.core.postgres as pg
    import backend.memory.consolidation as cons

    db = _ConsDB()

    async def fake_get_db():
        return db
    monkeypatch.setattr(pg, "get_db", fake_get_db)

    async def fake_qdel(fid):
        return True
    import backend.memory.semantic as sem
    monkeypatch.setattr(sem, "delete_semantic_fact", fake_qdel)
    monkeypatch.setattr(cons.settings, "donna_memory_enabled", True, raising=False)

    actions = await cons.consolidate_memories(DEV_USER_ID)
    assert actions == 2  # 1 duplicate superseded + 1 overdue expired


# ── critical evaluation + routing tier (§39/§40/§45) ──────────────────────────

def test_reasoning_tier_classification():
    from backend.agents.donna_agent import classify_reasoning_tier
    assert classify_reasoning_tier("Mujhe AI startup ke liye business model aur revenue validate karna hai") == "deep"
    assert classify_reasoning_tier("hello donna") == "standard"


def test_decision_turn_gets_critical_section():
    from backend.agents.donna_agent import build_prompt
    state = _state("Mujhe lagta hai poora project scratch se dobara banana chahiye, decision lena hai")
    state.retrieved_context = []
    system, _ = build_prompt(state)
    assert "Critical evaluation (important decision)" in system
    assert "loyalty" in system.lower() or "not agreement" in system


def test_greeting_turn_has_no_critical_section():
    from backend.agents.donna_agent import build_prompt
    state = _state("hey donna")
    state.retrieved_context = []
    system, _ = build_prompt(state)
    assert "Critical evaluation (important decision)" not in system


def test_anti_sycophancy_rules_present_in_prompt():
    from backend.agents.donna_agent import build_prompt
    state = _state("mera startup idea definitely billion-dollar banega")
    system, _ = build_prompt(state)
    low = system.lower()
    # §38/§40: disagreement structure + evidence over agreement.
    assert "disagree when necessary" in low
    assert "never agree merely because" in low
    assert "better alternative" in low
    # §41: uncertainty language exists.
    assert "bina data ke" in low


# ── memory retrieval evaluation (§54) ─────────────────────────────────────────

def test_retrieval_precision_on_hinglish_queries():
    from backend.memory.retrieval import rerank_memories
    corpus = [
        {"category": "preference", "content": "Pasand hai: dark emerald green color", "score": 0.55},
        {"category": "fact", "content": "Kal meeting hai office mein", "score": 0.6},
        {"category": "project", "content": "Project: DONNA OS backend deployment", "score": 0.5},
        {"category": "preference", "content": "Pasand hai: filter coffee", "score": 0.65},
        {"category": "episodic", "content": "Biometric enrollment failure fix: threshold recalibrate kiya",
         "score": 0.45},
    ]
    cases = [
        ("mujhe kaunsa color pasand hai", "emerald"),
        ("kal ki meeting kab hai", "meeting"),
        ("DONNA OS backend project status", "DONNA OS"),
        ("biometric enrollment failure ka solution pehle kya tha", "enrollment"),
    ]
    hits = 0
    for query, expected_frag in cases:
        top2 = rerank_memories(corpus, query)[:2]
        if any(expected_frag.lower() in r["content"].lower() for r in top2):
            hits += 1
    assert hits >= 3, f"recall@2 too low: {hits}/4"


# ── memory export (§49) + WS interrupt pump (§10) ────────────────────────────

def test_memory_export_endpoint_shape():
    from fastapi.testclient import TestClient
    from backend.main import app
    with TestClient(app, raise_server_exceptions=False) as client:
        r = client.get("/api/v1/memory/export")
        assert r.status_code == 200, r.text
        body = r.json()
        assert "facts" in body and "feedback" in body
        assert body["counts"]["facts"] == len(body["facts"])


def test_ws_interrupt_then_chat_still_works():
    from fastapi.testclient import TestClient
    from backend.main import app
    with TestClient(app, raise_server_exceptions=False) as client:
        with client.websocket_connect(f"/ws/{DEV_USER_ID}") as ws:
            ws.send_json({"type": "interrupt", "session_id": str(uuid.uuid4()),
                          "played_text": "partial reply"})
            ws.send_json({"type": "chat", "text": "Hey Donna",
                          "session_id": str(uuid.uuid4()),
                          "persona": "donna", "language": "hinglish",
                          "response_id": str(uuid.uuid4())})
            seen_done = None
            for _ in range(20):
                msg = ws.receive_json()
                if msg.get("event") == "response_done":
                    seen_done = msg
                    break
            assert seen_done is not None
            assert "Sumeet" in seen_done["data"]


# ── fine-tune dataset curation (§33) ──────────────────────────────────────────

def test_dataset_builder_filters_and_splits():
    from backend.memory.dataset import build_dataset
    rows = [
        {"content": "Pasand hai: filter coffee", "category": "preference", "confirmation_status": "explicit"},
        {"content": "Pasand hai: filter coffee", "category": "preference", "confirmation_status": "explicit"},
        {"content": "my password is secret1234567890 okay", "category": "fact", "confirmation_status": "explicit"},
        {"content": "Inferred habit maybe", "category": "fact", "confirmation_status": "inferred"},
        {"content": "Project: DONNA OS", "category": "project", "confirmation_status": "stated"},
        {"content": "", "category": "fact", "confirmation_status": "explicit"},
    ]
    ds = build_dataset(rows)
    assert ds["stats"]["kept"] == 2
    assert ds["stats"]["skipped_duplicate"] == 1
    assert ds["stats"]["skipped_sensitive"] == 1
    assert ds["stats"]["skipped_status"] == 1
    assert ds["stats"]["train"] + ds["stats"]["eval"] == 2
