"""
DONNA OS — Emotional Context Engine (spec §35/§36).

Temporary, in-memory, expiring conversational context derived from
explicit words only. This is NOT emotion recognition from face/voice
and never claims to know hidden thoughts: signals are uncertain
textual cues, confidence-scored, and expire after 120s. Nothing here
is persisted to long-term memory.
"""

from __future__ import annotations

import re
import time

_TTL_S = 120.0
_sessions: dict[str, dict] = {}

_SIGNALS: dict[str, tuple[list[str], str]] = {
    "frustrated": (
        ["frustrat", "pareshan", "pareshani", "gussa aa raha", "kya bakwas",
         "samajh nahi aa raha", "dukhi hoon", "thak gaya hoon isse", "barbaad"],
        "The speaker may be frustrated (uncertain textual signal): first "
        "understand the exact problem, acknowledge briefly, then help "
        "toward one practical next step. No motivational speech, no jokes.",
    ),
    "excited": (
        ["bahut badhiya", "kya baat hai", "excited hoon", "amazing lag raha",
         "maza aa gaya", "finally ho gaya", "lets go", "chalo karte hain"],
        "The speaker sounds excited (uncertain signal): match the energy "
        "briefly while keeping practical judgment — enthusiasm without "
        "sycophancy, then ground it in the next step.",
    ),
    "tired": (
        ["thak gaya", "thak gayi", "neend aa rahi", "bahut thaka", "exhausted"],
        "The speaker may be tired (uncertain signal): be concise, reduce "
        "choices, avoid overwhelming detail unless asked.",
    ),
    "uncertain": (
        ["samajh nahi aa raha main kya karun", "confused hoon", "unsure hoon",
         "kya karna chahiye mujhe samajh nahi", "pata nahi kya hoga"],
        "The speaker seems uncertain (uncertain signal): help clarify the "
        "actual options and the one missing piece of information; do not "
        "solve everything at once.",
    ),
    "urgent": (
        ["urgent hai", "turant chahiye", "abhi chahiye", "asap", "bahut jaldi hai"],
        "Urgency signal detected: be composed, concise, factual and "
        "actionable; no jokes, no filler.",
    ),
    "vulnerable": (
        ["mujhe bahut dukh", "main akela", "rona aa raha", "bahut bura lag raha",
         "mujhe samajh nahi aa raha main kya karun"],
        "The speaker may be vulnerable (uncertain signal): warmth and "
        "attentive listening first; do not be overly sentimental and do "
        "not claim to be their only support.",
    ),
}


def _score(message: str) -> tuple[str, float, str]:
    text = (message or "").lower()
    best_label, best_hits, best_guide = "neutral", 0, ""
    for label, (patterns, guide) in _SIGNALS.items():
        hits = sum(1 for p in patterns if p in text)
        if hits > best_hits:
            best_label, best_hits, best_guide = label, hits, guide
    # Confidence: single weak cue stays low; repeated cues raise it.
    confidence = min(0.9, 0.45 * best_hits) if best_hits else 0.0
    return best_label, confidence, best_guide


def analyze_emotional_context(message: str, session_id: str = "default") -> dict:
    """Fresh analysis merged with the session's still-valid context.

    Returns a dict: {label, confidence, urgency, guidance, expires_in_s}.
    Guidance is empty for neutral turns (no prompt noise)."""
    now = time.time()
    label, confidence, guidance = _score(message)

    prev = _sessions.get(session_id)
    if prev and prev.get("expires_at", 0) > now and label == "neutral" and prev.get("label") != "neutral":
        # Carry a still-fresh non-neutral context through a neutral turn
        # at reduced confidence instead of snapping back instantly.
        carried = dict(prev)
        carried["confidence"] = round(prev["confidence"] * 0.6, 2)
        return carried

    ctx = {
        "label": label,
        "confidence": round(confidence, 2),
        "urgency": 0.9 if label == "urgent" else (0.5 if confidence >= 0.45 else 0.0),
        "guidance": guidance if confidence >= 0.45 else "",
        "expires_at": now + _TTL_S,
        "expires_in_s": _TTL_S,
    }
    if label != "neutral":
        _sessions[session_id] = ctx
    else:
        _sessions.pop(session_id, None)
    return ctx


def clear_session(session_id: str) -> None:
    _sessions.pop(session_id, None)
