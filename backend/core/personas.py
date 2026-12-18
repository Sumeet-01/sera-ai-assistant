"""
Donna OS — Voice Persona & Language (back-compat listing surface).

The canonical personality lives in ``backend/core/personality.py``
(single source of truth for every LLM provider). This module keeps the
historical shape used by the voices endpoint and voice resolution:
one Donna persona, Hinglish by default. Personality text below is
re-exported from the canonical module so the two can never drift.
"""

from __future__ import annotations

from backend.core.personality import BASE_STYLE, LANGUAGE_INSTRUCTION


PERSONAS: dict[str, dict] = {
    "donna": {
        "label": "DONNA",
        # Hindi voice only — Donna speaks Hinglish, never English/Hindi-pure.
        "tts_voice": "hf_beta",
        "tts_lang": "hi",
        "tts_speed": 1.0,
        "tts_voice_hi": "hf_beta",
        "tts_lang_hi": "hi",
        "tts_speed_hi": 1.0,
        "stt_lang": "hi",
        "style": BASE_STYLE,
    },
}

DEFAULT_PERSONA = "donna"


LANGUAGES: dict[str, dict] = {
    "hinglish": {
        "label": "Hinglish",
        "tts_lang": "hi",
        "stt_lang": "hi",
        "instruction": LANGUAGE_INSTRUCTION,
    },
}

DEFAULT_LANGUAGE = "hinglish"


def get_persona(name: str | None) -> dict:
    """Return Donna's preset (the only persona)."""
    return PERSONAS[DEFAULT_PERSONA]


def get_language(name: str | None) -> dict:
    """Return the Hinglish preset (the only listed language)."""
    return LANGUAGES[DEFAULT_LANGUAGE]


def persona_names() -> list[str]:
    return list(PERSONAS.keys())


def language_names() -> list[str]:
    return list(LANGUAGES.keys())


def resolve_voice(persona: str | None, language: str | None) -> tuple[str, str, float]:
    """
    Resolve (tts_voice, tts_lang, speed). Always Donna's Hindi voice —
    Hinglish text is transliterated to Devanagari before synthesis
    (see backend/perception/hinglish.py) so pronunciation is natural.
    """
    p = PERSONAS[DEFAULT_PERSONA]
    return (
        p.get("tts_voice_hi", p["tts_voice"]),
        p.get("tts_lang_hi", "hi"),
        float(p.get("tts_speed_hi", p.get("tts_speed", 1.0))),
    )
