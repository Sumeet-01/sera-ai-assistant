"""
DONNA — multi-user identity management routes.

All routes use the same local auth as the rest of the API
(``DONNA_API_TOKEN`` when configured, loopback dev user otherwise) — in
dev mode there is exactly one operator (the owner). Mutations here are
the sensitive operations the biometric layer must never perform alone:
adding users, enrolling/updating templates, revoking or deleting
identities all require this authenticated API channel.

Templates returned by ``GET /templates/face`` go only to this
authenticated local client (matching is on-device; frames never upload).
Public listings never contain embeddings.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from loguru import logger
from pydantic import BaseModel, Field

from backend.api.middleware import get_current_user
from backend.identity import store as identity_store

router = APIRouter()

MAX_AUDIO_BYTES = 10 * 1024 * 1024
MAX_VOICE_FILES = 8
MAX_FACE_BODY_BYTES = 2 * 1024 * 1024


async def _read_capped(file: UploadFile) -> bytes:
    data = await file.read(MAX_AUDIO_BYTES + 1)
    if len(data) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="audio file too large (max 10 MB)")
    return data


def _check_face_body_size(request: Request) -> None:
    raw = request.headers.get("content-length")
    if raw and raw.isdigit() and int(raw) > MAX_FACE_BODY_BYTES:
        raise HTTPException(status_code=413, detail="enrollment body too large")


class CreateUserRequest(BaseModel):
    display_name: str = Field(..., min_length=1, max_length=80)
    role: str = "trusted"  # trusted | guest (owner is the primary identity)


class UpdateUserRequest(BaseModel):
    display_name: str | None = None
    role: str | None = None
    status: str | None = None  # active | disabled | revoked
    permissions: dict | None = None


class FaceSampleQuality(BaseModel):
    face_width_ratio: float | None = None
    ear: float | None = None
    gaze_x: float | None = None
    gaze_y: float | None = None
    detection_score: float | None = None


class EnrollFaceRequest(BaseModel):
    descriptors: list[list[float]] = Field(..., min_length=1, max_length=16)
    model_id: str = identity_store.FACE_MODEL_ID
    qualities: list[FaceSampleQuality] | None = None
    replace: bool = True


class PolicyRequest(BaseModel):
    guest_access_enabled: bool


async def _ensure_profile(user: dict) -> None:
    """Best-effort Postgres profile row so chat/memory FKs resolve for
    this identity. Biometric registry remains the source of truth."""
    try:
        from backend.core.postgres import ensure_profile, get_db
        db = await get_db()
        await ensure_profile(
            db, user["id"], user.get("display_name", "DONNA User"),
            f"{user['id'][:8]}@donna.local")
    except Exception as e:
        logger.debug("profile ensure skipped: {}", e)


@router.get("/")
async def list_identities(user: dict = Depends(get_current_user)):
    users = [identity_store.public_user(u) for u in identity_store.list_users()]
    return {"users": users, "guest_access_enabled": identity_store.guest_access_enabled()}


@router.post("/")
async def create_identity(req: CreateUserRequest, user: dict = Depends(get_current_user)):
    try:
        created = identity_store.create_user(req.display_name, req.role)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    await _ensure_profile(created)
    return identity_store.public_user(created)


@router.get("/policy")
async def get_policy(user: dict = Depends(get_current_user)):
    return {"guest_access_enabled": identity_store.guest_access_enabled()}


@router.put("/policy")
async def set_policy(req: PolicyRequest, user: dict = Depends(get_current_user)):
    enabled = identity_store.set_guest_access(req.guest_access_enabled)
    return {"guest_access_enabled": enabled}


@router.get("/templates/face")
async def face_templates(user: dict = Depends(get_current_user)):
    """Recognition bundle: every active user's templates + incompatible
    notices (model mismatch → targeted re-enrollment, never silent)."""
    return identity_store.recognition_bundle()


@router.get("/{user_id}")
async def get_identity(user_id: str, user: dict = Depends(get_current_user)):
    u = identity_store.get_user(user_id)
    if not u:
        raise HTTPException(status_code=404, detail="identity not found")
    return identity_store.public_user(u)


@router.patch("/{user_id}")
async def update_identity(user_id: str, req: UpdateUserRequest,
                          user: dict = Depends(get_current_user)):
    try:
        updated = identity_store.update_user(
            user_id, display_name=req.display_name, role=req.role,
            status=req.status, permissions=req.permissions)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if not updated:
        raise HTTPException(status_code=404, detail="identity not found")
    return identity_store.public_user(updated)


@router.delete("/{user_id}")
async def delete_identity(user_id: str, user: dict = Depends(get_current_user)):
    try:
        deleted = identity_store.delete_user(user_id)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    return {"deleted": deleted}


@router.post("/{user_id}/face")
async def enroll_face(user_id: str, req: EnrollFaceRequest, request: Request,
                      user: dict = Depends(get_current_user)):
    _check_face_body_size(request)
    qualities = [q.model_dump(exclude_none=True) if q else {} for q in (req.qualities or [])]
    try:
        summary = identity_store.enroll_face(
            user_id, req.descriptors, model_id=req.model_id,
            qualities=qualities, replace=req.replace)
    except identity_store.DuplicateIdentityError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except LookupError:
        raise HTTPException(status_code=404, detail="identity not found")
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    return {"enrolled": True, "face": summary}


@router.delete("/{user_id}/face")
async def forget_face(user_id: str, user: dict = Depends(get_current_user)):
    return {"deleted": identity_store.clear_face(user_id)}


@router.post("/{user_id}/voice")
async def enroll_voice(user_id: str, files: list[UploadFile] = File(...),
                       user: dict = Depends(get_current_user)):
    """Transactional multi-sample voice enrollment (reads all samples,
    validates, then one atomic write — a bad sample cannot clobber a
    good existing template)."""
    from backend.perception.voiceprint import enroll_user_from_samples

    if len(files) > MAX_VOICE_FILES:
        raise HTTPException(status_code=413, detail=f"max {MAX_VOICE_FILES} samples per enrollment")
    blobs: list[bytes] = []
    for f in files:
        if not (f.content_type or "").startswith("audio/"):
            raise HTTPException(status_code=400, detail="File must be an audio file")
        blobs.append(await _read_capped(f))
    try:
        summary = enroll_user_from_samples(user_id, blobs)
    except LookupError:
        raise HTTPException(status_code=404, detail="identity not found")
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    return {"enrolled": True, "voice": summary}


@router.delete("/{user_id}/voice")
async def forget_voice(user_id: str, user: dict = Depends(get_current_user)):
    return {"deleted": identity_store.clear_voice(user_id)}
