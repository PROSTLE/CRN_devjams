"""
utils/auth_utils.py — Supabase Auth (JWT) verification.

Per Section 3: "Use Supabase Auth (JWT) with roles patient|clinician|admin.
Do not implement a custom auth system." This module only verifies tokens
issued by Supabase; it does not issue or manage credentials itself.
"""

import logging
from typing import Optional

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from config import settings

logger = logging.getLogger("crn.auth")

_bearer = HTTPBearer()


class AuthedUser:
    def __init__(self, user_id: str, role: str, email: Optional[str] = None):
        self.user_id = user_id
        self.role = role
        self.email = email


def _decode_supabase_jwt(token: str) -> dict:
    if not settings.SUPABASE_JWT_SECRET:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="CRN_SUPABASE_JWT_SECRET is not configured. Supply your Supabase project's JWT secret.",
        )
    try:
        return jwt.decode(token, settings.SUPABASE_JWT_SECRET, algorithms=["HS256"], audience="authenticated")
    except jwt.PyJWTError as e:
        logger.warning("JWT verification failed: %s", e)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(_bearer),
) -> AuthedUser:
    payload = _decode_supabase_jwt(credentials.credentials)
    user_id = payload.get("sub")
    role = (payload.get("user_metadata") or {}).get("role") or payload.get("role", "patient")
    email = payload.get("email")
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token missing subject claim")
    return AuthedUser(user_id=user_id, role=role, email=email)


def require_role(*allowed_roles: str):
    async def _check(user: AuthedUser = Depends(get_current_user)) -> AuthedUser:
        if user.role not in allowed_roles:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Requires role in {allowed_roles}")
        return user

    return _check
