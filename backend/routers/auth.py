"""
routers/auth.py — Supabase Auth handles login/signup client-side; this
router only provisions/reads/updates the CRN `users` profile row for an
already-authenticated Supabase session. Do not add password/session
endpoints here — that would be exactly the "invent a custom auth system"
Section 3 explicitly rules out.

WHY GET IS NOT READ-ONLY
------------------------
`GET /auth/me` provisions the row if it does not exist yet. Identity lives
in Supabase and the CRN profile is a second record for the same person;
something has to create it, and nothing did — a user could sign up, log in
and hold a valid token while every authenticated route 404'd on the row it
needed. This endpoint is the browser's first authenticated call, so it is
where provisioning belongs. It is idempotent (see profile_utils).
"""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from models.db_models import User
from models.pydantic_schemas import ProfileUpdateRequest
from utils.auth_utils import AuthedUser, get_current_user
from utils.profile_utils import get_or_create_profile

router = APIRouter(prefix="/auth", tags=["auth"])


def _profile_response(profile: User) -> dict:
    return {
        "id": profile.id,
        "name": profile.name,
        "email": profile.email,
        "role": profile.role,
        "consent_clinician_access": profile.consent_clinician_access,
        "glove_enrolled": profile.glove_enrolled,
        "cfc_session_count": profile.cfc_session_count,
        "emergency_contact_name": profile.emergency_contact_name,
        "emergency_contact_phone": profile.emergency_contact_phone,
        "emergency_contact_relation": profile.emergency_contact_relation,
        # An explicit availability flag rather than making every caller
        # re-derive "is a crisis SMS actually deliverable for this user?"
        # from a nullable string (Section 0.6).
        "emergency_contact_configured": profile.emergency_contact_phone is not None,
    }


@router.get("/me")
async def get_me(
    user: AuthedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    profile = await get_or_create_profile(db, user)
    return _profile_response(profile)


@router.patch("/me")
async def update_me(
    body: ProfileUpdateRequest,
    user: AuthedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Update the caller's own profile. Role is not settable — see
    ProfileUpdateRequest."""
    profile = await get_or_create_profile(db, user)

    for field, value in body.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(profile, field, value)

    await db.commit()
    await db.refresh(profile)
    return _profile_response(profile)
