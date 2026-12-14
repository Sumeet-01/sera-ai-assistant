"""
S.E.R.A. OS — Executor Node
Step verification for the agent loop.
Primary: local Ollama fast model. Cloud (Haiku) optional.
Used by sera_agent for the verification step.
"""

from __future__ import annotations

import json

from loguru import logger

from backend.core.config import settings


async def verify_step_result(step: dict, result: str) -> dict:
    """
    Verify if a plan step was executed successfully.

    Returns: {"success": bool, "reason": str, "should_retry": bool}
    """
    system = (
        "Given the plan step and the tool result, determine: did this step succeed? "
        'Output ONLY valid JSON: {"success": bool, "reason": str, "should_retry": bool}'
    )
    user_msg = f"Plan step: {step}\n\nResult: {result[:1000]}"

    # Primary: local fast model
    try:
        from backend.core.ollama_client import get_ollama
        ollama = get_ollama()
        if await ollama.is_healthy():
            response = await ollama.chat(
                model=settings.model_fast,
                messages=[{"role": "user", "content": user_msg}],
                system=system,
                temperature=0.1,
                max_tokens=200,
            )
            text = response.get("message", {}).get("content", "").strip()
            if text.startswith("```"):
                text = text.strip("`").split("\n", 1)[-1].rsplit("```", 1)[0]
            parsed = json.loads(text)
            if isinstance(parsed, dict) and "success" in parsed:
                return {
                    "success": bool(parsed.get("success")),
                    "reason": str(parsed.get("reason", "")),
                    "should_retry": bool(parsed.get("should_retry", False)),
                }
    except Exception as e:
        logger.warning("Local verification failed: {}", e)

    # Optional: cloud Haiku
    if settings.anthropic_api_key:
        try:
            import anthropic
            client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)

            response = await client.messages.create(
                model=settings.model_haiku,
                max_tokens=200,
                system=system,
                messages=[{"role": "user", "content": user_msg}],
            )

            return json.loads(response.content[0].text.strip())

        except Exception as e:
            logger.warning("Cloud verification failed: {}", e)

    return {"success": True, "reason": "Verification unavailable", "should_retry": False}
