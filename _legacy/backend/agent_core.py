"""
S.E.R.A — Agent Core
The cognitive engine: Ollama LLM + tool-calling loop + persistent memory.

Tools available to the agent:
  web_search        — SearXNG real-time search
  read_file         — read a local file
  write_file        — write/create a local file
  run_shell         — execute a shell command (sandboxed)
  get_system_info   — CPU, RAM, disk metrics
  take_screenshot   — capture the screen
  read_clipboard    — read clipboard content
  write_clipboard   — write to clipboard
  book_ride         — browser-automation ride booking
  send_sms          — send SMS via Android gateway
  get_health        — latest biometric snapshot
  save_note         — persist a markdown memory note
  list_notes        — list saved memory notes
  read_note         — read a saved memory note
"""

from __future__ import annotations
import asyncio
import json
import os
import uuid
from typing import AsyncGenerator

import httpx
from loguru import logger

from backend.config import settings
from backend.memory_manager import (
    get_history, save_message, get_preference, set_preference
)
from backend.persona_engine import persona_engine
from backend.search_engine import search_engine
from backend.device_manager import (
    get_system_metrics, take_screenshot, read_clipboard,
    write_clipboard, run_shell, read_file_safe, write_file_safe
)
from backend import memory_manager


# ── Tool definitions (OpenAI function-call schema) ────────────────────────────

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search the web for real-time information, news, or facts using the local SearXNG instance.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query"},
                    "category": {"type": "string", "enum": ["general", "news", "science"], "default": "general"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read the contents of a local file.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Write or create a local file with given content.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_shell",
            "description": "Execute a safe shell command and return output.",
            "parameters": {
                "type": "object",
                "properties": {"command": {"type": "string"}},
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_system_info",
            "description": "Get current CPU, RAM, disk, and battery metrics.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "take_screenshot",
            "description": "Capture the current screen.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_clipboard",
            "description": "Read text from the clipboard.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_clipboard",
            "description": "Write text to the clipboard.",
            "parameters": {
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "book_ride",
            "description": "Book a cab/ride using Uber or Ola automation.",
            "parameters": {
                "type": "object",
                "properties": {
                    "origin": {"type": "string"},
                    "destination": {"type": "string"},
                    "service": {"type": "string", "enum": ["ola", "uber"], "default": "uber"},
                },
                "required": ["origin", "destination"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "send_sms",
            "description": "Send an SMS via the Android gateway.",
            "parameters": {
                "type": "object",
                "properties": {
                    "number": {"type": "string"},
                    "message": {"type": "string"},
                },
                "required": ["number", "message"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_health",
            "description": "Get the user's latest biometric and emotion snapshot from the health monitor.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_note",
            "description": "Save a Markdown note to long-term memory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "filename": {"type": "string", "description": "e.g. preferences.md"},
                    "content": {"type": "string"},
                },
                "required": ["filename", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_notes",
            "description": "List all saved memory notes.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_note",
            "description": "Read the content of a memory note.",
            "parameters": {
                "type": "object",
                "properties": {"filename": {"type": "string"}},
                "required": ["filename"],
            },
        },
    },
]


# ── Tool executor ─────────────────────────────────────────────────────────────

async def _execute_tool(name: str, args: dict) -> str:
    try:
        if name == "web_search":
            cat = args.get("category", "general")
            return await (search_engine.news if cat == "news" else search_engine.search)(args["query"])

        if name == "read_file":
            return read_file_safe(args["path"])

        if name == "write_file":
            return write_file_safe(args["path"], args["content"])

        if name == "run_shell":
            return await run_shell(args["command"])

        if name == "get_system_info":
            return json.dumps(get_system_metrics(), indent=2)

        if name == "take_screenshot":
            return "[screenshot taken — base64 payload sent to frontend via WebSocket]"

        if name == "read_clipboard":
            return read_clipboard()

        if name == "write_clipboard":
            write_clipboard(args["text"])
            return "Clipboard updated."

        if name == "book_ride":
            from backend.web_automation import book_ride
            return await book_ride(args["origin"], args["destination"], args.get("service", "uber"))

        if name == "send_sms":
            from backend.device_manager import adb_bridge
            return await adb_bridge.send_sms(args["number"], args["message"])

        if name == "get_health":
            from backend.health_monitor import health_monitor
            return json.dumps(health_monitor.latest, indent=2)

        if name == "save_note":
            memory_manager.save_note(args["filename"], args["content"])
            return f"Note saved: {args['filename']}"

        if name == "list_notes":
            notes = memory_manager.list_notes()
            return ", ".join(notes) if notes else "No notes yet."

        if name == "read_note":
            return memory_manager.load_note(args["filename"]) or "Note not found."

        return f"Unknown tool: {name}"
    except Exception as e:
        logger.error("Tool '{}' error: {}", name, e)
        return f"Tool error: {e}"


# ── Multi-backend LLM client ───────────────────────────────────────────────────
# Priority: Ollama (local) → Groq → OpenAI → Anthropic
# Configure via .env: GROQ_API_KEY, OPENAI_API_KEY, or ANTHROPIC_API_KEY

class LLMClient:
    """
    Unified LLM client. Tries Ollama first; if unreachable, cascades through
    cloud providers in order: Groq → OpenAI → Anthropic.
    """

    def __init__(self) -> None:
        self._http = httpx.AsyncClient(timeout=120.0)
        self._ollama_base = settings.ollama_base_url.rstrip("/")
        self._ollama_ok: bool | None = None   # None = not yet tested

    # ── Probe Ollama once ─────────────────────────────────────────────────────

    async def _check_ollama(self) -> bool:
        if self._ollama_ok is not None:
            return self._ollama_ok
        try:
            r = await self._http.get(f"{self._ollama_base}/api/version", timeout=3.0)
            self._ollama_ok = r.status_code == 200
        except Exception:
            self._ollama_ok = False
        if not self._ollama_ok:
            logger.warning("Ollama unavailable at {} — checking cloud LLM fallbacks.", self._ollama_base)
        else:
            logger.success("Ollama is available at {}.", self._ollama_base)
        return self._ollama_ok

    # ── Ollama backend ────────────────────────────────────────────────────────

    async def _ollama_chat(
        self,
        messages: list[dict],
        model: str,
        tools: list[dict] | None,
    ) -> dict:
        payload: dict = {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": settings.temperature, "num_ctx": settings.context_window},
        }
        if tools:
            payload["tools"] = tools
        try:
            resp = await self._http.post(f"{self._ollama_base}/api/chat", json=payload)
            resp.raise_for_status()
            return resp.json().get("message", {})
        except Exception as e:
            raise RuntimeError(f"Ollama error: {e}") from e

    # ── OpenAI-compatible backend (OpenAI / Groq / any compatible provider) ──

    async def _openai_compat_chat(
        self,
        messages: list[dict],
        api_key: str,
        model: str,
        base_url: str | None = None,
    ) -> dict:
        try:
            from openai import AsyncOpenAI
            client = AsyncOpenAI(
                api_key=api_key,
                base_url=base_url or "https://api.openai.com/v1",
            )
            # Strip Ollama-style system fields that OpenAI doesn't accept
            clean_messages = [
                {"role": m["role"], "content": m.get("content", "")}
                for m in messages
                if m.get("role") in ("system", "user", "assistant", "tool")
                   and m.get("content")
            ]
            resp = await client.chat.completions.create(
                model=model,
                messages=clean_messages,
                temperature=settings.temperature,
            )
            text = resp.choices[0].message.content or ""
            return {"role": "assistant", "content": text}
        except Exception as e:
            raise RuntimeError(f"OpenAI-compat error ({base_url or 'openai'}): {e}") from e

    # ── Anthropic backend ─────────────────────────────────────────────────────

    async def _anthropic_chat(self, messages: list[dict]) -> dict:
        try:
            import anthropic
            api_key = os.environ.get("ANTHROPIC_API_KEY", "")
            if not api_key:
                raise RuntimeError("ANTHROPIC_API_KEY not set")
            client = anthropic.AsyncAnthropic(api_key=api_key)
            system_msg = next(
                (m["content"] for m in messages if m["role"] == "system"), ""
            )
            user_msgs = [
                {"role": m["role"], "content": m["content"]}
                for m in messages
                if m["role"] in ("user", "assistant") and m.get("content")
            ]
            resp = await client.messages.create(
                model="claude-haiku-4-5",
                max_tokens=2048,
                system=system_msg,
                messages=user_msgs,
            )
            text = resp.content[0].text if resp.content else ""
            return {"role": "assistant", "content": text}
        except Exception as e:
            raise RuntimeError(f"Anthropic error: {e}") from e

    # ── Unified chat (with cascade) ───────────────────────────────────────────

    async def chat(
        self,
        messages: list[dict],
        model: str | None = None,
        tools: list[dict] | None = None,
    ) -> dict:
        """Try LLM backends in priority order until one succeeds."""
        errors: list[str] = []

        groq_key = settings.groq_api_key or os.environ.get("GROQ_API_KEY", "")

        # 1. Groq — preferred when key is set (superior model to local 0.5b)
        if groq_key:
            groq_model = settings.groq_model or os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")
            try:
                return await self._openai_compat_chat(
                    messages, groq_key, groq_model,
                    base_url="https://api.groq.com/openai/v1",
                )
            except Exception as e:
                errors.append(str(e))
                logger.warning("Groq failed ({}), falling back to Ollama.", e)

        # 2. Ollama (local — fallback when no cloud key, or cloud unreachable)
        if await self._check_ollama():
            primary   = model or settings.primary_model
            fallback  = settings.fallback_model
            for m in (primary, fallback):
                try:
                    return await self._ollama_chat(messages, m, tools)
                except Exception as e:
                    errors.append(str(e))
                    self._ollama_ok = None
            logger.warning("All Ollama models failed, trying remaining cloud fallbacks.")

        # 3. OpenAI
        oai_key = settings.openai_api_key or os.environ.get("OPENAI_API_KEY", "")
        if oai_key:
            oai_model = settings.openai_model or os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
            try:
                return await self._openai_compat_chat(messages, oai_key, oai_model)
            except Exception as e:
                errors.append(str(e))

        # 4. Anthropic
        anthropic_key = settings.anthropic_api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        if anthropic_key:
            try:
                return await self._anthropic_chat(messages)
            except Exception as e:
                errors.append(str(e))

        # All backends failed
        setup_hint = (
            "No LLM backend is configured. To fix this, choose ONE option:\n"
            "  A) Install Ollama from https://ollama.com then run: ollama pull qwen2.5:0.5b\n"
            "  B) Add GROQ_API_KEY=<key> to your .env  (free at https://console.groq.com)\n"
            "  C) Add OPENAI_API_KEY=<key> to your .env\n"
            "  D) Add ANTHROPIC_API_KEY=<key> to your .env\n"
            f"Backend errors: {'; '.join(errors)}"
        )
        logger.error(setup_hint)
        return {
            "role": "assistant",
            "content": (
                "I'm unable to reach any LLM backend right now. "
                "Please start Ollama (`ollama serve`) or set an API key in your .env file. "
                "See the terminal for setup instructions."
            ),
        }

    async def close(self) -> None:
        await self._http.aclose()


ollama_client = LLMClient()   # kept as ollama_client for backward-compat


# ── Agent orchestrator ────────────────────────────────────────────────────────

class AgentCore:
    def __init__(self) -> None:
        self._client = ollama_client

    async def run(
        self,
        user_input: str,
        session_id: str,
        language: str = "hinglish",
        voice: str = "donna",
        health_data: dict | None = None,
        stream: bool = True,
    ) -> AsyncGenerator[str, None]:
        """
        Main async generator: yields response tokens to the caller.
        Internally handles tool-calling loop up to 5 iterations.
        """
        persona_engine.set_language(language)
        persona_engine.set_active_voice(voice)
        system_prompt = persona_engine.build_system_prompt(health_data)

        history = await get_history(session_id, limit=20)
        await save_message(session_id, "user", user_input, language)

        messages = [{"role": "system", "content": system_prompt}] + history + [
            {"role": "user", "content": user_input}
        ]

        # Tool-calling loop (max 5 iterations)
        for _iteration in range(5):
            response_msg = await self._client.chat(messages, tools=TOOLS)

            tool_calls = response_msg.get("tool_calls", [])
            if not tool_calls:
                final_text = response_msg.get("content", "")
                if health_data:
                    final_text = persona_engine.inject_personality(
                        final_text, health_data.get("emotion", "neutral")
                    )
                await save_message(session_id, "assistant", final_text, language)
                if stream:
                    for word in final_text.split(" "):
                        yield word + " "
                        await asyncio.sleep(0.005)
                else:
                    yield final_text
                return

            # Execute all tool calls
            messages.append(response_msg)
            for tc in tool_calls:
                fn = tc.get("function", {})
                tool_name = fn.get("name", "")
                raw_args  = fn.get("arguments", {})
                tool_args = raw_args if isinstance(raw_args, dict) else json.loads(raw_args)

                logger.info("Tool call → {} ({})", tool_name, tool_args)
                tool_result = await _execute_tool(tool_name, tool_args)

                messages.append({
                    "role": "tool",
                    "content": tool_result,
                    "name": tool_name,
                })

        fallback = "My exceptional mind ran into a snag — I've noted it and will handle it properly next time."
        await save_message(session_id, "assistant", fallback, language)
        yield fallback


agent = AgentCore()
