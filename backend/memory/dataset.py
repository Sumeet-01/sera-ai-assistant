"""
DONNA OS — Curated fine-tuning dataset builder (spec §33, infra-lite).

This is DATA PREPARATION only — no training is performed or implied.
Rows come from stored memories with confirmation_status explicit/
stated, sensitive-looking content filtered, exact duplicates removed,
and a deterministic hash split into train/eval. A future LoRA/QLoRA
run must additionally pass the evaluation gates in docs/COGNITIVE.md
before any checkpoint replaces the base model.
"""

from __future__ import annotations

import hashlib
import re

from backend.memory.extraction import is_sensitive

_ALLOWED_STATUS = {"explicit", "stated"}


def _normalize(content: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", (content or "").lower())).strip()


def build_dataset(rows: list[dict], eval_fraction: float = 0.15) -> dict:
    """rows: memory_facts dicts. Returns {train:[...], eval:[...], stats:{...}}."""
    seen: set[str] = set()
    kept: list[dict] = []
    stats = {"input": len(rows or []), "kept": 0, "skipped_status": 0,
             "skipped_sensitive": 0, "skipped_duplicate": 0, "skipped_empty": 0}
    for row in rows or []:
        content = str(row.get("content", "")).strip()
        if not content:
            stats["skipped_empty"] += 1
            continue
        status = str(row.get("confirmation_status", "explicit")).lower()
        if status not in _ALLOWED_STATUS:
            stats["skipped_status"] += 1
            continue
        if is_sensitive(content):
            stats["skipped_sensitive"] += 1
            continue
        key = _normalize(content)
        if not key or key in seen:
            stats["skipped_duplicate"] += 1
            continue
        seen.add(key)
        kept.append({
            "text": content,
            "category": row.get("category", "fact"),
            "confirmation_status": status,
        })
    train, eval_rows = [], []
    for item in kept:
        h = int(hashlib.md5(item["text"].encode()).hexdigest()[:8], 16) % 100
        (eval_rows if h < eval_fraction * 100 else train).append(item)
    stats["kept"] = len(kept)
    stats["train"] = len(train)
    stats["eval"] = len(eval_rows)
    return {"train": train, "eval": eval_rows, "stats": stats}
