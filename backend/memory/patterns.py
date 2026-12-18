"""
DONNA OS — Behavioural pattern recognition (spec §25–§27).

Interpretable statistics only: per-user observation counters with
exponentially-weighted confidence. A pattern is surfaced ONLY with
>= 3 supporting observations; contradictory observations decay it.
Patterns are stored per-user in data/user_patterns.json (0600),
learned exclusively from authorized, verified interactions — never
from raw audio/video surveillance.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

_LOCK = threading.Lock()
_PATH = Path(__file__).resolve().parents[2] / "data" / "user_patterns.json"
_ALPHA = 0.35          # EWMA weight for the newest observation
_MIN_OBSERVATIONS = 3  # a single observation is not a habit (§27)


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


def ewma_update(prev: float, value: float, alpha: float = _ALPHA) -> float:
    return round(alpha * value + (1 - alpha) * prev, 4)


def record_observation(user_id: str, kind: str, value: float, note: str = "",
                       at: float | None = None) -> dict | None:
    """Record one supporting (value≈1) or contradictory (value≈0) observation."""
    if not user_id or not kind:
        return None
    at = time.time() if at is None else at
    with _LOCK:
        data = _load()
        user = data.setdefault(user_id, {})
        pat = user.setdefault(kind, {
            "kind": kind, "count": 0, "ewma": 0.0,
            "first_at": at, "last_at": at, "notes": [],
        })
        pat["count"] += 1
        pat["ewma"] = ewma_update(float(pat.get("ewma", 0.0)), 1.0 if value >= 0.5 else 0.0)
        pat["last_at"] = at
        if note:
            pat["notes"] = (pat.get("notes") or [])[-4:] + [note[:120]]
        _save(data)
        return dict(pat)


def summarize_patterns(user_id: str) -> list[dict]:
    """Patterns with enough evidence to mention — with uncertainty language
    baked into ` phrasing_hint` so callers never state them as facts."""
    data = _load().get(user_id) or {}
    out = []
    for kind, pat in sorted(data.items()):
        count = int(pat.get("count", 0))
        if count < _MIN_OBSERVATIONS:
            continue
        ewma = float(pat.get("ewma", 0.0))
        confidence = round(min(0.9, ewma * min(1.0, count / 6)), 2)
        if confidence < 0.3:
            continue
        out.append({
            "kind": kind,
            "observations": count,
            "confidence": confidence,
            "first_at": pat.get("first_at"),
            "last_at": pat.get("last_at"),
            "evidence_notes": pat.get("notes") or [],
            "phrasing_hint": (
                f"Observed pattern (evidence: {count} observations, "
                f"confidence {confidence}): mention with uncertainty, "
                "e.g. 'maine ye notice kiya hai', never as a permanent trait."
            ),
        })
    return out
