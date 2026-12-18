"""
DONNA OS — Bayesian preference learning (spec §30/§31).

Deliberately NOT a neural model: response-length/style preferences are
simple, bounded, inspectable Beta(alpha, beta) counts learned from
explicit feedback only ("itna explain mat karo", "detail mein batao").
Stored per-user in one 0600 JSON file (data/user_preferences.json),
with a short change-history so the last change can be rolled back.
No learning from silence, interruptions, or unauthorized speakers —
callers gate on verified identity + explicit feedback detection.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

_LOCK = threading.Lock()
_PATH = Path(__file__).resolve().parents[2] / "data" / "user_preferences.json"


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


def _user(data: dict, user_id: str) -> dict:
    return data.setdefault(user_id, {
        "response_length": {"alpha": 1.0, "beta": 1.0},
        "history": [],
    })


def update_length_feedback(user_id: str, direction: str) -> dict:
    """direction: 'shorter' | 'longer'. Returns the updated preference."""
    if direction not in ("shorter", "longer") or not user_id:
        return {"preference": "balanced"}
    with _LOCK:
        data = _load()
        u = _user(data, user_id)
        rl = u["response_length"]
        if direction == "shorter":
            rl["alpha"] += 1.0   # evidence for short
        else:
            rl["beta"] += 1.0    # evidence for detailed
        u["history"] = (u.get("history") or [])[-19:] + [{
            "at": time.time(), "change": f"response_length->{direction}",
            "alpha": rl["alpha"], "beta": rl["beta"],
        }]
        _save(data)
        return get_length_preference(user_id, _data=data)


def get_length_preference(user_id: str, _data: dict | None = None) -> dict:
    data = _data if _data is not None else _load()
    u = data.get(user_id) or {}
    rl = u.get("response_length") or {"alpha": 1.0, "beta": 1.0}
    a, b = float(rl.get("alpha", 1.0)), float(rl.get("beta", 1.0))
    p_short = a / (a + b) if (a + b) else 0.5
    label = "shorter" if p_short >= 0.65 else ("detailed" if p_short <= 0.35 else "balanced")
    return {"preference": label, "p_shorter": round(p_short, 3), "alpha": a, "beta": b}


def rollback_last(user_id: str) -> bool:
    """Undo the most recent preference change (versioned rollback)."""
    with _LOCK:
        data = _load()
        u = data.get(user_id)
        if not u or not u.get("history"):
            return False
        last = u["history"].pop()
        # Recompute counts from scratch is overkill: subtract this delta.
        rl = u["response_length"]
        if last.get("change", "").endswith("->shorter"):
            rl["alpha"] = max(1.0, rl["alpha"] - 1.0)
        elif last.get("change", "").endswith("->longer"):
            rl["beta"] = max(1.0, rl["beta"] - 1.0)
        _save(data)
        return True
