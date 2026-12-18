"""
Donna OS — Health Check Route
Reports status of all local services + optional cloud.
"""

from __future__ import annotations

from fastapi import APIRouter

from backend.core.config import settings

router = APIRouter()


@router.get("/health")
async def health_check():
    """Full system health check."""
    status = {
        "status": "ok",
        "version": settings.app_version,
        "mode": "local-first",
        "execution_mode": settings.execution_mode,
        "production_mode": bool(getattr(settings, "donna_production_mode", False)),
        "services": {},
    }

    # Ollama
    try:
        from backend.core.ollama_client import get_ollama
        ollama = get_ollama()
        healthy = await ollama.is_healthy()
        if healthy:
            models = await ollama.list_models()
            status["services"]["ollama"] = {
                "status": "connected",
                "url": settings.ollama_base_url,
                "models": models[:10],
                "primary_model": settings.model_reasoning,
            }
        else:
            status["services"]["ollama"] = {
                "status": "disconnected",
                "url": settings.ollama_base_url,
                "fix": "Run: ollama serve",
            }
    except Exception as e:
        status["services"]["ollama"] = {"status": "error", "error": str(e)}

    # PostgreSQL
    try:
        from backend.core.postgres import get_db
        db = await get_db()
        if hasattr(db, '_pool') and db._pool:
            count = await db.fetchval("SELECT count(*) FROM profiles")
            status["services"]["postgres"] = {"status": "connected", "profiles": count}
        else:
            status["services"]["postgres"] = {"status": "fallback", "mode": "in-memory"}
    except Exception as e:
        status["services"]["postgres"] = {"status": "fallback", "mode": "in-memory", "note": str(e)[:100]}

    # Redis
    try:
        from backend.core.redis_client import get_redis
        redis = await get_redis()
        if hasattr(redis, 'ping'):
            await redis.ping()
            status["services"]["redis"] = {"status": "connected"}
        else:
            status["services"]["redis"] = {"status": "fallback", "mode": "in-memory"}
    except Exception:
        status["services"]["redis"] = {"status": "fallback", "mode": "in-memory"}

    # Qdrant
    try:
        from backend.memory.semantic import get_qdrant_client
        client = get_qdrant_client()
        collections = client.get_collections()
        status["services"]["qdrant"] = {
            "status": "connected",
            "collections": len(collections.collections),
        }
    except Exception as e:
        status["services"]["qdrant"] = {"status": "disconnected", "error": str(e)[:100]}

    # Optional: Anthropic
    if settings.has_cloud_llm:
        status["services"]["anthropic"] = {"status": "configured", "note": "Cloud enhancement active"}
    else:
        status["services"]["anthropic"] = {"status": "not_configured", "note": "Optional — using local Ollama"}

    # Primary brain: Gemini when a key is configured (Ollama then is fallback)
    if settings.gemini_api_key:
        status["services"]["gemini"] = {
            "status": "configured",
            "model": settings.gemini_model,
            "note": "Primary brain active (chat/intent/tools/vision/embeddings)",
        }
    else:
        status["services"]["gemini"] = {"status": "not_configured", "note": "Set GEMINI_API_KEY to use Gemini as the brain"}

    # Models config
    status["models"] = {
        "reasoning": settings.model_reasoning,
        "coding": settings.model_coding,
        "fast": settings.model_fast,
        "memory": settings.model_memory,
        "embedding": settings.model_embedding,
    }

    # Privacy-aware latency aggregates (counts/percentiles only)
    try:
        from backend.core.perf import get_perf
        status["perf"] = get_perf().snapshot()
    except Exception:
        status["perf"] = {}

    # Thermal status — critical for fanless M5 MacBook Air
    try:
        from backend.core.thermal import get_thermal_monitor
        thermal = get_thermal_monitor()
        reading = await thermal.get_reading()
        status["thermal"] = reading.as_dict()
    except Exception as e:
        status["thermal"] = {"state": "unknown", "error": str(e)[:100]}

    return status


@router.get("/health/perf")
async def perf_snapshot():
    """Latency aggregates (p50/p95/p99) — counts only, no content (§57)."""
    from backend.core.perf import get_perf
    return {"perf": get_perf().snapshot()}
