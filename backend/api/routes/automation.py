"""
S.E.R.A. OS — Automation Routes
Task CRUD backed by local PostgreSQL (``tasks`` table).

Note: approving a task only records the approval and flips its status
to ``running`` — there is intentionally no background scheduler that
executes tasks yet. Tasks are the record the (future) automation
engine will consume; chat-driven automation works via agent tools.
"""

from __future__ import annotations

import json
import uuid

from fastapi import APIRouter, Depends, HTTPException
from loguru import logger
from pydantic import BaseModel

from backend.api.middleware import get_current_user
from backend.core.postgres import ensure_profile, get_db
from backend.utils.security import parse_uuid

router = APIRouter(tags=["automation"])

ALLOWED_STATUSES = {"pending", "running", "completed", "failed", "cancelled"}


class TaskCreate(BaseModel):
    title: str
    plan: dict | None = None
    requires_approval: bool = False


class TaskUpdate(BaseModel):
    status: str | None = None
    result: dict | None = None
    error: str | None = None


@router.get("/tasks")
async def list_tasks(
    status: str | None = None,
    limit: int = 50,
    user: dict = Depends(get_current_user),
):
    """List automation tasks for the current user."""
    db = await get_db()
    try:
        if status:
            rows = await db.fetch(
                "SELECT * FROM tasks WHERE user_id = $1 AND status = $2 "
                "ORDER BY created_at DESC LIMIT $3",
                parse_uuid(user["id"]), status, limit,
            )
        else:
            rows = await db.fetch(
                "SELECT * FROM tasks WHERE user_id = $1 "
                "ORDER BY created_at DESC LIMIT $2",
                parse_uuid(user["id"]), limit,
            )
        return {"tasks": rows}
    except Exception as e:
        logger.debug("list_tasks failed: {}", e)
        return {"tasks": []}


@router.post("/tasks")
async def create_task(
    task: TaskCreate,
    user: dict = Depends(get_current_user),
):
    """Create a new automation task (record only — no engine runs it yet)."""
    db = await get_db()
    try:
        user_uuid = parse_uuid(user["id"])
        await ensure_profile(db, user_uuid, user.get("email", "dev@sera.local"))
        row = await db.fetchrow(
            "INSERT INTO tasks (user_id, title, status, plan, requires_approval) "
            "VALUES ($1, $2, 'pending', $3::jsonb, $4) RETURNING *",
            user_uuid, task.title, json.dumps(task.plan or {}), task.requires_approval,
        )
        if row is None:  # in-memory fallback has no RETURNING support
            row = {
                "id": str(uuid.uuid4()), "user_id": str(user_uuid),
                "title": task.title, "status": "pending",
                "plan": task.plan or {}, "requires_approval": task.requires_approval,
            }
        return {"task": row}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to create task: {e}")


@router.put("/tasks/{task_id}")
async def update_task(
    task_id: str,
    update: TaskUpdate,
    user: dict = Depends(get_current_user),
):
    """Update a task's status, result, or error."""
    updates = {k: v for k, v in update.model_dump().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    if "status" in updates and updates["status"] not in ALLOWED_STATUSES:
        raise HTTPException(status_code=400, detail=f"Invalid status: {updates['status']}")

    db = await get_db()
    try:
        set_clauses, params = [], []
        for field in ("status", "result", "error"):
            if field not in updates:
                continue
            params.append(updates[field])
            placeholder = f"${len(params)}"
            if field == "result":
                set_clauses.append(f"result = {placeholder}::jsonb")
                params[-1] = json.dumps(updates[field])
            else:
                set_clauses.append(f"{field} = {placeholder}")
        params += [parse_uuid(task_id), parse_uuid(user["id"])]
        row = await db.fetchrow(
            f"UPDATE tasks SET {', '.join(set_clauses)} "
            f"WHERE id = ${len(params) - 1} AND user_id = ${len(params)} RETURNING *",
            *params,
        )
        return {"task": row or updates}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to update task: {e}")


@router.post("/tasks/{task_id}/approve")
async def approve_task(
    task_id: str,
    user: dict = Depends(get_current_user),
):
    """Record approval for a task (status → running; no scheduler yet)."""
    db = await get_db()
    try:
        row = await db.fetchrow(
            "UPDATE tasks SET status = 'running', approved_at = NOW() "
            "WHERE id = $1 AND user_id = $2 RETURNING *",
            parse_uuid(task_id), parse_uuid(user["id"]),
        )
        return {
            "approved": True,
            "task": row or {},
            "note": "Approval recorded; no background scheduler executes tasks yet.",
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to approve task: {e}")


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(
    task_id: str,
    user: dict = Depends(get_current_user),
):
    """Cancel a pending or running task."""
    db = await get_db()
    try:
        row = await db.fetchrow(
            "UPDATE tasks SET status = 'cancelled' "
            "WHERE id = $1 AND user_id = $2 RETURNING *",
            parse_uuid(task_id), parse_uuid(user["id"]),
        )
        return {"cancelled": True, "task": row or {}}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to cancel task: {e}")
