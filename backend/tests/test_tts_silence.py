"""No-sound regression tests (user-reported: DONNA stopped speaking).

Failure chain fixed: (1) silence results were cached per phrase,
(2) cloud-mode failure returned silent WAV as success with no local
last-resort, (3) the TTS route/frontend swallowed the failure.
"""

import io

import numpy as np
import pytest
import soundfile as sf


@pytest.fixture(autouse=True)
def _reset_loop_singletons():
    # Pre-clean: earlier files' TestClients leave loop-bound singletons
    # (pg pool / redis / httpx) that break this file's lifespan shutdown.
    import backend.core.ollama_client as oc
    oc._ollama_client = None
    try:
        import backend.core.postgres as pg
        pg._pool = None
        pg._db_instance = None
    except Exception:
        pass
    try:
        import backend.core.redis_client as rc
        rc._redis_client = None
    except Exception:
        pass
    yield
    client = oc._ollama_client
    oc._ollama_client = None
    if client is not None:
        import asyncio

        async def _close():
            try:
                await client.close()
            except Exception:
                pass
        try:
            asyncio.run(_close())
        except Exception:
            pass


def _tone_wav() -> bytes:
    buf = io.BytesIO()
    sf.write(buf, (np.sin(np.arange(11025) * 0.05) * 0.3).astype("float32"), 22050, format="WAV")
    return buf.getvalue()


def test_silence_result_is_never_cached(monkeypatch):
    import asyncio
    from backend.perception import voice as v

    tone = _tone_wav()
    calls = {"n": 0}

    async def flaky(text, voice, speed, lang):
        calls["n"] += 1
        return v._silence_wav(0.5) if calls["n"] == 1 else tone

    monkeypatch.setattr(v, "_generate_speech_uncached", flaky)
    v._phrase_cache.clear()
    out1 = asyncio.run(v.generate_speech("Namaste Sumeet, cache test", voice="hf_beta", lang="hi"))
    assert v._wav_is_silence(out1)
    out2 = asyncio.run(v.generate_speech("Namaste Sumeet, cache test", voice="hf_beta", lang="hi"))
    assert out2 == tone and calls["n"] == 2  # retried, not served cached silence


def test_cloud_mode_falls_back_to_lekha_when_cloud_down(monkeypatch):
    import asyncio
    from backend.perception import voice as v

    tone = _tone_wav()

    async def edge_down(text, lang="hi", **kw):
        raise RuntimeError("edge down (stubbed)")

    monkeypatch.setattr(v.settings, "tts_engine", "cloud", raising=False)
    monkeypatch.setattr(v.settings, "donna_production_mode", True, raising=False)
    monkeypatch.setattr(v, "elevenlabs_configured", lambda: False)
    monkeypatch.setattr(v, "generate_edge_speech", edge_down)
    monkeypatch.setattr(v, "_macos_say_fallback", lambda text, lang="hi": tone)
    monkeypatch.setattr(v.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(v, "get_tts_model",
                        lambda: (_ for _ in ()).throw(AssertionError("Kokoro must not load in cloud mode")))
    v._phrase_cache.clear()
    out = asyncio.run(v.generate_speech("कोड ठीक है", voice="hf_beta", lang="hi"))
    assert out == tone  # Lekha last-resort, not silence


def test_testing_mode_never_calls_elevenlabs_or_edge(monkeypatch):
    """Owner token rule: DONNA_PRODUCTION_MODE=false (default) must
    burn ZERO ElevenLabs tokens — local chain only, even when a key
    is configured and tts_engine=cloud."""
    import asyncio
    from backend.perception import voice as v

    tone = _tone_wav()

    async def forbidden(*a, **k):
        raise AssertionError("cloud TTS must not be called in testing mode")

    monkeypatch.setattr(v.settings, "tts_engine", "cloud", raising=False)
    monkeypatch.setattr(v.settings, "donna_production_mode", False, raising=False)
    monkeypatch.setattr(v, "elevenlabs_configured", lambda: True)
    monkeypatch.setattr(v, "generate_elevenlabs_speech", forbidden)
    monkeypatch.setattr(v, "generate_edge_speech", forbidden)
    monkeypatch.setattr(v, "_macos_say_fallback", lambda text, lang="hi": tone)
    monkeypatch.setattr(v.platform, "system", lambda: "Darwin")
    v._phrase_cache.clear()
    out = asyncio.run(v.generate_speech("कोड ठीक है", voice="hf_beta", lang="hi"))
    assert out == tone  # local Lekha chain served it


def test_tts_route_returns_502_instead_of_silent_audio(monkeypatch):
    from fastapi.testclient import TestClient

    import backend.api.routes.perception as perc
    from backend.perception import voice as v

    async def silent_speech(text, voice=None, speed=None, lang=None, **kw):
        return v._silence_wav(0.5)

    monkeypatch.setattr(perc, "generate_speech", silent_speech)
    from backend.main import app
    with TestClient(app, raise_server_exceptions=False) as client:
        r = client.post("/api/v1/perception/tts/sync",
                        data={"text": "tumhara code galat hai", "persona": "donna",
                              "language": "hinglish"})
        assert r.status_code == 502, r.text
        assert "no audio" in r.json()["detail"].lower()
