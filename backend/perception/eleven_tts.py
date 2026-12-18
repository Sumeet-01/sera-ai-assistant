"""
Donna voice — ElevenLabs text-to-speech (cloud).

Follows the ElevenLabs text-to-speech skill: official Python SDK
(`ElevenLabs().text_to_speech.convert(...)`), premade voice from the
account (Sarah, plan-available), realtime model `eleven_v4_turbo`.
The SDK returns MP3 chunks; Donna's playback/lip-sync pipeline expects
WAV, so output is transcoded with ffmpeg (a converter, not a model).

Configuration (server-side only, never browser):
  ELEVENLABS_API_KEY   — loaded by pydantic-settings from .env (onboarding
                         also stores it in the macOS Keychain)
  ELEVENLABS_VOICE_ID  — owner's production voice EaBs7G1VibMrNAuz2Na7
                         (only reached when DONNA_PRODUCTION_MODE=true)
  ELEVENLABS_MODEL_ID  — default eleven_v4_turbo (~100ms, realtime agents)
"""

from __future__ import annotations

import asyncio
import shutil
import subprocess

from loguru import logger

from backend.core.config import settings

_client = None


def elevenlabs_configured() -> bool:
    return bool(getattr(settings, "elevenlabs_api_key", ""))


def _get_client():
    global _client
    if _client is None:
        from elevenlabs import ElevenLabs
        # api_key explicit: settings loaded it from .env (the SDK would
        # also read ELEVENLABS_API_KEY from the process environment).
        _client = ElevenLabs(api_key=settings.elevenlabs_api_key)
    return _client


def _mp3_to_wav(mp3: bytes) -> bytes | None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not mp3:
        return None
    try:
        proc = subprocess.run(
            [ffmpeg, "-v", "error", "-i", "pipe:0", "-f", "wav", "-ar", "22050", "-ac", "1", "pipe:1"],
            input=mp3, capture_output=True, timeout=30,
        )
        if proc.returncode == 0 and proc.stdout and proc.stdout[:4] == b"RIFF":
            return proc.stdout
    except Exception as e:
        logger.warning("ElevenLabs mp3->wav transcode failed: {}", e)
    return None


def _synth_sync(text: str, lang: str) -> bytes:
    from elevenlabs import VoiceSettings

    client = _get_client()
    voice_id = getattr(settings, "elevenlabs_voice_id", "") or "EaBs7G1VibMrNAuz2Na7"
    model_id = getattr(settings, "elevenlabs_model_id", "") or "eleven_v4_turbo"
    kwargs: dict = {
        "text": text,
        "voice_id": voice_id,
        "model_id": model_id,
        # DONNA voice character (personality.VOICE_CHARACTER): calm
        # confidence and professional steadiness over expressive
        # variation — higher stability keeps turn-to-turn delivery
        # consistent; similarity stays at the premade-voice sweet spot.
        "voice_settings": VoiceSettings(stability=0.62, similarity_boost=0.75),
    }
    # language_code guides pronunciation where the model supports it
    # (not supported on eleven_multilingual_v2 per the skill docs).
    if model_id != "eleven_multilingual_v2":
        kwargs["language_code"] = "hi" if (lang or "").startswith("hi") else "en"
    audio = client.text_to_speech.convert(**kwargs)
    return b"".join(audio)


async def generate_elevenlabs_speech(text: str, lang: str = "hi") -> bytes:
    """Synthesize speech via ElevenLabs; returns WAV bytes. Raises on failure."""
    if not elevenlabs_configured():
        raise RuntimeError("ELEVENLABS_API_KEY not configured")
    mp3 = await asyncio.to_thread(_synth_sync, text, lang)
    if not mp3:
        raise RuntimeError("ElevenLabs returned no audio")
    wav = await asyncio.to_thread(_mp3_to_wav, mp3)
    if not wav:
        raise RuntimeError("ElevenLabs mp3->wav transcode failed")
    return wav
