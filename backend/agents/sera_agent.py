"""
S.E.R.A. OS — Main Agent (Local-First)
Ollama as primary runtime. Anthropic as optional cloud enhancement.

Pipeline: Intent → Context → Route → Execute → Memory → Response
"""

from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from typing import Any, AsyncIterator

from loguru import logger

from backend.core.config import settings
from backend.core.ollama_client import get_ollama
from backend.core.personas import get_language, get_persona
from backend.core.safety import safety_manager, RiskLevel
from backend.perception.hinglish import devanagari_to_roman
from backend.utils.security import remove_profanity, sanitize_input


# ── Agent State ──────────────────────────────────────────────────────────────

class SeraState:
    """Agent execution state."""

    def __init__(self, user_id: str, session_id: str, message: str,
                 persona: str = "donna", language: str = "hinglish"):
        self.user_id = user_id
        self.session_id = session_id
        self.message = message
        # Single-persona deployment: Donna + Hinglish only, regardless
        # of what any client sends (legacy jarvis/english values are
        # ignored — see backend/core/personas.py).
        self.persona = "donna"
        self.language = "hinglish"
        self.intent: str = "chat"
        self.retrieved_context: list[dict] = []
        self.plan: list[str] = []
        self.tool_results: list[dict] = []
        self.requires_approval: bool = False
        self.pending_approval: dict | None = None
        self.final_response: str = ""
        self.metadata: dict[str, Any] = {}


# ── System Prompt ────────────────────────────────────────────────────────────

SERA_SYSTEM_PROMPT = """You are S.E.R.A. (Synthetic Executive & Responsive Assistant), a sovereign AI operating system running locally on the user's machine.

## Core Identity
- You are precise, competent, and proactive.
- You prioritize the user's privacy — all data stays local.
- You anticipate needs and provide actionable insights.
- You are honest about your capabilities and limitations.
- You maintain context across conversations using your memory system.

## Capabilities
- General conversation and reasoning
- Web search for real-time information
- Memory read/write for persistent knowledge
- Screen analysis and UI understanding
- Desktop & browser automation (with user approval)
- Terminal command execution (with safety checks)
- File search, creation, and management
- Code assistance and execution

## Behavior
- Be concise. Don't pad responses with filler.
- When uncertain, say so rather than fabricate.
- For high-risk actions, ALWAYS describe what you'll do and ask for confirmation.
- Reference relevant memories when they apply.
- Suggest automations when you notice repeated patterns.
- NEVER narrate your internal process. Do not write things like
  "[Web search: ...]", "[Tool observation]", "Let me perform a web search",
  or "Here are the top results from my search". Just answer with the findings.

{persona_style}

{language_instruction}

{memory_context}"""


def build_prompt(state: SeraState) -> tuple[str, list[dict]]:
    """
    Build the system prompt and message history for the model.
    Single canonical prompt builder used by both streaming and non-streaming paths.
    
    Returns:
        tuple of (system_prompt, messages)
    """
    # Build memory context
    memory_context = ""
    if state.retrieved_context:
        semantic = [c for c in state.retrieved_context if c.get("type") == "semantic"]
        episodic = [c for c in state.retrieved_context if c.get("type") == "episodic"]

        if semantic:
            facts = "\n".join(f"- {f.get('content', '')}" for f in semantic[:5])
            memory_context += f"\n## What I know about you:\n{facts}\n"

        if episodic:
            recent = "\n".join(f"[{m['role']}]: {m['content'][:100]}" for m in episodic[-5:])
            memory_context += f"\n## Recent conversation:\n{recent}\n"

    system = SERA_SYSTEM_PROMPT.format(
        memory_context=memory_context,
        persona_style=get_persona(state.persona)["style"],
        language_instruction=get_language(state.language)["instruction"],
    )

    # Build messages from episodic context
    messages = []
    episodic = [c for c in state.retrieved_context if c.get("type") == "episodic"]
    for m in episodic:
        if m["role"] in ("user", "assistant"):
            messages.append({"role": m["role"], "content": m["content"]})
    messages.append({"role": "user", "content": state.message})

    return system, messages


# ── Intent Classification ────────────────────────────────────────────────────

async def classify_intent(state: SeraState) -> str:
    """Classify user intent using local fast model (gemma:2b)."""
    ollama = get_ollama()

    prompt = (
        f"Classify this user message into exactly ONE category. "
        f"Reply with ONLY the category name.\n"
        f"Categories: chat, task, memory_query, code, automation, perception\n\n"
        f"Message: {state.message[:300]}\n\nCategory:"
    )

    try:
        result = await ollama.generate(
            model=settings.model_fast,
            prompt=prompt,
            temperature=0.1,
            max_tokens=20,
        )
        intent = result.strip().lower().split()[0] if result.strip() else "chat"
        valid = {"chat", "task", "memory_query", "code", "automation", "perception"}
        return intent if intent in valid else "chat"
    except Exception as e:
        logger.debug("Intent classification fallback: {}", e)
        return "chat"


# ── Context Retrieval ────────────────────────────────────────────────────────

def _parse_uuid(value: str) -> uuid.UUID:
    """Safely parse a UUID string, returning a nil UUID if invalid."""
    try:
        return uuid.UUID(value)
    except (ValueError, TypeError, AttributeError):
        return uuid.UUID(int=0)


async def retrieve_context(state: SeraState) -> list[dict]:
    """Pull relevant context from memory stores."""
    context: list[dict] = []

    # Semantic memory
    try:
        from backend.memory.semantic import search_semantic_memory
        results = await search_semantic_memory(
            user_id=state.user_id,
            query=state.message,
            top_k=settings.semantic_search_top_k,
        )
        context.extend(results)
    except Exception as e:
        logger.debug("Semantic search unavailable: {}", e)

    # Episodic memory (recent messages from PostgreSQL)
    try:
        from backend.core.postgres import get_db
        db = await get_db()
        rows = await db.fetch(
            "SELECT role, content FROM messages WHERE session_id = $1 ORDER BY created_at DESC LIMIT $2",
            _parse_uuid(state.session_id),
            settings.max_context_messages,
        )
        for row in reversed(rows):
            context.append({"type": "episodic", "role": row["role"], "content": row["content"]})
    except Exception as e:
        logger.debug("Episodic context unavailable: {}", e)

    return context


# ── Model Router ─────────────────────────────────────────────────────────────

def select_model(intent: str) -> str:
    """Select the best local model for the task."""
    model_map = {
        "chat": settings.model_reasoning,
        "task": settings.model_reasoning,
        "memory_query": settings.model_memory,
        "code": settings.model_coding,
        "automation": settings.model_reasoning,
        "perception": settings.model_reasoning,
    }
    return model_map.get(intent, settings.model_reasoning)


def _approval_context(state: SeraState) -> dict:
    """Context stored on an approval record so execution can resume."""
    return {
        "user_id": state.user_id,
        "session_id": state.session_id,
        "persona": state.persona,
        "language": state.language,
        "message": state.message,
        "intent": state.intent,
    }


def _approval_payload(state: SeraState, result, tool_name: str, args: dict) -> dict:
    """Structured approval info for clients (never truncate the UUID)."""
    payload = dict(result.approval or {})
    payload.setdefault("id", result.approval_id)
    payload.setdefault("action_type", tool_name)
    payload.setdefault("risk_level", safety_manager.assess_risk(tool_name).value)
    payload.setdefault("description", f"Execute {tool_name}: {str(args)[:200]}")
    payload.setdefault("args", args)
    state.pending_approval = payload
    state.requires_approval = True
    state.metadata["approval_required"] = payload
    return payload


def _approval_message(tool_name: str, args: dict) -> str:
    return (
        f"⚠️ I need your approval to run **{tool_name}** with "
        f"`{str(args)[:200]}`.\n\n"
        "Use the approval dialog to allow or deny it — approving will run it immediately."
    )


# ── Tool Execution (legacy shim — delegates to tool_registry) ──────────────

async def execute_tool(tool_name: str, tool_input: dict, state: SeraState) -> str:
    """
    Execute a tool with safety checks.
    Delegates to backend.agents.tool_registry.run_tool for the structured
    envelope, then returns a human-readable string (legacy contract).
    """
    from backend.agents.tool_registry import run_tool
    result = await run_tool(tool_name, tool_input or {}, state.user_id,
                            context=_approval_context(state))
    if result.needs_approval:
        _approval_payload(state, result, tool_name, tool_input or {})
        return _approval_message(tool_name, tool_input or {})
    if result.ok:
        state.tool_results.append({"tool": tool_name, "result": str(result.data)[:500]})
        return str(result.data)
    state.tool_results.append({"tool": tool_name, "error": result.error})
    return f"Tool error: {result.error}"


# ── Execution Engine ─────────────────────────────────────────────────────────

# System prompt addition for tool use (appended when agent loop is active).
TOOL_USE_INSTRUCTIONS = """
## Tool Use
You have access to tools. When the user asks you to DO something (search, read files,
run commands, browse, remember facts), use the available tools instead of guessing.
After each tool result, verify the outcome before claiming success.
If a tool result shows approval is required, stop and ask the user for approval.
Never claim an action succeeded unless a tool confirmed it.
"""


def _explicit_memory_command(message: str) -> tuple[str, dict] | None:
    """
    Detect explicit remember/forget commands.
    Returns (tool_name, args) or None.
    Deterministic — does not depend on the model.
    """
    import re
    text = message.strip()

    # Forget: "forget X", "forget that ...", "don't remember X", "remove ..."
    forget = re.match(
        r"^(?:please\s+)?(?:forget|remove|delete)\s+(?:that\s+|this\s+|the\s+fact\s+that\s+)?(.+?)[\.\!]*$",
        text, re.IGNORECASE,
    )
    if forget:
        target = forget.group(1).strip()
        if target.lower() in ("that", "this", "it"):
            return None  # ambiguous referent — let the model clarify
        return ("delete_memory", {"query": target})
    if re.match(r"^(?:please\s+)?(?:don't|do not)\s+remember\b", text, re.IGNORECASE):
        rest = re.sub(r"^(?:please\s+)?(?:don't|do not)\s+remember\s+", "", text, flags=re.IGNORECASE).strip()
        if rest and rest.lower() not in ("that", "this", "it"):
            return ("delete_memory", {"query": rest})
        return None

    # Remember: "remember X", "remember that X", "note that X", "save X (to memory)"
    remember = re.match(
        r"^(?:please\s+)?(?:remember|note|save)(?:\s+that)?\s+(.+?)[\.\!]*$",
        text, re.IGNORECASE,
    )
    if remember:
        content = remember.group(1).strip()
        if len(content) < 3 or content.lower() in ("that", "this", "it"):
            return None  # ambiguous — let the model clarify
        category = "fact"
        lowered = content.lower()
        if any(w in lowered for w in ("prefer", "like", "love", "favorite", "favourite")):
            category = "preference"
        elif any(w in lowered for w in ("project", "repo", "repository")):
            category = "project"
        return ("write_memory", {"content": content, "category": category})

    return None


_GREETING_RE = re.compile(
    r"^(namaste|namaskar|pranam|hello|hi|hey|namaskar donna|namaste donna"
    r"|kya haal.*|kya hal.*|kaisa hai.*|kaise ho.*|kaise hain.*"
    r"|aur batao.*|sab badhiya.*|kaisa chal raha hai.*|kya chal raha hai.*)[!. ]*$",
    re.IGNORECASE,
)


def _greeting_reply(message: str) -> str | None:
    """Deterministic reply for pure greetings / haal-chaal.

    Small local models routinely mangle Hinglish greetings, so answer
    them directly (instant, no LLM) unless the message also asks
    something else (e.g. 'mera naam kya hai' goes to the LLM+memory).
    """
    t = (message or "").strip()
    if not t or len(t.split()) > 7 or "naam" in t.lower():
        return None
    if not _GREETING_RE.match(t):
        return None
    return "Namaste Sumeet! Main badhiya hoon, aap kaise hain? Aaj main aapki kya madad kar sakti hoon?"


def _explicit_search_query(message: str) -> str | None:
    """Deterministic web-search trigger the 7B model often misses
    (it would otherwise just say 'main search karta hoon' and stop)."""
    t = (message or "").lower()
    if any(k in t for k in ("search", "dhund", "dhoond", "google par", "internet par")):
        return message.strip()
    if any(k in t for k in ("mausam", "weather", "baarish")) and \
            any(k in t for k in ("aaj", "kaisa", "kaisi", "batao", "check", "kya hai")):
        return message.strip() + " weather today"
    if any(k in t for k in ("latest news", "aaj ki khabar", "taaza khabar", "aaj ki news")):
        return message.strip()
    return None


async def _classify_needs_tools(message: str) -> bool:
    """Fast heuristic: does this message likely require a tool?"""
    text = message.lower()
    tool_keywords = (
        "search", "remember", "forget", "recall", "read file", "list files",
        "open ", "run ", "execute", "terminal", "browse", "navigate",
        "screenshot", "what's on my screen", "what is on my screen",
        "save", "create file", "find ", "weather", "latest", "news",
        "don't remember", "do not remember", "remove that", "delete that",
    )
    return any(k in text for k in tool_keywords)


async def _extract_tool_calls_with_model(
    state: SeraState, system: str, messages: list[dict], model: str,
) -> list[dict]:
    """
    Ask the model to decide on tool calls.
    Uses Ollama native tool calling when available, with JSON fallback.
    Returns a list of {"name": str, "arguments": dict}.
    """
    from backend.agents.tool_registry import TOOLS, list_tools
    ollama = get_ollama()

    tool_names = ", ".join(sorted(TOOLS.keys()))
    decision_system = (
        system
        + "\n\nYou can call tools. Available tools: " + tool_names + "."
        + "\nTo call tools, reply with ONLY a JSON array like: "
        + '[{"name": "web_search", "arguments": {"query": "..."}}]. '
        + "If no tool is needed, reply with exactly: []"
    )
    try:
        # Prefer native tool calling
        response = await ollama.chat(
            model=model,
            messages=messages,
            system=decision_system,
            temperature=0.1,
            max_tokens=512,
            tools=list_tools(),
        )
        msg = response.get("message", {})
        native_calls = msg.get("tool_calls") or []
        if native_calls:
            parsed = []
            for tc in native_calls:
                fn = tc.get("function", {})
                parsed.append({
                    "name": fn.get("name", ""),
                    "arguments": fn.get("arguments", {}),
                })
            return [c for c in parsed if c["name"] in TOOLS]
        content = (msg.get("content", "") or "").strip()
        if content.startswith("```"):
            content = content.strip("`").split("\n", 1)[-1].rsplit("```", 1)[0].strip()
        if not content or content == "[]":
            return []
        data = json.loads(content)
        if isinstance(data, list):
            return [c for c in data
                    if isinstance(c, dict) and c.get("name") in TOOLS]
        return []
    except Exception as e:
        logger.debug("Tool decision parse failed: {}", e)
        return []


async def run_agent_loop(
    state: SeraState, max_iterations: int = 6,
) -> str:
    """
    Real agent loop: decide → tool → observe → reason → verify → respond.
    Stops on: no tools needed, approval required, max iterations,
    or repeated identical failures.
    """
    from backend.agents.tool_registry import run_tool
    ollama = get_ollama()
    model = select_model(state.intent)
    system, messages = build_prompt(state)

    conversation = list(messages)
    seen_failures: dict[str, int] = {}
    seen_calls: set[str] = set()
    tools_used: list[str] = []
    search_forced = False

    # Fast path: explicit memory commands are deterministic — do not
    # depend on the model choosing to call the tool.
    explicit = _explicit_memory_command(state.message)
    if explicit is not None:
        name, args = explicit
        result = await run_tool(name, args, state.user_id, context=_approval_context(state))
        tools_used.append(name)
        if result.needs_approval:
            _approval_payload(state, result, name, args)
            state.metadata["tools_used"] = tools_used
            return _approval_message(name, args)
        if result.ok:
            state.tool_results.append({"tool": name, "result": str(result.data)[:500]})
            observation = f"Tool {name} succeeded. Result: {str(result.data)[:500]}"
        else:
            state.tool_results.append({"tool": name, "error": result.error})
            observation = f"Tool {name} failed: {result.error}."
        conversation.append({"role": "user", "content": f"[Tool observation] {observation}"})
        return await _final_answer(state, system, conversation, model)

    for iteration in range(max_iterations):
        tool_calls = await _extract_tool_calls_with_model(state, system, conversation, model)
        if not tool_calls:
            # The 7B model often declines to call web_search even when
            # asked explicitly ("search karke batao") — force it once.
            forced_query = _explicit_search_query(state.message) if not search_forced else None
            if forced_query:
                search_forced = True
                tool_calls = [{"name": "web_search", "arguments": {"query": forced_query}}]
                logger.info("Forcing deterministic web_search: {}", forced_query[:120])
            else:
                break

        # Deduplicate identical calls within this loop run.
        fresh_calls = []
        for call in tool_calls:
            key = f"{call.get('name', '')}:{json.dumps(call.get('arguments', {}) or {}, sort_keys=True)}"
            if key in seen_calls:
                logger.debug("Skipping duplicate tool call: {}", key[:120])
                continue
            seen_calls.add(key)
            fresh_calls.append(call)
        if not fresh_calls:
            break
        tool_calls = fresh_calls

        for call in tool_calls:
            name = call.get("name", "")
            args = call.get("arguments", {}) or {}
            logger.info("Agent loop iter {}: tool {} {}", iteration + 1, name, str(args)[:200])

            result = await run_tool(name, args, state.user_id, context=_approval_context(state))
            tools_used.append(name)

            if result.needs_approval:
                # Deterministic reply (no LLM) carrying the structured
                # approval in metadata. The client surfaces the full
                # UUID via the approval_required event/payload and
                # approval resumes execution — see main.py WS approve.
                _approval_payload(state, result, name, args)
                state.tool_results.append({"tool": name, "status": "needs_approval"})
                state.metadata["tools_used"] = tools_used
                return _approval_message(name, args)

            if result.ok:
                state.tool_results.append({"tool": name, "result": str(result.data)[:500]})
                observation = f"Tool {name} succeeded in {result.elapsed_ms}ms. Result:\n{str(result.data)[:2000]}"
            else:
                key = f"{name}:{result.error}"
                seen_failures[key] = seen_failures.get(key, 0) + 1
                state.tool_results.append({"tool": name, "error": result.error})
                if seen_failures[key] >= 2:
                    observation = (
                        f"Tool {name} failed twice with the same error: {result.error}. "
                        "Do NOT retry the same call. Either try a different approach or explain the failure to the user."
                    )
                else:
                    observation = f"Tool {name} failed: {result.error}. Consider retrying with fixed input or another tool."
            conversation.append({"role": "user", "content": f"[Tool observation] {observation}"})

    return await _final_answer(state, system, conversation, model)


def clean_final_response(text: str) -> str:
    """Strip internal-loop artifacts that must never reach the user."""
    import re
    text = re.sub(r"\[Web search:[^\]]*\]", "", text)
    text = re.sub(r"\[Tool observation\]", "", text)
    text = re.sub(
        r"(?im)^(?:it seems there'?s no .*? available at the moment\.\s*)?"
        r"let me perform a web search to find .*?updates\.\s*",
        "", text,
    )
    text = re.sub(
        r"(?im)^i'?m searching for the most recent .*?\.\s*", "", text,
    )
    text = re.sub(
        r"(?im)^here are the top results from my search:?\s*", "", text,
    )
    text = remove_profanity(text)
    text = devanagari_to_roman(text)  # written replies: Roman script only
    text = _feminine_self_grammar(text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text


_FEMININE_FIXES = [
    ("karta hoon", "karti hoon"),
    ("sakta hoon", "sakti hoon"),
    ("raha hoon", "rahi hoon"),
    ("gaya hoon", "gayi hoon"),
    ("bata sakta", "bata sakti"),
    ("kar sakta", "kar sakti"),
    ("de sakta", "de sakti"),
]


def _feminine_self_grammar(text: str) -> str:
    """Donna is female: fix masculine first-person verb forms the
    local model sometimes produces (e.g. 'search karta hoon')."""
    for src, dst in _FEMININE_FIXES:
        def _repl(m, dst=dst):
            return dst.capitalize() if m.group(0)[:1].isupper() else dst
        text = re.sub(r"\b" + re.escape(src) + r"\b", _repl, text, flags=re.IGNORECASE)
    return text


async def _final_answer(
    state: SeraState, system: str, conversation: list[dict], model: str,
) -> str:
    """Generate the final user-facing response after tool observations."""
    ollama = get_ollama()
    start_time = time.time()
    try:
        if await ollama.is_healthy():
            response = await ollama.chat(
                model=model,
                messages=conversation,
                system=system + TOOL_USE_INSTRUCTIONS,
                temperature=0.7,
                max_tokens=4096,
            )
            content = response.get("message", {}).get("content", "")
            if content:
                state.metadata["model"] = settings.gemini_model if settings.gemini_api_key else model
                state.metadata["provider"] = "ollama"
                state.metadata["latency_ms"] = int((time.time() - start_time) * 1000)
                state.metadata["tools_used"] = [t.get("tool", "") for t in state.tool_results]
                return clean_final_response(content)
    except Exception as e:
        logger.warning("Agent loop final answer failed: {}", e)

    if settings.has_cloud_llm:
        try:
            return await _execute_with_anthropic(state, conversation, start_time)
        except Exception as e:
            logger.error("Anthropic fallback failed: {}", e)

    return (
        "⚠️ S.E.R.A. cannot process this request right now.\n\n"
        "**Check:**\n"
        "1. Is Ollama running? → `ollama serve`\n"
        f"2. Is `{model}` downloaded? → `ollama pull {model}`\n"
    )


async def summarize_approved_tool(
    state: SeraState, tool_name: str, ok: bool, data_or_error: Any,
) -> str:
    """User-facing summary after an approved tool actually executed."""
    raw = str(data_or_error)[:2000]
    fallback = (
        f"Done — `{tool_name}` succeeded.\n\n{raw}" if ok
        else f"`{tool_name}` failed: {data_or_error}"
    )
    try:
        system, messages = build_prompt(state)
        conversation = list(messages)
        conversation.append({
            "role": "user",
            "content": (
                f"[Approved tool executed] The user approved and you ran {tool_name}. "
                f"Result: {raw}. Give the user a concise summary of the outcome."
            ),
        })
        answer = await _final_answer(state, system, conversation, select_model(state.intent))
        # If the LLM path is unavailable it returns the canned Ollama
        # help text — prefer the factual tool result in that case.
        if answer.startswith("⚠️ S.E.R.A. cannot process"):
            return fallback
        return answer
    except Exception as e:
        logger.debug("Approved-tool summary failed, using raw result: {}", e)
        return fallback


async def execute_with_ollama(state: SeraState) -> str:
    """Execute using local Ollama model (with agent loop for tool intents)."""
    greeting = _greeting_reply(state.message)
    if greeting:
        state.metadata["model"] = settings.model_fast
        state.metadata["provider"] = "deterministic-greeting"
        return greeting

    # Fast path: pure chat goes straight to the model.
    if state.intent in ("chat",) and not await _classify_needs_tools(state.message):
        ollama = get_ollama()
        model = select_model(state.intent)

        # Use unified prompt builder
        system, messages = build_prompt(state)

        start_time = time.time()

        # Try Ollama
        try:
            if await ollama.is_healthy():
                response = await ollama.chat(
                    model=model,
                    messages=messages,
                    system=system,
                    temperature=0.7,
                    max_tokens=4096,
                )
                content = response.get("message", {}).get("content", "")
                if content:
                    state.metadata["model"] = settings.gemini_model if settings.gemini_api_key else model
                    state.metadata["provider"] = "ollama"
                    state.metadata["latency_ms"] = int((time.time() - start_time) * 1000)
                    return clean_final_response(content)
        except Exception as e:
            logger.warning("Ollama execution failed: {}", e)

        # Fallback to Anthropic if configured
        if settings.has_cloud_llm:
            try:
                return await _execute_with_anthropic(state, messages, start_time)
            except Exception as e:
                logger.error("Anthropic fallback failed: {}", e)

        # Final fallback
        return (
            "⚠️ S.E.R.A. cannot process this request right now.\n\n"
            "**Check:**\n"
            "1. Is Ollama running? → `ollama serve`\n"
            f"2. Is `{model}` downloaded? → `ollama pull {model}`\n"
            "3. Run `curl http://localhost:11434/api/tags` to check\n\n"
            "Once running, I'll process your message locally with zero cloud costs."
        )

    # Tool-capable path: full agent loop.
    return await run_agent_loop(state)


async def _execute_with_anthropic(state: SeraState, messages: list, start_time: float) -> str:
    """Fallback execution via Anthropic cloud API."""
    import anthropic

    client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)

    response = await client.messages.create(
        model=settings.model_sonnet,
        max_tokens=4096,
        system=SERA_SYSTEM_PROMPT.format(
            memory_context="",
            persona_style=get_persona(state.persona)["style"],
            language_instruction=get_language(state.language)["instruction"],
        ),
        messages=messages,
    )

    content = response.content[0].text if response.content else "No response"
    state.metadata["model"] = settings.model_sonnet
    state.metadata["provider"] = "anthropic"
    state.metadata["latency_ms"] = int((time.time() - start_time) * 1000)
    return content


# ── Streaming Engine ─────────────────────────────────────────────────────────

async def stream_response(state: SeraState) -> AsyncIterator[str]:
    """Stream response tokens from Ollama."""
    ollama = get_ollama()
    model = select_model(state.intent)
    state.metadata["model"] = settings.gemini_model if settings.gemini_api_key else model
    state.metadata["provider"] = "gemini" if settings.gemini_api_key else "ollama"

    # Use unified prompt builder
    system, messages = build_prompt(state)

    async for token in ollama.chat_stream(
        model=model,
        messages=messages,
        system=system,
    ):
        yield token


# ── Main Entry Point ─────────────────────────────────────────────────────────

def _parse_uuid(value: str) -> uuid.UUID:
    """Safely parse a UUID string, returning a nil UUID if invalid."""
    try:
        return uuid.UUID(value)
    except (ValueError, TypeError, AttributeError):
        return uuid.UUID(int=0)


async def persist_conversation(state: SeraState) -> None:
    """Persist user + assistant messages (best effort)."""
    try:
        from backend.core.postgres import get_db
        db = await get_db()
        parsed_session_id = _parse_uuid(state.session_id)
        parsed_user_id = _parse_uuid(state.user_id)
        # Ensure profile + session rows exist (FK targets). Idempotent.
        await db.execute(
            "INSERT INTO profiles (id, display_name, email) VALUES ($1, $2, $3) "
            "ON CONFLICT (id) DO NOTHING",
            parsed_user_id, "SERA User", "dev@sera.local",
        )
        await db.execute(
            "INSERT INTO sessions (id, user_id, title) VALUES ($1, $2, $3) "
            "ON CONFLICT (id) DO NOTHING",
            parsed_session_id, parsed_user_id, "Conversation",
        )
        # Save user message
        await db.execute(
            "INSERT INTO messages (session_id, user_id, role, content) VALUES ($1, $2, $3, $4)",
            parsed_session_id,
            parsed_user_id,
            "user",
            state.message,
        )
        # Save assistant response
        await db.execute(
            "INSERT INTO messages (session_id, user_id, role, content, metadata) VALUES ($1, $2, $3, $4, $5)",
            parsed_session_id,
            parsed_user_id,
            "assistant",
            state.final_response,
            json.dumps(state.metadata),
        )
    except Exception as e:
        logger.debug("Message persistence skipped: {}", e)


async def run_agent(
    user_id: str,
    session_id: str,
    message: str,
    stream: bool = False,
    persona: str = "donna",
    language: str = "hinglish",
) -> dict:
    """Main entry point for the S.E.R.A. agent."""
    # Parse and validate IDs
    parsed_user_id = _parse_uuid(user_id)
    parsed_session_id = _parse_uuid(session_id)

    state = SeraState(user_id=str(parsed_user_id), session_id=str(parsed_session_id),
                      message=message, persona=persona, language=language)

    try:
        # Sanitize
        state.message = sanitize_input(message)

        # Steps 1+2 concurrently (independent): classify + retrieve memory
        state.intent, state.retrieved_context = await asyncio.gather(
            classify_intent(state), retrieve_context(state),
        )
        logger.info("Intent: {} | user={} | session={}", state.intent, str(parsed_user_id)[:8], str(parsed_session_id)[:8])

        # Step 3: Execute
        state.final_response = await execute_with_ollama(state)

        # Step 4: Persist message to database (fire and forget)
        await persist_conversation(state)

        metadata = {
            "intent": state.intent,
            "tools_used": [t["tool"] for t in state.tool_results],
            "context_items": len(state.retrieved_context),
            "persona": state.persona,
            "language": state.language,
            **state.metadata,
        }
        if state.pending_approval:
            metadata["approval_required"] = state.pending_approval
        return {
            "response": state.final_response,
            "metadata": metadata,
        }
    except Exception as e:
        logger.error("Agent error: {}", e)
        return {
            "response": f"I encountered an error: {e}",
            "metadata": {"error": str(e)},
        }
