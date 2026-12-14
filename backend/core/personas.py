"""
S.E.R.A. OS — Voice Personas & Languages
Presets for assistant voice, language, and communication style.
Selected per-request from the frontend; never global state.
"""

from __future__ import annotations


PERSONAS: dict[str, dict] = {
    "jarvis": {
        "label": "JARVIS",
        # English: British male, slightly slowed for gravitas.
        "tts_voice": "bm_george",
        "tts_lang": "en-gb",
        "tts_speed": 0.92,
        # Hindi: deep male Hindi voice (closest local match to the
        # Hindi-dub JARVIS baritone; exact film voice is unavailable).
        "tts_voice_hi": "hm_omega",
        "tts_lang_hi": "hi",
        "tts_speed_hi": 0.95,
        "stt_lang": "en",
        "style": (
            "Speak as JARVIS: precise, formal, composed British-butler efficiency. "
            "Address the user as 'sir' occasionally (not every sentence). "
            "Keep responses crisp and competent."
        ),
    },
    "edith": {
        "label": "EDITH",
        "tts_voice": "af_sarah",
        "tts_lang": "en-us",
        "tts_speed": 1.0,
        "tts_voice_hi": "hf_alpha",
        "tts_lang_hi": "hi",
        "tts_speed_hi": 1.0,
        "stt_lang": "en",
        "style": (
            "Speak as EDITH: warm, sharp, lightly playful. "
            "Confident and direct, with a touch of dry wit. Never stiff."
        ),
    },
    "donna": {
        "label": "DONNA",
        "tts_voice": "af_bella",
        "tts_lang": "en-us",
        "tts_speed": 1.0,
        "tts_voice_hi": "hf_beta",
        "tts_lang_hi": "hi",
        "tts_speed_hi": 1.0,
        "stt_lang": "en",
        "style": (
            "Speak as DONNA: friendly, natural, conversational. "
            "Match the user's language energy. Plain and warm."
        ),
    },
}

DEFAULT_PERSONA = "donna"


LANGUAGES: dict[str, dict] = {
    "english": {
        "label": "English",
        "tts_lang": "en-us",
        "stt_lang": "en",
        "instruction": "Respond in English.",
    },
    "hinglish": {
        "label": "Hinglish",
        "tts_lang": "en-us",
        "stt_lang": "hi",
        "instruction": (
            "Respond in Hinglish (Hindi written in Latin script mixed naturally "
            "with English), matching the user's mix."
        ),
    },
    "hindi": {
        "label": "हिन्दी",
        "tts_lang": "hi",
        "stt_lang": "hi",
        "instruction": "Respond in Hindi (Devanagari script).",
    },
}

DEFAULT_LANGUAGE = "english"


def get_persona(name: str | None) -> dict:
    """Return persona preset, falling back to default."""
    return PERSONAS.get((name or "").lower(), PERSONAS[DEFAULT_PERSONA])


def get_language(name: str | None) -> dict:
    """Return language preset, falling back to default."""
    return LANGUAGES.get((name or "").lower(), LANGUAGES[DEFAULT_LANGUAGE])


def persona_names() -> list[str]:
    return list(PERSONAS.keys())


def language_names() -> list[str]:
    return list(LANGUAGES.keys())


def resolve_voice(persona: str | None, language: str | None) -> tuple[str, str, float]:
    """
    Resolve (tts_voice, tts_lang, speed) for a persona + language pair.
    Hindi/Hinglish always use the persona's native Hindi voice — never an
    English voice reading Hindi (the "British guy speaking Hindi" problem).
    """
    p = get_persona(persona)
    lang_id = (language or "").lower()
    if lang_id in ("hindi", "hinglish"):
        return (
            p.get("tts_voice_hi", p["tts_voice"]),
            p.get("tts_lang_hi", "hi"),
            float(p.get("tts_speed_hi", p.get("tts_speed", 1.0))),
        )
    return (p["tts_voice"], p["tts_lang"], float(p.get("tts_speed", 1.0)))
