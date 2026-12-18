"""
S.E.R.A. OS — Memory Consolidation Daemon
Background async task that extracts semantic facts from conversation history.
Runs every 30 minutes via APScheduler.
"""

from __future__ import annotations

import json

from loguru import logger

from backend.core.config import settings
from backend.core.database import get_database


async def consolidate_memories(user_id: str) -> int:
    """
    Extract semantic facts from recent messages and store in Qdrant.
    
    1. Fetch last 100 messages from Supabase
    2. Extract facts using Claude Haiku
    3. Deduplicate against existing facts in Qdrant
    4. Upsert new facts
    
    Returns: number of new facts extracted
    """
    # Check if Ollama is available
    from backend.core.ollama_client import get_ollama
    ollama = get_ollama()
    if not await ollama.is_healthy():
        logger.debug("Memory consolidation skipped — Ollama not running")
        return 0

    db = get_database()
    new_facts = 0

    try:
        # Step 1: Fetch recent messages
        result = (
            db.table("messages")
            .select("role,content,created_at")
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .limit(100)
            .execute()
        )

        if not result.data or len(result.data) < 5:
            return 0

        messages_text = "\n".join(
            f"[{m['role']}]: {m['content'][:200]}" for m in reversed(result.data)
        )

        # Step 2: Extract facts using local Ollama model
        prompt = f"""
Extract factual claims, user preferences, project context, and learned skills from these messages.
Return ONLY a valid JSON array of objects with keys: "content" (the fact), "category" (preference, fact, skill, project).
Skip pleasantries. Do not add any text outside the JSON.

Messages:
{messages_text}
"""
        response_text = await ollama.generate(
            prompt=prompt,
            model=settings.model_memory,  # Defaults to phi3:mini
            format="json"
        )

        try:
            extracted_facts = json.loads(response_text)
            if not isinstance(extracted_facts, list):
                extracted_facts = extracted_facts.get("facts", [])
        except json.JSONDecodeError:
            extracted_facts = []

        if not isinstance(extracted_facts, list) or not extracted_facts:
            return 0

        # Step 3 & 4: Deduplicate and upsert
        from backend.memory.embeddings import embed_text
        from backend.memory.semantic import search_semantic_memory, upsert_semantic_fact
        import uuid

        for fact in extracted_facts:
            content = fact.get("content", "")
            category = fact.get("category", "fact")

            if not content or len(content) < 10:
                continue

            # Check for duplicates
            existing = await search_semantic_memory(
                user_id=user_id, query=content, top_k=1
            )
            if existing and existing[0].get("score", 0) > 0.92:
                continue  # Too similar to existing fact

            # Generate embedding and upsert
            embedding = await embed_text(content)
            if embedding:
                fact_id = str(uuid.uuid4())
                success = await upsert_semantic_fact(
                    user_id=user_id,
                    fact_id=fact_id,
                    content=content,
                    category=category,
                    embedding=embedding,
                )
                if success:
                    # Also save to PostgreSQL
                    db.table("memory_facts").insert({
                        "user_id": user_id,
                        "category": category,
                        "content": content,
                        "confidence": 0.8,
                        "embedding_id": fact_id,
                    }).execute()
                    new_facts += 1

        logger.info(
            "Memory consolidation complete for user {}: {} new facts extracted",
            user_id[:8], new_facts,
        )

    except json.JSONDecodeError:
        logger.warning("Failed to parse extracted facts as JSON")
    except Exception as e:
        logger.error("Memory consolidation error: {}", e)

    return new_facts
