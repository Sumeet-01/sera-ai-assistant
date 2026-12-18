"""
DONNA OS — Pronunciation / speech-normalization layer (spec §8).

Visible text stays natural Romanized Hinglish; only the internal
speech representation is normalized, and only for the Hindi TTS path
(display text returned to the client is untouched). Built-in defaults
fix the observed transliterator errors (DONNA→सेरा, Sangwan, common
tech terms); Sumeet's own corrections persist in
data/pronunciation.json and override defaults forever after.
"""

from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

_LOCK = threading.Lock()
_PATH = Path(__file__).resolve().parents[2] / "data" / "pronunciation.json"

# term (lowercase, roman) -> spoken form (Devanagari for Hindi TTS)
BUILTIN: dict[str, str] = {
    "sumeet": "सुमीत",
    "sangwan": "सांगवान",
    "donna": "डॉना",
    "backend": "बैकएंड",
    "frontend": "फ्रंटएंड",
    "database": "डेटाबेस",
    "deployment": "डिप्लॉयमेंट",
    "deploy": "डिप्लॉय",
    "api": "एपीआई",
    "authentication": "ऑथेंटिकेशन",
    "token": "टोकन",
    "architecture": "आर्किटेक्चर",
    "optimize": "ऑप्टिमाइज़",
    "accuracy": "अक्यूरेसी",
    "verify": "वेरिफाई",
    "verified": "वेरिफाइड",
    "successful": "सक्सेसफुल",
    "successfully": "सक्सेसफुली",
    "machine learning": "मशीन लर्निंग",
    "model": "मॉडल",
    "meeting": "मीटिंग",
    "kal": "कल",
}


def _load_user() -> dict:
    try:
        data = json.loads(_PATH.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_user(data: dict) -> None:
    _PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = _PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False))
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(_PATH)


def dictionary() -> dict[str, str]:
    """Effective term -> spoken map (user corrections win over built-ins)."""
    merged = dict(BUILTIN)
    merged.update({k.lower(): v for k, v in _load_user().items()})
    return merged


def upsert_correction(term: str, spoken_roman: str) -> dict:
    """Persist Sumeet's correction. Spoken form is stored in Devanagari
    (converted once here) so future synthesis uses it verbatim."""
    term = (term or "").strip()
    spoken_roman = (spoken_roman or "").strip()
    if not term or not spoken_roman:
        return {}
    from backend.perception.hinglish import hinglish_to_devanagari
    spoken_deva = hinglish_to_devanagari(spoken_roman)
    with _LOCK:
        data = _load_user()
        data[term.lower()] = spoken_deva
        _save_user(data)
    return {"term": term, "spoken_roman": spoken_roman, "spoken_devanagari": spoken_deva}


def normalize_speech_text(text: str) -> str:
    """Roman Hinglish -> mixed speech text (dictionary terms in
    Devanagari, rest still Roman for hinglish_to_devanagari to finish).
    Currency symbol is verbalized so TTS engines don't swallow it."""
    if not text:
        return text
    out = text.replace("₹", " रुपये ")
    merged = dictionary()
    # Longest terms first so multi-word entries win over their parts.
    for term in sorted(merged, key=len, reverse=True):
        pattern = r"(?<!\w)" + re.escape(term) + r"(?!\w)"
        out = re.sub(pattern, merged[term], out, flags=re.IGNORECASE)
    return out


def full_speech_text(roman_text: str) -> str:
    """Complete Hindi-path pipeline: normalize, then transliterate."""
    from backend.perception.hinglish import hinglish_to_devanagari
    return hinglish_to_devanagari(normalize_speech_text(roman_text))
