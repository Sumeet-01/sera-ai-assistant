"""
Donna OS — Voice Stack (Local-First)
Speech-to-Text via faster-whisper | Text-to-Speech via kokoro-onnx.

Fix log (Phase 5D+):
  - voices.bin (binary) replaces voices.json (pickled, wrong format)
  - Added macOS system TTS fallback so voice ALWAYS works even if Kokoro fails
  - generate_speech returns silence-safe bytes (never raises to caller)
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import platform
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

import httpx
import numpy as np
import soundfile as sf
from loguru import logger

from backend.core.config import settings
from backend.perception.edge_tts import block_edge, edge_is_blocked, generate_edge_speech
from backend.perception.eleven_tts import elevenlabs_configured, generate_elevenlabs_speech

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


def _audio_suffix(audio_data: bytes) -> str:
    """Sniff container format from magic bytes (Hex needs the extension)."""
    if audio_data[:4] == b"RIFF":
        return ".wav"
    if audio_data[:4] == b"OggS":
        return ".ogg"
    if audio_data[:3] == b"ID3" or audio_data[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return ".mp3"
    if len(audio_data) > 8 and audio_data[4:8] == b"ftyp":
        return ".m4a"
    if audio_data[:4] == b"\x1a\x45\xdf\xa3":
        return ".webm"
    return ".webm"  # browser MediaRecorder default


def _parse_hex_output(stdout: str) -> str:
    """Extract transcript text from `hex transcribe --json` output."""
    raw = (stdout or "").strip()
    if not raw:
        return ""
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return raw  # plain-text mode fallback
    if isinstance(data, str):
        return data.strip()
    if isinstance(data, dict):
        for key in ("text", "transcript", "result"):
            val = data.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
        # Nested shapes e.g. {"data": {"text": ...}} / {"result": {"text": ...}}
        for key in ("data", "result", "output"):
            nested = data.get(key)
            if isinstance(nested, dict):
                for k2 in ("text", "transcript"):
                    if isinstance(nested.get(k2), str) and nested[k2].strip():
                        return nested[k2].strip()
        # Segment-list shapes e.g. {"segments": [{"text": "..."}, ...]}
        for key in ("segments", "chunks", "utterances"):
            segs = data.get(key)
            if isinstance(segs, list) and segs:
                parts = []
                for seg in segs:
                    if isinstance(seg, dict):
                        t = seg.get("text") or seg.get("transcript") or ""
                    else:
                        t = str(seg)
                    if t.strip():
                        parts.append(t.strip())
                if parts:
                    return " ".join(parts)
        raise RuntimeError(f"Unrecognized hex transcribe JSON shape: {list(data)[:6]}")
    return raw


def _transcribe_with_hex(audio_data: bytes, language: str) -> str:
    """Transcribe via the Hex app's local models (`hex transcribe` CLI).

    Works with the Hex app stopped; needs a model installed
    (`hex model install whisper_large_v3_turbo`). Raises on any failure
    so the caller can fall back to faster-whisper.
    """
    exe = shutil.which("hex")
    if not exe:
        raise RuntimeError("hex CLI not found on PATH")
    suffix = _audio_suffix(audio_data)
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
        f.write(audio_data)
        path = f.name
    try:
        proc = subprocess.run(
            [exe, "transcribe", "--json", "--language", language or "hi", path],
            capture_output=True, text=True, timeout=120,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"hex transcribe failed ({proc.returncode}): {(proc.stderr or '')[:200]}")
        text = _parse_hex_output(proc.stdout)
        if not text:
            raise RuntimeError("hex transcribe returned empty text")
        return text
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


# ── Custom vocabulary (Hex-style spelling fixes) ─────────────────────────────
# Stored in backend/data/vocabulary.json as [{"wrong": "sumeet sir", "right": "Sumeet"}]
# or plain strings (exact spelling enforced case-insensitively, whole-word).
# Applied as post-correction on every transcript — the STT engines get no
# reliable custom-vocabulary biasing on this stack, so deterministic fixes win.

import re as _re

_VOCAB_PATH = MODELS_DIR.parent / "vocabulary.json"


def load_vocabulary(path: Path = _VOCAB_PATH) -> list[dict]:
    try:
        raw = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return []
    out: list[dict] = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str) and item.strip():
                out.append({"wrong": item.strip().lower(), "right": item.strip()})
            elif isinstance(item, dict) and item.get("wrong") and item.get("right"):
                out.append({"wrong": str(item["wrong"]).strip().lower(),
                            "right": str(item["right"]).strip()})
    return out


def apply_vocabulary(text: str, entries: list[dict] | None = None) -> str:
    """Whole-word/phrase spelling correction (case-insensitive match,
    replacement keeps its own casing). No entries -> text unchanged."""
    if not text:
        return text
    if entries is None:
        entries = load_vocabulary()
    result = text
    for e in entries:
        wrong = e.get("wrong", "").strip().lower()
        right = e.get("right", "").strip()
        if not wrong or not right:
            continue
        pattern = r"(?<!\w)" + _re.escape(wrong) + r"(?!\w)"
        result = _re.sub(pattern, right.replace("\\", "\\\\"), result, flags=_re.IGNORECASE)
    return result


def _normalize_to_wav(audio_data: bytes) -> bytes | None:
    """Transcode any browser container (webm/opus, mp4/aac, ogg, ...) to
    16kHz mono WAV via ffmpeg. Some Chromium forks (e.g. Arc) emit
    MediaRecorder containers that `hex` and PyAV reject outright
    ("Invalid data found when processing input") even though the audio
    itself is fine — normalizing here makes STT container-proof."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not audio_data:
        return None
    try:
        proc = subprocess.run(
            [ffmpeg, "-v", "error", "-i", "pipe:0", "-f", "wav", "-ar", "16000", "-ac", "1", "pipe:1"],
            input=audio_data, capture_output=True, timeout=30,
        )
        if proc.returncode == 0 and proc.stdout and proc.stdout[:4] == b"RIFF":
            return proc.stdout
    except Exception as e:
        logger.warning("ffmpeg normalize failed: {}", e)
    return None


def _parse_cloud_transcript(payload: dict) -> str:
    """Gemini generateContent payload -> transcript text (first candidate)."""
    try:
        parts = (payload.get("candidates") or [{}])[0].get("content", {}).get("parts") or []
        return "".join(p.get("text", "") for p in parts).strip()
    except Exception:
        return ""


async def _transcribe_with_gemini_cloud(audio_data: bytes, language: str) -> str:
    """Cloud STT via Google Gemini audio input — NO local model runs.
    Audio is sent as inline base64 (utterances are short); the same
    normalization to WAV happens before this in transcribe_audio."""
    api_key = getattr(settings, "gemini_api_key", "")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not set — cloud STT unavailable")
    suffix = _audio_suffix(audio_data)
    mime = {".wav": "audio/wav", ".webm": "audio/webm", ".m4a": "audio/mp4",
            ".mp3": "audio/mpeg", ".ogg": "audio/ogg"}.get(suffix, "audio/wav")
    prompt = (
        f"Transcribe this audio exactly as spoken. The spoken language is "
        f"Hindi/Hinglish (code: {language or 'hi'}). Return ONLY the transcript text."
    )
    payload = {
        "contents": [{"parts": [
            {"inlineData": {"mimeType": mime, "data": base64.b64encode(audio_data).decode()}},
            {"text": prompt},
        ]}],
        "generationConfig": {"temperature": 0},
    }
    model = getattr(settings, "gemini_model", "") or "gemini-2.5-flash"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    async with httpx.AsyncClient(timeout=60) as client:
        r = await client.post(url, json=payload, headers={"x-goog-api-key": api_key})
        r.raise_for_status()
        text = _parse_cloud_transcript(r.json())
    if not text:
        raise RuntimeError("cloud STT returned empty transcript")
    return text


async def transcribe_audio(audio_data: bytes, language: str = "hi") -> dict:
    """Transcribe audio bytes (Hindi/Hinglish-first).

    STT_ENGINE=cloud (DEFAULT): Google Gemini — no local model runs, and
    there is deliberately NO local fallback (a cloud failure surfaces as
    an error, never a surprise local load). "hex"/"whisper" remain as
    explicit local opt-ins with their existing fallback chain.
    """
    if not audio_data:
        return {"text": "", "language": language or "hi", "status": "ok", "engine": "empty"}

    # Container-proofing: normalize anything that isn't already WAV.
    if _audio_suffix(audio_data) != ".wav":
        wav = await asyncio.to_thread(_normalize_to_wav, audio_data)
        if wav:
            audio_data = wav
        else:
            logger.warning("STT: could not normalize container ({} bytes), trying raw", len(audio_data))

    engine = (getattr(settings, "stt_engine", "cloud") or "cloud").lower()
    if engine == "cloud":
        try:
            text = await _transcribe_with_gemini_cloud(audio_data, language or "hi")
            return {
                "text": apply_vocabulary(text.strip()),
                "language": language or "hi",
                "status": "ok",
                "engine": "gemini-cloud",
            }
        except Exception as e:
            if len(audio_data) < 2000:
                logger.warning("Cloud STT: empty/tiny audio ({} bytes): {}", len(audio_data), e)
                return {"text": "", "language": language or "hi", "status": "ok", "engine": "empty"}
            logger.error("Cloud STT failed (no local fallback in cloud mode): {}", e)
            return {"text": "", "status": "error", "error": str(e)}
    if engine == "hex":
        try:
            text = await asyncio.to_thread(_transcribe_with_hex, audio_data, language or "hi")
            return {
                "text": apply_vocabulary(text.strip()),
                "language": language or "hi",
                "status": "ok",
                "engine": "hex",
            }
        except Exception as e:
            logger.warning("Hex STT unavailable ({}), falling back to faster-whisper", e)

    try:
        model    = get_stt_model()
        audio_io = io.BytesIO(audio_data)
        segments, info = model.transcribe(audio_io, beam_size=5, language=language)
        text = " ".join(s.text for s in segments)
        return {
            "text": apply_vocabulary(text.strip()),
            "language": info.language,
            "language_probability": info.language_probability,
            "status": "ok",
            "engine": "faster-whisper",
        }
    except Exception as e:
        # Tiny/undecodable uploads (mic hiccup, instant tap, truncated
        # recording) are "no speech", not a server error — the frontend's
        # re-listen flow handles them gracefully instead of a 500 loop.
        if len(audio_data) < 2000 or "Invalid data" in str(e):
            logger.warning("STT: empty/undecodable audio ({} bytes): {}", len(audio_data), e)
            return {"text": "", "language": language or "hi", "status": "ok", "engine": "empty"}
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
      DONNA_PRODUCTION_MODE=false (DEFAULT/testing): ElevenLabs and Edge
      are NEVER called (zero ElevenLabs tokens) — local chain only:
      macOS Lekha (hi) → Kokoro → macOS say → silence.
      Production on + TTS_ENGINE=cloud: ElevenLabs (owner voice) →
      Edge Neural → Lekha last-resort; on total failure silence-safe wav.
      "auto"/"edge": Edge first (hi-IN-SwaraNeural for Donna) with local
      fallbacks (macOS Lekha → Kokoro → macOS say → silence).
      "local": fully offline. Identical phrases are cached in-memory.
    """
    if not text.strip():
        return _silence_wav(0.5)

    cache_key = (text, voice, round(float(speed), 2), lang)
    if cache_key in _phrase_cache:
        return _phrase_cache[cache_key]

    wav = await _generate_speech_uncached(text, voice, speed, lang)

    # NEVER cache silence: a transient provider failure (rate limit,
    # quota burst) would otherwise poison this exact phrase forever —
    # the user hears no sound even after the provider recovers.
    if not _wav_is_silence(wav):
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
    engine = (getattr(settings, "tts_engine", "cloud") or "cloud").lower()
    # Production switch (owner instruction): testing mode must not burn
    # ElevenLabs tokens. Production off → skip ElevenLabs AND Edge
    # entirely and fall through to the local chain (Lekha → Kokoro →
    # macOS say). Production on → configured cloud chain as before.
    production = bool(getattr(settings, "donna_production_mode", False))
    if not production:
        logger.debug("Testing/local mode (DONNA_PRODUCTION_MODE=false): "
                     "ElevenLabs disabled, zero tokens — local TTS chain")
    elif engine == "elevenlabs":
        # ElevenLabs only — Donna's primary voice. Never loads a local model.
        try:
            wav = await generate_elevenlabs_speech(text, lang=("hi" if lang.startswith("hi") else "en"))
            if not _wav_is_silence(wav):
                return wav
            raise RuntimeError("ElevenLabs TTS returned silence")
        except Exception as e:
            logger.error("ElevenLabs TTS failed (no local fallback in elevenlabs mode): {}", e)
            return _silence_wav(0.5)
    elif engine == "cloud":
        # Cloud-only chain: ElevenLabs (if configured) → Edge Neural.
        # NEVER loads Kokoro/Lekha; failures degrade within the cloud.
        if elevenlabs_configured():
            try:
                wav = await generate_elevenlabs_speech(text, lang=("hi" if lang.startswith("hi") else "en"))
                if not _wav_is_silence(wav):
                    logger.debug("ElevenLabs TTS (cloud): {} chars → {} bytes WAV", len(text), len(wav))
                    return wav
                raise RuntimeError("ElevenLabs TTS returned silence")
            except Exception as e:
                logger.warning("ElevenLabs TTS unavailable, falling back to Edge (cloud): {}", e)
        try:
            wav = await generate_edge_speech(text, lang=("hi" if lang.startswith("hi") else "en"))
            if not _wav_is_silence(wav):
                logger.debug("Edge Neural TTS (cloud): {} chars → {} bytes WAV", len(text), len(wav))
                return wav
            raise RuntimeError("Edge TTS returned silence")
        except Exception as e:
            logger.error("Cloud TTS failed (ElevenLabs + Edge): {}", e)
            # Last resort (reliability over cloud purity — total silence
            # is the worst failure): macOS Lekha via `say` needs NO model
            # load, is instant, and always exists on this machine. The
            # speech text arriving here is already Devanagari-segmented
            # for Hindi, which Lekha (hi_IN) handles natively.
            if platform.system() == "Darwin" and lang.startswith("hi"):
                try:
                    wav = _macos_say_fallback(text, lang="hi")
                    if not _wav_is_silence(wav):
                        logger.warning("TTS fell back to macOS Lekha (cloud providers down)")
                        return wav
                except Exception as le:
                    logger.error("Lekha last-resort fallback failed: {}", le)
            return _silence_wav(0.5)
    if production and engine in ("auto", "edge") and not edge_is_blocked():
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
