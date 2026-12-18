"""Multi-user identity registry tests: persistence, migration, transactional
enrollment, duplicate guard, per-user voice verification, revocation.

Storage-level + TestClient route tests against a tmp registry — no Docker,
Postgres or camera needed. Live camera/mic accuracy is NOT covered here
(that needs real humans; see docs/IDENTITY.md).
"""

import io
import json

import numpy as np
import pytest
import soundfile as sf

from backend.identity import store


def _vec(seed=0, dim=128):
    rng = np.random.default_rng(seed)
    v = rng.normal(size=dim)
    return (v / np.linalg.norm(v)).tolist()


def _tone_wav(freq=120.0, seconds=2.0):
    sr = 16000
    t = np.arange(int(sr * seconds)) / sr
    sig = sum((1.0 / k) * np.sin(2 * np.pi * freq * k * t) for k in (1, 2, 3, 4))
    sig = (sig / np.max(np.abs(sig)) * 0.5).astype("float32")
    buf = io.BytesIO()
    sf.write(buf, sig, sr, format="WAV")
    return buf.getvalue()


def _owner(path):
    """Materialize the primary owner in a tmp registry."""
    with store._lock:
        reg = store.load_registry(path)
        if not reg["users"]:
            reg["users"] = [store._new_user("Sumeet", "owner")]
            store._save_registry(reg, path)
        return reg["users"][0]


# ── persistence + migration ───────────────────────────────────────────────────

def test_registry_roundtrip_and_legacy_migration(tmp_path, monkeypatch):
    reg_path = tmp_path / "identities.json"
    legacy_face = tmp_path / "owner_face.json"
    legacy_face.write_text(json.dumps(
        {"descriptor": _vec(3), "threshold": 0.55, "enrolled_at": 111.0,
         "last_owner_seen_at": 222.0}))
    monkeypatch.setattr(store, "LEGACY_OWNER_FACE_PATH", legacy_face)
    monkeypatch.setattr(store, "LEGACY_VOICEPRINT_PATH", tmp_path / "voiceprint.json")
    monkeypatch.setattr(store, "REGISTRY_PATH", reg_path)

    reg = store.load_registry()
    assert reg["migrated_legacy"] is True
    owner = reg["users"][0]
    assert owner["role"] == "owner"
    assert owner["face"]["templates"][0]["descriptor"] == pytest.approx(
        _vec(3), abs=1e-9)
    # Legacy file untouched (backup preserved, never silently deleted).
    assert legacy_face.exists()
    # Reload from disk yields the same template (survives "restart").
    reloaded = store.load_registry()
    assert reloaded["users"][0]["face"]["templates"][0]["descriptor"] == \
        owner["face"]["templates"][0]["descriptor"]


def test_corrupt_registry_quarantined_not_deleted(tmp_path, monkeypatch):
    reg_path = tmp_path / "identities.json"
    reg_path.write_text("{nope")
    monkeypatch.setattr(store, "REGISTRY_PATH", reg_path)
    monkeypatch.setattr(store, "LEGACY_OWNER_FACE_PATH", tmp_path / "missing.json")
    monkeypatch.setattr(store, "LEGACY_VOICEPRINT_PATH", tmp_path / "missing2.json")
    reg = store.load_registry()
    assert reg["users"] == []
    quarantined = list(tmp_path.glob("identities.json.corrupt-*"))
    assert len(quarantined) == 1
    assert quarantined[0].read_text() == "{nope"


def test_encrypted_at_rest_roundtrip(tmp_path, monkeypatch):
    import base64, os
    key = base64.urlsafe_b64encode(os.urandom(32)).decode()
    monkeypatch.setenv("DONNA_BIOMETRIC_KEY", key)
    path = tmp_path / "identities.json"
    owner = _owner(path)
    store.enroll_face(owner["id"], [_vec(5)], path=path)
    raw = json.loads(path.read_text())
    stored = raw["users"][0]["face"]["templates"][0]["descriptor"]
    assert isinstance(stored, dict) and "enc" in stored  # not plaintext
    reloaded = store.load_registry(path)
    assert reloaded["users"][0]["face"]["templates"][0]["descriptor"] == \
        pytest.approx(_vec(5), abs=1e-9)
    # Missing key must fail loud, not silently drop templates.
    monkeypatch.delenv("DONNA_BIOMETRIC_KEY")
    with pytest.raises(store.BiometricKeyError):
        store.load_registry(path)


# ── face enrollment ───────────────────────────────────────────────────────────

def test_face_enrollment_is_transactional_on_bad_input(tmp_path):
    path = tmp_path / "identities.json"
    owner = _owner(path)
    store.enroll_face(owner["id"], [_vec(1)], path=path)
    before = store.get_user(owner["id"], path)["face"]
    with pytest.raises(ValueError):
        store.enroll_face(owner["id"], [_vec(2), [0.0] * 128], path=path)
    after = store.get_user(owner["id"], path)["face"]
    assert after["templates"] == before["templates"]  # untouched


def test_face_model_mismatch_rejected_explicitly(tmp_path):
    path = tmp_path / "identities.json"
    owner = _owner(path)
    with pytest.raises(ValueError, match="re-enrollment required"):
        store.enroll_face(owner["id"], [_vec(1)], model_id="other-model", path=path)


def test_duplicate_identity_guard(tmp_path):
    path = tmp_path / "identities.json"
    owner = _owner(path)
    store.enroll_face(owner["id"], [_vec(7)], path=path)
    second = store.create_user("Priya", "trusted", path=path)
    with pytest.raises(store.DuplicateIdentityError):
        store.enroll_face(second["id"], [_vec(7)], path=path)
    # A genuinely different face enrolls fine.
    summary = store.enroll_face(second["id"], [_vec(9)], path=path)
    assert summary["face_enrolled"] is True


def test_owner_cannot_be_deleted_or_demoted(tmp_path):
    path = tmp_path / "identities.json"
    owner = _owner(path)
    with pytest.raises(ValueError):
        store.delete_user(owner["id"], path=path)
    with pytest.raises(ValueError):
        store.update_user(owner["id"], role="trusted", path=path)


def test_revoked_and_disabled_excluded_from_recognition(tmp_path):
    path = tmp_path / "identities.json"
    owner = _owner(path)
    store.enroll_face(owner["id"], [_vec(1)], path=path)
    guest = store.create_user("Guest", "trusted", path=path)
    store.enroll_face(guest["id"], [_vec(2)], path=path)
    assert len(store.face_templates_for_recognition(path)) == 2
    store.update_user(guest["id"], status="revoked", path=path)
    templates = store.face_templates_for_recognition(path)
    assert len(templates) == 1
    assert templates[0]["user_id"] == owner["id"]
    assert store.validate_ws_user(guest["id"], path) is False
    assert store.validate_ws_user(owner["id"], path) is True
    assert store.validate_ws_user(store.DEV_USER_ID, path) is True


# ── voice enrollment / verification (per user) ────────────────────────────────

def test_voice_enrollment_transactional_and_per_user(tmp_path):
    from backend.perception.voiceprint import enroll_user_from_samples, verify_user_audio
    path = tmp_path / "identities.json"
    owner = _owner(path)
    second = store.create_user("Priya", "trusted", path=path)

    low = _tone_wav(110, 2.0)
    summary = enroll_user_from_samples(
        owner["id"], [low, _tone_wav(110, 2.0)], registry_path=path)
    assert summary["voice_enrolled"] is True

    # Own voice matches own template; a very different pitch does not.
    assert verify_user_audio(owner["id"], _tone_wav(110, 1.6), registry_path=path)["match"] is True
    other = verify_user_audio(owner["id"], _tone_wav(300, 1.6), registry_path=path)
    assert other["match"] is False

    # A failed (mixed-speaker) enrollment leaves the good template intact.
    before = store.get_user(owner["id"], path)["voice"]["vector"]
    with pytest.raises(ValueError):
        enroll_user_from_samples(
            owner["id"], [_tone_wav(110, 2.0), _tone_wav(300, 2.0)], registry_path=path)
    after = store.get_user(owner["id"], path)["voice"]["vector"]
    assert after == before

    # Second user has no voice template: not enrolled, never matches.
    res = verify_user_audio(second["id"], low, registry_path=path)
    assert res["enrolled"] is False and res["match"] is False


def test_voice_silent_sample_rejected(tmp_path):
    from backend.perception.voiceprint import enroll_user_from_samples
    path = tmp_path / "identities.json"
    owner = _owner(path)
    silent = _tone_wav(120, 2.0)
    buf = io.BytesIO()
    sf.write(buf, np.zeros(32000, dtype="float32"), 16000, format="WAV")
    with pytest.raises(ValueError):
        enroll_user_from_samples(owner["id"], [buf.getvalue(), silent], registry_path=path)
    assert store.get_user(owner["id"], path)["voice"]["enrolled"] is False


# ── HTTP routes ───────────────────────────────────────────────────────────────

@pytest.fixture()
def client(tmp_path, monkeypatch):
    reg_path = tmp_path / "identities.json"
    monkeypatch.setattr(store, "REGISTRY_PATH", reg_path)
    monkeypatch.setattr(store, "LEGACY_OWNER_FACE_PATH", tmp_path / "owner_face.json")
    monkeypatch.setattr(store, "LEGACY_VOICEPRINT_PATH", tmp_path / "voiceprint.json")
    from backend.api.routes import owner_face as owner_face_routes
    monkeypatch.setattr(owner_face_routes, "OWNER_FACE_PATH", tmp_path / "owner_face.json")
    from fastapi.testclient import TestClient
    from backend.main import app
    return TestClient(app, raise_server_exceptions=False)


def test_http_identity_lifecycle(client):
    # No identities yet: status reports not-enrolled (distinct from error).
    r = client.get("/api/v1/owner-face/status")
    assert r.status_code == 200 and r.json()["enrolled"] is False

    # Owner face enrollment via legacy endpoint materializes the owner.
    r = client.post("/api/v1/owner-face/enroll",
                    json={"descriptor": _vec(11), "threshold": 0.6})
    assert r.status_code == 200, r.text
    owner_id = r.json()["user_id"]
    assert owner_id

    # Re-fetch confirms persistence (the frontend's verify-after-save).
    r = client.get("/api/v1/owner-face/descriptor")
    assert r.status_code == 200
    assert len(r.json()["descriptor"]) == 128

    # Second user: create → enroll face → templates bundle includes both.
    r = client.post("/api/v1/identities/", json={"display_name": "Priya", "role": "trusted"})
    assert r.status_code == 200, r.text
    priya = r.json()["id"]
    r = client.post(f"/api/v1/identities/{priya}/face", json={"descriptors": [_vec(12)]})
    assert r.status_code == 200, r.text
    r = client.get("/api/v1/identities/templates/face")
    assert r.status_code == 200
    owners_seen = {t["user_id"] for t in r.json()["templates"]}
    assert owners_seen == {owner_id, priya}

    # Duplicate face for Priya-as-owner is rejected with 409.
    r = client.post(f"/api/v1/identities/{priya}/face", json={"descriptors": [_vec(11)]})
    assert r.status_code == 409

    # Revoke Priya → excluded from recognition; delete removes her data.
    r = client.patch(f"/api/v1/identities/{priya}", json={"status": "revoked"})
    assert r.status_code == 200
    r = client.get("/api/v1/identities/templates/face")
    assert {t["user_id"] for t in r.json()["templates"]} == {owner_id}
    r = client.delete(f"/api/v1/identities/{priya}")
    assert r.json()["deleted"] is True
    r = client.get("/api/v1/identities/")
    assert [u["id"] for u in r.json()["users"]] == [owner_id]


def test_http_voice_enroll_verify_per_user(client):
    r = client.post("/api/v1/owner-face/enroll", json={"descriptor": _vec(21)})
    owner_id = r.json()["user_id"]
    wav = _tone_wav(110, 2.0)
    r = client.post("/api/v1/voiceprint/enroll",
                    files=[("files", ("a.wav", io.BytesIO(wav), "audio/wav")),
                           ("files", ("b.wav", io.BytesIO(wav), "audio/wav"))],
                    data={"user_id": owner_id})
    assert r.status_code == 200, r.text
    assert r.json()["samples"] == 2
    r = client.post("/api/v1/voiceprint/verify",
                    files={"file": ("v.wav", io.BytesIO(_tone_wav(110, 1.6)), "audio/wav")},
                    data={"user_id": owner_id})
    assert r.status_code == 200 and r.json()["match"] is True
    # Unknown user id must never match.
    r = client.post("/api/v1/voiceprint/verify",
                    files={"file": ("v.wav", io.BytesIO(wav), "audio/wav")},
                    data={"user_id": "00000000-0000-0000-0000-000000000099"})
    assert r.json()["enrolled"] is False and r.json()["match"] is False


# ── Security hardening (audit fixes) ──────────────────────────────────────────

def test_role_escalation_to_owner_rejected(tmp_path):
    path = tmp_path / "identities.json"
    _owner(path)
    second = store.create_user("Priya", "trusted", path=path)
    with pytest.raises(ValueError):
        store.update_user(second["id"], role="owner", path=path)
    assert store.get_user(second["id"], path)["role"] == "trusted"


def test_guest_recognition_requires_policy(tmp_path):
    path = tmp_path / "identities.json"
    _owner(path)
    guest = store.create_user("Mehman", "guest", path=path)
    store.enroll_face(guest["id"], [_vec(31)], path=path)
    # Policy off (default): guest templates withheld, WS identity invalid.
    assert all(t["user_id"] != guest["id"]
               for t in store.face_templates_for_recognition(path))
    assert store.validate_ws_user(guest["id"], path) is False
    # Owner enables guest access: both open up.
    store.set_guest_access(True, path=path)
    assert any(t["user_id"] == guest["id"]
               for t in store.face_templates_for_recognition(path))
    assert store.validate_ws_user(guest["id"], path) is True


def test_ws_permissions_defaults_and_dev(tmp_path):
    path = tmp_path / "identities.json"
    owner = _owner(path)
    second = store.create_user("Priya", "trusted", path=path)
    # Trusted defaults: chat only, no tools, no approvals.
    assert store.ws_permissions(second["id"], path) == \
        {"chat": True, "tools": False, "approve": False}
    assert store.ws_permissions(owner["id"], path)["approve"] is True
    assert store.ws_permissions(store.DEV_USER_ID, path) == \
        {"chat": True, "tools": True, "approve": True}
    store.update_user(second["id"], permissions={"tools": True}, path=path)
    assert store.ws_permissions(second["id"], path)["tools"] is True


def test_require_local_or_token_guard(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from fastapi import HTTPException as FE
    from backend.api import middleware as mw

    def req(host):
        return SimpleNamespace(client=SimpleNamespace(host=host))

    monkeypatch.setattr(mw.settings, "donna_api_token", "")
    asyncio.run(mw.require_local_or_token(req("127.0.0.1")))  # loopback ok
    asyncio.run(mw.require_local_or_token(req("::1")))
    with pytest.raises(FE) as e:
        asyncio.run(mw.require_local_or_token(req("203.0.113.9")))
    assert e.value.status_code == 403
    monkeypatch.setattr(mw.settings, "donna_api_token", "secret-token")
    # Token configured: per-route auth enforces it; guard passes any host.
    asyncio.run(mw.require_local_or_token(req("203.0.113.9")))


def test_voice_upload_size_cap(client, monkeypatch):
    from backend.api.routes import voiceprint as vp_routes
    monkeypatch.setattr(vp_routes, "MAX_AUDIO_BYTES", 64)
    wav = _tone_wav(110, 2.0)  # ~64KB, well above the test cap
    r = client.post("/api/v1/voiceprint/verify",
                    files={"file": ("v.wav", io.BytesIO(wav), "audio/wav")})
    assert r.status_code == 413


def test_http_role_escalation_rejected(client):
    r = client.post("/api/v1/identities/", json={"display_name": "Priya", "role": "trusted"})
    priya = r.json()["id"]
    r = client.patch(f"/api/v1/identities/{priya}", json={"role": "owner"})
    assert r.status_code == 422


def test_ws_approve_requires_permission(client):
    r = client.post("/api/v1/identities/", json={"display_name": "Priya", "role": "trusted"})
    priya = r.json()["id"]
    with client.websocket_connect(f"/ws/{priya}") as ws:
        ws.send_json({"type": "approve", "request_id": "00000000-0000-0000-0000-0000000000aa"})
        msg = ws.receive_json()
        assert msg["event"] == "approval_failed"
        # set_mode from a non-approver is ignored (no mode_changed echo)
        ws.send_json({"type": "set_mode", "mode": "autopilot"})
        ws.send_json({"type": "approve", "request_id": "00000000-0000-0000-0000-0000000000bb"})
        msg2 = ws.receive_json()
        assert msg2["event"] == "approval_failed"
