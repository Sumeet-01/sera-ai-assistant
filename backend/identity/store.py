"""
DONNA — persistent multi-user identity registry.

Source of truth for biometric identity profiles: face templates and voice
templates per user, roles, permissions and enrollment metadata, stored in
``data/identities.json`` (gitignored, mode 0600, atomic replace).

Why a file registry rather than Postgres: the existing owner-lock already
persists embeddings this way (data/owner_face.json, data/voiceprint.json),
works with zero infrastructure, and the registry replaces both files'
roles while *importing* their contents on first load (nothing is deleted:
the legacy files stay on disk untouched as a migration backup, and the
legacy HTTP endpoints keep their response shapes).

Contract:
- Templates are plain embedding vectors (128-d face descriptors / 61-d
  voiceprint vectors). No photos, no audio are ever stored.
- Enrollment mutations are transactional in memory: a record is validated
  and built completely, then swapped in and written once. A failed
  enrollment never clobbers an existing valid profile.
- Encryption at rest is supported via env ``DONNA_BIOMETRIC_KEY``
  (urlsafe-base64 32-byte key, AES-GCM). Unset = plaintext JSON (0600),
  which matches the previous deployment's posture; set it before exposing
  the backend beyond loopback.
- Matching happens in the browser (frames never leave the device); this
  module only validates, deduplicates and serves templates to the
  authenticated local client.
- Corrupt registry files are quarantined (``identities.json.corrupt-<ts>``)
  rather than silently discarded, and an empty registry is returned.
"""

from __future__ import annotations

import base64
import json
import math
import os
import threading
import time
import uuid
from pathlib import Path

from loguru import logger

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
REGISTRY_PATH = DATA_DIR / "identities.json"
LEGACY_OWNER_FACE_PATH = DATA_DIR / "owner_face.json"
LEGACY_VOICEPRINT_PATH = DATA_DIR / "voiceprint.json"

REGISTRY_VERSION = 2
FACE_MODEL_ID = "vladmandic-face-api/face-recognition-net v1 (128-d L2)"
FACE_DIM = 128
FACE_DEFAULT_THRESHOLD = 0.6
# A new enrollment landing this close to *another* user's average template
# is treated as a probable duplicate identity and rejected for owner review
# (spec: prevent duplicate identities, no automatic merging).
DUPLICATE_FACE_DISTANCE = 0.45
MAX_FACE_TEMPLATES = 8
VOICE_MODEL_ID = "donna-voiceprint mel-MFCC+pitch v1 (61-d unit)"
VOICE_DEFAULT_THRESHOLD = 0.88
VOICE_DIM = 61

ROLES = ("owner", "trusted", "guest")
STATUSES = ("active", "disabled", "revoked")
PRIMARY_OWNER_NAME = "Sumeet"
DEV_USER_ID = "00000000-0000-0000-0000-000000000001"

_lock = threading.RLock()


class DuplicateIdentityError(ValueError):
    """Enrollment collides with another user's template (owner review)."""


class BiometricKeyError(RuntimeError):
    """Encrypted templates present but DONNA_BIOMETRIC_KEY is not set."""


# ── encryption at rest (optional, AES-GCM) ────────────────────────────────────

def _aesgcm():
    key_b64 = os.environ.get("DONNA_BIOMETRIC_KEY", "").strip()
    if not key_b64:
        return None
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        key = base64.urlsafe_b64decode(key_b64.encode())
        if len(key) != 32:
            raise ValueError("DONNA_BIOMETRIC_KEY must decode to 32 bytes")
        return AESGCM(key)
    except Exception as e:  # misconfigured key must be loud, not silent
        raise BiometricKeyError(f"DONNA_BIOMETRIC_KEY unusable: {e}") from e


def _encrypt_vector(vec: list[float]) -> list[float] | dict:
    aes = _aesgcm()
    if aes is None:
        return vec
    raw = json.dumps(vec).encode()
    nonce = os.urandom(12)
    return {"enc": base64.urlsafe_b64encode(nonce + aes.encrypt(nonce, raw, None)).decode()}


def _decrypt_vector(value) -> list[float]:
    if isinstance(value, list):
        return [float(x) for x in value]
    if isinstance(value, dict) and "enc" in value:
        aes = _aesgcm()
        if aes is None:
            raise BiometricKeyError(
                "Stored biometric templates are encrypted but DONNA_BIOMETRIC_KEY is not set")
        blob = base64.urlsafe_b64decode(value["enc"].encode())
        raw = aes.decrypt(blob[:12], blob[12:], None)
        return [float(x) for x in json.loads(raw)]
    raise ValueError("invalid stored vector")


def _stored_vector(vec: list[float]) -> list[float] | dict:
    return _encrypt_vector([float(x) for x in vec])


# ── vector helpers ────────────────────────────────────────────────────────────

def normalize_vector(values, dim: int) -> list[float]:
    if values is None or len(values) != dim:
        raise ValueError(f"vector must have {dim} values")
    cleaned = []
    for v in values:
        f = float(v)
        if not math.isfinite(f):
            raise ValueError("vector values must be finite")
        cleaned.append(f)
    norm = math.sqrt(sum(x * x for x in cleaned))
    if norm == 0:
        raise ValueError("vector is all zeros")
    return [x / norm for x in cleaned]


def vector_distance(a, b) -> float:
    return math.sqrt(sum((float(x) - float(y)) ** 2 for x, y in zip(a, b)))


def average_vectors(vectors) -> list[float]:
    if not vectors:
        raise ValueError("at least one vector is required")
    dim = len(vectors[0])
    avg = [sum(col) / len(col) for col in zip(*vectors)]
    return normalize_vector(avg, dim)


# ── registry load/save/migration ──────────────────────────────────────────────

def _empty_registry() -> dict:
    return {"version": REGISTRY_VERSION, "users": [],
            "policy": {"guest_access_enabled": False}, "migrated_legacy": False}


def _read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _register_to_memory(raw: dict) -> dict:
    """Decrypt stored vectors into plain in-memory floats."""
    reg = {"version": REGISTRY_VERSION, "users": [],
           "policy": raw.get("policy") or {"guest_access_enabled": False},
           "migrated_legacy": bool(raw.get("migrated_legacy"))}
    for u in raw.get("users", []):
        user = dict(u)
        face = dict(user.get("face") or {})
        face["templates"] = [
            {**t, "descriptor": _decrypt_vector(t["descriptor"])}
            for t in face.get("templates", []) if "descriptor" in t
        ]
        user["face"] = face
        voice = dict(user.get("voice") or {})
        if voice.get("vector") is not None:
            voice["vector"] = _decrypt_vector(voice["vector"])
        user["voice"] = voice
        reg["users"].append(user)
    return reg


def _register_to_disk(reg: dict) -> dict:
    users = []
    for u in reg["users"]:
        user = dict(u)
        face = dict(user.get("face") or {})
        face["templates"] = [
            {**t, "descriptor": _stored_vector(t["descriptor"])}
            for t in face.get("templates", [])
        ]
        user["face"] = face
        voice = dict(user.get("voice") or {})
        if voice.get("enrolled") and voice.get("vector") is not None:
            voice["vector"] = _stored_vector(voice["vector"])
        user["voice"] = voice
        users.append(user)
    return {"version": REGISTRY_VERSION, "users": users,
            "policy": reg.get("policy") or {"guest_access_enabled": False},
            "migrated_legacy": bool(reg.get("migrated_legacy"))}


def _save_registry(reg: dict, path: Path | None = None) -> None:
    path = path or REGISTRY_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(_register_to_disk(reg)))
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    with open(tmp, "r+b") as fh:
        fh.flush()
        os.fsync(fh.fileno())
    tmp.replace(path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _legacy_owner_templates() -> tuple[dict | None, dict | None]:
    owner_face = _read_json(LEGACY_OWNER_FACE_PATH)
    voiceprint = _read_json(LEGACY_VOICEPRINT_PATH)
    face = None
    if owner_face and isinstance(owner_face.get("descriptor"), list) \
            and len(owner_face["descriptor"]) == FACE_DIM:
        try:
            face = normalize_vector(owner_face["descriptor"], FACE_DIM)
        except ValueError:
            face = None
    voice_vec = None
    if voiceprint and isinstance(voiceprint.get("vector"), list) \
            and len(voiceprint["vector"]) == VOICE_DIM:
        try:
            voice_vec = normalize_vector(voiceprint["vector"], VOICE_DIM)
        except ValueError:
            voice_vec = None
    return ({"descriptor": face, "data": owner_face} if face else None,
            {"vector": voice_vec, "data": voiceprint} if voice_vec else None)


def _new_user(display_name: str, role: str) -> dict:
    now = time.time()
    return {
        "id": str(uuid.uuid4()),
        "display_name": display_name,
        "role": role,
        "status": "active",
        "face": {"model_id": FACE_MODEL_ID, "dim": FACE_DIM,
                 "threshold": FACE_DEFAULT_THRESHOLD, "templates": [],
                 "enrolled_at": None, "template_version": 0},
        "voice": {"model_id": VOICE_MODEL_ID, "dim": VOICE_DIM,
                  "threshold": VOICE_DEFAULT_THRESHOLD, "enrolled": False,
                  "vector": None, "samples": 0, "enrolled_at": None},
        "permissions": {"chat": True, "tools": role == "owner", "approve": role == "owner"},
        "created_at": now, "last_verified_at": None, "last_seen_at": None,
        "profile_status": "pending_enrollment",
    }


def load_registry(path: Path | None = None) -> dict:
    """Load registry (decrypted in memory). Migrates legacy files once.

    A corrupt registry file is quarantined, never deleted. Missing/invalid
    legacy files simply mean 'not enrolled yet' — enrollment status is
    always derived from stored templates, never assumed.
    """
    path = path or REGISTRY_PATH
    with _lock:
        if path.exists():
            try:
                raw = json.loads(path.read_text())
                if not isinstance(raw, dict) or not isinstance(raw.get("users"), list):
                    raise ValueError("registry shape invalid")
                return _register_to_memory(raw)
            except BiometricKeyError:
                # Encrypted templates but no key: fail loud, keep the file
                # exactly where it is (never quarantine encrypted data away).
                raise
            except (OSError, json.JSONDecodeError, ValueError) as e:
                if path != REGISTRY_PATH:
                    raise
                quarantine = path.with_name(
                    f"identities.json.corrupt-{int(time.time())}")
                try:
                    path.replace(quarantine)
                    logger.error("Identity registry corrupt ({}) — quarantined to {} "
                                 "(original preserved); rebuilding from legacy files",
                                 e, quarantine.name)
                except OSError:
                    logger.error("Identity registry corrupt and quarantine failed")
                # fall through: rebuild (legacy migration below)
        # First load at the canonical path: import legacy single-owner files.
        reg = _empty_registry()
        if path != REGISTRY_PATH:
            return reg
        face, voice = _legacy_owner_templates()
        if face or voice:
            owner = _new_user(PRIMARY_OWNER_NAME, "owner")
            now = time.time()
            if face:
                legacy = face["data"]
                desc = face["descriptor"]
                if isinstance(legacy.get("descriptor"), list):
                    try:
                        desc = _decrypt_vector(legacy["descriptor"])
                    except Exception:
                        desc = face["descriptor"]
                owner["face"] = {
                    "model_id": FACE_MODEL_ID, "dim": FACE_DIM,
                    "threshold": float(legacy.get("threshold", FACE_DEFAULT_THRESHOLD)),
                    "templates": [{"descriptor": desc, "enrolled_at": legacy.get("enrolled_at", now),
                                   "quality": {}, "version": 1}],
                    "enrolled_at": legacy.get("enrolled_at", now), "template_version": 1,
                }
                owner["last_verified_at"] = legacy.get("last_owner_seen_at")
                owner["last_seen_at"] = legacy.get("last_owner_seen_at")
            if voice:
                legacy_v = voice["data"]
                vec = voice["vector"]
                if isinstance(legacy_v.get("vector"), list):
                    try:
                        vec = _decrypt_vector(legacy_v["vector"])
                    except Exception:
                        vec = voice["vector"]
                owner["voice"] = {
                    "model_id": VOICE_MODEL_ID, "dim": VOICE_DIM,
                    "threshold": float(legacy_v.get("threshold", VOICE_DEFAULT_THRESHOLD)),
                    "enrolled": True, "vector": vec,
                    "samples": int(legacy_v.get("samples", 1)),
                    "enrolled_at": legacy_v.get("enrolled_at", now),
                }
            owner["profile_status"] = "active"
            reg["users"] = [owner]
            reg["migrated_legacy"] = True
            logger.info("Identity registry migrated from legacy owner files "
                        "(owner + {} face template(s), voice={})",
                        len(owner["face"]["templates"]), owner["voice"]["enrolled"])
            _save_registry(reg, path)
        return reg


def _mutate(fn, path: Path | None = None):
    """Load → mutate → save, all under lock, one atomic write."""
    with _lock:
        reg = load_registry(path)
        result = fn(reg)
        _save_registry(reg, path)
        return result


# ── queries ───────────────────────────────────────────────────────────────────

def list_users(path: Path | None = None) -> list[dict]:
    return load_registry(path)["users"]


def get_user(user_id: str, path: Path | None = None) -> dict | None:
    for u in load_registry(path)["users"]:
        if u["id"] == user_id:
            return u
    return None


def primary_owner(path: Path | None = None) -> dict | None:
    reg = load_registry(path)
    for u in reg["users"]:
        if u.get("role") == "owner":
            return u
    return reg["users"][0] if reg["users"] else None


def guest_access_enabled(path: Path | None = None) -> bool:
    return bool(load_registry(path).get("policy", {}).get("guest_access_enabled"))


def set_guest_access(enabled: bool, path: Path | None = None) -> bool:
    def _fn(reg):
        reg.setdefault("policy", {})["guest_access_enabled"] = bool(enabled)
        return bool(enabled)
    return _mutate(_fn, path)


def public_user(u: dict) -> dict:
    """Template-free view for listings (never leaks embeddings)."""
    return {
        "id": u["id"], "display_name": u.get("display_name", ""),
        "role": u.get("role", "trusted"), "status": u.get("status", "active"),
        "profile_status": u.get("profile_status", "pending_enrollment"),
        "permissions": u.get("permissions", {}),
        "face_enrolled": bool((u.get("face") or {}).get("templates")),
        "face_templates": len((u.get("face") or {}).get("templates", [])),
        "face_enrolled_at": (u.get("face") or {}).get("enrolled_at"),
        "face_model_id": (u.get("face") or {}).get("model_id"),
        "face_threshold": (u.get("face") or {}).get("threshold", FACE_DEFAULT_THRESHOLD),
        "voice_enrolled": bool((u.get("voice") or {}).get("enrolled")),
        "voice_samples": (u.get("voice") or {}).get("samples", 0),
        "voice_enrolled_at": (u.get("voice") or {}).get("enrolled_at"),
        "voice_model_id": (u.get("voice") or {}).get("model_id"),
        "voice_threshold": (u.get("voice") or {}).get("threshold", VOICE_DEFAULT_THRESHOLD),
        "created_at": u.get("created_at"),
        "last_verified_at": u.get("last_verified_at"),
        "last_seen_at": u.get("last_seen_at"),
    }


def face_templates_for_recognition(path: Path | None = None) -> list[dict]:
    """All active users' face templates (for client-side matching).

    Incompatible-model templates are excluded and reported via the
    ``incompatible`` list by ``recognition_bundle`` instead of silently
    failing to match forever.
    """
    bundle = recognition_bundle(path)
    return bundle["templates"]


def recognition_bundle(path: Path | None = None) -> dict:
    reg = load_registry(path)
    templates, incompatible = [], []
    guest_ok = bool(reg.get("policy", {}).get("guest_access_enabled"))
    for u in reg["users"]:
        if u.get("status") != "active":
            continue
        # Guests are never recognizable unless the owner explicitly
        # enabled guest access — recognition must not silently grant a
        # session (chat/tools) to a guest identity.
        if u.get("role") == "guest" and not guest_ok:
            continue
        face = u.get("face") or {}
        if face.get("model_id") != FACE_MODEL_ID or face.get("dim") != FACE_DIM:
            if face.get("templates"):
                incompatible.append({"user_id": u["id"],
                                     "display_name": u.get("display_name", ""),
                                     "reason": "model_mismatch"})
            continue
        for t in face.get("templates", []):
            templates.append({
                "user_id": u["id"], "display_name": u.get("display_name", ""),
                "role": u.get("role", "trusted"),
                "descriptor": t["descriptor"],
                "threshold": float(face.get("threshold", FACE_DEFAULT_THRESHOLD)),
                "template_version": t.get("version", 1),
                "enrolled_at": t.get("enrolled_at"),
            })
    return {"templates": templates, "incompatible": incompatible,
            "guest_access_enabled": bool(reg.get("policy", {}).get("guest_access_enabled"))}


def validate_ws_user(user_id: str, path: Path | None = None) -> bool:
    """WS chat identity gate: the hardcoded dev identity always passes
    (lock-disabled / single-user dev mode). Any other UUID must be an
    active registry identity — arbitrary memory namespaces are rejected.
    Guests additionally require the owner's guest-access policy."""
    if user_id == DEV_USER_ID:
        return True
    u = get_user(user_id, path)
    if not u or u.get("status") != "active":
        return False
    if u.get("role") == "guest" and not guest_access_enabled(path):
        return False
    return True


def ws_permissions(user_id: str, path: Path | None = None) -> dict:
    """Effective WS permissions for an identity. The dev identity is the
    local operator (full access, as before multi-user). Registry users
    get exactly their stored permissions (chat default on; tools/approve
    owner-granted only). Face/voice match alone never widens these."""
    if user_id == DEV_USER_ID:
        return {"chat": True, "tools": True, "approve": True}
    u = get_user(user_id, path)
    if not u:
        return {"chat": False, "tools": False, "approve": False}
    perms = dict(u.get("permissions") or {})
    return {"chat": bool(perms.get("chat", True)),
            "tools": bool(perms.get("tools", u.get("role") == "owner")),
            "approve": bool(perms.get("approve", u.get("role") == "owner"))}


# ── mutations ─────────────────────────────────────────────────────────────────

def create_user(display_name: str, role: str = "trusted",
                path: Path | None = None) -> dict:
    name = (display_name or "").strip()
    if not name:
        raise ValueError("display_name is required")
    if role not in ROLES or role == "owner":
        raise ValueError("role must be 'trusted' or 'guest' (owner is the primary identity)")
    user = _new_user(name, role)

    def _fn(reg):
        reg["users"].append(user)
        return user
    return _mutate(_fn, path)


def update_user(user_id: str, *, display_name: str | None = None,
                role: str | None = None, status: str | None = None,
                permissions: dict | None = None,
                path: Path | None = None) -> dict | None:
    if role is not None and role not in ROLES:
        raise ValueError("invalid role")
    if status is not None and status not in STATUSES:
        raise ValueError("invalid status")

    def _fn(reg):
        for u in reg["users"]:
            if u["id"] == user_id:
                if display_name is not None and display_name.strip():
                    u["display_name"] = display_name.strip()
                if role is not None:
                    # The primary owner cannot be demoted (lockout guard),
                    # and nobody can be *promoted* to owner via the API —
                    # owner is assigned only by legacy migration/first setup.
                    if u.get("role") == "owner" and role != "owner":
                        raise ValueError("the primary owner role cannot be changed")
                    if role == "owner" and u.get("role") != "owner":
                        raise ValueError("the owner role cannot be assigned via the API")
                    u["role"] = role
                if status is not None:
                    u["status"] = status
                    if status in ("disabled", "revoked"):
                        u["profile_status"] = status
                    elif u.get("face", {}).get("templates"):
                        u["profile_status"] = "active"
                if permissions is not None:
                    u.setdefault("permissions", {}).update(permissions)
                return u
        return None
    return _mutate(_fn, path)


def delete_user(user_id: str, path: Path | None = None) -> bool:
    """Hard-delete a user and all biometric templates. The primary owner
    cannot be deleted (use revoke/forget flows instead) — prevents
    permanent lockout of the machine's only administrator."""
    def _fn(reg):
        for i, u in enumerate(reg["users"]):
            if u["id"] == user_id:
                if u.get("role") == "owner":
                    raise ValueError("the primary owner identity cannot be deleted")
                del reg["users"][i]
                return True
        return False
    return _mutate(_fn, path)


def enroll_face(user_id: str, descriptors: list, model_id: str = FACE_MODEL_ID,
                qualities: list | None = None, replace: bool = True,
                threshold: float | None = None,
                path: Path | None = None) -> dict:
    """Transactionally enroll face descriptors for a user.

    Validates every descriptor + model compatibility + cross-user duplicate
    check *before* touching storage; on any error the existing profile is
    untouched. Returns the public face summary.
    """
    if model_id != FACE_MODEL_ID:
        raise ValueError(
            f"face model mismatch: enrollment uses {model_id!r}, "
            f"registry expects {FACE_MODEL_ID!r} — targeted re-enrollment required")
    if not descriptors:
        raise ValueError("at least one descriptor is required")
    normed = [normalize_vector(d, FACE_DIM) for d in descriptors]
    qualities = list(qualities or []) + [{}] * len(normed)
    now = time.time()

    def _fn(reg):
        target = None
        for u in reg["users"]:
            if u["id"] == user_id:
                target = u
                break
        if target is None:
            raise LookupError("user not found")
        # Duplicate-identity guard against every *other* active user.
        candidate_avg = average_vectors(normed)
        for u in reg["users"]:
            if u["id"] == user_id or u.get("status") != "active":
                continue
            for t in (u.get("face") or {}).get("templates", []):
                if vector_distance(candidate_avg, t["descriptor"]) < DUPLICATE_FACE_DISTANCE:
                    raise DuplicateIdentityError(
                        f"face already matches enrolled user "
                        f"{u.get('display_name', '?')} — resolve duplicates with the owner")
        face = target.setdefault("face", {})
        face.setdefault("templates", [])
        version = int(face.get("template_version", 0)) + 1
        new_templates = [
            {"descriptor": d, "enrolled_at": now,
             "quality": dict(qualities[i]) if isinstance(qualities[i], dict) else {},
             "version": version}
            for i, d in enumerate(normed)
        ]
        merged = new_templates if replace else (face["templates"] + new_templates)
        face["templates"] = merged[-MAX_FACE_TEMPLATES:]
        face["model_id"] = FACE_MODEL_ID
        face["dim"] = FACE_DIM
        if threshold is not None:
            face["threshold"] = float(threshold)
        face["enrolled_at"] = now
        face["template_version"] = version
        if target.get("status") == "active":
            target["profile_status"] = "active"
        return public_user(target)
    return _mutate(_fn, path)


def enroll_voice(user_id: str, vector, samples: int,
                 threshold: float = VOICE_DEFAULT_THRESHOLD,
                 path: Path | None = None) -> dict:
    """Store a validated voice vector for a user (extraction happens in
    perception.voiceprint; this function is the only writer)."""
    vec = normalize_vector(vector, VOICE_DIM)
    now = time.time()

    def _fn(reg):
        for u in reg["users"]:
            if u["id"] == user_id:
                u["voice"] = {"model_id": VOICE_MODEL_ID, "dim": VOICE_DIM,
                              "threshold": float(threshold), "enrolled": True,
                              "vector": vec, "samples": int(samples),
                              "enrolled_at": now}
                return public_user(u)
        raise LookupError("user not found")
    return _mutate(_fn, path)


def clear_face(user_id: str, path: Path | None = None) -> bool:
    def _fn(reg):
        for u in reg["users"]:
            if u["id"] == user_id:
                u["face"] = {"model_id": FACE_MODEL_ID, "dim": FACE_DIM,
                             "threshold": FACE_DEFAULT_THRESHOLD, "templates": [],
                             "enrolled_at": None,
                             "template_version": int((u.get("face") or {}).get("template_version", 0)) + 1}
                u["profile_status"] = "pending_enrollment" if u.get("status") == "active" else u.get("profile_status")
                return True
        return False
    return _mutate(_fn, path)


def clear_voice(user_id: str, path: Path | None = None) -> bool:
    def _fn(reg):
        for u in reg["users"]:
            if u["id"] == user_id:
                u["voice"] = {"model_id": VOICE_MODEL_ID, "dim": VOICE_DIM,
                              "threshold": VOICE_DEFAULT_THRESHOLD, "enrolled": False,
                              "vector": None, "samples": 0, "enrolled_at": None}
                return True
        return False
    return _mutate(_fn, path)


def record_seen(user_id: str, when: float | None = None,
                path: Path | None = None) -> None:
    when = time.time() if when is None else when

    def _fn(reg):
        for u in reg["users"]:
            if u["id"] == user_id:
                u["last_seen_at"] = when
                u["last_verified_at"] = when
                return None
        return None
    try:
        _mutate(_fn, path)
    except Exception as e:  # heartbeat is best-effort; never break recognition
        logger.debug("record_seen skipped: {}", e)


def owner_recently_seen(user: dict | None, window_s: float = 60.0,
                        now: float | None = None) -> bool:
    """Back-compat helper for the legacy owner-face heartbeat semantics."""
    if not user:
        return False
    seen = user.get("last_verified_at") or user.get("last_seen_at")
    if not seen:
        # Legacy records carried last_owner_seen_at inside the face blob.
        seen = (user.get("face") or {}).get("last_owner_seen_at")
    if not seen:
        return False
    return (time.time() if now is None else now) - float(seen) <= window_s
