"""
Donna OS — Configuration
Local-first sovereign architecture. All AI runs on-device via Ollama.
Cloud APIs (Anthropic, Supabase) are OPTIONAL enhancements only.
"""

from __future__ import annotations

import os
from typing import Optional

from pydantic import Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    # ── Application ──────────────────────────────────────────────────────────
    app_name: str = "Donna OS"
    app_version: str = "3.2.0"
    debug: bool = False
    log_level: str = "info"

    # ── Server ───────────────────────────────────────────────────────────────
    host: str = "127.0.0.1"
    port: int = 8000
    frontend_url: str = "http://localhost:3000"
    allowed_origins: str = "http://localhost:3000,http://localhost:3001,http://localhost:3002,http://localhost:3003,http://localhost:3004,http://localhost:3005,http://localhost:5173"

    # ── Ollama (LOCAL-FIRST — PRIMARY RUNTIME) ───────────────────────────────
    ollama_base_url: str = "http://localhost:11434"
    model_reasoning: str = "qwen2.5:7b"        # Primary reasoning
    model_coding: str = "deepseek-coder:6.7b"   # Code generation
    model_fast: str = "gemma:2b"                 # Fast lightweight tasks
    model_memory: str = "phi3:mini"              # Summarization / memory
    model_embedding: str = "nomic-embed-text"    # Local embeddings

    # ── Anthropic (OPTIONAL CLOUD ENHANCEMENT) ───────────────────────────────
    anthropic_api_key: str = ""
    model_sonnet: str = "claude-sonnet-4-20250514"
    model_haiku: str = "claude-3-5-haiku-latest"
    model_opus: str = "claude-opus-4-20250514"

    # ── Google Gemini (PRIMARY BRAIN when key set; Ollama is fallback) ──────
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    gemini_embedding_model: str = "gemini-embedding-001"

    # ── ElevenLabs (PRIMARY VOICE — Donna's speech, cloud) ───────────────────
    # Key is written to .env by `elevenlabs onboard init` (also in macOS
    # Keychain). Server-side only — never exposed to the browser.
    elevenlabs_api_key: str = ""
    # Owner's chosen production voice (set 2026-12-18). Only used when
    # donna_production_mode is on (see below) — testing must not burn tokens.
    elevenlabs_voice_id: str = "EaBs7G1VibMrNAuz2Na7"
    # Measured (scripts/eval_pronunciation.py round-trip): multilingual_v2
    # handles Hinglish code-switching far better than v4_turbo for Hindi
    # (18/22 English words preserved vs 13/22). Env can override.
    elevenlabs_model_id: str = "eleven_multilingual_v2"

    # ── OpenAI (OPTIONAL — audio transcription fallback only) ─────────────────
    openai_api_key: str = ""

    # ── PostgreSQL (LOCAL — PRIMARY STORAGE) ─────────────────────────────────
    postgres_url: str = "postgresql://donna:donna_local_dev@localhost:5432/donna"

    # ── Supabase (OPTIONAL CLOUD OVERRIDE) ───────────────────────────────────
    supabase_url: str = ""
    supabase_anon_key: str = ""
    supabase_service_role_key: str = ""

    # ── Qdrant (LOCAL — VECTOR MEMORY) ───────────────────────────────────────
    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: str = ""

    # ── Redis (LOCAL — WORKING MEMORY) ───────────────────────────────────────
    redis_url: str = "redis://localhost:6379"

    # ── Search ───────────────────────────────────────────────────────────────
    tavily_api_key: str = ""

    # ── Google Drive Sync (OPTIONAL) ─────────────────────────────────────────
    gdrive_sync_enabled: bool = False
    gdrive_sync_path: str = "DONNA_Sync"
    gdrive_sync_interval_minutes: int = 30

    # ── Voice Stack ──────────────────────────────────────────────────────────
    whisper_model: str = "small"  # tiny mangles Hindi/Hinglish; small is the minimum good tier
    # STT engine: "cloud" (DEFAULT) = Google Gemini audio transcription —
    # no local model runs on this machine. "hex" = Hex app's local models
    # via `hex transcribe` CLI + faster-whisper fallback (explicit opt-in
    # only); "whisper" = faster-whisper only.
    stt_engine: str = "cloud"
    # TTS engine: "cloud" (DEFAULT) = Edge Neural online voices only, never
    # loads a local model. "auto"/"edge" = Edge with local fallback
    # (macOS Lekha -> Kokoro); "local" = fully offline local voices.
    tts_engine: str = "cloud"
    whisper_device: str = "cpu"
    tts_voice: str = "af_bella"
    tts_speed: float = 1.0
    vad_threshold: float = 0.5

    # ── Safety ───────────────────────────────────────────────────────────────
    execution_mode: str = "supervised"  # supervised | autopilot | lockdown
    require_approval_high_risk: bool = True

    # ── Optional API token ───────────────────────────────────────────────────
    # Empty (default) = local dev mode: no authentication, intended for
    # loopback-only use on the owner's machine. Set DONNA_API_TOKEN to
    # require `Authorization: Bearer <token>` on REST calls and
    # `?token=<token>` on the WebSocket — recommended before binding
    # the backend beyond 127.0.0.1.
    donna_api_token: str = ""

    # ── Embedding ────────────────────────────────────────────────────────────
    embedding_dimensions: int = 768  # nomic-embed-text / all-mpnet-base-v2 dimension
    embedding_model_hf: str = "sentence-transformers/all-mpnet-base-v2"  # 768-dim HF fallback (~420MB)

    # ── Memory ───────────────────────────────────────────────────────────────
    consolidation_interval_minutes: int = 30
    max_context_messages: int = 20
    semantic_search_top_k: int = 5
    # Semantic retrieval is raced against this budget on the conversational
    # path: slower embeddings degrade to keyword/episodic context instead
    # of delaying first token (spec §23/§46).
    memory_retrieval_timeout_ms: int = 1500
    # Privacy controls (spec §49): extraction/learning honour these
    # server-side env switches; defaults preserve existing behaviour
    # (memory on, behavioural learning on explicit signals only).
    donna_memory_enabled: bool = True
    donna_behavioral_learning_enabled: bool = True
    donna_proactive_enabled: bool = True
    # Production voice switch (owner instruction 2026-12-18):
    # False (default/testing) = ElevenLabs is NEVER called (zero token
    # burn); speech uses the local chain (macOS Lekha → Kokoro → say).
    # True = production: ElevenLabs with elevenlabs_voice_id, then the
    # configured cloud/local fallbacks. Flip in .env + restart backend.
    donna_production_mode: bool = False

    # ── Rate Limiting ────────────────────────────────────────────────────────
    rate_limit_chat: str = "60/minute"
    rate_limit_perception: str = "30/minute"
    rate_limit_automation: str = "20/minute"
    rate_limit_default: str = "200/minute"
    # Biometric verify/enroll oracles get a tighter bucket (match probing).
    rate_limit_biometric: str = "30/minute"

    # ── Sentry (optional) ────────────────────────────────────────────────────
    sentry_dsn: str = ""

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "case_sensitive": False,
        "extra": "ignore",
    }

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    @property
    def has_cloud_llm(self) -> bool:
        """Check if a cloud LLM is configured."""
        return bool(self.anthropic_api_key)

    @property
    def has_local_db(self) -> bool:
        """Check if local PostgreSQL is configured."""
        return bool(self.postgres_url)

    @property
    def has_cloud_db(self) -> bool:
        """Check if Supabase is configured."""
        return bool(self.supabase_url and self.supabase_anon_key)

    def check_services(self) -> dict[str, dict]:
        """Check all service statuses."""
        return {
            "ollama": {"required": True, "configured": True, "url": self.ollama_base_url},
            "postgres": {"required": True, "configured": bool(self.postgres_url), "url": self.postgres_url.split("@")[-1] if "@" in self.postgres_url else "local"},
            "qdrant": {"required": True, "configured": bool(self.qdrant_url), "url": self.qdrant_url},
            "redis": {"required": False, "configured": bool(self.redis_url)},
            "anthropic": {"required": False, "configured": bool(self.anthropic_api_key), "note": "Optional cloud enhancement"},
            "supabase": {"required": False, "configured": self.has_cloud_db, "note": "Optional cloud override"},
            "tavily": {"required": False, "configured": bool(self.tavily_api_key), "fallback": "DuckDuckGo"},
            "gdrive": {"required": False, "configured": self.gdrive_sync_enabled},
            "api_token": {"required": False, "configured": bool(self.donna_api_token),
                          "note": "unset = local dev mode (no auth, loopback only)"},
            "gemini": {"required": False, "configured": bool(self.gemini_api_key),
                       "note": "primary brain when set; Ollama is the fallback"},
        }

    def print_service_status(self) -> None:
        """Print clear service configuration status."""
        services = self.check_services()
        print("\n" + "═" * 60)
        print("  Donna OS — Local-First Service Status")
        print("═" * 60)

        for name, info in services.items():
            is_configured = info["configured"]
            is_required = info["required"]

            if is_configured:
                status = "✅"
            elif is_required:
                status = "❌ REQUIRED"
            else:
                status = "⚡ OPTIONAL"

            line = f"  {status}  {name.upper()}"
            if "note" in info and not is_configured:
                line += f"  ({info['note']})"
            if "fallback" in info and not is_configured:
                line += f"  → Using {info['fallback']}"
            if "url" in info and is_configured and is_required:
                line += f"  [{info['url']}]"
            print(line)

        print(f"\n  🧠 Models: {self.model_reasoning} | {self.model_fast} | {self.model_coding}")
        print(f"  🔒 Safety: {self.execution_mode}")
        print("═" * 60 + "\n")


settings = Settings()
