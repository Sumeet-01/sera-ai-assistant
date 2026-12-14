"""
S.E.R.A. OS — Intent Router
Classifies user intent and routes to the appropriate model/pipeline.
Aligned with sera_agent.classify_intent categories.
"""

from __future__ import annotations

from loguru import logger

from backend.core.config import settings


INTENT_CATEGORIES = {
    "chat": "General conversation, greetings, questions",
    "task": "Complex multi-step tasks requiring planning",
    "memory_query": "Questions about past interactions or stored facts",
    "code": "Code generation, debugging, explanation",
    "perception": "Image/screen/audio analysis",
    "automation": "Recurring tasks, scheduling, workflow automation",
}


def get_model_for_intent(intent: str) -> str:
    """Select the appropriate local model based on intent."""
    model_map = {
        "chat": settings.model_reasoning,
        "task": settings.model_reasoning,
        "memory_query": settings.model_memory,
        "code": settings.model_coding,
        "perception": settings.model_reasoning,
        "automation": settings.model_reasoning,
    }
    return model_map.get(intent, settings.model_reasoning)


def get_cloud_model_for_intent(intent: str) -> str:
    """Select the appropriate cloud model based on intent (when cloud enabled)."""
    model_map = {
        "chat": settings.model_sonnet,
        "task": settings.model_opus,       # Deep planning
        "memory_query": settings.model_haiku,  # Fast retrieval
        "code": settings.model_sonnet,
        "perception": settings.model_sonnet,
        "automation": settings.model_sonnet,
    }
    return model_map.get(intent, settings.model_sonnet)
