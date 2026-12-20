"""Local TTS round-trip eval (zero cloud tokens).

Synthesizes the pronunciation dataset sentences with local voices only
(macOS Lekha vs Kokoro variants), transcribes back via Gemini STT, and
scores English-word + Hindi-stem preservation. Picks the local chain
order for DONNA_PRODUCTION_MODE=false.
"""

from __future__ import annotations

import asyncio
import io
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from scripts.eval_pronunciation import CASES, _score  # noqa: E402


def _kokoro_wav(text: str, voice: str = "hf_beta", lang: str = "hi") -> bytes:
    import soundfile as sf
    from backend.perception.voice import get_tts_model
    model = get_tts_model()
    samples, sr = model.create(text, voice=voice, speed=1.0, lang=lang)
    buf = io.BytesIO()
    sf.write(buf, samples, sr, format="WAV")
    return buf.getvalue()


async def main() -> None:
    from backend.perception.voice import _macos_say_fallback, _transcribe_with_gemini_cloud
    from backend.perception.pronunciation import full_speech_text, full_speech_text_v2

    def variants(text: str):
        seg = full_speech_text_v2(text, "devanagari")
        legacy = full_speech_text(text)
        return {
            "lekha-segmented": lambda: _macos_say_fallback(seg, lang="hi"),
            "kokoro-segmented": lambda: _kokoro_wav(seg),
            "kokoro-legacy": lambda: _kokoro_wav(legacy),
        }

    for name in ("lekha-segmented", "kokoro-segmented", "kokoro-legacy"):
        en_hit = en_tot = hi_hit = hi_tot = 0
        for case in CASES:
            try:
                wav = await asyncio.to_thread(variants(case["text"])[name])
                transcript = await _transcribe_with_gemini_cloud(wav, "hi")
            except Exception as e:
                print(f"[{name}] FAILED {case['text'][:40]}... {type(e).__name__}: {e}")
                transcript = ""
            sc = _score(transcript, case)
            en_hit += len(sc["en_hit"]); en_tot += sc["en_total"]
            hi_hit += len(sc["hi_hit"]); hi_tot += sc["hi_total"]
            print(f"[{name}] en{sc['en_hit']}/{sc['en_total']} hi{sc['hi_hit']}/{sc['hi_total']} | {sc['transcript_roman'][:90]}")
        print(f"== {name}: EN {en_hit}/{en_tot}  HI {hi_hit}/{hi_tot}\n")


if __name__ == "__main__":
    asyncio.run(main())
