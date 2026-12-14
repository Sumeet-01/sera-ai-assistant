"""
S.E.R.A. OS — Ollama Client
Local-first LLM inference through Ollama HTTP API.
Handles model selection, health checks, and streaming.
"""

from __future__ import annotations

import json
from typing import Any, AsyncIterator, Optional

import httpx
from loguru import logger

from backend.core.config import settings


class OllamaClient:
    """Async client for Ollama local inference."""

    def __init__(self, base_url: str | None = None):
        self.base_url = (base_url or settings.ollama_base_url).rstrip("/")
        self._client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=httpx.Timeout(connect=5.0, read=120.0, write=10.0, pool=5.0),
            )
        return self._client

    async def close(self):
        if self._client and not self._client.is_closed:
            await self._client.aclose()

    # ── Health Check ────────────────────────────────────────────────────────

    async def is_healthy(self) -> bool:
        """Check if Ollama is running and responsive."""
        try:
            client = await self._get_client()
            r = await client.get("/api/tags")
            return r.status_code == 200
        except Exception:
            return False

    async def list_models(self) -> list[str]:
        """List locally available models."""
        try:
            client = await self._get_client()
            r = await client.get("/api/tags")
            if r.status_code == 200:
                data = r.json()
                return [m["name"] for m in data.get("models", [])]
        except Exception as e:
            logger.debug("Cannot list Ollama models: {}", e)
        return []

    async def ensure_model(self, model_name: str) -> bool:
        """Check if a model is available locally."""
        models = await self.list_models()
        return any(model_name in m for m in models)

    # ── Chat Completion ──────────────────────────────────────────────────────

    async def chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        system: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        stream: bool = False,
        tools: list[dict] | None = None,
    ) -> dict[str, Any]:
        """Non-streaming chat completion."""
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": False,
            "keep_alive": "30m",  # avoid cold-reload latency between turns
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
            },
        }
        if system:
            payload["messages"] = [{"role": "system", "content": system}] + messages
        if tools:
            payload["tools"] = tools

        try:
            client = await self._get_client()
            r = await client.post("/api/chat", json=payload)
            r.raise_for_status()
            return r.json()
        except httpx.ReadTimeout:
            logger.warning("Ollama read timeout on model {}", model)
            return {"message": {"content": "⚠️ Model timed out. Try a smaller model or shorter query."}}
        except Exception as e:
            logger.error("Ollama chat error: {}", e)
            return {"message": {"content": f"⚠️ Local inference error: {e}"}}

    async def chat_stream(
        self,
        model: str,
        messages: list[dict[str, str]],
        system: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        tools: list[dict] | None = None,
    ) -> AsyncIterator[str]:
        """Streaming chat completion — yields token strings."""
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": True,
            "keep_alive": "30m",
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
            },
        }
        if system:
            payload["messages"] = [{"role": "system", "content": system}] + messages
        if tools:
            payload["tools"] = tools

        try:
            client = await self._get_client()
            async with client.stream("POST", "/api/chat", json=payload) as response:
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        data = json.loads(line)
                        token = data.get("message", {}).get("content", "")
                        if token:
                            yield token
                    except json.JSONDecodeError:
                        continue
        except Exception as e:
            logger.error("Ollama stream error: {}", e)
            yield f"\n\n⚠️ Stream error: {e}"

    # ── Simple Generate ──────────────────────────────────────────────────────

    async def generate(
        self,
        model: str,
        prompt: str,
        system: str | None = None,
        temperature: float = 0.3,
        max_tokens: int = 256,
        images: list[str] | None = None,
        format: str | None = None,
    ) -> str:
        """Simple text generation (no chat format). For classification, vision, structured output."""
        payload: dict[str, Any] = {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "keep_alive": "30m",
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
            },
        }
        if system:
            payload["system"] = system
        if images:
            payload["images"] = images
        if format:
            payload["format"] = format

        try:
            client = await self._get_client()
            r = await client.post("/api/generate", json=payload)
            r.raise_for_status()
            return r.json().get("response", "")
        except Exception as e:
            logger.error("Ollama generate error: {}", e)
            return ""

    # ── Embeddings ───────────────────────────────────────────────────────────

    async def embed(self, model: str, text: str) -> list[float]:
        """Get embeddings from a local model (e.g., nomic-embed-text)."""
        try:
            client = await self._get_client()
            r = await client.post("/api/embeddings", json={
                "model": model,
                "prompt": text,
                "keep_alive": "30m",
            })
            r.raise_for_status()
            return r.json().get("embedding", [])
        except Exception as e:
            logger.error("Ollama embed error: {}", e)
            return []


# Singleton — Gemini when GEMINI_API_KEY is set (primary brain),
# local Ollama otherwise. Both expose the same interface, so every
# caller (agent, intent, tools, vision, skills, embeddings) just works.
_ollama_client: OllamaClient | object | None = None


def get_ollama():
    global _ollama_client
    if _ollama_client is None:
        if settings.gemini_api_key:
            from backend.core.gemini_client import GeminiClient
            _ollama_client = GeminiClient()
            logger.info("Primary brain: Google Gemini ({})", settings.gemini_model)
        else:
            _ollama_client = OllamaClient()
            logger.info("Primary brain: local Ollama ({})", settings.ollama_base_url)
    return _ollama_client
