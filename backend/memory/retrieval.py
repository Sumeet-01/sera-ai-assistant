"""
DONNA OS — Hybrid memory retrieval ranking (spec §23).

Pure reranking over already-scoped candidates (Qdrant/keyword hits are
always filtered by user_id upstream): semantic score + keyword overlap
+ importance + confidence. No content is fetched here — this only
orders what retrieval found, so unrelated memories don't get injected.
"""

from __future__ import annotations

import re

_STOP = {
    "the", "a", "an", "hai", "hain", "ka", "ki", "ke", "ko", "mein", "me",
    "mujhe", "tumhe", "tumhara", "mara", "mera", "yeh", "woh", "aur", "ya",
    "kya", "kab", "kahan", "batao", "bata", "do", "kar", "karo", "is", "us",
    "to", "of", "in", "on", "for",
}

_CATEGORY_IMPORTANCE = {
    "preference": 0.9,
    "project": 0.85,
    "procedural": 0.8,
    "prospective": 0.8,
    "fact": 0.65,
    "episodic": 0.55,
    "skill": 0.6,
}


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", (text or "").lower()) if t not in _STOP and len(t) > 1}


def overlap_score(content: str, query: str) -> float:
    ct, qt = _tokens(content), _tokens(query)
    if not ct or not qt:
        return 0.0
    return len(ct & qt) / max(1, len(qt))


def rank_score(item: dict, query: str) -> float:
    raw = item.get("score")
    semantic = float(raw) if isinstance(raw, (int, float)) else 0.3
    semantic = max(0.0, min(1.0, semantic))
    importance = item.get("importance_score")
    if not isinstance(importance, (int, float)):
        importance = _CATEGORY_IMPORTANCE.get(item.get("category", ""), 0.5)
    confidence = item.get("confidence", item.get("confidence_score", 0.8))
    confidence = float(confidence) if isinstance(confidence, (int, float)) else 0.8
    return round(
        0.55 * semantic
        + 0.20 * overlap_score(str(item.get("content", "")), query)
        + 0.15 * float(importance)
        + 0.10 * max(0.0, min(1.0, confidence)),
        4,
    )


def rerank_memories(items: list[dict], query: str) -> list[dict]:
    """Order candidates by hybrid score; attach round score for logs/tests."""
    out = []
    for it in items or []:
        if not it.get("content"):
            continue
        scored = dict(it)
        scored["rerank_score"] = rank_score(it, query)
        out.append(scored)
    out.sort(key=lambda x: x["rerank_score"], reverse=True)
    return out
