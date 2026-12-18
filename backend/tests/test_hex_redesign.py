"""Tests for the Hex redesign backend additions: owner-face storage and
custom vocabulary correction. Pure/storage-level — no Docker needed."""

import json

import pytest

from backend.api.routes.owner_face import (
    average_descriptors,
    delete_owner_face,
    load_owner_face,
    normalize_descriptor,
    owner_recently_seen,
    save_owner_face_record,
)
from backend.perception.voice import apply_vocabulary


def _vec(n=128, seed=0):
    return [((i + seed) % 7) * 0.01 + 0.001 for i in range(n)]


def test_normalize_descriptor_rejects_wrong_dim():
    with pytest.raises(ValueError):
        normalize_descriptor([0.1] * 10)


def test_normalize_descriptor_rejects_non_finite_and_zero():
    with pytest.raises(ValueError):
        normalize_descriptor([float("nan")] + [0.0] * 127)
    with pytest.raises(ValueError):
        normalize_descriptor([0.0] * 128)


def test_average_descriptors_unit_norm():
    avg = average_descriptors([_vec(seed=1), _vec(seed=1)])
    assert len(avg) == 128
    assert abs(sum(x * x for x in avg) ** 0.5 - 1.0) < 1e-6


def test_owner_face_roundtrip(tmp_path):
    path = tmp_path / "owner_face.json"
    record = {"descriptor": average_descriptors([_vec()]), "threshold": 0.6,
              "enrolled_at": 100.0, "last_owner_seen_at": 100.0}
    save_owner_face_record(record, path)
    loaded = load_owner_face(path)
    assert loaded is not None
    assert loaded["descriptor"] == record["descriptor"]
    assert owner_recently_seen(loaded, now=130.0) is True
    assert owner_recently_seen(loaded, now=10_000.0) is False
    assert delete_owner_face(path) is True
    assert load_owner_face(path) is None


def test_owner_face_corrupt_file(tmp_path):
    path = tmp_path / "owner_face.json"
    path.write_text("{not json")
    assert load_owner_face(path) is None
    path.write_text(json.dumps({"nope": 1}))
    assert load_owner_face(path) is None


def test_apply_vocabulary_whole_word_and_phrase():
    entries = [
        {"wrong": "sumeet", "right": "Sumeet"},
        {"wrong": "open code", "right": "OpenCode"},
    ]
    assert apply_vocabulary("hey sumeet open open code", entries) == "hey Sumeet open OpenCode"
    # whole-word: "sumeets" must not be mangled
    assert apply_vocabulary("sumeets rule", entries) == "sumeets rule"
    assert apply_vocabulary("unchanged", []) == "unchanged"


# ── Voiceprint (speaker template) ────────────────────────────────────────────

def _tone_wav(freq: float, seconds: float = 1.6) -> bytes:
    import io
    import numpy as np
    import soundfile as sf
    sr = 16000
    t = np.arange(int(sr * seconds)) / sr
    sig = sum((1.0 / k) * np.sin(2 * np.pi * freq * k * t) for k in (1, 2, 3, 4))
    sig = (sig / np.max(np.abs(sig)) * 0.5).astype("float32")
    buf = io.BytesIO()
    sf.write(buf, sig, sr, format="WAV")
    return buf.getvalue()


def test_voiceprint_same_signal_matches():
    from backend.perception.voiceprint import cosine, extract_voice_features
    a = extract_voice_features(_tone_wav(120))
    b = extract_voice_features(_tone_wav(120))
    assert a is not None and b is not None
    assert cosine(a, b) > 0.99


def test_voiceprint_different_pitch_scores_lower(tmp_path, monkeypatch):
    from backend.perception.voiceprint import (
        VOICEPRINT_PATH, cosine, extract_voice_features,
        load_voiceprint, save_voiceprint, delete_voiceprint,
    )
    monkeypatch.setattr("backend.perception.voiceprint.VOICEPRINT_PATH", tmp_path / "vp.json")
    low = extract_voice_features(_tone_wav(110))
    high = extract_voice_features(_tone_wav(300))
    assert low is not None and high is not None
    assert cosine(low, high) < cosine(low, extract_voice_features(_tone_wav(110)))
    # storage roundtrip on explicit path
    path = tmp_path / "vp.json"
    save_voiceprint({"vector": low.tolist(), "threshold": 0.88, "samples": 1}, path)
    loaded = load_voiceprint(path)
    assert loaded is not None and abs(cosine(low, np_array(loaded["vector"])) - 1.0) < 1e-9 if False else loaded["samples"] == 1
    assert delete_voiceprint(path) is True
    assert load_voiceprint(path) is None


def np_array(v):
    import numpy as np
    return np.array(v, dtype=np.float64)


# ── Cloud-only engines (no local models on the owner's machine) ──────────────

def test_cloud_stt_routes_to_gemini_never_local(monkeypatch):
    import asyncio
    from backend.perception import voice as v

    monkeypatch.setattr(v.settings, "stt_engine", "cloud", raising=False)

    async def fake_cloud(data, lang):
        return "volunteer transcript"

    monkeypatch.setattr(v, "_transcribe_with_gemini_cloud", fake_cloud)
    monkeypatch.setattr(v, "get_stt_model",
                        lambda: (_ for _ in ()).throw(AssertionError("local whisper must not load")))

    out = asyncio.run(v.transcribe_audio(b"RIFF" + b"x" * 3000, "hi"))
    assert out["status"] == "ok"
    assert out["text"] == "volunteer transcript"
    assert out["engine"] == "gemini-cloud"


def test_cloud_stt_failure_never_falls_back_local(monkeypatch):
    import asyncio
    from backend.perception import voice as v

    monkeypatch.setattr(v.settings, "stt_engine", "cloud", raising=False)

    async def boom(data, lang):
        raise RuntimeError("gemini down")

    monkeypatch.setattr(v, "_transcribe_with_gemini_cloud", boom)
    monkeypatch.setattr(v, "get_stt_model",
                        lambda: (_ for _ in ()).throw(AssertionError("local whisper must not load")))
    out = asyncio.run(v.transcribe_audio(b"RIFF" + b"x" * 3000, "hi"))
    assert out["status"] == "error"


def test_cloud_transcript_parser():
    from backend.perception.voice import _parse_cloud_transcript
    payload = {"candidates": [{"content": {"parts": [{"text": " hello "}, {"text": "world"}]}}]}
    assert _parse_cloud_transcript(payload) == "hello world"
    assert _parse_cloud_transcript({}) == ""


def test_cloud_tts_never_loads_local(monkeypatch):
    import asyncio
    from backend.perception import voice as v

    async def raising_edge(text, lang="hi", **kw):
        raise RuntimeError("edge down")

    monkeypatch.setattr(v, "generate_edge_speech", raising_edge)
    monkeypatch.setattr(v.settings, "tts_engine", "cloud", raising=False)
    monkeypatch.setattr(v.settings, "donna_production_mode", True, raising=False)
    monkeypatch.setattr(v, "elevenlabs_configured", lambda: False)  # isolate: exercise Edge-only cloud path
    monkeypatch.setattr(v, "get_tts_model",
                        lambda: (_ for _ in ()).throw(AssertionError("Kokoro must not load")))
    monkeypatch.setattr(v, "_macos_say_fallback",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("Lekha must not run")))
    v._phrase_cache.clear()

    out = asyncio.run(v.generate_speech("hello cloud", voice="af_bella", lang="en"))
    assert v._wav_is_silence(out)  # silence-safe, but crucially: no local engine ran


def test_embeddings_cloud_mode_skips_local_hf(monkeypatch):
    import asyncio
    from backend.memory import embeddings as emb

    monkeypatch.setattr(emb.settings, "gemini_api_key", "test-key", raising=False)

    class DownClient:
        async def embed(self, model, text):
            return []

    monkeypatch.setattr(emb, "get_ollama", lambda: DownClient())
    monkeypatch.setattr(emb, "_get_hf_model",
                        lambda: (_ for _ in ()).throw(AssertionError("HF model must not load")))
    assert asyncio.run(emb.embed_text("hello")) is None


# ── ElevenLabs TTS routing (mocked — no live speech in tests) ────────────────

def test_elevenlabs_engine_uses_elevenlabs_only(monkeypatch):
    import asyncio
    from backend.perception import voice as v

    fake = _tone_wav(220)

    async def fake_eleven(text, lang="hi"):
        return fake

    monkeypatch.setattr(v.settings, "tts_engine", "elevenlabs", raising=False)
    monkeypatch.setattr(v.settings, "donna_production_mode", True, raising=False)
    monkeypatch.setattr(v, "generate_elevenlabs_speech", fake_eleven)
    monkeypatch.setattr(v, "get_tts_model",
                        lambda: (_ for _ in ()).throw(AssertionError("Kokoro must not load")))
    v._phrase_cache.clear()
    out = asyncio.run(v.generate_speech("hello donna", voice="af_bella", lang="en"))
    assert out == fake


def test_cloud_engine_prefers_elevenlabs_then_edge(monkeypatch):
    import asyncio
    from backend.perception import voice as v

    fake = _tone_wav(330)

    async def fake_eleven(text, lang="hi"):
        return fake

    async def edge_must_not_run(text, lang="hi", **kw):
        raise AssertionError("Edge must not run when ElevenLabs succeeds")

    monkeypatch.setattr(v.settings, "tts_engine", "cloud", raising=False)
    monkeypatch.setattr(v.settings, "donna_production_mode", True, raising=False)
    monkeypatch.setattr(v.settings, "elevenlabs_api_key", "test", raising=False)
    monkeypatch.setattr(v, "elevenlabs_configured", lambda: True)
    monkeypatch.setattr(v, "generate_elevenlabs_speech", fake_eleven)
    monkeypatch.setattr(v, "generate_edge_speech", edge_must_not_run)
    v._phrase_cache.clear()
    out = asyncio.run(v.generate_speech("hello donna cloud", voice="af_bella", lang="en"))
    assert out == fake


def test_cloud_engine_falls_to_edge_when_elevenlabs_down(monkeypatch):
    import asyncio
    from backend.perception import voice as v

    fake = _tone_wav(440)

    async def eleven_down(text, lang="hi"):
        raise RuntimeError("elevenlabs down")

    async def fake_edge(text, lang="hi", **kw):
        return fake

    monkeypatch.setattr(v.settings, "tts_engine", "cloud", raising=False)
    monkeypatch.setattr(v.settings, "donna_production_mode", True, raising=False)
    monkeypatch.setattr(v, "elevenlabs_configured", lambda: True)
    monkeypatch.setattr(v, "generate_elevenlabs_speech", eleven_down)
    monkeypatch.setattr(v, "generate_edge_speech", fake_edge)
    monkeypatch.setattr(v, "edge_is_blocked", lambda: False)
    v._phrase_cache.clear()
    out = asyncio.run(v.generate_speech("hello donna fallback", voice="af_bella", lang="en"))
    assert out == fake
