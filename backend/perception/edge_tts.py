"""
Neural TTS via Microsoft Edge's speech service (edge-tts library).

Voice: hi-IN-SwaraNeural — a natural female Hindi voice. Benchmarked
2026-12-14 against Kokoro Hindi voices (poor intelligibility) and
macOS Lekha (intelligible but robotic compact voice): Swara was the
most natural-sounding female Hindi voice by a wide margin.

Trade-off: this is an online service. First audio byte typically
arrives in ~1–2s at conversational pacing, but can spike under
rate-limiting. Callers must apply a first-byte watchdog and fall
back to a local voice (see voice.py: Lekha → Kokoro). After a
failure/timeout the circuit breaker blocks Edge for a cooldown
period so replies stay consistent instead of flip-flopping voices.
"""

from __future__ import annotations

import asyncio
import subprocess
import tempfile
import time

from loguru import logger

VOICE_HI = "hi-IN-SwaraNeural"   # female, Hindi (India)
VOICE_EN = "en-IN-NeerjaNeural"  # female, English (India)

_blocked_until: float = 0.0
_COOLDOWN_S = 60.0


def edge_is_blocked() -> bool:
    return time.time() < _blocked_until


def block_edge(seconds: float = _COOLDOWN_S) -> None:
    global _blocked_until
    _blocked_until = time.time() + seconds
    logger.warning("Edge TTS circuit-breaker: blocked for {:.0f}s", seconds)


def reset_edge_block() -> None:
    global _blocked_until
    _blocked_until = 0.0


async def generate_edge_speech(
    text: str,
    lang: str = "hi",
    *,
    first_byte_timeout: float = 3.0,
    total_timeout: float = 12.0,
) -> bytes:
    """Synthesize speech, returning WAV bytes (22050 Hz mono).

    Raises TimeoutError if the first audio chunk doesn't arrive
    within ``first_byte_timeout`` seconds, or on any other failure.
    The caller is expected to block_edge() and fall back locally.
    """
    try:
        import edge_tts
    except ImportError as e:  # package missing -> caller falls back
        raise RuntimeError("edge-tts is not installed") from e

    voice = VOICE_HI if lang.startswith("hi") else VOICE_EN
    comm = edge_tts.Communicate(text, voice, rate="+0%")

    chunks: list[bytes] = []
    stream_iter = comm.stream().__aiter__()
    deadline = asyncio.get_running_loop().time() + total_timeout
    while True:
        if not chunks:
            timeout = first_byte_timeout
        else:
            timeout = max(0.1, deadline - asyncio.get_running_loop().time())
        try:
            chunk = await asyncio.wait_for(stream_iter.__anext__(), timeout=timeout)
        except StopAsyncIteration:
            break
        except asyncio.TimeoutError:
            raise TimeoutError(
                f"Edge TTS first-byte timeout after {timeout:.1f}s (voice={voice})"
            )
        if chunk.get("type") == "audio":
            chunks.append(chunk["data"])

    if not chunks:
        raise RuntimeError("Edge TTS returned no audio")

    mp3 = b"".join(chunks)
    return _mp3_to_wav(mp3)


def _mp3_to_wav(mp3: bytes) -> bytes:
    with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
        f.write(mp3)
        mp3_path = f.name
    wav_path = mp3_path + ".wav"
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", mp3_path,
             "-ar", "22050", "-ac", "1", wav_path],
            check=True, capture_output=True, timeout=20,
        )
        with open(wav_path, "rb") as f:
            return f.read()
    finally:
        for p in (mp3_path, wav_path):
            try:
                import os
                os.remove(p)
            except OSError:
                pass
