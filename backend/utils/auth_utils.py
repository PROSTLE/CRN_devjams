"""
utils/auth_utils.py — Supabase Auth (JWT) verification.

Per Section 3: "Use Supabase Auth (JWT) with roles patient|clinician|admin.
Do not implement a custom auth system." This module only verifies tokens
issued by Supabase; it does not issue or manage credentials itself.

SIGNING ALGORITHMS
------------------
This module accepts both schemes a Supabase project can be on, and picks
between them from the token's own header:

  ES256 / RS256 (asymmetric) — the default for projects created with
    `sb_publishable_` API keys. There is no shared secret to hold; tokens
    are verified against the public JWKS the project publishes at
    {CRN_SUPABASE_URL}/auth/v1/.well-known/jwks.json.

  HS256 (legacy symmetric) — projects still on the old shared secret.
    Requires CRN_SUPABASE_JWT_SECRET.

The previous implementation permitted HS256 only. This project signs with
ES256, so PyJWT raised "The specified alg value is not allowed" for every
genuine login and the browser showed `Could not start a session: HTTP 401`.

ROLE DERIVATION
---------------
`AuthedUser.role` is derived from `app_metadata.role` ONLY. Two claims that
look usable are deliberately ignored:

  - the top-level `role` claim, which Supabase sets to the POSTGRES role
    ("authenticated") and never to an application role. Falling back to it
    produced `role == "authenticated"`, a value `users.role` may not hold
    and that satisfies no `require_role` check.
  - `user_metadata`, which the user can edit themselves — reading a role
    from it would let any account promote itself to clinician.

Once a `users` row exists, the STORED role is authoritative; see
utils/profile_utils.require_profile_role. The token claim only seeds that
row at provisioning time.
"""

import logging
import time
from typing import Any, Dict, Optional

import httpx
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from config import settings

logger = logging.getLogger("crn.auth")

# The application roles of Section 3. Anything else a token claims is not
# one of these and is not honoured.
APP_ROLES = ("patient", "clinician", "admin")

# Supabase sets `aud` to this on every user access token.
SUPABASE_AUDIENCE = "authenticated"

ASYMMETRIC_ALGORITHMS = ("ES256", "RS256")

# An unrecognised `kid` is the one legitimate reason to re-fetch the JWKS
# (Supabase rotates signing keys). It is also what a flood of forged tokens
# looks like, so refreshes are rate-limited: outside this window an unknown
# kid is rejected from cache without touching the network.
JWKS_REFRESH_COOLDOWN_SECONDS = 300.0
JWKS_FETCH_TIMEOUT_SECONDS = 5.0

# `auto_error=False` so a MISSING credential reaches our own handler.
# HTTPBearer's built-in error is a 403 carrying "Not authenticated", which
# is both the wrong status for an unauthenticated request and
# indistinguishable from a genuine authorization failure.
_bearer = HTTPBearer(auto_error=False)


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


class JWKSCache:
    """The project's public signing keys, keyed by `kid`.

    Deliberately not an `lru_cache` over a fetch: key rotation has to be
    able to invalidate this, tests have to be able to seed it without a
    network round trip, and a cache miss must not be free to trigger a
    fetch.
    """

    def __init__(self) -> None:
        self._keys: Dict[str, Any] = {}
        self._last_refresh_at: float = 0.0

    # -- test / bootstrap seam -------------------------------------------
    def load_from_jwks(self, jwks: dict) -> None:
        """Replace the cached keys with the contents of a JWKS document."""
        keys: Dict[str, Any] = {}
        for entry in jwks.get("keys", []):
            kid = entry.get("kid")
            if not kid:
                continue
            try:
                keys[kid] = jwt.PyJWK.from_dict(entry).key
            except Exception as exc:  # noqa: BLE001 — one bad key must not void the set
                logger.warning("Skipping unusable JWKS entry kid=%s: %s", kid, exc)
        self._keys = keys
        self._last_refresh_at = time.monotonic()

    def clear(self) -> None:
        self._keys = {}
        self._last_refresh_at = 0.0

    # -- lookup -----------------------------------------------------------
    async def get_signing_key(self, kid: str) -> Optional[Any]:
        key = self._keys.get(kid)
        if key is not None:
            return key
        if time.monotonic() - self._last_refresh_at < JWKS_REFRESH_COOLDOWN_SECONDS:
            # Refreshed recently and this kid still is not in it. Rejecting
            # from cache keeps forged tokens off the network path.
            return None
        await self.refresh()
        return self._keys.get(kid)

    async def refresh(self) -> None:
        if not settings.SUPABASE_URL:
            # A configuration error, not an auth failure. Saying so beats
            # letting it surface to the browser as a mystery 401.
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=(
                    "CRN_SUPABASE_URL is not configured, so asymmetric (ES256/RS256) "
                    "tokens cannot be verified against the project's JWKS."
                ),
            )
        url = f"{settings.SUPABASE_URL.rstrip('/')}/auth/v1/.well-known/jwks.json"
        # Stamp the attempt before awaiting, so a JWKS endpoint that is down
        # cannot be retried once per forged token.
        self._last_refresh_at = time.monotonic()
        try:
            async with httpx.AsyncClient(timeout=JWKS_FETCH_TIMEOUT_SECONDS) as client:
                resp = await client.get(url)
                resp.raise_for_status()
                document = resp.json()
        except Exception as exc:  # noqa: BLE001
            logger.error("Could not fetch Supabase JWKS from %s: %s", url, exc)
            return
        self.load_from_jwks(document)
        logger.info("Loaded %d Supabase signing key(s) from JWKS.", len(self._keys))


jwks_cache = JWKSCache()


class AuthedUser:
    """A verified Supabase identity. Not a CRN profile — see profile_utils."""

    def __init__(
        self,
        user_id: str,
        role: str,
        email: Optional[str] = None,
        name: Optional[str] = None,
    ):
        self.user_id = user_id
        self.role = role
        self.email = email
        self.name = name


def app_role_from_claims(payload: dict) -> str:
    """The application role a token may be trusted for.

    Only `app_metadata.role` counts, and only when it names a real app role.
    See this module's docstring for why the alternatives are refused.
    """
    app_metadata = payload.get("app_metadata") or {}
    role = app_metadata.get("role")
    if isinstance(role, str) and role in APP_ROLES:
        return role
    return "patient"


def display_name_from_claims(payload: dict) -> Optional[str]:
    """A display name, when the identity provider supplied one.

    `user_metadata` being user-editable rules it out for anything that
    grants access, but it is exactly right for a name the person chose.
    """
    metadata = payload.get("user_metadata") or {}
    for key in ("name", "full_name", "preferred_username"):
        value = metadata.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _verify(token: str, key: Any, algorithms: list) -> dict:
    """Verify signature and expiry, then check the audience by hand.

    PyJWT's own `audience=` raises MissingRequiredClaim when a token carries
    no `aud` at all, which would reject otherwise-valid legacy HS256 tokens.
    So the audience is verified only when the claim is present.
    """
    try:
        payload = jwt.decode(token, key, algorithms=algorithms, options={"verify_aud": False})
    except jwt.PyJWTError as exc:
        logger.warning("JWT verification failed: %s", exc)
        raise _unauthorized("Invalid or expired token")

    aud = payload.get("aud")
    if aud is not None:
        audiences = [aud] if isinstance(aud, str) else list(aud)
        if SUPABASE_AUDIENCE not in audiences:
            logger.warning("JWT audience %r is not %r.", aud, SUPABASE_AUDIENCE)
            raise _unauthorized("Invalid or expired token")
    return payload


async def decode_supabase_jwt(token: str) -> dict:
    """Verify a Supabase access token and return its claims.

    The header's algorithm is read only to CHOOSE a key. It is then pinned
    when verifying, so a token cannot nominate its own verification scheme
    — that is the `alg: none` and HS256-over-a-public-key confusion attack.
    """
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        logger.warning("Malformed JWT header: %s", exc)
        raise _unauthorized("Malformed token")

    alg = header.get("alg", "")

    if alg == "HS256":
        if not settings.SUPABASE_JWT_SECRET:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=(
                    "This token is signed with HS256 but CRN_SUPABASE_JWT_SECRET is not "
                    "configured. Set it, or move the project to asymmetric signing keys "
                    "and set CRN_SUPABASE_URL."
                ),
            )
        return _verify(token, settings.SUPABASE_JWT_SECRET, ["HS256"])

    if alg in ASYMMETRIC_ALGORITHMS:
        kid = header.get("kid")
        if not kid:
            raise _unauthorized("Token header carries no key id (kid)")
        key = await jwks_cache.get_signing_key(kid)
        if key is None:
            logger.warning("No published signing key matches kid=%s.", kid)
            raise _unauthorized("Invalid or expired token")
        return _verify(token, key, [alg])

    raise _unauthorized(f"Unsupported JWT algorithm: {alg or 'none given'}")


async def user_from_token(token: str) -> AuthedUser:
    """Verified identity from a raw bearer token.

    Kept separate from `get_current_user` because the WebSocket handshake
    has no Authorization header to depend on — it carries the token in the
    query string and calls this directly.
    """
    payload = await decode_supabase_jwt(token)
    user_id = payload.get("sub")
    if not user_id:
        raise _unauthorized("Token missing subject claim")
    return AuthedUser(
        user_id=user_id,
        role=app_role_from_claims(payload),
        email=payload.get("email"),
        name=display_name_from_claims(payload),
    )


async def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
) -> AuthedUser:
    if credentials is None or not credentials.credentials:
        raise _unauthorized("Missing bearer token")
    return await user_from_token(credentials.credentials)


def require_role(*allowed_roles: str):
    """Authorize on the TOKEN's role claim.

    Prefer `profile_utils.require_profile_role` on any route that also
    touches the database: once a `users` row exists its role is the
    authoritative one, and it must not be re-derived per request from
    whatever a token happens to carry.
    """

    async def _check(user: AuthedUser = Depends(get_current_user)) -> AuthedUser:
        if user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Requires role in {allowed_roles}",
            )
        return user

    return _check
