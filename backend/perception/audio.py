"""
S.E.R.A. OS — Audio Perception
Local-first transcription via faster-whisper (backend/perception/voice.py).
OpenAI Whisper API is an optional fallback if configured.
"""

from __future__ import annotations

from loguru import logger

from backend.core.config import settings


async def transcribe(audio_data: bytes, language: str = "en") -> dict:
    """
    Transcribe audio to text.
    Chain:
    1. Local faster-whisper (primary)
    2. OpenAI Whisper API (if OPENAI_API_KEY set)
    """
    # Primary: local faster-whisper
    try:
        from backend.perception.voice import transcribe_audio
        result = await transcribe_audio(audio_data, language=language)
        if result.get("status") == "ok" and result.get("text"):
            return {
                "text": result["text"],
                "confidence": 1.0,
                "language": result.get("language", language),
                "status": "ok",
            }
        logger.warning("Local STT produced no text, trying fallback")
    except Exception as e:
        logger.warning("Local STT failed: {}", e)

    # Fallback: OpenAI Whisper (optional)
    if settings.openai_api_key:
        try:
            return await _openai_whisper(audio_data, language)
        except Exception as e:
            logger.warning("OpenAI Whisper failed: {}", e)

    return {
        "text": "",
        "confidence": 0.0,
        "language": language,
        "error": "Audio transcription unavailable. Check STT model / OPENAI_API_KEY.",
        "status": "unavailable",
    }


async def _openai_whisper(audio_data: bytes, language: str) -> dict:
    """Transcribe using OpenAI Whisper API."""
    import httpx
    import io

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            "https://api.openai.com/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {settings.openai_api_key}"},
            files={"file": ("audio.webm", io.BytesIO(audio_data), "audio/webm")},
            data={"model": "whisper-1", "language": language},
        )
        response.raise_for_status()
        data = response.json()

        return {
            "text": data.get("text", ""),
            "confidence": 1.0,
            "language": language,
            "status": "ok",
        }
