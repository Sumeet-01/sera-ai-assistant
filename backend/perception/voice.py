"""
S.E.R.A. OS — Voice Stack (Local-First)
Speech-to-Text via faster-whisper | Text-to-Speech via kokoro-onnx.

Fix log (Phase 5D+):
  - voices.bin (binary) replaces voices.json (pickled, wrong format)
  - Added macOS system TTS fallback so voice ALWAYS works even if Kokoro fails
  - generate_speech returns silence-safe bytes (never raises to caller)
"""

from __future__ import annotations

import io
import os
import platform
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np
import soundfile as sf
from loguru import logger

from backend.core.config import settings
from backend.perception.edge_tts import block_edge, edge_is_blocked, generate_edge_speech

# ── Model state ──────────────────────────────────────────────────────────────
_stt_model = None
_tts_model  = None

# Phrase cache: repeated short phrases ("Namaste Sumeet", acknowledgements)
# synthesize once, then replay instantly.
_phrase_cache: dict[tuple, bytes] = {}
_PHRASE_CACHE_MAX = 200


def _wav_is_silence(wav_bytes: bytes) -> bool:
    try:
        data, _sr = sf.read(io.BytesIO(wav_bytes))
        return bool(data.size == 0 or float(abs(data).max()) < 0.001)
    except Exception:
        return False

MODELS_DIR = Path("backend/data/models")
MODELS_DIR.mkdir(parents=True, exist_ok=True)

# Prefer the new binary voices file; fall back to old json name if somehow present
_VOICES_BIN  = MODELS_DIR / "voices.bin"
_VOICES_V1   = MODELS_DIR / "voices-v1.0.bin"
_MODEL_ONNX  = MODELS_DIR / "kokoro-v0_19.onnx"


def _find_voices_file() -> Path | None:
    for p in (_VOICES_BIN, _VOICES_V1):
        if p.exists():
            return p
    return None


# ── STT (faster-whisper) ──────────────────────────────────────────────────────

def get_stt_model():
    global _stt_model
    if _stt_model is None:
        try:
            from faster_whisper import WhisperModel
            logger.info("Loading STT model: {}", settings.whisper_model)
            device       = settings.whisper_device
            compute_type = "int8" if device == "cpu" else "float16"
            _stt_model   = WhisperModel(settings.whisper_model, device=device, compute_type=compute_type)
        except Exception as e:
            logger.error("Failed to load STT model: {}", e)
            raise
    return _stt_model


async def transcribe_audio(audio_data: bytes, language: str = "hi") -> dict:
    """Transcribe audio bytes using faster-whisper (Hindi/Hinglish-first;
    language=None would auto-detect, but Hinglish is the only input mode)."""
    try:
        model    = get_stt_model()
        audio_io = io.BytesIO(audio_data)
        segments, info = model.transcribe(audio_io, beam_size=5, language=language)
        text = " ".join(s.text for s in segments)
        return {
            "text": text.strip(),
            "language": info.language,
            "language_probability": info.language_probability,
            "status": "ok",
        }
    except Exception as e:
        logger.error("STT Error: {}", e)
        return {"text": "", "status": "error", "error": str(e)}


# ── TTS (kokoro-onnx, with macOS say fallback) ────────────────────────────────

def get_tts_model():
    """
    Lazy-load Kokoro TTS model.

    Requires:
      - backend/data/models/kokoro-v0_19.onnx
      - backend/data/models/voices.bin  (binary format, NOT voices.json)

    Download voices.bin:
      curl -L https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin
           -o backend/data/models/voices.bin
    """
    global _tts_model
    if _tts_model is None:
        voices = _find_voices_file()
        if not _MODEL_ONNX.exists():
            raise FileNotFoundError(f"Kokoro ONNX model not found at {_MODEL_ONNX}")
        if voices is None:
            raise FileNotFoundError(
                "voices.bin not found. Run: "
                "curl -L https://github.com/thewh1teagle/kokoro-onnx/releases/download/"
                "model-files-v1.0/voices-v1.0.bin -o backend/data/models/voices.bin"
            )
        try:
            from kokoro_onnx import Kokoro
            logger.info("Loading Kokoro TTS: model={} voices={}", _MODEL_ONNX.name, voices.name)
            _tts_model = Kokoro(str(_MODEL_ONNX), str(voices))
            logger.success("Kokoro TTS loaded ✅")
        except Exception as e:
            logger.error("Failed to load Kokoro TTS: {}", e)
            raise
    return _tts_model


def _macos_say_fallback(text: str, lang: str = "en-us") -> bytes:
    """
    Generate speech using macOS built-in 'say' command.
    Voice matched to language: Lekha (hi_IN) for Hindi, Samantha otherwise.
    Returns WAV bytes. Used when Kokoro is unavailable.
    """
    say_voice = "Lekha" if lang.startswith("hi") else "Samantha"
    with tempfile.NamedTemporaryFile(suffix=".aiff", delete=False) as aiff_f:
        aiff_path = aiff_f.name

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as wav_f:
        wav_path = wav_f.name

    try:
        # Use 'say' to write AIFF
        subprocess.run(
            ["say", "-v", say_voice, "-o", aiff_path, text],
            check=True,
            capture_output=True,
            timeout=30,
        )
        # Convert AIFF → WAV using afconvert
        subprocess.run(
            ["afconvert", "-f", "WAVE", "-d", "LEI16@22050", aiff_path, wav_path],
            check=True,
            capture_output=True,
            timeout=15,
        )
        with open(wav_path, "rb") as f:
            return f.read()
    except Exception as e:
        logger.warning("macOS say fallback failed: {} — returning silence", e)
        return _silence_wav()
    finally:
        for p in (aiff_path, wav_path):
            if os.path.exists(p):
                os.remove(p)


def _silence_wav(duration_s: float = 1.0, sample_rate: int = 22050) -> bytes:
    """Return a short WAV of silence — guarantees the audio pipeline doesn't break."""
    samples = np.zeros(int(duration_s * sample_rate), dtype=np.float32)
    buf = io.BytesIO()
    sf.write(buf, samples, sample_rate, format="WAV")
    return buf.getvalue()


async def generate_speech(
    text: str, voice: str = "af_bella", speed: float = 1.0, lang: str = "en-us",
) -> bytes:
    """
    Generate WAV speech bytes from text. Never raises.

    Engine priority:
      Edge Neural female voices first (hi-IN-SwaraNeural for Donna —
      benchmarked most natural; macOS Lekha is intelligible but robotic,
      Kokoro Hindi garbled) with a first-byte watchdog + 60s circuit
      breaker, then local fallbacks: macOS Lekha (Hindi) → Kokoro ONNX
      → macOS say → silence. TTS_ENGINE=local disables Edge (offline).
    Identical phrases are served from an in-memory cache.
    """
    if not text.strip():
        return _silence_wav(0.5)

    cache_key = (text, voice, round(float(speed), 2), lang)
    if cache_key in _phrase_cache:
        return _phrase_cache[cache_key]

    wav = await _generate_speech_uncached(text, voice, speed, lang)

    if len(_phrase_cache) >= _PHRASE_CACHE_MAX:
        _phrase_cache.pop(next(iter(_phrase_cache)))
    _phrase_cache[cache_key] = wav
    return wav


async def _generate_speech_uncached(
    text: str, voice: str, speed: float, lang: str,
) -> bytes:
    # 0. Edge Neural (natural female voices) with watchdog + circuit
    # breaker. Donna is female: hi-IN-SwaraNeural. On timeout/failure
    # we block Edge for 60s and fall through to local voices, so a
    # reply stays mostly in one voice instead of flip-flopping.
    engine = (getattr(settings, "tts_engine", "auto") or "auto").lower()
    if engine in ("auto", "edge") and not edge_is_blocked():
        try:
            wav = await generate_edge_speech(text, lang=("hi" if lang.startswith("hi") else "en"))
            if not _wav_is_silence(wav):
                logger.debug("Edge Neural TTS: {} chars → {} bytes WAV", len(text), len(wav))
                return wav
            raise RuntimeError("Edge TTS returned silence")
        except Exception as e:
            logger.warning("Edge TTS unavailable ({}), blocking 60s, using local voice", e)
            block_edge(60)

    # 1. macOS Lekha for Hindi (best local Hindi pronunciation + fast).
    if lang.startswith("hi") and platform.system() == "Darwin":
        try:
            wav = _macos_say_fallback(text, lang="hi")
            if not _wav_is_silence(wav):
                logger.debug("macOS Lekha TTS: {} chars → {} bytes WAV", len(text), len(wav))
                return wav
            logger.warning("macOS Lekha returned silence, trying Kokoro")
        except Exception as e:
            logger.warning("macOS Lekha TTS failed ({}), trying Kokoro", e)

    # 2. Try Kokoro (requested lang; English voices fall back to en-us.
    #     Hindi NEVER falls back to en-us — that causes English-accented Hindi.)
    attempt_langs = [lang]
    if lang.startswith("en") and lang != "en-us":
        attempt_langs.append("en-us")
    for attempt_lang in attempt_langs:
        try:
            model = get_tts_model()
            samples, sample_rate = model.create(text, voice=voice, speed=speed, lang=attempt_lang)
            out = io.BytesIO()
            sf.write(out, samples, sample_rate, format="WAV")
            logger.debug("Kokoro TTS [{}|{}]: {} chars → {} bytes WAV", voice, attempt_lang, len(text), out.tell())
            return out.getvalue()
        except Exception as e:
            logger.warning("Kokoro TTS [{}|{}] failed ({}), trying fallback", voice, attempt_lang, e)

    # 3. macOS say fallback (language-matched voice)
    try:
        wav = _macos_say_fallback(text, lang=lang)
        logger.info("macOS say TTS: {} bytes WAV", len(wav))
        return wav
    except Exception as e:
        logger.error("Both TTS engines failed: {}", e)

    # 4. Silence (pipeline still works, avatar just won't move mouth)
    return _silence_wav(2.0)
