"""
routers/auth.py — Supabase Auth handles login/signup client-side; this
router only syncs/reads the CRN `users` profile row for an already
-authenticated Supabase session. Do not add password/session endpoints
here — that would be exactly the "invent a custom auth system" Section 3
explicitly rules out.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from models.db_models import User
from utils.auth_utils import AuthedUser, get_current_user

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/me")
async def get_me(user: AuthedUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(User).where(User.supabase_auth_id == user.user_id))
    profile = result.scalar_one_or_none()
    if profile is None:
        raise HTTPException(
            status_code=404,
            detail="No CRN profile row exists for this Supabase user yet. "
            "Profile provisioning (name, role, emergency contact) happens on first onboarding, not here.",
        )
    return {
        "id": profile.id,
        "name": profile.name,
        "email": profile.email,
        "role": profile.role,
        "consent_clinician_access": profile.consent_clinician_access,
        "glove_enrolled": profile.glove_enrolled,
        "cfc_session_count": profile.cfc_session_count,
    }
