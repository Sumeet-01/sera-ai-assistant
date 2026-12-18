"""
S.E.R.A. OS — Semantic Memory
Qdrant vector store operations for semantic fact storage and retrieval.
"""

from __future__ import annotations

from typing import Optional

from loguru import logger

from backend.core.config import settings


_qdrant_client = None


def get_qdrant_client():
    """Get or create Qdrant client."""
    global _qdrant_client
    if _qdrant_client is not None:
        return _qdrant_client

    try:
        from qdrant_client import QdrantClient

        if settings.qdrant_api_key:
            _qdrant_client = QdrantClient(
                url=settings.qdrant_url,
                api_key=settings.qdrant_api_key,
                timeout=10,
            )
        else:
            _qdrant_client = QdrantClient(
                url=settings.qdrant_url,
                timeout=10,
            )
        logger.success("Qdrant client connected to {}", settings.qdrant_url)
        return _qdrant_client
    except Exception as e:
        logger.warning("Qdrant unavailable: {}", e)
        return None


async def init_collections(user_id: str = None) -> None:
    """Initialize Qdrant collections for semantic and episodic memory."""
    client = get_qdrant_client()
    if client is None:
        logger.warning("Skipping Qdrant collection init — client not available")
        return

    try:
        from qdrant_client.models import VectorParams, Distance

        collections_to_create = ["sera_semantic", "sera_episodic"]
        existing = {c.name for c in client.get_collections().collections}

        for collection_name in collections_to_create:
            if collection_name not in existing:
                client.create_collection(
                    collection_name=collection_name,
                    vectors_config=VectorParams(
                        size=settings.embedding_dimensions,
                        distance=Distance.COSINE,
                    ),
                )
                logger.info("Created Qdrant collection: {}", collection_name)
            else:
                logger.debug("Qdrant collection exists: {}", collection_name)

    except Exception as e:
        logger.error("Failed to init Qdrant collections: {}", e)


async def search_semantic_memory(
    user_id: str,
    query: str,
    top_k: int = 5,
    category: Optional[str] = None,
) -> list[dict]:
    """Search semantic memory using vector similarity."""
    client = get_qdrant_client()
    if client is None:
        return []

    try:
        from backend.memory.embeddings import embed_text

        query_vector = await embed_text(query)
        if query_vector is None:
            return []

        from qdrant_client.models import Filter, FieldCondition, MatchValue

        # Build filter
        must_conditions = [
            FieldCondition(key="user_id", match=MatchValue(value=user_id))
        ]
        if category:
            must_conditions.append(
                FieldCondition(key="category", match=MatchValue(value=category))
            )

        search_filter = Filter(must=must_conditions) if must_conditions else None

        # Use query_points API (qdrant-client 1.x)
        results = client.query_points(
            collection_name="sera_semantic",
            query=query_vector,
            query_filter=search_filter,
            limit=top_k,
        )

        return [
            {
                "type": "semantic",
                "content": point.payload.get("content", ""),
                "category": point.payload.get("category", ""),
                "score": point.score,
                "id": str(point.id),
            }
            for point in results.points
        ]

    except Exception as e:
        logger.error("Semantic search failed: {}", e)
        return []


async def upsert_semantic_fact(
    user_id: str,
    fact_id: str,
    content: str,
    category: str,
    embedding: list[float],
) -> bool:
    """Upsert a fact into semantic memory."""
    client = get_qdrant_client()
    if client is None:
        return False

    try:
        from qdrant_client.models import PointStruct

        client.upsert(
            collection_name="sera_semantic",
            points=[
                PointStruct(
                    id=fact_id,
                    vector=embedding,
                    payload={
                        "user_id": user_id,
                        "content": content,
                        "category": category,
                    },
                )
            ],
            wait=True,
        )
        return True

    except Exception as e:
        logger.error("Semantic upsert failed: {}", e)
        return False


async def delete_semantic_fact(fact_id: str) -> bool:
    """Delete a fact from semantic memory."""
    client = get_qdrant_client()
    if client is None:
        return False

    try:
        from qdrant_client.models import PointIdsList
        client.delete(
            collection_name="sera_semantic",
            points_selector=PointIdsList(points=[fact_id]),
            wait=True,
        )
        return True
    except Exception as e:
        logger.error("Semantic delete failed: {}", e)
        return False
