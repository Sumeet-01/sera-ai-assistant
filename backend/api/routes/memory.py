"""
Donna OS — Memory Routes
CRUD endpoints for semantic memory facts.

Persistence mirrors the agent path: facts live in local PostgreSQL
(``memory_facts``) with a best-effort Qdrant mirror for semantic
search. When Postgres is unavailable the in-memory fallback returns
empty results rather than pretending data was stored elsewhere.
"""

from __future__ import annotations

import json
import uuid

from fastapi import APIRouter, Depends, HTTPException
from loguru import logger
from pydantic import BaseModel

from backend.api.middleware import get_current_user
from backend.core.postgres import ensure_profile, get_db
from backend.utils.security import parse_uuid, sanitize_input

router = APIRouter(tags=["memory"])


class MemoryFactCreate(BaseModel):
    category: str  # 'preference', 'fact', 'skill', 'project'
    content: str
    source_message_id: str | None = None
    confidence: float = 1.0


class MemorySearch(BaseModel):
    query: str
    top_k: int = 10
    category: str | None = None


@router.get("/facts")
async def list_facts(
    category: str | None = None,
    limit: int = 50,
    user: dict = Depends(get_current_user),
):
    """List semantic memory facts for the current user."""
    db = await get_db()
    try:
        if category:
            rows = await db.fetch(
                "SELECT * FROM memory_facts WHERE user_id = $1 AND category = $2 "
                "ORDER BY created_at DESC LIMIT $3",
                parse_uuid(user["id"]), category, limit,
            )
        else:
            rows = await db.fetch(
                "SELECT * FROM memory_facts WHERE user_id = $1 "
                "ORDER BY created_at DESC LIMIT $2",
                parse_uuid(user["id"]), limit,
            )
        return {"facts": rows, "count": len(rows)}
    except Exception as e:
        logger.debug("list_facts failed: {}", e)
        return {"facts": [], "count": 0}


@router.post("/facts")
async def create_fact(
    fact: MemoryFactCreate,
    user: dict = Depends(get_current_user),
):
    """Create a new semantic memory fact (+ best-effort Qdrant mirror)."""
    content = sanitize_input(fact.content)
    if not content:
        raise HTTPException(status_code=400, detail="Empty content")

    db = await get_db()
    try:
        user_uuid = parse_uuid(user["id"])
        await ensure_profile(db, user_uuid, user.get("email", "dev@donna.local"))
        row_data = {
            "user_id": user_uuid,
            "category": fact.category,
            "content": content,
            "confidence": fact.confidence,
        }
        if fact.source_message_id:
            row_data["source_message_id"] = parse_uuid(fact.source_message_id)
        row = await db.insert("memory_facts", row_data)
        fact_row = row or {**row_data, "id": str(uuid.uuid4())}

        # Mirror into Qdrant under the same id for semantic search.
        try:
            from backend.memory.embeddings import embed_text
            from backend.memory.semantic import upsert_semantic_fact

            embedding = await embed_text(content)
            if embedding:
                await upsert_semantic_fact(
                    user_id=str(user_uuid),
                    fact_id=str(fact_row.get("id")),
                    content=content,
                    category=fact.category,
                    embedding=embedding,
                )
        except Exception as e:
            logger.debug("Qdrant mirror skipped: {}", e)

        return {"fact": fact_row}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to create fact: {e}")


@router.delete("/facts/{fact_id}")
async def delete_fact(
    fact_id: str,
    user: dict = Depends(get_current_user),
):
    """Delete a semantic memory fact by id."""
    db = await get_db()
    try:
        fact_uuid = parse_uuid(fact_id)
        result = await db.execute(
            "DELETE FROM memory_facts WHERE id = $1 AND user_id = $2",
            fact_uuid, parse_uuid(user["id"]),
        )
        # asyncpg returns e.g. "DELETE 1"; the mock fallback returns "OK".
        deleted = result != "DELETE 0"
        if deleted:
            try:
                from backend.memory.semantic import delete_semantic_fact
                await delete_semantic_fact(str(fact_uuid))
            except Exception as e:
                logger.debug("Qdrant delete skipped: {}", e)
        return {"deleted": deleted}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to delete fact: {e}")


@router.get("/export")
async def export_memories(user: dict = Depends(get_current_user)):
    """Portable JSON export of the authenticated user's memories (§49).

    Facts (all statuses, for audit) + feedback rows. Scoped to the
    authenticated user exactly like /facts — never cross-user.
    """
    from datetime import datetime, timezone
    db = await get_db()
    uid = parse_uuid(user["id"])
    facts, feedback = [], []
    try:
        facts = await db.fetch(
            "SELECT * FROM memory_facts WHERE user_id = $1 ORDER BY created_at ASC LIMIT 10000", uid)
    except Exception as e:
        logger.debug("export facts failed: {}", e)
    try:
        feedback = await db.fetch(
            "SELECT * FROM memory_feedback WHERE user_id = $1 ORDER BY created_at ASC LIMIT 10000", uid)
    except Exception:
        feedback = []  # pre-002 schema
    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "user_id": str(uid),
        "facts": [{k: (str(v) if k in ("id", "user_id", "source_message_id") else v)
                   for k, v in dict(r).items()} for r in facts],
        "feedback": [{k: (str(v) if k in ("id", "user_id") else v)
                      for k, v in dict(r).items()} for r in feedback],
        "counts": {"facts": len(facts), "feedback": len(feedback)},
    }


@router.post("/search")
async def search_memory(
    search: MemorySearch,
    user: dict = Depends(get_current_user),
):
    """Semantic search over memory facts (Qdrant → Postgres fallback)."""
    query = sanitize_input(search.query)
    if not query:
        raise HTTPException(status_code=400, detail="Empty query")

    try:
        from backend.memory.semantic import search_semantic_memory
        results = await search_semantic_memory(
            user_id=user["id"],
            query=query,
            top_k=search.top_k,
            category=search.category,
        )
        if results:
            return {"results": results}
    except Exception as e:
        logger.debug("Semantic search failed, falling back to text search: {}", e)

    # Fallback: case-insensitive substring match in Postgres.
    db = await get_db()
    try:
        if search.category:
            rows = await db.fetch(
                "SELECT * FROM memory_facts WHERE user_id = $1 AND category = $2 "
                "AND content ILIKE $3 ORDER BY created_at DESC LIMIT $4",
                parse_uuid(user["id"]), search.category, f"%{query}%", search.top_k,
            )
        else:
            rows = await db.fetch(
                "SELECT * FROM memory_facts WHERE user_id = $1 AND content ILIKE $2 "
                "ORDER BY created_at DESC LIMIT $3",
                parse_uuid(user["id"]), f"%{query}%", search.top_k,
            )
        return {"results": rows, "search_mode": "fallback"}
    except Exception as e:
        logger.debug("Fallback memory search failed: {}", e)
        return {"results": [], "search_mode": "error"}
