"""
S.E.R.A — Synthetic Executive & Responsive Assistant
Configuration Module
Centralised settings via Pydantic-Settings (reads from .env)
"""

from __future__ import annotations
from typing import Literal
from pydantic_settings import BaseSettings
from pydantic import Field
import os


class Settings(BaseSettings):
    # ── Application ──────────────────────────────────────────────────────────
    app_name: str = "S.E.R.A"
    app_version: str = "2.0.0"
    debug: bool = False

    # ── Server ───────────────────────────────────────────────────────────────
    host: str = "0.0.0.0"
    port: int = 8000
    frontend_url: str = "http://localhost:3000"

    # ── Ollama / Local LLM ───────────────────────────────────────────────────
    ollama_base_url: str = "http://localhost:11434"
    primary_model: str = "qwen2.5:0.5b"            # installed local model
    fallback_model: str = "qwen2.5:0.5b"           # same; cloud keys override
    coding_model: str = "qwen2.5-coder:7b"
    context_window: int = 8192
    temperature: float = 0.7

    # ── Speech-to-Text  (faster-whisper) ─────────────────────────────────────
    whisper_model: str = "large-v3-turbo"          # or "base" on low-VRAM
    whisper_device: str = "cuda"                   # "cpu" if no GPU
    whisper_compute_type: str = "float16"          # "int8" for CPU
    whisper_language: str | None = None            # None = auto-detect

    # ── Text-to-Speech  (Kokoro) ─────────────────────────────────────────────
    tts_sample_rate: int = 24000
    tts_speed: float = 1.0

    # ── Voice Profiles ───────────────────────────────────────────────────────
    # Kokoro speaker IDs
    voice_jarvis: str = "bm_george"    # British Male  — JARVIS
    voice_edith: str = "af_sky"        # American Female youth — EDITH
    voice_donna: str = "af_bella"      # Warm American Female — Donna
    default_voice: Literal["jarvis", "edith", "donna"] = "donna"

    # ── Language Mode ────────────────────────────────────────────────────────
    default_language: Literal["english", "hindi", "hinglish"] = "hinglish"

    # ── Health Monitor ───────────────────────────────────────────────────────
    camera_index: int = 0
    health_sample_interval: float = 1.0     # seconds
    rppg_window: int = 150                  # frames for heart-rate estimation
    face_confidence: float = 0.7

    # ── Search — SearXNG ─────────────────────────────────────────────────────
    searxng_url: str = "http://localhost:8080"
    search_results_limit: int = 5

    # ── Redis ────────────────────────────────────────────────────────────────
    redis_url: str = "redis://localhost:6379"

    # ── Android Gateway ──────────────────────────────────────────────────────
    android_device_ip: str = Field(default="192.168.1.100", description="IP of Android gateway phone")
    android_sms_port: int = 8765
    android_webhook_token: str = "sera_secret_token"   # set a strong token in .env

    # ── Cloud LLM API Keys ───────────────────────────────────────────────────
    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    anthropic_api_key: str = ""

    # ── FFmpeg ───────────────────────────────────────────────────────────────
    ffmpeg_path: str = r"D:\Startup\S.E.R.A\ffmpeg-7.0.1-full_build-shared\ffmpeg-7.0.1-full_build-shared\bin"

    # ── Paths ────────────────────────────────────────────────────────────────
    memory_dir: str = "./memory"
    db_path: str = "./data/sera.db"
    log_path: str = "./data/sera.log"

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


settings = Settings()

# Inject FFmpeg into PATH so audio libraries can find it automatically
_ffmpeg = settings.ffmpeg_path
if _ffmpeg and os.path.isdir(_ffmpeg) and _ffmpeg not in os.environ.get("PATH", ""):
    os.environ["PATH"] = _ffmpeg + os.pathsep + os.environ.get("PATH", "")
