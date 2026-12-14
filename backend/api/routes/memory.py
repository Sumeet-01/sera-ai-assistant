"""
S.E.R.A. OS — Memory Routes
CRUD endpoints for semantic memory facts.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from backend.api.middleware import get_current_user
from backend.core.database import get_database
from backend.utils.security import sanitize_input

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
    """List semantic memory facts."""
    db = get_database()
    try:
        query = db.table("memory_facts").select("*").eq("user_id", user["id"])
        if category:
            query = query.eq("category", category)
        result = query.order("created_at", desc=True).limit(limit).execute()
        return {"facts": result.data, "count": len(result.data)}
    except Exception as e:
        return {"facts": [], "count": 0}


@router.post("/facts")
async def create_fact(
    fact: MemoryFactCreate,
    user: dict = Depends(get_current_user),
):
    """Create a new semantic memory fact."""
    content = sanitize_input(fact.content)
    if not content:
        raise HTTPException(status_code=400, detail="Empty content")

    db = get_database()
    try:
        row = {
            "user_id": user["id"],
            "category": fact.category,
            "content": content,
            "confidence": fact.confidence,
        }
        if fact.source_message_id:
            row["source_message_id"] = fact.source_message_id

        result = db.table("memory_facts").insert(row).execute()
        return {"fact": result.data[0] if result.data else row}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to create fact: {e}")


@router.delete("/facts/{fact_id}")
async def delete_fact(
    fact_id: str,
    user: dict = Depends(get_current_user),
):
    """Delete a semantic memory fact."""
    db = get_database()
    try:
        db.table("memory_facts").delete().eq("id", fact_id).eq("user_id", user["id"]).execute()
        return {"deleted": True}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to delete fact: {e}")


@router.post("/search")
async def search_memory(
    search: MemorySearch,
    user: dict = Depends(get_current_user),
):
    """Semantic search over memory facts using Qdrant."""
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
        return {"results": results}
    except Exception as e:
        # Fallback to simple text search
        db = get_database()
        try:
            result = (
                db.table("memory_facts")
                .select("*")
                .eq("user_id", user["id"])
                .limit(search.top_k)
                .execute()
            )
            return {"results": result.data, "search_mode": "fallback"}
        except Exception:
            return {"results": [], "search_mode": "error"}
