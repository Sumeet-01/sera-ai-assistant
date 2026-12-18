"""
Donna OS — Camera Owner-Lock storage routes.

Stores the owner's face *embeddings* (128 floats from the browser's
on-device face-api model). Raw frames/photos never reach the backend —
matching happens in the browser; this service is the durable, local
storage plus a "last seen" heartbeat the macOS companion consults.

Source of truth is now the identity registry
(<repo>/data/identities.json, migrated from the legacy
data/owner_face.json which is preserved untouched). All routes use the
same auth as the rest of the local API (DONNA_API_TOKEN when configured,
loopback dev user otherwise).
"""

from __future__ import annotations

import json
import math
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from backend.api.middleware import get_current_user

router = APIRouter()

# Repo root is backend/api/routes -> ../../.. ; storage lives in <root>/data
OWNER_FACE_PATH = Path(__file__).resolve().parents[3] / "data" / "owner_face.json"

DESCRIPTOR_DIM = 128
DEFAULT_THRESHOLD = 0.6  # euclidean distance (face-api default); lower = stricter


# ── Pure helpers (unit-tested) ────────────────────────────────────────────────

def normalize_descriptor(values: list[float]) -> list[float]:
    """Validate + L2-normalize a face descriptor. Raises ValueError."""
    if len(values) != DESCRIPTOR_DIM:
        raise ValueError(f"descriptor must have {DESCRIPTOR_DIM} values")
    cleaned: list[float] = []
    for v in values:
        f = float(v)
        if not math.isfinite(f):
            raise ValueError("descriptor values must be finite")
        cleaned.append(f)
    norm = math.sqrt(sum(x * x for x in cleaned))
    if norm == 0:
        raise ValueError("descriptor is all zeros")
    return [x / norm for x in cleaned]


def average_descriptors(descriptors: list[list[float]]) -> list[float]:
    """Average several enrollment descriptors into one normalized vector."""
    if not descriptors:
        raise ValueError("at least one descriptor is required")
    normed = [normalize_descriptor(d) for d in descriptors]
    avg = [sum(col) / len(col) for col in zip(*normed)]
    return normalize_descriptor(avg)


def load_owner_face(path: Path | None = None) -> dict | None:
    path = path or OWNER_FACE_PATH
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or "descriptor" not in data:
        return None
    return data


def save_owner_face_record(record: dict, path: Path | None = None) -> None:
    path = path or OWNER_FACE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(record))
    tmp.replace(path)


def delete_owner_face(path: Path | None = None) -> bool:
    path = path or OWNER_FACE_PATH
    try:
        path.unlink()
        return True
    except FileNotFoundError:
        return False
    except OSError:
        return False


# ── Request models ────────────────────────────────────────────────────────────

class EnrollRequest(BaseModel):
    # Legacy single averaged descriptor (back-compat) …
    descriptor: list[float] | None = Field(default=None, min_length=DESCRIPTOR_DIM, max_length=DESCRIPTOR_DIM)
    # … or the multi-template enrollment used by the current frontend.
    descriptors: list[list[float]] | None = Field(default=None, max_length=16)
    model_id: str | None = None
    threshold: float = Field(default=DEFAULT_THRESHOLD, ge=0.1, le=1.2)


class HeartbeatRequest(BaseModel):
    recognized: bool
    user_id: str | None = None


# ── Routes (identity-registry backed; legacy response shapes preserved) ──────
#
# The registry (backend.identity.store) is the source of truth and is
# migrated from the legacy files on first load. These endpoints remain so
# the macOS companion and older clients keep working unchanged; the
# current frontend uses /api/v1/identities.

def _owner_or_none() -> dict | None:
    from backend.identity import store as identity_store
    registry_owner = identity_store.primary_owner()
    if registry_owner is not None:
        return registry_owner
    # Registry empty but a legacy file exists and migration has not run
    # (e.g. registry file quarantined): surface it rather than claiming
    # "not enrolled" — enrollment status must never be guessed.
    legacy = load_owner_face()
    if legacy:
        return {"id": "", "role": "owner", "status": "legacy",
                "face": {"templates": [{"descriptor": legacy["descriptor"],
                                         "enrolled_at": legacy.get("enrolled_at")}],
                          "threshold": legacy.get("threshold", DEFAULT_THRESHOLD),
                          "enrolled_at": legacy.get("enrolled_at")},
                "last_verified_at": legacy.get("last_owner_seen_at")}
    return None


@router.get("/status")
async def owner_face_status(user: dict = Depends(get_current_user)):
    from backend.identity import store as identity_store
    owner = _owner_or_none()
    if not owner:
        return {"enrolled": False, "last_owner_seen_at": None,
                "threshold": DEFAULT_THRESHOLD, "user_id": None,
                "template_count": 0, "model_id": identity_store.FACE_MODEL_ID}
    face = owner.get("face") or {}
    templates = face.get("templates", [])
    return {
        "enrolled": bool(templates) and owner.get("status") != "revoked",
        "enrolled_at": face.get("enrolled_at"),
        "threshold": face.get("threshold", DEFAULT_THRESHOLD),
        "last_owner_seen_at": owner.get("last_verified_at") or owner.get("last_seen_at"),
        "owner_recently_seen": identity_store.owner_recently_seen(owner),
        "user_id": owner.get("id") or None,
        "display_name": owner.get("display_name", "Sumeet"),
        "template_count": len(templates),
        "model_id": face.get("model_id"),
        "status": owner.get("status"),
    }


def owner_recently_seen(data: dict, window_s: float = 60.0, now: float | None = None) -> bool:
    seen = data.get("last_owner_seen_at") or data.get("last_verified_at") or data.get("last_seen_at")
    if not seen:
        return False
    return (time.time() if now is None else now) - float(seen) <= window_s


@router.get("/descriptor")
async def owner_face_descriptor(user: dict = Depends(get_current_user)):
    """Return the owner's template(s) (loopback/local API only, token-gated
    when DONNA_API_TOKEN is configured). Never returns photos — none exist."""
    owner = _owner_or_none()
    if not owner or not (owner.get("face") or {}).get("templates"):
        raise HTTPException(status_code=404, detail="Owner face not enrolled")
    face = owner["face"]
    templates = [t["descriptor"] for t in face["templates"]]
    return {
        # Average kept for back-compat clients; `templates` is authoritative.
        "descriptor": average_descriptors(templates),
        "templates": templates,
        "threshold": face.get("threshold", DEFAULT_THRESHOLD),
        "enrolled_at": face.get("enrolled_at"),
        "user_id": owner.get("id") or None,
        "display_name": owner.get("display_name", "Sumeet"),
        "model_id": face.get("model_id"),
        "template_version": face.get("template_version"),
    }


@router.post("/enroll")
async def enroll_owner_face(req: EnrollRequest, request: Request, user: dict = Depends(get_current_user)):
    raw_len = request.headers.get("content-length")
    if raw_len and raw_len.isdigit() and int(raw_len) > 2 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="enrollment body too large")
    """Transactional owner enrollment: the write either lands whole or
    not at all; callers must not report success until this returns 2xx
    *and* a re-fetch confirms the template (the frontend does both)."""
    from backend.identity import store as identity_store
    owner = _owner_or_none()
    if owner is None or not owner.get("id"):
        # First-ever enrollment: materialize the primary owner identity.
        owner = _materialize_owner()
    descriptors = req.descriptors or ([req.descriptor] if req.descriptor else None)
    if not descriptors:
        raise HTTPException(status_code=422, detail="descriptor or descriptors required")
    try:
        summary = identity_store.enroll_face(
            owner["id"], descriptors,
            model_id=req.model_id or identity_store.FACE_MODEL_ID,
            threshold=req.threshold)
    except identity_store.DuplicateIdentityError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except LookupError:
        raise HTTPException(status_code=404, detail="owner identity not found")
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    return {"enrolled": True, "threshold": req.threshold,
            "user_id": owner["id"], "face": summary}


def _materialize_owner() -> dict:
    """Create the primary owner row directly (create_user rejects role
    owner by design for API callers; first-enrollment goes through here)."""
    from backend.identity import store as identity_store
    existing = identity_store.primary_owner()
    if existing and existing.get("id"):
        return existing
    with identity_store._lock:
        reg = identity_store.load_registry()
        if not reg["users"]:
            owner = identity_store._new_user(identity_store.PRIMARY_OWNER_NAME, "owner")
            reg["users"] = [owner]
            identity_store._save_registry(reg)
            return owner
        return reg["users"][0]


@router.post("/forget")
async def forget_owner_face(user: dict = Depends(get_current_user)):
    from backend.identity import store as identity_store
    owner = _owner_or_none()
    deleted = False
    if owner and owner.get("id"):
        deleted = identity_store.clear_face(owner["id"])
    still = bool(owner and (owner.get("face") or {}).get("templates")) and not deleted
    return {"deleted": deleted, "enrolled": still}


@router.post("/heartbeat")
async def owner_heartbeat(req: HeartbeatRequest, user: dict = Depends(get_current_user)):
    """Browser face-lock loop reports recognition so the macOS companion
    can require a recently-seen owner before dictating/talking."""
    from backend.identity import store as identity_store
    owner = _owner_or_none()
    if not owner:
        return {"enrolled": False, "owner_recent": False}
    user_id = req.user_id or owner.get("id")
    enrolled = bool((owner.get("face") or {}).get("templates"))
    if req.recognized and user_id:
        identity_store.record_seen(user_id)
    fresh = identity_store.get_user(user_id) if user_id else owner
    return {
        "enrolled": enrolled,
        "owner_recently_seen": identity_store.owner_recently_seen(fresh) if req.recognized else False,
    }
