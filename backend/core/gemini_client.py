"""
S.E.R.A. OS — Google Gemini client (primary brain when GEMINI_API_KEY set)

Implements the same interface as backend.core.ollama_client.OllamaClient
(chat / chat_stream / generate / embed / is_healthy / list_models / close)
so every existing caller — agent loop, intent classification, tool
decisions, final answers, vision, skill compilation, embeddings —
runs on Gemini without code changes. Model names passed by callers
(Ollama names like "qwen2.5:7b") are ignored and mapped to the
configured Gemini model (settings.gemini_model, default
gemini-2.5-flash). Embeddings use gemini-embedding-001 truncated to
768 dimensions to stay compatible with the existing Qdrant
collections (see settings.embedding_dimensions).

Transport: Gemini REST API via httpx (no extra SDK dependency).
Auth: x-goog-api-key header (never in URLs/logs).
"""

from __future__ import annotations

import json
import time
from typing import Any, AsyncIterator

import httpx
from loguru import logger

from backend.core.config import settings

BASE_URL = "https://generativelanguage.googleapis.com"

_SAFETY_SETTINGS = [
    {"category": c, "threshold": "BLOCK_ONLY_HIGH"}
    for c in (
        "HARM_CATEGORY_HARASSMENT",
        "HARM_CATEGORY_HATE_SPEECH",
        "HARM_CATEGORY_SEXUALLY_EXPLICIT",
        "HARM_CATEGORY_DANGEROUS_CONTENT",
    )
]


# ── Pure conversion helpers (unit-tested) ────────────────────────────────────

def to_gemini_contents(messages: list[dict]) -> list[dict]:
    """Ollama/OpenAI-style messages -> Gemini contents[]."""
    contents = []
    for msg in messages or []:
        role = msg.get("role", "user")
        if role == "system":
            continue  # system prompt travels via systemInstruction
        text = msg.get("content") or ""
        if not isinstance(text, str):
            text = str(text)
        if not text.strip():
            continue
        gemini_role = "model" if role == "assistant" else "user"
        contents.append({"role": gemini_role, "parts": [{"text": text}]})
    return contents


def _upper_schema_types(node: Any) -> Any:
    """Gemini JSON-schema wants uppercase type names (OBJECT/STRING...)."""
    if isinstance(node, dict):
        out = {}
        for k, v in node.items():
            if k == "type" and isinstance(v, str):
                out[k] = v.upper()
            else:
                out[k] = _upper_schema_types(v)
        return out
    if isinstance(node, list):
        return [_upper_schema_types(x) for x in node]
    return node


def tools_to_gemini(tools: list[dict] | None) -> list[dict] | None:
    """Ollama list_tools() schemas -> Gemini functionDeclarations."""
    if not tools:
        return None
    decls = []
    for t in tools:
        fn = t.get("function", t) if isinstance(t, dict) else {}
        name = fn.get("name")
        if not name:
            continue
        decl = {"name": name, "description": fn.get("description", "")}
        params = fn.get("parameters")
        if params:
            decl["parameters"] = _upper_schema_types(params)
        decls.append(decl)
    return [{"functionDeclarations": decls}] if decls else None


def parse_gemini_response(payload: dict) -> dict:
    """Gemini generateContent payload -> Ollama-shaped chat response."""
    candidates = payload.get("candidates") or []
    text_parts: list[str] = []
    tool_calls: list[dict] = []
    if candidates:
        parts = (candidates[0].get("content") or {}).get("parts") or []
        for part in parts:
            if "text" in part:
                text_parts.append(part["text"])
            fc = part.get("functionCall")
            if fc and fc.get("name"):
                tool_calls.append({
                    "type": "function",
                    "function": {
                        "name": fc["name"],
                        "arguments": fc.get("args") or {},
                    },
                })
    message: dict[str, Any] = {"content": "".join(text_parts)}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return {"message": message}


# ── Client ───────────────────────────────────────────────────────────────────

class GeminiClient:
    """Drop-in replacement for OllamaClient backed by Google Gemini."""

    def __init__(self, api_key: str | None = None,
                 model: str | None = None,
                 embedding_model: str | None = None,
                 transport: httpx.AsyncBaseTransport | None = None):
        self.api_key = api_key or settings.gemini_api_key
        self.model = model or settings.gemini_model
        self.embedding_model = embedding_model or settings.gemini_embedding_model
        self._transport = transport
        self._client: httpx.AsyncClient | None = None
        self._healthy_until: float = 0.0
        self._healthy_cache: bool = False
        self._models_cache: list[str] | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=BASE_URL,
                headers={"x-goog-api-key": self.api_key, "Content-Type": "application/json"},
                timeout=httpx.Timeout(connect=10.0, read=120.0, write=10.0, pool=5.0),
                transport=self._transport,
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    # -- health / models ------------------------------------------------------

    async def is_healthy(self) -> bool:
        if time.time() < self._healthy_until:
            return self._healthy_cache
        try:
            client = await self._get_client()
            r = await client.get("/v1beta/models")
            self._healthy_cache = r.status_code == 200
        except Exception as e:
            logger.debug("Gemini health check failed: {}", e)
            self._healthy_cache = False
        self._healthy_until = time.time() + 30
        return self._healthy_cache

    async def list_models(self) -> list[str]:
        if self._models_cache is not None:
            return self._models_cache
        try:
            client = await self._get_client()
            r = await client.get("/v1beta/models")
            r.raise_for_status()
            names = []
            for m in r.json().get("models", []):
                methods = m.get("supportedGenerationMethods") or []
                name = (m.get("name") or "").replace("models/", "")
                if name and "generateContent" in methods and "embed" not in name:
                    names.append(name)
            # Ensure the configured chat model is always listed first.
            if self.model in names:
                names.remove(self.model)
                names.insert(0, self.model)
            self._models_cache = names
            return names
        except Exception as e:
            logger.debug("Gemini list_models failed: {}", e)
            return [self.model]

    async def ensure_model(self, model_name: str) -> bool:
        return self.model in await self.list_models()

    # -- request builder ------------------------------------------------------

    def _build_body(self, messages, system, temperature, max_tokens,
                    tools=None, images=None, response_json=False) -> dict:
        contents = to_gemini_contents(messages)
        if images:
            parts = []
            for img in images:
                parts.append({"inline_data": {"mime_type": "image/jpeg", "data": img}})
            # Vision callers pass the question as the last user message.
            if contents and contents[-1]["role"] == "user":
                contents[-1]["parts"] = parts + contents[-1]["parts"]
            else:
                contents.append({"role": "user", "parts": parts})
        body: dict[str, Any] = {
            "contents": contents,
            "safetySettings": _SAFETY_SETTINGS,
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens,
            },
        }
        if response_json:
            body["generationConfig"]["responseMimeType"] = "application/json"
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        gemini_tools = tools_to_gemini(tools)
        if gemini_tools:
            body["tools"] = gemini_tools
        return body

    # -- chat -----------------------------------------------------------------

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
        """Non-streaming chat completion (Ollama-shaped result)."""
        body = self._build_body(messages, system, temperature, max_tokens, tools=tools)
        try:
            client = await self._get_client()
            r = await client.post(f"/v1beta/models/{self.model}:generateContent", json=body)
            r.raise_for_status()
            return parse_gemini_response(r.json())
        except Exception as e:
            logger.error("Gemini chat error: {}", e)
            return {"message": {"content": f"⚠️ Gemini inference error: {e}"}}

    async def chat_stream(
        self,
        model: str,
        messages: list[dict[str, str]],
        system: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        tools: list[dict] | None = None,
    ) -> AsyncIterator[str]:
        """Streaming chat completion — yields text tokens."""
        body = self._build_body(messages, system, temperature, max_tokens, tools=tools)
        try:
            client = await self._get_client()
            async with client.stream(
                "POST", f"/v1beta/models/{self.model}:streamGenerateContent?alt=sse", json=body
            ) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line.strip() or not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        payload = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue
                    parsed = parse_gemini_response(payload)
                    token = parsed["message"].get("content", "")
                    if token:
                        yield token
        except Exception as e:
            logger.error("Gemini stream error: {}", e)
            yield f"\n\n⚠️ Stream error: {e}"

    # -- generate -------------------------------------------------------------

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
        """Simple text generation (intent classification, vision, skills...)."""
        messages = [{"role": "user", "content": prompt}]
        body = self._build_body(
            messages, system, temperature, max_tokens,
            images=images, response_json=(format == "json"),
        )
        try:
            client = await self._get_client()
            r = await client.post(f"/v1beta/models/{self.model}:generateContent", json=body)
            r.raise_for_status()
            parsed = parse_gemini_response(r.json())
            return parsed["message"].get("content", "")
        except Exception as e:
            logger.error("Gemini generate error: {}", e)
            return ""

    # -- embeddings -----------------------------------------------------------

    async def embed(self, model: str, text: str) -> list[float]:
        """Gemini embedding truncated to settings.embedding_dimensions (768)
        to stay compatible with the existing Qdrant collections."""
        dims = int(getattr(settings, "embedding_dimensions", 768) or 768)
        body = {
            "content": {"parts": [{"text": text}]},
            "taskType": "RETRIEVAL_QUERY",
            "outputDimensionality": dims,
        }
        try:
            client = await self._get_client()
            r = await client.post(
                f"/v1beta/models/{self.embedding_model}:embedContent", json=body
            )
            r.raise_for_status()
            return r.json().get("embedding", {}).get("values", [])
        except Exception as e:
            logger.error("Gemini embed error: {}", e)
            return []
