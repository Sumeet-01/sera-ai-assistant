"""
Donna OS — SentiCore  (Phase 5C)
Lightweight emotional context classifier for avatar expression.

─── Design Principles ───────────────────────────────────────────────────────
  • Sub-10ms classification — keyword-based, no LLM inference required.
  • 6-emotion vocabulary: NEUTRAL, FOCUSED, CONCERN, JOY, WARM, THINKING
  • Conversational continuity: emotion decays toward NEUTRAL across turns,
    rather than snapping back immediately.
  • Dual analysis: user message intent + agent response content.
  • No overacting: scores must clear a confidence threshold before
    displacing the current emotion.

─── Emotion Vocabulary ───────────────────────────────────────────────────────
  NEUTRAL  — calm, no strong signal.  Default resting state.
  FOCUSED  — analysing / technical / precise task execution.
  CONCERN  — error, warning, risk, apology, uncertainty.
  JOY      — celebration, success, positive affirmation, warmth.
  WARM     — empathetic, personal, supportive, human connection.
  THINKING — exploratory, uncertain, reflective, philosophical.

─── Conversational Continuity ───────────────────────────────────────────────
  Emotion score carries 40% weight from the previous turn.
  This prevents single-word triggers from whipsawing the avatar.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Literal

# ─── Types ────────────────────────────────────────────────────────────────────

EmotionLabel = Literal[
    "NEUTRAL",
    "FOCUSED",
    "CONCERN",
    "JOY",
    "WARM",
    "THINKING",
]

# ─── Trigger keyword banks ─────────────────────────────────────────────────────
# Each bank is a list of substring patterns (case-insensitive).
# Keep each list focused — 15–25 terms per emotion.

_TRIGGERS: dict[EmotionLabel, list[str]] = {
    "JOY": [
        "great", "excellent", "wonderful", "congrat", "perfect",
        "love it", "fantastic", "amazing", "success", "done!",
        "celebrate", "nice", "brilliant", "well done", "cheers",
        "happy", "delighted", "glad", "exciting", "outstanding",
        # Hinglish (DONNA's replies are Hinglish — English-only banks
        # left the avatar neutral through most conversations).
        "bahut badhiya", "kya baat hai", "shabaash", "mubarak",
        "shandar", "kaam ho gaya", "maza aa gaya", "badhaai",
    ],
    "WARM": [
        "thank", "appreciate", "feel", "understand", "here for you",
        "care", "support", "help you", "you're", "you are",
        "personal", "friend", "comfort", "heart", "kind",
        "empathy", "hope you", "how are you", "missing",
        "samajh sakti hoon", "main yahan hoon", "theek ho jayega",
        "apna khayal", "tum akeli nahi", "tum akele nahi",
    ],
    "CONCERN": [
        "sorry", "apologi", "unfortunate", "error", "fail",
        "problem", "issue", "wrong", "risk", "danger",
        "warning", "careful", "caution", "concern", "trouble",
        "cannot", "can't", "unable", "lost", "uncertain",
        "incorrect", "mistake", "bad", "critical",
        # Hinglish distress/risk signals. Deliberately specific —
        # bare 'ho gaya' would misfire on 'galat ho gaya' talk.
        "pareshani", "pareshan", "takleef", "dukh ho raha",
        "mushkil hai", "samajh nahi aa raha", "chinta ho rahi",
        "galat ho gaya", "bigad gaya", "khatra hai",
    ],
    "FOCUSED": [
        "analyz", "calculat", "process", "optimiz", "execut",
        "deploy", "implement", "code", "algorithm", "system",
        "debug", "error log", "configure", "architecture", "pipeline",
        "database", "query", "function", "class", "module",
        "performance", "benchmark", "precision",
        "verify kar liya", "check kar liya", "audit kar",
    ],
    "THINKING": [
        "interesting", "curious", "wonder", "perhaps", "maybe",
        "consider", "reflect", "philosophi", "explore", "contemplate",
        "ponder", "hypothes", "imagine", "what if", "how does",
        "could be", "uncertain", "unclear", "complex", "nuanced",
        "dekhte hain", "sochna padega", "kya hoga agar", "samjho toh",
    ],
    "NEUTRAL": [],  # Matched by exclusion — lowest score wins neutral
}

# ─── Per-emotion base weights ──────────────────────────────────────────────────
# Controls how much a single keyword match contributes to the emotion score.
# CONCERN and JOY are weighted slightly higher (clearer emotional signals).

_WEIGHTS: dict[EmotionLabel, float] = {
    "JOY":      1.3,
    "WARM":     1.1,
    "CONCERN":  1.2,
    "FOCUSED":  1.0,
    "THINKING": 0.9,
    "NEUTRAL":  0.0,
}

# ─── Threshold — minimum score to displace the current emotion ────────────────
_MIN_CONFIDENCE = 2.0

# ─── Continuity decay — weight of previous emotion carried into next turn ─────
_CONTINUITY_WEIGHT = 0.40  # 40% of previous score carries forward


@dataclass
class EmotionContext:
    """Persistent context maintained across conversation turns."""
    current_emotion: EmotionLabel = "NEUTRAL"
    prev_scores: dict[str, float] = field(default_factory=lambda: {e: 0.0 for e in _TRIGGERS})
    turn_count: int = 0
    last_updated: float = field(default_factory=time.monotonic)

    def decay(self) -> None:
        """Apply continuity decay — blend previous scores toward zero."""
        self.prev_scores = {
            k: v * _CONTINUITY_WEIGHT
            for k, v in self.prev_scores.items()
        }


def _score_text(text: str, scores: dict[str, float]) -> None:
    """
    Add keyword match scores to `scores` in-place.
    Uses simple substring search — case-insensitive.
    """
    lower = text.lower()
    for emotion, triggers in _TRIGGERS.items():
        if emotion == "NEUTRAL":
            continue
        weight = _WEIGHTS[emotion]
        for trigger in triggers:
            # Count non-overlapping occurrences
            count = lower.count(trigger)
            if count:
                scores[emotion] = scores.get(emotion, 0.0) + weight * count


def _pick_winner(scores: dict[str, float]) -> EmotionLabel:
    """
    Select the emotion with the highest score, falling back to NEUTRAL if
    no emotion clears the confidence threshold.
    """
    if not scores:
        return "NEUTRAL"

    best_emotion = max(scores, key=lambda e: scores[e])
    best_score   = scores[best_emotion]

    if best_score < _MIN_CONFIDENCE:
        return "NEUTRAL"

    return best_emotion  # type: ignore[return-value]


class SentiCore:
    """
    Emotional context classifier for Donna's avatar expression system.

    Usage (one instance per session, or shared singleton):
        senti = SentiCore()
        emotion = senti.classify(user_message, agent_response)

    Thread-safety: not thread-safe — use one instance per async context
    or wrap in a lock for concurrent access.
    """

    def __init__(self) -> None:
        self._ctx: dict[str, EmotionContext] = {}  # keyed by session_id

    # ── Public API ─────────────────────────────────────────────────────────────

    def classify(
        self,
        user_message: str,
        agent_response: str,
        session_id: str = "default",
    ) -> EmotionLabel:
        """
        Classify the emotional context from a user↔agent exchange.

        Analyses:
          1. User message — what emotional context is the user in?
          2. Agent response — what is Donna expressing?
          3. Conversation history — blend with previous turn's scores.

        Returns: the dominant EmotionLabel for this turn.
        """
        ctx = self._get_or_create_ctx(session_id)
        ctx.decay()

        # Fresh scores for this turn (start from decayed previous scores)
        scores: dict[str, float] = dict(ctx.prev_scores)

        # Score user message (half weight — it's the human's emotion, not DONNA's)
        _score_text(user_message, scores)
        # Scale user scores down so they influence but don't dominate
        scores = {k: v * 0.6 for k, v in scores.items()}

        # Score agent response (full weight — this is what DONNA is expressing)
        _score_text(agent_response, scores)

        # Pick winner
        emotion = _pick_winner(scores)

        # Update context
        ctx.current_emotion = emotion
        ctx.prev_scores = scores
        ctx.turn_count += 1
        ctx.last_updated = time.monotonic()

        return emotion

    def get_current(self, session_id: str = "default") -> EmotionLabel:
        """Return the current emotion for a session without classifying."""
        return self._get_or_create_ctx(session_id).current_emotion

    def reset(self, session_id: str = "default") -> None:
        """Reset emotional context for a session."""
        self._ctx[session_id] = EmotionContext()

    # ── Private ────────────────────────────────────────────────────────────────

    def _get_or_create_ctx(self, session_id: str) -> EmotionContext:
        if session_id not in self._ctx:
            self._ctx[session_id] = EmotionContext()
        return self._ctx[session_id]


# ─── Module-level singleton ───────────────────────────────────────────────────
# Shared across all WebSocket sessions.
# Each session maintains independent context via session_id key.

_senti_instance: SentiCore | None = None


def get_senticore() -> SentiCore:
    """Return the singleton SentiCore instance (lazy init)."""
    global _senti_instance
    if _senti_instance is None:
        _senti_instance = SentiCore()
    return _senti_instance
