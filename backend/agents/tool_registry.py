"""
S.E.R.A. OS — Tool Registry
Centralized registry of agent tools with schemas, risk levels,
timeouts, and execution functions.

Each tool returns a consistent envelope:
    {"ok": bool, "data": any, "error": str | None,
     "elapsed_ms": int, "tool_name": str}
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from loguru import logger

from backend.core.safety import approval_bypass_var, safety_manager


@dataclass
class ToolResult:
    ok: bool
    data: Any = None
    error: str | None = None
    elapsed_ms: int = 0
    tool_name: str = ""
    needs_approval: bool = False
    approval_id: str | None = None
    approval: dict | None = None

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "data": self.data,
            "error": self.error,
            "elapsed_ms": self.elapsed_ms,
            "tool_name": self.tool_name,
            "needs_approval": self.needs_approval,
            "approval_id": self.approval_id,
            "approval": self.approval,
        }


@dataclass
class ToolDefinition:
    name: str
    description: str
    parameters: dict
    risk: str = "low"
    timeout_s: int = 30
    retryable: bool = True
    handler: Callable[..., Awaitable[Any]] | None = None


# ── Tool handlers (thin wrappers around existing modules) ─────────────────

async def _web_search(args: dict, user_id: str) -> Any:
    from backend.agents.tools.web_search import search
    return await search(args.get("query", ""))


async def _read_memory(args: dict, user_id: str) -> Any:
    from backend.memory.semantic import search_semantic_memory
    results = await search_semantic_memory(
        user_id=user_id, query=args.get("query", ""), top_k=5,
    )
    return results if results else "No relevant memories found."


async def _write_memory(args: dict, user_id: str) -> Any:
    from backend.core.postgres import get_db
    db = await get_db()
    await db.insert("memory_facts", {
        "user_id": user_id,
        "category": args.get("category", "fact"),
        "content": args.get("content", ""),
        "confidence": 1.0,
    })
    # Also upsert into Qdrant for semantic retrieval
    try:
        import uuid
        from backend.memory.embeddings import embed_text
        from backend.memory.semantic import upsert_semantic_fact
        embedding = await embed_text(args.get("content", ""))
        if embedding:
            await upsert_semantic_fact(
                user_id=user_id,
                fact_id=str(uuid.uuid4()),
                content=args.get("content", ""),
                category=args.get("category", "fact"),
                embedding=embedding,
            )
    except Exception as e:
        logger.debug("Qdrant mirror skipped: {}", e)
    return f"Memory saved: {args.get('content', '')[:100]}"


async def _delete_memory(args: dict, user_id: str) -> Any:
    """Find facts matching the query and delete them (Qdrant + Postgres)."""
    from backend.memory.semantic import (
        delete_semantic_fact,
        search_semantic_memory,
    )
    from backend.core.postgres import get_db

    query = args.get("query", "")
    if not query.strip():
        return "No query provided — nothing deleted."

    matches = await search_semantic_memory(user_id=user_id, query=query, top_k=5)
    # Only delete confident matches — never wipe unrelated facts.
    matches = [m for m in matches if m.get("score", 0) > 0.55]
    if not matches:
        # Fall back to Postgres substring match
        db = await get_db()
        rows = await db.fetch(
            "SELECT id, content FROM memory_facts WHERE user_id = $1 AND content ILIKE $2 LIMIT 5",
            user_id, f"%{query[:60]}%",
        )
        if not rows:
            return f"No memories found matching '{query}'. Nothing deleted."
        for row in rows:
            await db.execute("DELETE FROM memory_facts WHERE id = $1", row["id"])
        return f"Forgot {len(rows)} memor{'y' if len(rows) == 1 else 'ies'} matching '{query}'."

    deleted = 0
    db = await get_db()
    for m in matches:
        try:
            if await delete_semantic_fact(m["id"]):
                deleted += 1
        except Exception as e:
            logger.debug("Qdrant delete skipped: {}", e)
        try:
            await db.execute(
                "DELETE FROM memory_facts WHERE user_id = $1 AND content = $2",
                user_id, m.get("content", ""),
            )
        except Exception as e:
            logger.debug("Postgres delete skipped: {}", e)
    if deleted == 0 and matches:
        # Qdrant unavailable — still clear Postgres by content
        for m in matches:
            try:
                await db.execute(
                    "DELETE FROM memory_facts WHERE user_id = $1 AND content = $2",
                    user_id, m.get("content", ""),
                )
                deleted += 1
            except Exception:
                pass
    return f"Forgot {deleted} memor{'y' if deleted == 1 else 'ies'} matching '{query}'."


async def _terminal(args: dict, user_id: str) -> Any:
    from backend.automation.terminal import execute_command
    return await execute_command(args.get("command", ""))


async def _read_file(args: dict, user_id: str) -> Any:
    from backend.automation.files import read_file
    return await read_file(args.get("path", ""))


async def _list_dir(args: dict, user_id: str) -> Any:
    from backend.automation.files import list_directory
    return await list_directory(args.get("path", "."))


async def _create_file(args: dict, user_id: str) -> Any:
    from backend.automation.files import create_file
    return await create_file(args.get("path", ""), args.get("content", ""))


async def _browser_navigate(args: dict, user_id: str) -> Any:
    from backend.automation.browser import get_browser
    browser = await get_browser()
    return await browser.navigate(args.get("url", ""))


async def _browser_click(args: dict, user_id: str) -> Any:
    from backend.automation.browser import get_browser
    browser = await get_browser()
    return await browser.click(args.get("selector", ""))


async def _browser_type(args: dict, user_id: str) -> Any:
    from backend.automation.browser import get_browser
    browser = await get_browser()
    return await browser.type_text(args.get("selector", ""), args.get("text", ""))


async def _browser_read(args: dict, user_id: str) -> Any:
    from backend.automation.browser import get_browser
    browser = await get_browser()
    return await browser.get_text()


async def _analyze_screen(args: dict, user_id: str) -> Any:
    from backend.perception.vision import read_screen
    return await read_screen(args.get("question", "Describe what is on the screen."))


async def _screenshot(args: dict, user_id: str) -> Any:
    from backend.automation.desktop import get_desktop
    desktop = get_desktop()
    path = args.get("path", "/tmp/sera_screenshot.png")
    await desktop.screenshot(path)
    return f"Screenshot saved to {path}"


async def _system_control(args: dict, user_id: str) -> Any:
    from backend.automation.terminal import system_control
    return await system_control(args.get("action", ""), args.get("target", ""))


async def _learn_workflow(args: dict, user_id: str) -> Any:
    from backend.automation.macro import compiler
    from backend.perception.vision import read_screen
    vision_context = await read_screen()
    return await compiler.compile_skill(args.get("request", ""), vision_context)


async def _execute_skill(args: dict, user_id: str) -> Any:
    from backend.automation.macro import compiler
    return await compiler.execute_skill(args.get("skill_name", ""), user_id=user_id)


# ── Registry ──────────────────────────────────────────────────────────────

TOOLS: dict[str, ToolDefinition] = {
    "web_search": ToolDefinition(
        name="web_search",
        description="Search the web for current information. Input: {query}.",
        parameters={"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
        risk="low", timeout_s=30, handler=_web_search,
    ),
    "read_memory": ToolDefinition(
        name="read_memory",
        description="Search long-term semantic memory. Input: {query}.",
        parameters={"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
        risk="low", timeout_s=15, handler=_read_memory,
    ),
    "write_memory": ToolDefinition(
        name="write_memory",
        description="Save a fact. Input: {content, category}. Categories: fact, preference, project, person, workflow, goal.",
        parameters={"type": "object", "properties": {"content": {"type": "string"}, "category": {"type": "string"}}, "required": ["content"]},
        risk="medium", timeout_s=15, handler=_write_memory,
    ),
    "terminal_command": ToolDefinition(
        name="terminal_command",
        description="Run a shell command. Input: {command}. High-risk; requires approval in supervised mode.",
        parameters={"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]},
        risk="high", timeout_s=60, retryable=False, handler=_terminal,
    ),
    "delete_memory": ToolDefinition(
        name="delete_memory",
        description="Forget memories matching a query. Input: {query}. Use when the user says forget/remove/delete something remembered.",
        parameters={"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
        risk="medium", timeout_s=20, handler=_delete_memory,
    ),
    "read_file": ToolDefinition(
        name="read_file",
        description="Read a file. Input: {path}.",
        parameters={"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
        risk="low", timeout_s=15, handler=_read_file,
    ),
    "list_directory": ToolDefinition(
        name="list_directory",
        description="List a directory. Input: {path}.",
        parameters={"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
        risk="low", timeout_s=15, handler=_list_dir,
    ),
    "create_file": ToolDefinition(
        name="create_file",
        description="Create a file with content. Input: {path, content}.",
        parameters={"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"]},
        risk="medium", timeout_s=15, handler=_create_file,
    ),
    "browser_navigate": ToolDefinition(
        name="browser_navigate",
        description="Navigate the browser to a URL. Input: {url}.",
        parameters={"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]},
        risk="medium", timeout_s=30, handler=_browser_navigate,
    ),
    "browser_click": ToolDefinition(
        name="browser_click",
        description="Click a page element. Input: {selector}.",
        parameters={"type": "object", "properties": {"selector": {"type": "string"}}, "required": ["selector"]},
        risk="high", timeout_s=20, handler=_browser_click,
    ),
    "browser_type": ToolDefinition(
        name="browser_type",
        description="Type text into a page element. Input: {selector, text}.",
        parameters={"type": "object", "properties": {"selector": {"type": "string"}, "text": {"type": "string"}}, "required": ["selector", "text"]},
        risk="high", timeout_s=20, handler=_browser_type,
    ),
    "browser_read": ToolDefinition(
        name="browser_read",
        description="Read current page text. No input required.",
        parameters={"type": "object", "properties": {}},
        risk="low", timeout_s=20, handler=_browser_read,
    ),
    "analyze_screen": ToolDefinition(
        name="analyze_screen",
        description="Capture and describe the screen. Input: {question}.",
        parameters={"type": "object", "properties": {"question": {"type": "string"}}},
        risk="low", timeout_s=60, handler=_analyze_screen,
    ),
    "screenshot": ToolDefinition(
        name="screenshot",
        description="Save a screenshot. Input: {path (optional)}.",
        parameters={"type": "object", "properties": {"path": {"type": "string"}}},
        risk="low", timeout_s=15, handler=_screenshot,
    ),
    "system_control": ToolDefinition(
        name="system_control",
        description="System action: volume, sleep, open_app. Input: {action, target}.",
        parameters={"type": "object", "properties": {"action": {"type": "string"}, "target": {"type": "string"}}, "required": ["action"]},
        risk="medium", timeout_s=20, handler=_system_control,
    ),
    "learn_workflow": ToolDefinition(
        name="learn_workflow",
        description="Compile a natural-language automation into a reusable skill. Input: {request}.",
        parameters={"type": "object", "properties": {"request": {"type": "string"}}, "required": ["request"]},
        risk="medium", timeout_s=120, retryable=False, handler=_learn_workflow,
    ),
    "execute_skill": ToolDefinition(
        name="execute_skill",
        description="Execute a compiled skill. Input: {skill_name}. ALWAYS requires approval.",
        parameters={"type": "object", "properties": {"skill_name": {"type": "string"}}, "required": ["skill_name"]},
        risk="critical", timeout_s=90, retryable=False, handler=_execute_skill,
    ),
}


def list_tools() -> list[dict]:
    """Return Ollama-compatible tool schemas for the model."""
    return [
        {"type": "function", "function": {
            "name": t.name,
            "description": t.description,
            "parameters": t.parameters,
        }}
        for t in TOOLS.values()
    ]


async def run_tool(
    tool_name: str,
    tool_args: dict,
    user_id: str,
    *,
    approval_granted: bool = False,
    context: dict | None = None,
) -> ToolResult:
    """
    Execute a tool with safety gating, timeout, and structured envelope.
    Never raises — failures are captured in the envelope.

    ``approval_granted=True`` is only for re-executing a previously
    consumed approval (see SafetyManager.consume_approval): it skips
    the gate for this one call and sets the approval_bypass contextvar
    so internal gates (terminal/macro/system_control) don't re-prompt.
    ``context`` (user/session/persona/message) is stored on the
    approval record so execution can resume on approval.
    """
    start = time.time()
    tool = TOOLS.get(tool_name)

    if tool is None:
        return ToolResult(ok=False, error=f"Unknown tool: {tool_name}",
                          tool_name=tool_name, elapsed_ms=0)
    if tool.handler is None:
        return ToolResult(ok=False, error=f"Tool '{tool_name}' has no handler",
                          tool_name=tool_name, elapsed_ms=0)

    # Safety gate
    if not approval_granted and safety_manager.requires_approval(tool_name):
        approval = safety_manager.request_approval(
            action_type=tool_name,
            action_detail=tool_args,
            description=f"Execute {tool_name}: {str(tool_args)[:200]}",
            context=context,
        )
        elapsed = int((time.time() - start) * 1000)
        return ToolResult(ok=False, error="Approval required", tool_name=tool_name,
                          elapsed_ms=elapsed, needs_approval=True,
                          approval_id=approval["id"],
                          approval={
                              "id": approval["id"],
                              "action_type": approval["action_type"],
                              "risk_level": approval["risk_level"],
                              "description": approval["description"],
                              "args": tool_args,
                          })

    safety_manager.log_execution(
        user_id=user_id,
        action_type=tool_name,
        action_detail=tool_args,
    )

    _bypass_token = approval_bypass_var.set(approval_granted)
    try:
        data = await asyncio.wait_for(
            tool.handler(tool_args or {}, user_id),
            timeout=tool.timeout_s,
        )
    except asyncio.TimeoutError:
        elapsed = int((time.time() - start) * 1000)
        logger.warning("Tool '{}' timed out after {}s", tool_name, tool.timeout_s)
        return ToolResult(ok=False, error=f"Timed out after {tool.timeout_s}s",
                          tool_name=tool_name, elapsed_ms=elapsed)
    except Exception as e:
        elapsed = int((time.time() - start) * 1000)
        logger.error("Tool '{}' error: {}", tool_name, e)
        return ToolResult(ok=False, error=str(e), tool_name=tool_name, elapsed_ms=elapsed)
    finally:
        approval_bypass_var.reset(_bypass_token)

    elapsed = int((time.time() - start) * 1000)
    # Persist to execution_logs (best effort)
    try:
        import json as _json
        from backend.core.postgres import get_db
        db = await get_db()
        await db.execute(
            "INSERT INTO execution_logs (user_id, action_type, action_detail, risk_level, status) "
            "VALUES ($1, $2, $3::jsonb, $4, $5)",
            user_id, tool_name, _json.dumps(tool_args or {}), tool.risk, "executed",
        )
    except Exception as e:
        logger.debug("execution_logs write skipped: {}", e)
    return ToolResult(ok=True, data=data, tool_name=tool_name, elapsed_ms=elapsed)
