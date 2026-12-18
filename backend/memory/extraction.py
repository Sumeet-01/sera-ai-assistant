"""
DONNA OS — Asynchronous memory extraction pipeline (spec §15–§21, §31).

Runs AFTER the spoken response (scheduled from run_agent / WS), never
on the conversational path. Deterministic extractors handle the
common Hinglish/English shapes; an optional LLM pass (strict JSON,
validated against an allowlist) catches novel phrasings. Guards:

  * verified speakers only (caller enforces identity; unknown = skip)
  * hypotheticals / jokes / quoted speech are never stored as facts
  * sensitive-looking content (credentials, IDs, contact details) is
    never auto-stored
  * duplicates are skipped; a newer contradictory preference
    supersedes the older active one (old row marked, not deleted)
  * explicit feedback updates style/pronunciation learning immediately
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta

from loguru import logger

from backend.core.config import settings

_HYPOTHETICAL = (
    "agar main", "suppose karo", "maan lo ki", "example ke liye",
    "mazak", "mazaak", "filmy", "hypothetical", "just imagine",
    "ek kahani", "story suna raha",
)

_SENSITIVE_RE = re.compile(
    r"(password|passwd|api[_ ]?key|secret token|aadhaar|aadhar|"
    r"\b\d{10,}\b|@gmail\.com|@yahoo|@hotmail|\+91[\s-]?\d)",
    re.IGNORECASE,
)

_PREF_PATTERNS = [
    (r"mujhe\s+(.+?)\s+(?:bahut\s+)?(?:pasand hai|pasand aata hai|acha lagta hai|achha lagta hai)",
     "preference"),
    (r"mera\s+favou?rite\s+(.+?)(?:\s+hai|\s*$)", "preference"),
    (r"i\s+(?:really\s+)?(?:like|love|prefer)\s+(.+?)(?:\.|!|$)", "preference"),
    (r"mujhe\s+(.+?)\s+bilkul\s+(?:pasand nahi|nahi pasand)", "preference"),
]

_PROJECT_PATTERNS = [
    r"mera project\s+(.+?)(?:\s+hai|\s+par|\.|,|$)",
    r"main\s+(.+?)\s+par kaam kar raha",
    r"i'?m working on\s+(.+?)(?:\.|,|$)",
]

_PROCEDURAL_PATTERNS = [
    r"hamesha\s+(.+?)\s+yaad rakho",
    r"jab bhi\s+(.+?),\s*pehle\s+(.+)",
    r"always\s+first\s+(.+?)(?:\.|$)",
]

_PROSPECTIVE_PATTERNS = [
    r"(?:kal|parso|aaj)\s+(.+?)\s+karna hai",
    r"mujhe\s+(.+?)\s+karna hai",
    r"deadline\s+(.+?)(?:\s+hai|\.|$)",
    r"remind me\s+(?:to\s+)?(.+?)(?:\.|$)",
]

_EPISODIC_CUES = ("ho gaya", "solve ho gayi", "ho gayi", "error aaya tha",
                 "problem thi", "seekha ki", "milestone", "decision liya")

# Feedback (§31) — phrase -> (category, action)
_FEEDBACK_RULES: list[tuple[re.Pattern, str, str]] = [
    (re.compile(r"itna (?:explain|detail) mat karo|kam explain karo|short mein batao|brief mein", re.I),
     "style", "shorter"),
    (re.compile(r"detail mein batao|detail me batao|poora explain karo|properly explain karo", re.I),
     "style", "longer"),
    (re.compile(r"naturally bolo|natural tareeke|robot jaisa mat bolo", re.I),
     "style", "shorter"),
    (re.compile(r"ye response (?:bahut )?achha tha|response bahut badhiya|aise hi pasand hain|aise responses pasand", re.I),
     "style", "longer"),
    (re.compile(r"ye information galat hai|galat information di|tumne galat samjha|meri baat galat samjhi", re.I),
     "factual", "correct"),
    (re.compile(r"pronounce nahi hota|pronunciation galat|aise pronounce nahi", re.I),
     "pronunciation", "correct-term"),
]

_PRONUNCE_CORRECTION_RE = re.compile(
    r"(?:^|\s)([A-Za-z][A-Za-z ]{1,30}?)\s+ko\s+([A-Za-z][A-Za-z ]+?)\s+(?:bolo|pronounce karo|bulao)",
    re.IGNORECASE,
)

_ALLOWED_CATEGORIES = {"preference", "fact", "project", "procedural",
                       "prospective", "episodic", "skill"}


def is_hypothetical(message: str) -> bool:
    text = (message or "").lower()
    return any(m in text for m in _HYPOTHETICAL)


def is_sensitive(message: str) -> bool:
    return bool(_SENSITIVE_RE.search(message or ""))


def _clean_capture(raw: str) -> str:
    return re.sub(r"\s+", " ", (raw or "")).strip(" .!?,").strip()


def deterministic_extract(message: str) -> list[dict]:
    """Pure extractor: message -> candidate memories (no DB)."""
    text = (message or "").strip()
    if not text or is_hypothetical(text) or is_sensitive(text):
        return []
    out: list[dict] = []

    for pat, cat in _PREF_PATTERNS:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            val = _clean_capture(m.group(1))
            if 2 < len(val) < 120:
                neg = "nahi pasand" in text.lower()[m.start():m.end() + 12]
                out.append({
                    "category": cat, "memory_type": "semantic",
                    "content": f"{'Na-' if neg else ''}Pasand: {val}" if neg else f"Pasand hai: {val}",
                    "normalized_value": val.lower(),
                    "confirmation_status": "stated", "confidence": 0.85,
                    "importance_score": 0.8,
                })
                break

    for pat in _PROJECT_PATTERNS:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            val = _clean_capture(m.group(1))
            if 2 < len(val) < 120:
                out.append({
                    "category": "project", "memory_type": "semantic",
                    "content": f"Project: {val}", "normalized_value": val.lower(),
                    "confirmation_status": "stated", "confidence": 0.8,
                    "importance_score": 0.85,
                })
                break

    for pat in _PROCEDURAL_PATTERNS:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            val = _clean_capture(" ".join(g for g in m.groups() if g))
            if 3 < len(val) < 160:
                out.append({
                    "category": "procedural", "memory_type": "procedural",
                    "content": f"Prefer karo: {val}", "normalized_value": val.lower(),
                    "confirmation_status": "explicit", "confidence": 0.8,
                    "importance_score": 0.75,
                })
                break

    for pat in _PROSPECTIVE_PATTERNS:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            val = _clean_capture(m.group(1))
            if 3 < len(val) < 160:
                due = _parse_due(text)
                out.append({
                    "category": "prospective", "memory_type": "prospective",
                    "content": f"Karne ka irada: {val}",
                    "normalized_value": val.lower(),
                    "confirmation_status": "stated", "confidence": 0.75,
                    "importance_score": 0.8,
                    "expiration_date": due,
                })
                break

    low = text.lower()
    if any(cue in low for cue in _EPISODIC_CUES) and len(text) > 25:
        out.append({
            "category": "episodic", "memory_type": "episodic",
            "content": text[:240], "normalized_value": None,
            "confirmation_status": "observed", "confidence": 0.7,
            "importance_score": 0.55,
        })
    return out


_WEEKDAYS = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
             "friday": 4, "saturday": 5, "sunday": 6}


def _parse_due(text: str) -> str | None:
    low = text.lower()
    today = datetime.now().date()
    delta = None
    if "parso" in low or "parson" in low:
        delta = 2
    elif "kal" in low:
        delta = 1
    elif "aaj" in low:
        delta = 0
    else:
        for name, wd in _WEEKDAYS.items():
            if name in low:
                delta = (wd - today.weekday()) % 7 or 7
                break
    if delta is None:
        return None
    return (datetime.combine(today + timedelta(days=delta), datetime.min.time())
            .isoformat())


def detect_feedback(message: str) -> list[dict]:
    """Pure feedback detector (§31)."""
    out = []
    for pat, category, action in _FEEDBACK_RULES:
        if pat.search(message or ""):
            out.append({"category": category, "action": action,
                        "content": (message or "")[:200]})
    m = _PRONUNCE_CORRECTION_RE.search(message or "")
    if m:
        term, spoken = _clean_capture(m.group(1)), _clean_capture(m.group(2))
        if term and spoken:
            out.append({"category": "pronunciation", "action": "set",
                        "term": term, "spoken_roman": spoken,
                        "content": (message or "")[:200]})
    return out


async def _llm_extract(message: str) -> list[dict]:
    """Optional strict-JSON LLM pass for novel phrasings (background only)."""
    try:
        from backend.core.ollama_client import get_ollama
        ollama = get_ollama()
        prompt = (
            "Extract durable personal facts/preferences/projects from this ONE user "
            "message. Return ONLY a JSON array of objects with keys "
            "category (preference|fact|project|procedural|prospective), content, "
            "confidence (0-1). At most 3 items; [] if none. Skip jokes, "
            f"hypotheticals, questions, and sensitive data.\nMessage: {message[:600]}"
        )
        raw = await ollama.generate(model=settings.model_memory, prompt=prompt,
                                     temperature=0.1, max_tokens=400, format="json")
        raw = (raw or "").strip().strip("`")
        if raw.startswith("json"):
            raw = raw[4:].strip()
        data = json.loads(raw)
        if isinstance(data, dict):
            data = data.get("memories", [])
        out = []
        for item in data[:3]:
            if not isinstance(item, dict):
                continue
            cat = str(item.get("category", "")).lower()
            content = str(item.get("content", "")).strip()
            if cat not in _ALLOWED_CATEGORIES or not (3 < len(content) < 240):
                continue
            if is_sensitive(content):
                continue
            conf = item.get("confidence", 0.7)
            out.append({
                "category": cat,
                "memory_type": "procedural" if cat == "procedural" else "semantic",
                "content": content, "normalized_value": content.lower()[:80],
                "confirmation_status": "inferred",
                "confidence": max(0.0, min(0.85, float(conf))) if isinstance(conf, (int, float)) else 0.7,
                "importance_score": 0.6,
            })
        return out
    except Exception as e:
        logger.debug("LLM memory extraction unavailable: {}", e)
        return []


def find_superseded(existing: list[dict], new_content: str, category: str) -> list[dict]:
    """Pure contradiction helper: same-category rows about the same
    normalized topic (high token overlap) that the new row replaces."""
    new_tokens = set(re.findall(r"[a-z0-9]+", (new_content or "").lower()))
    out = []
    for row in existing or []:
        old = str(row.get("content", ""))
        old_tokens = set(re.findall(r"[a-z0-9]+", old.lower()))
        if not new_tokens or not old_tokens:
            continue
        jaccard = len(new_tokens & old_tokens) / max(1, len(new_tokens | old_tokens))
        # Preference flips (“Pasand: X” → “Na-Pasand: X”) share topic tokens.
        same_topic = len(new_tokens & old_tokens) >= 2
        flipped = ("pasand" in old.lower()) != ("pasand" in (new_content or "").lower())
        if same_topic and (jaccard > 0.45 or (category == "preference" and flipped)):
            out.append(row)
    return out


async def _store_candidate(db, user_uuid, cand: dict, source_ref: str) -> dict | None:
    """Insert one memory (structured columns when migrated, basic otherwise)."""
    base = {
        "user_id": user_uuid,
        "category": cand["category"],
        "content": cand["content"],
        "confidence": cand.get("confidence", 0.8),
    }
    exp = cand.get("expiration_date")
    if isinstance(exp, str):
        try:
            exp = datetime.fromisoformat(exp)
        except ValueError:
            exp = None
    structured = {
        **base,
        "memory_type": cand.get("memory_type", "semantic"),
        "normalized_value": cand.get("normalized_value"),
        "source_type": "conversation",
        "source_reference": source_ref[:200],
        "importance_score": cand.get("importance_score", 0.5),
        "confirmation_status": cand.get("confirmation_status", "stated"),
        "expiration_date": exp,
    }
    try:
        row = await db.insert("memory_facts", structured)
        return row or structured
    except Exception:
        try:
            return await db.insert("memory_facts", base) or base
        except Exception as e:
            logger.debug("Memory store failed: {}", e)
            return None


async def extract_and_store_memories(
    user_id: str,
    session_id: str,
    user_message: str,
    assistant_response: str = "",
    identity=None,
) -> dict:
    """Full background pipeline for one turn. Returns a small summary
    (counts only — safe to log/return). Caller guarantees verified identity."""
    summary = {"memories": 0, "feedback": 0, "superseded": 0, "skipped": True}
    if not settings.donna_memory_enabled or identity is None or not getattr(identity, "verified", False):
        return summary
    summary["skipped"] = False
    text = (user_message or "").strip()
    if not text:
        return summary

    from backend.core.perf import get_perf
    _t0 = time.perf_counter()
    try:
        # 1) Feedback first — corrections apply promptly (§31).
        feedback = detect_feedback(text)
        for fb in feedback:
            await _apply_feedback(user_id, fb)
            summary["feedback"] += 1

        # 2) Memory candidates (deterministic, then LLM if nothing found).
        candidates = deterministic_extract(text)
        if not candidates and not is_hypothetical(text) and not is_sensitive(text) and len(text) >= 60:
            candidates = await _llm_extract(text)

        if candidates:
            from backend.core.postgres import get_db, ensure_profile
            from backend.utils.security import parse_uuid
            db = await get_db()
            user_uuid = parse_uuid(user_id)
            try:
                await ensure_profile(db, user_uuid, f"{str(user_uuid)[:8]}@donna.local",
                                     display_name=getattr(identity, "display_name", "") or "DONNA User")
            except Exception:
                pass

            for cand in candidates[:3]:
                # Dedup: exact/near content already stored?
                try:
                    existing = await db.fetch(
                        "SELECT id, content FROM memory_facts WHERE user_id = $1 AND category = $2 "
                        "AND content ILIKE $3 LIMIT 1",
                        user_uuid, cand["category"], f"%{cand['content'][:80]}%",
                    )
                    if existing:
                        continue
                except Exception:
                    existing = []

                row = await _store_candidate(db, user_uuid, cand, f"session:{session_id}")
                if row is None:
                    continue
                summary["memories"] += 1

                # Supersede older contradictory preference/fact rows.
                try:
                    recent = await db.fetch(
                        "SELECT id, content FROM memory_facts WHERE user_id = $1 AND category = $2 "
                        "AND active_status = 'active' ORDER BY created_at DESC LIMIT 10",
                        user_uuid, cand["category"],
                    )
                    for old in find_superseded(recent, cand["content"], cand["category"]):
                        if str(old.get("id")) == str(row.get("id")):
                            continue
                        await db.execute(
                            "UPDATE memory_facts SET active_status='superseded' WHERE id=$1 AND user_id=$2",
                            parse_uuid(str(old.get("id"))), user_uuid,
                        )
                        summary["superseded"] += 1
                        try:
                            from backend.memory.semantic import delete_semantic_fact
                            await delete_semantic_fact(str(old.get("id")))
                        except Exception:
                            pass
                except Exception:
                    pass  # pre-migration schema: supersede is best-effort

                # Knowledge-graph edge + Qdrant mirror (best effort).
                try:
                    from backend.memory.graph import upsert_edge
                    rel = {"preference": "prefers", "project": "works_on",
                           "procedural": "prefers_working_style"}.get(cand["category"])
                    if rel:
                        obj = cand.get("normalized_value") or cand["content"]
                        subj = getattr(identity, "display_name", "") or "Sumeet"
                        upsert_edge(user_id, subj, rel, obj[:80],
                                    confidence=cand.get("confidence", 0.8))
                        # Postgres mirror (memory_relations, migration 002)
                        try:
                            await db.insert("memory_relations", {
                                "user_id": user_uuid, "subject": subj,
                                "relation": rel, "object": obj[:200],
                                "confidence": cand.get("confidence", 0.8),
                                "source": "conversation",
                            })
                        except Exception:
                            pass
                except Exception:
                    pass
                try:
                    from backend.memory.embeddings import embed_text
                    from backend.memory.semantic import upsert_semantic_fact
                    emb = await embed_text(cand["content"])
                    if emb and row.get("id"):
                        await upsert_semantic_fact(str(user_uuid), str(row["id"]),
                                                   cand["content"], cand["category"], emb)
                except Exception:
                    pass

        # 3) Behavioural observations (explicit signals only).
        if settings.donna_behavioral_learning_enabled:
            try:
                from backend.memory.patterns import record_observation
                hour = datetime.now().hour
                low = text.lower()
                if any(w in low for w in ("code", "project", "debug", "backend", "api")):
                    record_observation(user_id, "late_night_work" if hour >= 22 or hour < 5 else "daytime_work",
                                       1.0, note=text[:80])
                for fb in feedback:
                    if fb["category"] == "style":
                        record_observation(user_id, f"style_feedback_{fb.get('action','')}", 1.0, note=text[:80])
            except Exception:
                pass

        get_perf().record("memory_extract_ms", (time.perf_counter() - _t0) * 1000)
    except Exception as e:
        logger.debug("Memory extraction pipeline skipped: {}", e)
    return summary


_proactive_cooldown: dict[str, float] = {}


async def get_due_prospective(user_id: str, within_hours: int = 24) -> list[dict]:
    """Real scheduled intentions due soon/overdue (spec §19/§42-43).

    Only rows with an actual expiration_date qualify — DONNA never
    claims a reminder exists unless extraction scheduled one. A
    one-hour in-memory cooldown per item prevents nagging.
    """
    if not settings.donna_proactive_enabled:
        return []
    try:
        from backend.core.postgres import get_db
        from backend.utils.security import parse_uuid
        db = await get_db()
        rows = await db.fetch(
            "SELECT id, content, expiration_date FROM memory_facts "
            "WHERE user_id = $1 AND category = 'prospective' AND active_status = 'active' "
            "AND expiration_date IS NOT NULL "
            "AND expiration_date <= NOW() + ($2 * INTERVAL '1 hour') "
            "ORDER BY expiration_date ASC LIMIT 3",
            parse_uuid(user_id), within_hours,
        )
        now = time.time()
        out = []
        for r in rows or []:
            fid = str(r.get("id"))
            if now - _proactive_cooldown.get(fid, 0) < 3600:
                continue
            _proactive_cooldown[fid] = now
            out.append({"id": fid, "content": r.get("content", ""),
                        "expiration_date": str(r.get("expiration_date", ""))})
        return out
    except Exception as e:
        logger.debug("Due prospective lookup skipped: {}", e)
        return []


async def _apply_feedback(user_id: str, fb: dict) -> None:
    try:
        if fb.get("category") == "style" and fb.get("action") in ("shorter", "longer"):
            from backend.memory.preferences import update_length_feedback
            update_length_feedback(user_id, fb["action"])
        elif fb.get("category") == "pronunciation" and fb.get("action") == "set":
            from backend.perception.pronunciation import upsert_correction
            upsert_correction(fb["term"], fb["spoken_roman"])
        # Persist feedback as its own memory row for audit/review.
        from backend.core.postgres import get_db, ensure_profile
        from backend.utils.security import parse_uuid
        db = await get_db()
        user_uuid = parse_uuid(user_id)
        await ensure_profile(db, user_uuid, f"{str(user_uuid)[:8]}@donna.local")
        try:
            await db.insert("memory_feedback", {
                "user_id": user_uuid, "category": fb.get("category", "style"),
                "content": fb.get("content", "")[:200],
            })
        except Exception:
            pass  # pre-migration: feedback row is best-effort audit
    except Exception as e:
        logger.debug("Feedback apply skipped: {}", e)
