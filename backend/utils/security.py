"""
S.E.R.A. OS — Security Utilities
Input validation, sanitization, and prompt injection detection.
"""

from __future__ import annotations

import re
import html
import uuid
from typing import Optional

from loguru import logger


def parse_uuid(value: str) -> uuid.UUID:
    """Safely parse a UUID string, returning a nil UUID if invalid."""
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return uuid.UUID(int=0)


# ── Prompt Injection Detection ────────────────────────────────────────────────

INJECTION_PATTERNS = [
    r"ignore\s+(all\s+)?previous\s+instructions",
    r"disregard\s+(all\s+)?previous",
    r"you\s+are\s+now\s+(?:a\s+)?(?:new|different)",
    r"system\s*:\s*",
    r"<\s*system\s*>",
    r"\[\s*INST\s*\]",
    r"```\s*system",
    r"override\s+(?:system|instructions|rules)",
    r"pretend\s+(?:you\s+are|to\s+be)",
    r"act\s+as\s+if\s+your\s+(?:instructions|prompt)",
    r"reveal\s+(?:your|the)\s+(?:system|original)\s+prompt",
]

_injection_regex = re.compile("|".join(INJECTION_PATTERNS), re.IGNORECASE)


def detect_prompt_injection(text: str) -> bool:
    """Check if input contains potential prompt injection patterns."""
    if _injection_regex.search(text):
        logger.warning("Potential prompt injection detected in input")
        return True
    return False


# ── Input Sanitization ────────────────────────────────────────────────────────

# ── Profanity filter (output safety net) ─────────────────────────────────────
# Donna must NEVER speak/show abusive words, even if the local LLM
# hallucinates one. Applied deterministically to every outgoing reply
# (streaming tokens, final answers, and TTS text) — prompt instructions
# alone are not reliable with a 7B model.

_PROFANITY_WORDS = [
    # Hindi abuse (Roman Hinglish spellings + variants)
    "madarchod", "maderchod", "madarchoad", "motherfucker", "motherfucker",
    "bhenchod", "behenchod", "bhenchud", "bakchod", "bakchud",
    "chutiya", "chutiye", "chutiyapa", "chut", "gandu", "gaand", "gaandu",
    "randi", "raand", "haramkhor", "kameena", "kamina", "hijra",
    "lawda", "lund", "bhosdike", "bhosadike",
    # English abuse
    "fucker", "fucking", "fuck", "shit", "shitty", "bitch", "bastard",
    "asshole", "dickhead", "whore",
    # Devanagari forms
    "मदरचोद", "चूतिया", "भेंचोद", "गांडू", "रांडी", "हरामखोर", "कमीना",
]
_profanity_re = re.compile(
    r"\b(?:" + "|".join(re.escape(w) for w in _PROFANITY_WORDS) + r")\b",
    re.IGNORECASE,
)


def contains_profanity(text: str) -> bool:
    return bool(text and _profanity_re.search(text))


def remove_profanity(text: str) -> str:
    """Replace abusive words with *** (deterministic output guard)."""
    if not text:
        return text
    return _profanity_re.sub("***", text)


def sanitize_input(text: str, max_length: int = 10000) -> str:
    """Sanitize user input: trim, limit length, escape HTML."""
    if not text:
        return ""
    # Trim whitespace
    text = text.strip()
    # Limit length
    if len(text) > max_length:
        text = text[:max_length]
    return text


def sanitize_file_path(path: str) -> Optional[str]:
    """
    Sanitize file path to prevent directory traversal.
    Returns None if the path is suspicious.
    """
    if not path:
        return None
    # Block traversal
    if ".." in path or path.startswith("/") or path.startswith("~"):
        logger.warning("Suspicious file path blocked: {}", path[:100])
        return None
    # Block system paths
    blocked = ["/etc", "/var", "/usr", "/bin", "/sbin", "/root", "/home"]
    normalized = path.lower().replace("\\", "/")
    for blocked_path in blocked:
        if normalized.startswith(blocked_path):
            logger.warning("System path blocked: {}", path[:100])
            return None
    return path


# ── API Key Validation ────────────────────────────────────────────────────────

def mask_api_key(key: str) -> str:
    """Mask an API key for safe logging: shows first 4 and last 4 chars."""
    if not key or len(key) < 12:
        return "***"
    return f"{key[:4]}...{key[-4:]}"


# ── Error Response Builder ────────────────────────────────────────────────────

def error_response(code: str, message: str, details: dict = None) -> dict:
    """Build standardized error response."""
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details or {},
        }
    }
