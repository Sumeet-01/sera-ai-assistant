"""Pronunciation round-trip evaluation (spec §8).

Synthesizes each test sentence with a speech variant, transcribes the
AUDIO back with Gemini STT, and scores how many target English words
and Hindi stems survive intelligibly. This measures actual generated
audio, not just text.

Variants:
  A-legacy-elevenlabs   full transliteration (old pipeline) -> ElevenLabs
  B-rawroman-elevenlabs original Roman text -> ElevenLabs
  C-segmented-deva      Hindi=Devanagari, loanwords=Devanagari -> ElevenLabs
  D-segmented-latin     Hindi=Devanagari, all English=Latin -> ElevenLabs
  E-segmented-multi     segmented (deva) -> ElevenLabs eleven_multilingual_v2
  F-segmented-edge      segmented (deva) -> Edge hi-IN-SwaraNeural

Usage: backend/.venv/bin/python scripts/eval_pronunciation.py
Costs a small number of ElevenLabs characters + Gemini STT calls.
"""

from __future__ import annotations

import asyncio
import json
import pathlib
import re
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

CASES = [
    {
        "text": "Sumeet, tumhara code galat hai, debug karo aur error fix karo.",
        "en": ["code", "debug", "error", "fix"],
        "hi_stems": ["tumhar", "galat", "karo"],
    },
    {
        "text": "API ka authentication token expire ho gaya hai.",
        "en": ["api", "authentication", "token", "expire"],
        "hi_stems": ["ho gaya"],
    },
    {
        "text": "Backend deployment successful ho gaya hai.",
        "en": ["backend", "deployment", "successful"],
        "hi_stems": ["ho gaya"],
    },
    {
        "text": "Maine machine learning model ki accuracy verify kar li hai.",
        "en": ["machine", "learning", "model", "accuracy", "verify"],
        "hi_stems": ["maine", "kar li"],
    },
    {
        "text": "Tumhari meeting kal saade das baje hai, database optimize karna chahiye.",
        "en": ["meeting", "database", "optimize"],
        "hi_stems": ["tumhar", "kal", "chahiye"],
    },
    {
        "text": "Mujhe lagta hai tumhe pehle system architecture check karna chahiye.",
        "en": ["system", "architecture", "check"],
        "hi_stems": ["mujhe", "lagta", "pehle", "chahiye"],
    },
]


def _norm_roman(transcript: str) -> str:
    from backend.perception.hinglish import devanagari_to_roman
    t = devanagari_to_roman(transcript or "")
    t = re.sub(r"[^a-z0-9 ]+", " ", t.lower())
    return re.sub(r"\s+", " ", t).strip()


def _score(transcript: str, case: dict) -> dict:
    t = _norm_roman(transcript)
    en_hit = [w for w in case["en"] if re.search(rf"\b{re.escape(w)}\b", t)]
    hi_hit = [s for s in case["hi_stems"] if s in t]
    return {
        "transcript_roman": t,
        "en_hit": en_hit, "en_total": len(case["en"]),
        "hi_hit": hi_hit, "hi_total": len(case["hi_stems"]),
        "abusive": "chode" in t,
    }


async def _synth(variant: str, text: str) -> bytes:
    from backend.perception.pronunciation import full_speech_text, full_speech_text_v2
    from backend.core.config import settings

    if variant == "A-legacy-elevenlabs":
        from backend.perception.eleven_tts import generate_elevenlabs_speech
        return await generate_elevenlabs_speech(full_speech_text(text), lang="hi")
    if variant == "B-rawroman-elevenlabs":
        from backend.perception.eleven_tts import generate_elevenlabs_speech
        return await generate_elevenlabs_speech(text, lang="hi")
    if variant == "C-segmented-deva":
        from backend.perception.eleven_tts import generate_elevenlabs_speech
        return await generate_elevenlabs_speech(full_speech_text_v2(text, "devanagari"), lang="hi")
    if variant == "D-segmented-latin":
        from backend.perception.eleven_tts import generate_elevenlabs_speech
        return await generate_elevenlabs_speech(full_speech_text_v2(text, "latin"), lang="hi")
    if variant == "E-segmented-multi":
        orig = settings.elevenlabs_model_id
        settings.elevenlabs_model_id = "eleven_multilingual_v2"
        try:
            from backend.perception.eleven_tts import generate_elevenlabs_speech
            return await generate_elevenlabs_speech(full_speech_text_v2(text, "devanagari"), lang="hi")
        finally:
            settings.elevenlabs_model_id = orig
    if variant == "F-segmented-edge":
        from backend.perception.edge_tts import generate_edge_speech
        return await generate_edge_speech(full_speech_text_v2(text, "devanagari"), lang="hi")
    raise ValueError(variant)


async def main() -> None:
    from backend.perception.voice import _transcribe_with_gemini_cloud

    variants = ["A-legacy-elevenlabs", "B-rawroman-elevenlabs", "C-segmented-deva",
                "D-segmented-latin", "E-segmented-multi", "F-segmented-edge"]
    results: dict[str, dict] = {}
    for variant in variants:
        agg = {"en_hit": 0, "en_total": 0, "hi_hit": 0, "hi_total": 0, "abusive": 0, "cases": []}
        for case in CASES:
            t0 = time.perf_counter()
            try:
                wav = await _synth(variant, case["text"])
                transcript = await _transcribe_with_gemini_cloud(wav, "hi")
            except Exception as e:
                print(f"[{variant}] FAILED {case['text'][:40]}... {e}")
                transcript = ""
            sc = _score(transcript, case)
            sc["ms"] = int((time.perf_counter() - t0) * 1000)
            agg["cases"].append({"text": case["text"], **sc})
            agg["en_hit"] += len(sc["en_hit"]); agg["en_total"] += sc["en_total"]
            agg["hi_hit"] += len(sc["hi_hit"]); agg["hi_total"] += sc["hi_total"]
            agg["abusive"] += 1 if sc["abusive"] else 0
            print(f"[{variant}] {sc['en_hit']}/{sc['en_total']}en {sc['hi_hit']}/{sc['hi_total']}hi "
                  f"abusive={sc['abusive']} {sc['ms']}ms | {sc['transcript_roman'][:90]}")
        results[variant] = agg
        print(f"== {variant}: EN {agg['en_hit']}/{agg['en_total']}  HI {agg['hi_hit']}/{agg['hi_total']}  abusive={agg['abusive']}\n")

    out = pathlib.Path(__file__).resolve().parents[1] / "docs" / "pronunciation-eval-results.json"
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2))
    print(f"wrote {out}")


if __name__ == "__main__":
    asyncio.run(main())
