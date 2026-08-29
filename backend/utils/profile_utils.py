"""
utils/profile_utils.py — resolve a verified Supabase identity to the CRN
`users` profile row, creating it on first contact.

WHY THIS EXISTS
---------------
Supabase Auth owns identity; the `users` table owns everything CRN needs
that Supabase does not store (app role, emergency contact, CfC hidden
state, session counters). Those are two records for one person, and
something has to create the second one.

Nothing did. Every authenticated route in the backend did:

    select(User).where(User.supabase_auth_id == user.user_id)

and raised 404 when it came back empty — and no code path anywhere, in
any router, service or migration, ever INSERTed a `User`. Only the tests
constructed one. So a real user could sign up through Supabase, log in
successfully, hold a perfectly valid token, and still be unable to start
a session, read their journal, or fetch their own profile: the row those
lookups need had no way to come into existence. `routers/auth.py`
described provisioning as happening "on first onboarding, not here", but
there was no onboarding endpoint to do it.

WHAT IS AND IS NOT TAKEN FROM THE TOKEN
---------------------------------------
`supabase_auth_id`, `email` and display name come from verified token
claims. The app role comes from `app_metadata` only (see
`auth_utils.app_role_from_claims`) and defaults to 'patient' — a user
cannot mint themselves a clinician profile by editing their own
`user_metadata`.

Nothing clinical is invented here. `emergency_contact_*` stay NULL until
the person supplies them, `cfc_session_count` starts at 0, and
`cfc_hidden_state_blob` starts NULL so the first session begins from the
population prior rather than from a fabricated history.

ROLE AUTHORITY
--------------
Once the row exists, `users.role` is authoritative, not the token claim.
A clinician's role is an administrative fact about the deployment, and it
must not be re-derived from whatever a token happens to carry on a given
request.
"""

import logging
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from models.db_models import User
from utils.auth_utils import AuthedUser

logger = logging.getLogger("crn.profile")


async def get_profile(db: AsyncSession, user: AuthedUser) -> Optional[User]:
    result = await db.execute(select(User).where(User.supabase_auth_id == user.user_id))
    return result.scalar_one_or_none()


async def get_or_create_profile(db: AsyncSession, user: AuthedUser) -> User:
    """Idempotently return this identity's CRN profile row.

    Safe to call concurrently: two in-flight requests for a brand-new user
    can both find nothing and both try to insert. The unique constraint on
    `supabase_auth_id` settles that race, and the loser re-reads the
    winner's row instead of surfacing an IntegrityError to the client.
    """
    profile = await get_profile(db, user)
    if profile is not None:
        return profile

    if not user.email:
        # `email` is NOT NULL, and inventing one would put a fabricated
        # address on a record that can be used to contact a patient.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Cannot provision a CRN profile: this Supabase identity carries no email "
                "claim, and CRN's users.email is required. Sign in with an email-bearing "
                "provider, or create the profile row explicitly."
            ),
        )

    profile = User(
        supabase_auth_id=user.user_id,
        email=user.email,
        # Display name only. Not a clinical field; the person can change it.
        name=user.name or user.email.split("@")[0],
        role=user.role,
    )
    db.add(profile)
    try:
        await db.commit()
    except IntegrityError:
        # Lost the race, or the email is already attached to another
        # identity. Re-read; if it really was a race we get the winner's row.
        await db.rollback()
        existing = await get_profile(db, user)
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Could not provision a CRN profile for this identity — the email is "
                    "already registered to a different Supabase user."
                ),
            )
        return existing

    await db.refresh(profile)
    logger.info(
        "Provisioned CRN profile %s for Supabase identity %s (role=%s).",
        profile.id,
        user.user_id,
        profile.role,
    )
    return profile


async def require_profile(db: AsyncSession, user: AuthedUser) -> User:
    """For routes that must not create anything (reads over existing data)."""
    profile = await get_profile(db, user)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No CRN profile row exists for this Supabase user yet.",
        )
    return profile


async def require_profile_role(db: AsyncSession, user: AuthedUser, *allowed: str) -> User:
    """Authorize against the STORED role, not the token's claim."""
    profile = await require_profile(db, user)
    if profile.role not in allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Requires role in {allowed}",
        )
    return profile
