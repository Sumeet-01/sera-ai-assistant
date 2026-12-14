"""
S.E.R.A. OS — Auth Routes
Verify Supabase JWT tokens and manage user profiles.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from backend.api.middleware import get_current_user
from backend.core.database import get_database

router = APIRouter(tags=["auth"])


class ProfileUpdate(BaseModel):
    display_name: str | None = None
    avatar_url: str | None = None
    preferences: dict | None = None


@router.post("/verify")
async def verify_token(user: dict = Depends(get_current_user)):
    """Verify JWT and return user info."""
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
    """Get the current user's profile."""
    db = get_database()
    try:
        result = db.table("profiles").select("*").eq("id", user["id"]).execute()
        if result.data:
            return {"profile": result.data[0]}
        # Auto-create profile if it doesn't exist
        profile = {
            "id": user["id"],
            "display_name": user.get("email", "").split("@")[0],
            "preferences": {},
        }
        db.table("profiles").insert(profile).execute()
        return {"profile": profile}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Profile fetch failed: {e}")


@router.put("/profile")
async def update_profile(
    update: ProfileUpdate,
    user: dict = Depends(get_current_user),
):
    """Update the current user's profile."""
    db = get_database()
    try:
        updates = {k: v for k, v in update.model_dump().items() if v is not None}
        if not updates:
            raise HTTPException(status_code=400, detail="No fields to update")

        result = db.table("profiles").update(updates).eq("id", user["id"]).execute()
        return {"profile": result.data[0] if result.data else updates}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Profile update failed: {e}")
