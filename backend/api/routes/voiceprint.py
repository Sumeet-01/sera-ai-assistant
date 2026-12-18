"""
Donna voiceprint routes — speaker recognition (second factor beside face).

Speaker recognition (who is speaking) is distinct from STT (what was
said) and from ElevenLabs TTS (DONNA's own generated voice): none of
those verify identity. Audio is processed in memory; only the numeric
template is stored (identity registry, migrated from the legacy
data/voiceprint.json). Same local auth as the rest of the API.

New behavior:
- ``POST /enroll`` accepts multiple files (``files``) and enrolls them
  transactionally for ``user_id`` (default: primary owner).
- ``POST /verify`` accepts ``user_id``: the recording must match *that*
  identity's template — the caller pairs this with the face-verified
  session user, so face-of-A + voice-of-B never authenticates as A.
- Legacy single-file enroll (owner, legacy file) still works and writes
  through to the registry owner.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from backend.api.middleware import get_current_user
from backend.identity import store as identity_store
from backend.perception.voiceprint import (
    DEFAULT_THRESHOLD,
    enroll_from_audio,
    enroll_user_from_samples,
    load_voiceprint,
    verify_user_audio,
)

router = APIRouter()

MAX_AUDIO_BYTES = 10 * 1024 * 1024
MAX_VOICE_FILES = 8


async def _read_capped(file: UploadFile) -> bytes:
    data = await file.read(MAX_AUDIO_BYTES + 1)
    if len(data) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="audio file too large (max 10 MB)")
    return data


def _resolve_user(user_id: str | None) -> dict | None:
    if user_id:
        return identity_store.get_user(user_id)
    return identity_store.primary_owner() or _legacy_owner_view()


def _legacy_owner_view() -> dict | None:
    data = load_voiceprint()
    if not data:
        return None
    return {"id": "", "voice": {"enrolled": True, "vector": data.get("vector"),
                                 "samples": data.get("samples", 1),
                                 "threshold": data.get("threshold", DEFAULT_THRESHOLD),
                                 "enrolled_at": data.get("enrolled_at")}}


@router.get("/status")
async def voiceprint_status(user_id: str | None = None,
                            user: dict = Depends(get_current_user)):
    owner = _resolve_user(user_id)
    if not owner or not (owner.get("voice") or {}).get("enrolled"):
        # Legacy file fallback (registry migration may not have run yet).
        data = load_voiceprint()
        if data and not user_id:
            return {"enrolled": True, "threshold": data.get("threshold", DEFAULT_THRESHOLD),
                    "samples": data.get("samples", 1), "enrolled_at": data.get("enrolled_at"),
                    "user_id": owner.get("id") if owner else None}
        return {"enrolled": False, "threshold": DEFAULT_THRESHOLD, "samples": 0,
                "user_id": user_id}
    voice = owner["voice"]
    return {
        "enrolled": True,
        "threshold": voice.get("threshold", DEFAULT_THRESHOLD),
        "samples": voice.get("samples", 1),
        "enrolled_at": voice.get("enrolled_at"),
        "user_id": owner.get("id") or None,
        "model_id": voice.get("model_id", identity_store.VOICE_MODEL_ID),
    }


@router.post("/enroll")
async def enroll_voiceprint(
    file: UploadFile | None = File(default=None),
    files: list[UploadFile] | None = File(default=None),
    mode: str = Form("replace"),
    user_id: str | None = Form(default=None),
    user: dict = Depends(get_current_user),
):
    uploads = files or ([file] if file else [])
    if not uploads:
        raise HTTPException(status_code=422, detail="audio file(s) required")
    if len(uploads) > MAX_VOICE_FILES:
        raise HTTPException(status_code=413, detail=f"max {MAX_VOICE_FILES} samples per enrollment")
    blobs: list[bytes] = []
    for f in uploads:
        if not (f.content_type or "").startswith("audio/"):
            raise HTTPException(status_code=400, detail="File must be an audio file")
        blobs.append(await _read_capped(f))

    # Multi-sample transactional path (current frontend): all samples are
    # validated before one atomic registry write; a failure anywhere
    # leaves the existing template intact.
    if len(blobs) > 1 or user_id:
        owner = _resolve_user(user_id)
        if owner is None or not owner.get("id"):
            raise HTTPException(status_code=404, detail="identity not found")
        try:
            summary = enroll_user_from_samples(owner["id"], blobs)
        except LookupError:
            raise HTTPException(status_code=404, detail="identity not found")
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        return {"enrolled": True, "samples": summary["voice_samples"],
                "threshold": summary["voice_threshold"], "user_id": owner["id"]}

    # Legacy single-sample path (owner + legacy file + registry owner).
    try:
        record = enroll_from_audio(blobs[0], mode=mode if mode in ("replace", "add") else "replace")
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    owner = _resolve_user(user_id)
    if owner and owner.get("id"):
        try:
            identity_store.enroll_voice(owner["id"], record["vector"], record["samples"],
                                        threshold=record["threshold"])
        except Exception:
            pass  # legacy file remains authoritative fallback for this call
    return {"enrolled": True, "samples": record["samples"], "threshold": record["threshold"],
            "user_id": owner.get("id") if owner else None}


@router.post("/verify")
async def verify_voiceprint(file: UploadFile = File(...),
                            user_id: str | None = Form(default=None),
                            user: dict = Depends(get_current_user)):
    if not (file.content_type or "").startswith("audio/"):
        raise HTTPException(status_code=400, detail="File must be an audio file")
    audio = await _read_capped(file)
    owner = _resolve_user(user_id)
    if owner and owner.get("id"):
        return verify_user_audio(owner["id"], audio)
    # Legacy file-only fallback.
    from backend.perception.voiceprint import verify_audio
    return verify_audio(audio)


@router.post("/forget")
async def forget_voiceprint(user_id: str | None = Form(default=None),
                            user: dict = Depends(get_current_user)):
    from backend.perception.voiceprint import delete_voiceprint
    owner = _resolve_user(user_id)
    deleted = False
    if owner and owner.get("id"):
        deleted = identity_store.clear_voice(owner["id"])
    legacy_deleted = delete_voiceprint() if not user_id else False
    return {"deleted": bool(deleted or legacy_deleted),
            "enrolled": bool((owner.get("voice") or {}).get("enrolled")) and not deleted}
