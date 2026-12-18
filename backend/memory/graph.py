"""
DONNA OS — Lightweight personal knowledge graph (spec §28).

Relational JSON store (data/knowledge_graph.json, 0600) — no graph DB:
scale here is one owner's people/projects/preferences. Edges carry
confidence + provenance; inferred edges (confidence < 0.8) must never
be presented as confirmed facts. Edges never grant privileges.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

_LOCK = threading.Lock()
_PATH = Path(__file__).resolve().parents[2] / "data" / "knowledge_graph.json"


def _load() -> dict:
    try:
        data = json.loads(_PATH.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save(data: dict) -> None:
    _PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = _PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data))
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(_PATH)


def upsert_edge(user_id: str, subject: str, relation: str, obj: str,
                confidence: float = 1.0, source: str = "conversation") -> dict:
    subject, relation, obj = subject.strip(), relation.strip(), obj.strip()
    if not (user_id and subject and relation and obj):
        return {}
    with _LOCK:
        data = _load()
        edges = data.setdefault(user_id, [])
        for e in edges:
            if (e.get("subject") == subject and e.get("relation") == relation
                    and e.get("object", "").lower() == obj.lower()):
                # Re-observation strengthens confidence (bounded).
                e["confidence"] = round(min(1.0, float(e.get("confidence", 0)) + 0.1), 2)
                e["last_seen_at"] = time.time()
                _save(data)
                return dict(e)
        edge = {
            "subject": subject, "relation": relation, "object": obj,
            "confidence": round(max(0.0, min(1.0, confidence)), 2),
            "source": source, "created_at": time.time(), "last_seen_at": time.time(),
        }
        edges.append(edge)
        _save(data)
        return dict(edge)


def edges_for(user_id: str) -> list[dict]:
    return list(_load().get(user_id) or [])


def related_for_query(user_id: str, query: str, limit: int = 4) -> list[dict]:
    """Edges whose subject/object appears in the query (lowercased match)."""
    q = (query or "").lower()
    out = []
    for e in edges_for(user_id):
        if e.get("subject", "").lower() in q or e.get("object", "").lower() in q:
            out.append(e)
        if len(out) >= limit:
            break
    return out


def delete_user_graph(user_id: str) -> bool:
    with _LOCK:
        data = _load()
        if user_id in data:
            del data[user_id]
            _save(data)
            return True
        return False
