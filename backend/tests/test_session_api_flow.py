"""
tests/test_session_api_flow.py — the authenticated REST flow, end to end,
over a real database.

WHY THIS FILE EXISTS
--------------------
Two independent blockers each made "Begin check-in" impossible, and the
existing suite caught neither, because nothing in it ever called a router
with a token and a database attached:

  1. Token verification rejected every real Supabase token (see
     tests/test_auth_verification.py).
  2. Even with a perfect token, `POST /session/start` returned 404. It
     required a `users` row keyed by `supabase_auth_id`, and no code path
     anywhere in the application ever INSERTed one. Only tests did. So a
     user could sign up, log in, hold a valid token, and still never get a
     session — the row those lookups needed had no way to exist.

The tests below drive the app the way the browser does: real router, real
dependency graph, real SQLite session, verified token.
"""

import time

import jwt
import pytest
import pytest_asyncio
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from database import get_db
from models.db_models import Base, Session as SessionModel, User
from routers import auth as auth_router
from routers import journal as journal_router
from routers import session as session_router
from utils import auth_utils

KID = "flow-test-key"
SIGNING_KEY = ec.generate_private_key(ec.SECP256R1())


def _publish_jwks():
    import base64

    numbers = SIGNING_KEY.public_key().public_numbers()

    def b64(v: int) -> str:
        return base64.urlsafe_b64encode(v.to_bytes(32, "big")).rstrip(b"=").decode()

    auth_utils.jwks_cache.load_from_jwks(
        {"keys": [{"alg": "ES256", "crv": "P-256", "kid": KID, "kty": "EC",
                   "use": "sig", "x": b64(numbers.x), "y": b64(numbers.y)}]}
    )


def token_for(sub: str, email: str, role: str | None = None, name: str | None = None) -> str:
    claims = {
        "sub": sub,
        "email": email,
        "role": "authenticated",  # the Postgres role Supabase always sets
        "exp": int(time.time()) + 3600,
    }
    if role:
        claims["app_metadata"] = {"role": role}
    if name:
        claims["user_metadata"] = {"name": name}
    return jwt.encode(claims, SIGNING_KEY, algorithm="ES256", headers={"kid": KID})


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest_asyncio.fixture
async def api():
    """App + a fresh in-memory database, wired exactly as main.py wires it."""
    _publish_jwks()
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessionmaker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    app = FastAPI()
    app.include_router(auth_router.router)
    app.include_router(session_router.router)
    app.include_router(journal_router.router)

    async def _override_db():
        async with sessionmaker() as db:
            yield db

    app.dependency_overrides[get_db] = _override_db

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client, sessionmaker

    await engine.dispose()
    auth_utils.jwks_cache.clear()


# ---------------------------------------------------------------------------
# The screenshot's failure, reproduced as a test
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_begin_checkin_succeeds_for_a_brand_new_supabase_user(api):
    """THE BUG, end to end.

    A user who has just signed up through Supabase has no CRN `users` row.
    Pressing "Begin check-in" hit `POST /session/start`, which looked that
    row up and 404'd, and nothing in the system could ever have created it.
    """
    client, _ = api
    tok = token_for("new-user-uuid", "newcomer@example.com")

    resp = await client.post("/session/start", json={"session_type": "checkin"}, headers=auth(tok))

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["session_id"]
    assert body["is_baseline_period"] is True  # 0 sessions < CFC_BASELINE_SESSION_COUNT


@pytest.mark.asyncio
async def test_session_start_without_a_token_is_401(api):
    client, _ = api
    resp = await client.post("/session/start", json={"session_type": "checkin"})
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_profile_is_provisioned_once_not_per_request(api):
    """Provisioning must be idempotent — repeated calls, one row."""
    client, sessionmaker = api
    tok = token_for("stable-uuid", "stable@example.com")

    for _ in range(3):
        assert (await client.get("/auth/me", headers=auth(tok))).status_code == 200
    await client.post("/session/start", json={}, headers=auth(tok))

    async with sessionmaker() as db:
        rows = (await db.execute(select(User).where(User.supabase_auth_id == "stable-uuid"))).scalars().all()
    assert len(rows) == 1


@pytest.mark.asyncio
async def test_provisioned_profile_takes_identity_from_verified_claims(api):
    client, _ = api
    tok = token_for("claims-uuid", "claims@example.com", name="Asha Rao")
    body = (await client.get("/auth/me", headers=auth(tok))).json()

    assert body["email"] == "claims@example.com"
    assert body["name"] == "Asha Rao"
    assert body["role"] == "patient"
    # Nothing clinical is invented at provisioning time.
    assert body["emergency_contact_phone"] is None
    assert body["emergency_contact_configured"] is False
    assert body["cfc_session_count"] == 0


@pytest.mark.asyncio
async def test_provisioning_never_stores_the_postgres_role_claim(api):
    """`role: authenticated` must not land in users.role."""
    client, sessionmaker = api
    tok = token_for("role-uuid", "role@example.com")
    await client.get("/auth/me", headers=auth(tok))

    async with sessionmaker() as db:
        profile = (await db.execute(select(User).where(User.supabase_auth_id == "role-uuid"))).scalar_one()
    assert profile.role == "patient"
    assert profile.role in ("patient", "clinician", "admin")


# ---------------------------------------------------------------------------
# Authorization — the IDOR on /session/end
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_cannot_end_another_users_session(api):
    """THE BUG: `/session/end` looked the session up by id and ignored the
    caller entirely — the authenticated `user` parameter was accepted and
    never read. Any account could end, aggregate over, and write a
    reflection onto any other patient's session by guessing its id, and
    would receive that session's averages in the response."""
    client, _ = api
    victim = token_for("victim-uuid", "victim@example.com")
    attacker = token_for("attacker-uuid", "attacker@example.com")

    session_id = (await client.post("/session/start", json={}, headers=auth(victim))).json()["session_id"]
    await client.get("/auth/me", headers=auth(attacker))  # attacker has a valid profile

    resp = await client.post(
        "/session/end",
        json={"session_id": session_id, "user_reflection": "written by someone else"},
        headers=auth(attacker),
    )
    assert resp.status_code == 404, resp.text


@pytest.mark.asyncio
async def test_cannot_read_another_users_journal(api):
    client, _ = api
    victim = token_for("v2-uuid", "v2@example.com")
    attacker = token_for("a2-uuid", "a2@example.com")

    session_id = (await client.post("/session/start", json={}, headers=auth(victim))).json()["session_id"]
    await client.get("/auth/me", headers=auth(attacker))

    resp = await client.get(f"/journal/session/{session_id}", headers=auth(attacker))
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_owner_can_end_their_own_session(api):
    client, _ = api
    tok = token_for("owner-uuid", "owner@example.com")
    session_id = (await client.post("/session/start", json={}, headers=auth(tok))).json()["session_id"]

    resp = await client.post(
        "/session/end", json={"session_id": session_id, "user_reflection": "ok"}, headers=auth(tok)
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["session_id"] == session_id


@pytest.mark.asyncio
async def test_session_cannot_be_ended_twice(api):
    """Double-ending would double-increment cfc_session_count and write a
    second trajectory row for one session, distorting the longitudinal
    record the CfC model is built on."""
    client, sessionmaker = api
    tok = token_for("dbl-uuid", "dbl@example.com")
    session_id = (await client.post("/session/start", json={}, headers=auth(tok))).json()["session_id"]

    first = await client.post("/session/end", json={"session_id": session_id}, headers=auth(tok))
    second = await client.post("/session/end", json={"session_id": session_id}, headers=auth(tok))

    assert first.status_code == 200
    assert second.status_code == 409

    async with sessionmaker() as db:
        profile = (await db.execute(select(User).where(User.supabase_auth_id == "dbl-uuid"))).scalar_one()
    assert profile.cfc_session_count == 1


@pytest.mark.asyncio
async def test_no_trajectory_row_is_written_when_the_model_never_ran(api):
    """A session with no CfC output must record NO resilience, not 0.0.

    `resilience_score` is NOT NULL and the code used to coalesce a missing
    output to 0.0 — the minimum possible resilience — which then fed the
    trend line, the clinician graph and Check B's seed as though the model
    had measured a patient at rock bottom.
    """
    from models.db_models import CfcTrajectoryLog

    client, sessionmaker = api
    tok = token_for("noscore-uuid", "noscore@example.com")
    session_id = (await client.post("/session/start", json={}, headers=auth(tok))).json()["session_id"]

    resp = await client.post("/session/end", json={"session_id": session_id}, headers=auth(tok))
    assert resp.status_code == 200
    assert resp.json()["resilience_available"] is False

    async with sessionmaker() as db:
        rows = (await db.execute(select(CfcTrajectoryLog))).scalars().all()
    assert rows == []


@pytest.mark.asyncio
async def test_trajectory_row_is_written_when_the_model_did_run(api):
    from models.db_models import CfcTrajectoryLog

    client, sessionmaker = api
    tok = token_for("score-uuid", "score@example.com")
    session_id = (await client.post("/session/start", json={}, headers=auth(tok))).json()["session_id"]

    async with sessionmaker() as db:
        s = (await db.execute(select(SessionModel).where(SessionModel.id == session_id))).scalar_one()
        s.cfc_output = 0.62
        s.delta_R = 0.03
        s.delta2_R = -0.01
        await db.commit()

    await client.post("/session/end", json={"session_id": session_id}, headers=auth(tok))

    async with sessionmaker() as db:
        row = (await db.execute(select(CfcTrajectoryLog))).scalar_one()
    assert row.resilience_score == pytest.approx(0.62)
    # Exercises the lowercase column mapping in both directions.
    assert row.delta_R == pytest.approx(0.03)
    assert row.delta2_R == pytest.approx(-0.01)


# ---------------------------------------------------------------------------
# Profile updates
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_patient_cannot_promote_themselves_via_profile_update(api):
    client, sessionmaker = api
    tok = token_for("promo-uuid", "promo@example.com")
    await client.get("/auth/me", headers=auth(tok))

    resp = await client.patch("/auth/me", json={"role": "admin"}, headers=auth(tok))
    assert resp.status_code == 200
    assert resp.json()["role"] == "patient"

    async with sessionmaker() as db:
        profile = (await db.execute(select(User).where(User.supabase_auth_id == "promo-uuid"))).scalar_one()
    assert profile.role == "patient"


@pytest.mark.asyncio
async def test_emergency_contact_must_be_e164(api):
    """Twilio is handed this number verbatim during a crisis."""
    client, _ = api
    tok = token_for("e164-uuid", "e164@example.com")
    await client.get("/auth/me", headers=auth(tok))

    bad = await client.patch("/auth/me", json={"emergency_contact_phone": "98765 43210"}, headers=auth(tok))
    assert bad.status_code == 422

    good = await client.patch("/auth/me", json={"emergency_contact_phone": "+919876543210"}, headers=auth(tok))
    assert good.status_code == 200
    assert good.json()["emergency_contact_configured"] is True
