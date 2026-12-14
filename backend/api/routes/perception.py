"""
S.E.R.A. OS — Perception Routes
Endpoints for Speech-to-Text, Text-to-Speech, and Vision/OCR.
"""

from __future__ import annotations

import base64
import os
import re
import tempfile

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from loguru import logger

from backend.api.middleware import get_current_user
from backend.perception.lipsync import get_viseme_payload
from backend.utils.security import remove_profanity
from backend.perception.voice import generate_speech, transcribe_audio

router = APIRouter()


# ── STT ───────────────────────────────────────────────────────────────────────

@router.post("/stt")
async def speech_to_text(file: UploadFile = File(...), language: str = Form("hi"),
                         user: dict = Depends(get_current_user)):
    """Transcribe uploaded audio file using local faster-whisper STT."""
    if not (file.content_type or "").startswith("audio/"):
        raise HTTPException(status_code=400, detail="File must be an audio file")

    audio_bytes = await file.read()
    result = await transcribe_audio(audio_bytes, language=language or "hi")

    if result.get("status") == "error":
        raise HTTPException(status_code=500, detail=result.get("error"))

    return result


# ── TTS text preprocessor ─────────────────────────────────────────────────────

def preprocess_tts_text(text: str, max_sentences: int = 3, max_chars: int = 600) -> str:
    """
    Prepare text for Kokoro TTS synthesis.

    1. Strip markdown formatting (headers, bold, code blocks, bullets, links)
    2. Limit to the first N sentences so the avatar responds quickly
    3. Never cut in the middle of a word

    Design principle: fast first response beats complete coverage.
    S.E.R.A. should begin speaking within ~1.5s of the response arriving.
    """
    if not text:
        return ""

    # Remove fenced code blocks (unreadable aloud)
    text = re.sub(r"```[\s\S]*?```", "", text)
    text = re.sub(r"`[^`]+`", "", text)

    # Remove markdown headers
    text = re.sub(r"^#{1,6}\s+", "", text, flags=re.MULTILINE)

    # Remove bold / italic markers — keep the inner text
    text = re.sub(r"\*{1,3}([^*]+)\*{1,3}", r"\1", text)
    text = re.sub(r"_{1,3}([^_]+)_{1,3}", r"\1", text)

    # Remove markdown links — keep link text
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)

    # Remove bullet / numbered list markers
    text = re.sub(r"^\s*[-*+]\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\s*\d+\.\s+", "", text, flags=re.MULTILINE)

    # Flatten newlines into spaces
    text = re.sub(r"\n{2,}", " ", text)
    text = re.sub(r"\n", " ", text)

    # Collapse multiple spaces
    text = re.sub(r"\s{2,}", " ", text).strip()

    # Remove emoji / symbols that Kokoro would pronounce oddly
    text = re.sub(r"[⚡⚠️✅❌🔍📁💾🧠🤖→←↑↓►◄]+", "", text)

    # Split at sentence boundaries (period / ! / ? followed by capital letter)
    # This avoids cutting "e.g.", "Dr.", "vs.", etc.
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z])", text)

    # Take first N sentences
    limited = " ".join(sentences[:max_sentences]).strip()

    # Hard character cap — cut at last sentence boundary before max_chars
    if len(limited) > max_chars:
        truncated = limited[:max_chars]
        last_punct = max(
            truncated.rfind(". "),
            truncated.rfind("! "),
            truncated.rfind("? "),
        )
        if last_punct > max_chars // 2:
            limited = truncated[:last_punct + 1].strip()
        else:
            limited = truncated.strip()

    return limited if limited else text[:max_chars]


# ── TTS + Lip-Sync ────────────────────────────────────────────────────────────

@router.post("/tts/sync")
async def synchronized_text_to_speech(
    text: str = Form(...),
    voice: str = Form(""),
    speed: float = Form(0.0),
    language: str = Form("hinglish"),
    persona: str = Form("donna"),
    user: dict = Depends(get_current_user),
):
    """
    Generate audio + viseme data for synchronized avatar lip-sync.

    Voice resolution: persona + language select a native voice
    (Hindi/Hinglish always use a Hindi-trained voice). Explicit
    voice/speed/language-espeak-code params override when provided.
    """
    raw = text.strip()
    if not raw:
        raise HTTPException(status_code=400, detail="Text cannot be empty")

    try:
        from backend.core.personas import resolve_voice
        resolved_voice, resolved_lang, resolved_speed = resolve_voice(persona, language)
        # Back-compat: explicit espeak lang codes ("en-us", "hi") still work.
        if language and "-" in language:
            resolved_lang = language
        if voice:
            resolved_voice = voice
        if speed > 0:
            resolved_speed = speed

        # 1. Preprocess text (+ profanity guard: Donna never speaks abuse,
        # even if a client sends unfiltered text)
        clean_text = remove_profanity(preprocess_tts_text(raw))
        logger.debug(
            "TTS preprocess: {} → {} chars",
            len(raw), len(clean_text)
        )

        # 2. Kokoro synthesis. Hinglish is displayed in Roman script
        # but spoken from Devanagari — feeding Roman text to the Hindi
        # voice is what made pronunciation sound broken.
        speech_text = clean_text
        if resolved_lang.startswith("hi"):
            from backend.perception.hinglish import hinglish_to_devanagari
            speech_text = hinglish_to_devanagari(clean_text)
            logger.debug("TTS Hinglish->Devanagari: {}", speech_text[:120])

        wav_bytes = await generate_speech(
            speech_text, voice=resolved_voice, speed=resolved_speed, lang=resolved_lang,
        )

        # 3. Viseme generation — write to temp file for Rhubarb
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            tmp.write(wav_bytes)
            tmp_path = tmp.name

        viseme_data = await get_viseme_payload(tmp_path)

        # 4. Clean up temp artifacts
        for path in (tmp_path, tmp_path + ".json"):
            if os.path.exists(path):
                os.remove(path)

        # 5. Encode audio as base64 data URL
        audio_b64 = base64.b64encode(wav_bytes).decode("utf-8")

        return {
            "audio": f"data:audio/wav;base64,{audio_b64}",
            "visemes": viseme_data,
            "text": clean_text,
            "speech_text": speech_text,
            "char_count": len(clean_text),
        }

    except Exception as e:
        logger.error("Synchronized TTS failed: {}", e)
        raise HTTPException(
            status_code=500,
            detail=f"TTS generation failed: {e}",
        )
