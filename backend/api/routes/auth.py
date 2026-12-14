"""
S.E.R.A. OS — Auth Routes
Token verification and user profiles, backed by local PostgreSQL.
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from backend.api.middleware import get_current_user
from backend.core.postgres import ensure_profile, get_db
from backend.utils.security import parse_uuid

router = APIRouter(tags=["auth"])


class ProfileUpdate(BaseModel):
    display_name: str | None = None
    avatar_url: str | None = None
    preferences: dict | None = None


@router.post("/verify")
async def verify_token(user: dict = Depends(get_current_user)):
    """Verify the current credentials and return user info."""
    return {
        "authenticated": True,
        "user": {
            "id": user["id"],
            "email": user.get("email", ""),
            "role": user.get("role", "authenticated"),
        },
    }


@router.get("/profile")
async def get_profile(user: dict = Depends(get_current_user)):
    """Get the current user's profile (auto-created if missing)."""
    db = await get_db()
    try:
        user_uuid = parse_uuid(user["id"])
        await ensure_profile(
            db, user_uuid,
            user.get("email", "dev@sera.local"),
            (user.get("email", "dev").split("@")[0] or "SERA User"),
        )
        row = await db.fetchrow("SELECT * FROM profiles WHERE id = $1", user_uuid)
        if row is None:  # in-memory fallback cannot read back
            row = {
                "id": str(user_uuid),
                "display_name": user.get("email", "").split("@")[0],
                "email": user.get("email", ""),
                "preferences": {},
            }
        return {"profile": row}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Profile fetch failed: {e}")


@router.put("/profile")
async def update_profile(
    update: ProfileUpdate,
    user: dict = Depends(get_current_user),
):
    """Update display name / avatar / preferences."""
    updates = {k: v for k, v in update.model_dump().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")

    db = await get_db()
    try:
        user_uuid = parse_uuid(user["id"])
        await ensure_profile(db, user_uuid, user.get("email", "dev@sera.local"))
        set_clauses, params = [], []
        for field in ("display_name", "avatar_url", "preferences"):
            if field not in updates:
                continue
            params.append(updates[field])
            placeholder = f"${len(params)}"
            if field == "preferences":
                set_clauses.append(f"preferences = {placeholder}::jsonb")
                params[-1] = json.dumps(updates[field])
            else:
                set_clauses.append(f"{field} = {placeholder}")
        params.append(user_uuid)
        row = await db.fetchrow(
            f"UPDATE profiles SET {', '.join(set_clauses)} "
            f"WHERE id = ${len(params)} RETURNING *",
            *params,
        )
        return {"profile": row or updates}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Profile update failed: {e}")
