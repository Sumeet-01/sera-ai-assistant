"""
Donna OS — Planner Node
Decomposes complex tasks into executable steps.
Primary: local Ollama reasoning model. Cloud (Opus) optional.
"""

from __future__ import annotations

import json

from loguru import logger

from backend.core.config import settings


async def create_plan(task_description: str, context: list[dict]) -> dict:
    """
    Create an execution plan for a complex task.

    Returns:
        {
            "plan": [{"step": 1, "action": "...", "tool": "...", "criteria": "..."}],
            "requires_approval": bool,
            "risk_level": "low" | "medium" | "high"
        }
    """
    context_text = "\n".join(
        f"- {c.get('content', '')[:200]}" for c in context[:5]
    )

    system = (
        "You are DONNA's strategic planner. Given a user request and retrieved context, "
        "decompose it into a numbered list of concrete, executable sub-tasks. "
        "Plan only with capabilities/tools that actually exist, respect "
        "approval and permission boundaries, and never invent a capability "
        "or claim an action already happened. "
        "Each sub-task must specify: (1) what tool/capability to use, (2) the exact input, "
        "(3) success criteria.\n"
        "Output ONLY valid JSON: "
        '{"plan": [...], "requires_approval": bool, "risk_level": "low|medium|high"}'
    )
    user_msg = f"Task: {task_description}\n\nContext:\n{context_text}"

    # Primary: local Ollama
    try:
        from backend.core.ollama_client import get_ollama
        ollama = get_ollama()
        if await ollama.is_healthy():
            response = await ollama.chat(
                model=settings.model_reasoning,
                messages=[{"role": "user", "content": user_msg}],
                system=system,
                temperature=0.3,
                max_tokens=2048,
            )
            plan_text = response.get("message", {}).get("content", "").strip()
            # Strip markdown fences if present
            if plan_text.startswith("```"):
                plan_text = plan_text.strip("`").split("\n", 1)[-1].rsplit("```", 1)[0]
            parsed = json.loads(plan_text)
            if isinstance(parsed, dict) and "plan" in parsed:
                return parsed
    except Exception as e:
        logger.warning("Local planning failed: {}", e)

    # Optional: cloud Opus
    if settings.anthropic_api_key:
        try:
            import anthropic
            client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)

            response = await client.messages.create(
                model=settings.model_opus,
                max_tokens=2048,
                system=system,
                messages=[{"role": "user", "content": user_msg}],
            )

            plan_text = response.content[0].text.strip()
            return json.loads(plan_text)

        except Exception as e:
            logger.error("Cloud planning failed: {}", e)

    return {
        "plan": [{"step": 1, "action": task_description, "tool": "direct", "criteria": "complete"}],
        "requires_approval": False,
        "risk_level": "low",
    }
