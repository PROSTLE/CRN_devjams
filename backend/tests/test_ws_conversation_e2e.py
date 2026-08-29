"""
tests/test_ws_conversation_e2e.py — a real WebSocket handshake, and the
bot's opening turn arriving on it.

Everything about the conversation was previously asserted only in pieces:
the greeting builder had unit coverage, Agent B had unit coverage, and
nothing checked that a connected client actually receives a turn. That is
precisely the gap the silent check-in fell through — every part worked and
none of them were joined up.

This drives the route through Starlette's real WebSocket transport, with
the database and the two slow external dependencies (TTS, Ollama)
substituted. Auth, ownership, session lookup, greeting generation,
persistence and the wire format are all real.
"""

import pytest
import pytest_asyncio
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from models.db_models import Base, Session as SessionModel, SessionEvent, User
from routers import websocket as ws_router
from utils.auth_utils import AuthedUser


@pytest_asyncio.fixture
async def wired(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    # The route uses AsyncSessionLocal directly rather than the get_db
    # dependency, so it is patched at the module it is looked up in.
    monkeypatch.setattr(ws_router, "AsyncSessionLocal", maker)

    async def fake_token(token):
        if token != "good-token":
            from fastapi import HTTPException

            raise HTTPException(status_code=401, detail="bad")
        return AuthedUser(user_id="auth-owner", role="patient", email="o@e.com", name="Asha Rao")

    monkeypatch.setattr(ws_router, "get_user_from_token", fake_token)

    # TTS is real but slow (~1s/turn) and its own tests cover it.
    class FakeTTS:
        audio_b64 = "QUJD"
        mime_type = "audio/wav"

    async def fake_synth(text):
        return FakeTTS()

    monkeypatch.setattr(ws_router.tts_service, "synthesize", fake_synth)

    async with maker() as db:
        owner = User(
            supabase_auth_id="auth-owner", name="Asha Rao", email="o@e.com",
            role="patient", cfc_session_count=0,
        )
        db.add(owner)
        await db.commit()
        await db.refresh(owner)
        session = SessionModel(user_id=owner.id, session_type="checkin")
        db.add(session)
        await db.commit()
        await db.refresh(session)
        session_id = session.id

    app = FastAPI()
    app.include_router(ws_router.router)
    yield TestClient(app), session_id, maker
    await engine.dispose()


def test_greeting_arrives_as_the_first_message(wired):
    """THE BUG: the session opened in silence. Step 1.7 was never called."""
    client, session_id, _ = wired
    with client.websocket_connect(
        f"/session/stream?session_id={session_id}&token=good-token"
    ) as ws:
        msg = ws.receive_json()

    assert msg["type"] == "question"
    assert msg["kind"] == "greeting"
    assert "Asha" in msg["text"]          # context-aware, per step 1.7
    assert msg["audio_available"] is True
    assert msg["audio_mime_type"] == "audio/wav"


def test_greeting_is_persisted_so_the_journal_can_replay_it(wired):
    """The conversation lives in session_events — no new table."""
    import asyncio

    client, session_id, maker = wired
    with client.websocket_connect(
        f"/session/stream?session_id={session_id}&token=good-token"
    ) as ws:
        ws.receive_json()

    async def read():
        async with maker() as db:
            rows = (
                await db.execute(
                    select(SessionEvent).where(SessionEvent.session_id == session_id)
                )
            ).scalars().all()
            return [(r.event_type, r.socratic_question) for r in rows]

    rows = asyncio.run(read())
    assert len(rows) == 1
    assert rows[0][0] == "socratic_question"
    assert "Asha" in rows[0][1]


def test_unauthenticated_handshake_is_refused(wired):
    client, session_id, _ = wired
    with pytest.raises(Exception):
        with client.websocket_connect(
            f"/session/stream?session_id={session_id}&token=wrong"
        ) as ws:
            ws.receive_json()


def test_someone_elses_session_is_refused(wired):
    """Ownership is checked before any data is streamed."""
    import asyncio

    client, _, maker = wired

    async def make_other_session():
        async with maker() as db:
            other = User(
                supabase_auth_id="auth-other", name="Other", email="x@e.com", role="patient"
            )
            db.add(other)
            await db.commit()
            await db.refresh(other)
            s = SessionModel(user_id=other.id, session_type="checkin")
            db.add(s)
            await db.commit()
            await db.refresh(s)
            return s.id

    other_session = asyncio.run(make_other_session())
    with pytest.raises(Exception):
        with client.websocket_connect(
            f"/session/stream?session_id={other_session}&token=good-token"
        ) as ws:
            ws.receive_json()
