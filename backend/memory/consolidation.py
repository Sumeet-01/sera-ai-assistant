"""
DONNA OS — Memory consolidation (spec §24), Postgres edition.

Replaces the previous Supabase-based daemon (dead in local-first mode:
get_database() returned None without Supabase keys, so consolidation
never ran). Responsibilities, all on local Postgres `memory_facts`:

  * merge exact/near duplicates (keep highest-confidence, mark rest
    superseded — reversible status, not deletion)
  * expire long-overdue prospective items (>7 days past due)
  * expire old temporary episodic entries (>90 days) — only rows whose
    metadata sets retention='temporary'; confirmed facts never expire
    by age alone.

Runs periodically from the app lifespan (settings.
consolidation_interval_minutes) and on demand. Deleted/superseded
rows are also removed from Qdrant best-effort so they cannot resurface
through semantic search.
"""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta, timezone

from loguru import logger

from backend.core.config import settings
from backend.utils.security import parse_uuid


def _normalize(content: str) -> str:
    text = re.sub(r"[^a-z0-9 ]+", " ", (content or "").lower())
    return re.sub(r"\s+", " ", text).strip()


def duplicate_ids_to_supersede(rows: list[dict]) -> list[str]:
    """Pure dedup: group by normalized content (per category handled by
    caller query), keep highest confidence then earliest created."""
    groups: dict[str, list[dict]] = {}
    for r in rows or []:
        key = r.get("normalized_value") or _normalize(str(r.get("content", "")))
        if key:
            groups.setdefault(key, []).append(r)
    doomed: list[str] = []
    for group in groups.values():
        if len(group) < 2:
            continue
        ordered = sorted(group, key=lambda r: (-float(r.get("confidence") or 0),
                                               str(r.get("created_at") or "")))
        doomed += [str(r["id"]) for r in ordered[1:] if r.get("id")]
    return doomed


async def _qdrant_delete(fact_ids: list[str]) -> None:
    if not fact_ids:
        return
    try:
        from backend.memory.semantic import delete_semantic_fact
        for fid in fact_ids:
            try:
                await delete_semantic_fact(fid)
            except Exception:
                pass
    except Exception:
        pass


async def consolidate_memories(user_id: str) -> int:
    """Run one consolidation pass for a user. Returns actions taken."""
    if not settings.donna_memory_enabled:
        return 0
    actions = 0
    try:
        from backend.core.postgres import get_db
        db = await get_db()
        uid = parse_uuid(user_id)
        now = datetime.now(timezone.utc)

        # 1) Duplicates within each category.
        rows = await db.fetch(
            "SELECT id, category, content, normalized_value, confidence, created_at "
            "FROM memory_facts WHERE user_id = $1 AND active_status = 'active' "
            "ORDER BY created_at ASC LIMIT 500", uid)
        by_cat: dict[str, list[dict]] = {}
        for r in rows or []:
            by_cat.setdefault(r.get("category", ""), []).append(r)
        doomed: list[str] = []
        for cat_rows in by_cat.values():
            doomed += duplicate_ids_to_supersede(cat_rows)
        for fid in doomed:
            await db.execute(
                "UPDATE memory_facts SET active_status='superseded' WHERE id=$1 AND user_id=$2",
                parse_uuid(fid), uid)
            actions += 1
        await _qdrant_delete(doomed)

        # 2) Long-overdue prospective items -> expired (kept, auditable).
        try:
            overdue = await db.fetch(
                "SELECT id FROM memory_facts WHERE user_id=$1 AND category='prospective' "
                "AND active_status='active' AND expiration_date IS NOT NULL "
                "AND expiration_date < $2",
                uid, now - timedelta(days=7))
            for r in overdue or []:
                await db.execute(
                    "UPDATE memory_facts SET active_status='expired' WHERE id=$1 AND user_id=$2",
                    parse_uuid(str(r["id"])), uid)
                actions += 1
        except Exception:
            pass  # pre-002 schema

        # 3) Old temporary episodic entries -> expired.
        try:
            old_tmp = await db.fetch(
                "SELECT id FROM memory_facts WHERE user_id=$1 AND category='episodic' "
                "AND active_status='active' AND created_at < $2 "
                "AND COALESCE(metadata->>'retention','permanent') = 'temporary'",
                uid, now - timedelta(days=90))
            for r in old_tmp or []:
                await db.execute(
                    "UPDATE memory_facts SET active_status='expired' WHERE id=$1 AND user_id=$2",
                    parse_uuid(str(r["id"])), uid)
                actions += 1
                await _qdrant_delete([str(r["id"])])
        except Exception:
            pass  # pre-002 schema

        # 4) Refresh last_retrieved bookkeeping is retrieval's job; nothing here.
        if actions:
            logger.info("Consolidation for user {}: {} actions", str(uid)[:8], actions)
        return actions
    except Exception as e:
        logger.debug("Consolidation skipped for user: {}", e)
        return 0


async def consolidate_all_users() -> int:
    """One pass over every profile that has memories."""
    total = 0
    try:
        from backend.core.postgres import get_db
        db = await get_db()
        rows = await db.fetch(
            "SELECT DISTINCT user_id FROM memory_facts WHERE active_status='active'")
        for r in rows or []:
            total += await consolidate_memories(str(r["user_id"]))
    except Exception as e:
        logger.debug("Consolidate-all skipped: {}", e)
    return total


async def run_consolidation_loop() -> None:
    """Periodic background loop (started from app lifespan)."""
    interval = max(60, int(settings.consolidation_interval_minutes) * 60)
    logger.info("Memory consolidation loop started (every {}s)", interval)
    while True:
        await asyncio.sleep(interval)
        try:
            await consolidate_all_users()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.debug("Consolidation pass failed: {}", e)
