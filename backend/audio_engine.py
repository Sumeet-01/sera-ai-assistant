"""
S.E.R.A — Audio Engine
Dual pipeline:
  STT — faster-whisper (tiny, CPU) for real-time transcription
  TTS — Kokoro-82M (primary) with pyttsx3 Windows fallback

Streaming TTS yields PCM chunks to minimise time-to-first-audio.
"""

from __future__ import annotations
import asyncio
import io
import os
import tempfile
import numpy as np
import soundfile as sf
from pathlib import Path
from typing import AsyncGenerator, Literal
from loguru import logger

from backend.config import settings

# ── Lazy imports (heavy models loaded once on first use) ──────────────────────
_whisper_model    = None
_kokoro_pipeline  = None
_kokoro_available: bool | None = None   # None = not yet checked

VoiceProfile = Literal["jarvis", "edith", "donna"]

_VOICE_MAP: dict[str, str] = {
    "jarvis": settings.voice_jarvis,   # bm_george  — British Male
    "edith":  settings.voice_edith,    # af_sky     — American Female
    "donna":  settings.voice_donna,    # af_bella   — Warm American Female
}


# ── STT ───────────────────────────────────────────────────────────────────────

def _load_whisper():
    global _whisper_model
    if _whisper_model is None:
        from faster_whisper import WhisperModel
        logger.info("Loading Whisper {} on {} / {}", settings.whisper_model,
                    settings.whisper_device, settings.whisper_compute_type)
        _whisper_model = WhisperModel(
            settings.whisper_model,
            device=settings.whisper_device,
            compute_type=settings.whisper_compute_type,
        )
        logger.success("Whisper loaded.")
    return _whisper_model


async def transcribe_audio(audio_bytes: bytes, language: str | None = None) -> dict:
    """
    Accepts raw PCM / WAV bytes, returns:
      { text, language, language_prob, segments }
    """
    model = await asyncio.get_event_loop().run_in_executor(None, _load_whisper)

    audio_io = io.BytesIO(audio_bytes)

    def _run():
        segments, info = model.transcribe(
            audio_io,
            language=language or settings.whisper_language,
            beam_size=5,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 500},
        )
        full_text = " ".join(seg.text.strip() for seg in segments)
        return {
            "text": full_text.strip(),
            "language": info.language,
            "language_prob": round(info.language_probability, 3),
        }

    result = await asyncio.get_event_loop().run_in_executor(None, _run)
    logger.debug("STT → {}", result["text"][:80])
    return result


# ── TTS ───────────────────────────────────────────────────────────────────────

def _is_kokoro_ready() -> bool:
    """Check if Kokoro model files are fully downloaded (non-zero weight file)."""
    global _kokoro_available
    if _kokoro_available is True:
        return True
    try:
        cache = os.path.expanduser("~/.cache/huggingface/hub")
        model_dir = os.path.join(cache, "models--hexgrad--Kokoro-82M")
        for root, dirs, files in os.walk(model_dir):
            for f in files:
                if f.endswith(".pth") and os.path.getsize(os.path.join(root, f)) > 1_000_000:
                    _kokoro_available = True
                    logger.info("Kokoro model ready.")
                    return True
    except Exception:
        pass
    return False


def _load_kokoro():
    global _kokoro_pipeline
    if _kokoro_pipeline is None:
        from kokoro import KPipeline
        logger.info("Loading Kokoro TTS pipeline …")
        _kokoro_pipeline = KPipeline(lang_code="a")   # 'a' = American English
        logger.success("Kokoro TTS loaded.")
    return _kokoro_pipeline


def _pyttsx3_synthesise(text: str) -> bytes:
    """Windows-native TTS fallback via pyttsx3. Returns WAV bytes."""
    import pyttsx3
    tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    tmp.close()
    try:
        engine = pyttsx3.init()
        engine.setProperty("rate", 175)
        engine.setProperty("volume", 0.95)
        # Prefer a female voice if available
        voices = engine.getProperty("voices")
        for v in voices:
            name_lower = v.name.lower()
            if "zira" in name_lower or "hazel" in name_lower or "female" in name_lower:
                engine.setProperty("voice", v.id)
                break
        engine.save_to_file(text, tmp.name)
        engine.runAndWait()
        with open(tmp.name, "rb") as fh:
            return fh.read()
    finally:
        try:
            os.unlink(tmp.name)
        except Exception:
            pass


def _kokoro_synthesise(text: str, voice: str, speed: float) -> bytes:
    """Blocking Kokoro synthesis — runs in a thread executor."""
    pipeline = _load_kokoro()
    audio_chunks: list[np.ndarray] = []
    generator = pipeline(text, voice=voice, speed=speed, split_pattern=r"\n+")
    for _, _, audio in generator:
        if audio is not None:
            audio_chunks.append(audio)
    if not audio_chunks:
        return b""
    combined = np.concatenate(audio_chunks)
    combined = (combined * 32767).clip(-32768, 32767).astype(np.int16)
    buf = io.BytesIO()
    sf.write(buf, combined, settings.tts_sample_rate, format="WAV", subtype="PCM_16")
    return buf.getvalue()


async def synthesise_speech(
    text: str,
    voice: VoiceProfile = "donna",
    speed: float | None = None,
) -> bytes:
    """
    Synthesise text to speech and return WAV bytes.
    Uses Kokoro-82M when available, falls back to pyttsx3 (Windows built-in).
    """
    loop = asyncio.get_event_loop()

    # Try Kokoro first (high quality)
    if _is_kokoro_ready():
        try:
            speaker_id = _VOICE_MAP.get(voice, settings.voice_donna)
            spd = speed or settings.tts_speed
            wav_bytes = await loop.run_in_executor(
                None, _kokoro_synthesise, text, speaker_id, spd
            )
            logger.debug("Kokoro TTS: {} chars → {} bytes", len(text), len(wav_bytes))
            return wav_bytes
        except Exception as exc:
            logger.warning("Kokoro TTS failed ({}), falling back to pyttsx3", exc)

    # pyttsx3 fallback
    logger.info("Using pyttsx3 TTS fallback")
    wav_bytes = await loop.run_in_executor(None, _pyttsx3_synthesise, text)
    logger.debug("pyttsx3 TTS: {} chars → {} bytes", len(text), len(wav_bytes))
    return wav_bytes


async def stream_speech(
    text: str,
    voice: VoiceProfile = "donna",
    speed: float | None = None,
) -> AsyncGenerator[bytes, None]:
    """
    Stream TTS audio as chunks for low latency.
    Tries Kokoro sentence-by-sentence (raw float32 PCM chunks);
    falls back to pyttsx3 (yields the full WAV as a single chunk).
    """
    if _is_kokoro_ready():
        try:
            loop = asyncio.get_event_loop()
            pipeline = await loop.run_in_executor(None, _load_kokoro)
            speaker_id = _VOICE_MAP.get(voice, settings.voice_donna)
            spd = speed or settings.tts_speed

            queue: asyncio.Queue[bytes | None] = asyncio.Queue()

            def _produce():
                try:
                    gen = pipeline(text, voice=speaker_id, speed=spd, split_pattern=r"[.!?]\s+")
                    for _, _, audio in gen:
                        if audio is not None:
                            pcm = audio.astype(np.float32).tobytes()
                            loop.call_soon_threadsafe(queue.put_nowait, pcm)
                finally:
                    loop.call_soon_threadsafe(queue.put_nowait, None)  # sentinel

            loop.run_in_executor(None, _produce)

            while True:
                chunk = await queue.get()
                if chunk is None:
                    break
                yield chunk
            return
        except Exception as exc:
            logger.warning("Kokoro stream failed ({}), falling back to pyttsx3", exc)

    # pyttsx3 fallback — synthesise whole utterance then yield in chunks
    logger.info("stream_speech: pyttsx3 fallback")
    wav_bytes = await asyncio.get_event_loop().run_in_executor(None, _pyttsx3_synthesise, text)
    chunk_size = 4096
    for i in range(0, len(wav_bytes), chunk_size):
        yield wav_bytes[i:i + chunk_size]


# ── Helper: get voice label for display ──────────────────────────────────────

def voice_display_name(voice: str) -> str:
    return {
        "jarvis": "J.A.R.V.I.S",
        "edith":  "E.D.I.T.H",
        "donna":  "Donna",
    }.get(voice, voice.title())
