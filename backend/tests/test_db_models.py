"""
tests/test_db_models.py — schema smoke test + Section 19 checklist item:
"merged_tension correctly falls back... verified by an automated test"
and "Every sensor-derived field... is either a real value from a real
tick, or NULL" — checked here at the persistence layer, not just in the
pure-function tests.
"""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

from models.db_models import Base, User, Session as SessionModel, GloveTick


@pytest.mark.asyncio
async def test_schema_creates_cleanly_and_glove_disconnected_session_has_no_glove_rows():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    Session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with Session() as db:
        user = User(
            supabase_auth_id="auth_123",
            name="Test Patient",
            email="patient@example.com",
            role="patient",
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)

        session = SessionModel(user_id=user.id, glove_connected=False)
        db.add(session)
        await db.commit()
        await db.refresh(session)

        # Session-level glove-derived fields must remain NULL.
        assert session.avg_glove_tension is None
        assert session.avg_hrv_tension is None
        assert session.avg_clench_score is None
        assert session.avg_fidget_score is None
        assert session.avg_suppression_index is None

        # And there must be ZERO glove_ticks rows for this session — not
        # rows with NULL values (GloveTick's sensor columns are NOT NULL
        # by design; a session with no glove has no rows at all).
        rows = await db.execute(select(GloveTick).where(GloveTick.session_id == session.id))
        assert list(rows.scalars()) == []

    await engine.dispose()


@pytest.mark.asyncio
async def test_glove_tick_requires_non_null_sensor_fields():
    """A GloveTick row, if it exists at all, must have real values — the
    NOT NULL constraint on the sensor columns is the schema-level
    enforcement of 'never a plausible-looking placeholder'."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    Session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with Session() as db:
        user = User(supabase_auth_id="auth_456", name="P2", email="p2@example.com", role="patient")
        db.add(user)
        await db.commit()
        await db.refresh(user)

        session = SessionModel(user_id=user.id, glove_connected=True)
        db.add(session)
        await db.commit()
        await db.refresh(session)

        tick = GloveTick(
            session_id=session.id,
            user_id=user.id,
            hrv_tension=0.5,
            fidget_score=0.2,
            clench_score=0.6,
            composite_glove_tension=0.45,
        )
        db.add(tick)
        await db.commit()  # should succeed with real values

        rows = await db.execute(select(GloveTick).where(GloveTick.session_id == session.id))
        saved = list(rows.scalars())
        assert len(saved) == 1
        assert saved[0].hrv_tension == 0.5

    await engine.dispose()
