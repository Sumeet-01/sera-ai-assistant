"""
S.E.R.A. OS — Automation Routes
Task management and automation endpoints.
Phase 1: Basic CRUD. Full automation engine in Phase 3.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from backend.api.middleware import get_current_user
from backend.core.database import get_database

router = APIRouter(tags=["automation"])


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
    """List automation tasks."""
    db = get_database()
    try:
        query = db.table("tasks").select("*").eq("user_id", user["id"])
        if status:
            query = query.eq("status", status)
        result = query.order("created_at", desc=True).limit(limit).execute()
        return {"tasks": result.data}
    except Exception:
        return {"tasks": []}


@router.post("/tasks")
async def create_task(
    task: TaskCreate,
    user: dict = Depends(get_current_user),
):
    """Create a new automation task."""
    db = get_database()
    try:
        row = {
            "user_id": user["id"],
            "title": task.title,
            "status": "pending",
            "plan": task.plan or {},
            "requires_approval": task.requires_approval,
        }
        result = db.table("tasks").insert(row).execute()
        return {"task": result.data[0] if result.data else row}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to create task: {e}")


@router.put("/tasks/{task_id}")
async def update_task(
    task_id: str,
    update: TaskUpdate,
    user: dict = Depends(get_current_user),
):
    """Update a task's status or result."""
    db = get_database()
    try:
        updates = {k: v for k, v in update.model_dump().items() if v is not None}
        result = (
            db.table("tasks")
            .update(updates)
            .eq("id", task_id)
            .eq("user_id", user["id"])
            .execute()
        )
        return {"task": result.data[0] if result.data else updates}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to update task: {e}")


@router.post("/tasks/{task_id}/approve")
async def approve_task(
    task_id: str,
    user: dict = Depends(get_current_user),
):
    """Approve a task that requires confirmation."""
    db = get_database()
    try:
        from datetime import datetime
        result = (
            db.table("tasks")
            .update({"status": "running", "approved_at": datetime.utcnow().isoformat()})
            .eq("id", task_id)
            .eq("user_id", user["id"])
            .execute()
        )
        return {"approved": True, "task": result.data[0] if result.data else {}}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to approve task: {e}")


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(
    task_id: str,
    user: dict = Depends(get_current_user),
):
    """Cancel a pending or running task."""
    db = get_database()
    try:
        result = (
            db.table("tasks")
            .update({"status": "cancelled"})
            .eq("id", task_id)
            .eq("user_id", user["id"])
            .execute()
        )
        return {"cancelled": True}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to cancel task: {e}")
