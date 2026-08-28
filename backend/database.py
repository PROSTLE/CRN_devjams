"""
database.py — async engine/session factory.

Dev: SQLite + aiosqlite (config.settings.DATABASE_URL default).
Prod: point CRN_DATABASE_URL at Supabase PostgreSQL, e.g.
  postgresql+asyncpg://<user>:<pass>@<host>:5432/postgres
RLS policies for the Postgres target live in docs/schema.sql — SQLAlchemy
itself does not manage RLS; it's applied via the Postgres DDL directly.
"""

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from config import settings
from models.db_models import Base

engine = create_async_engine(settings.DATABASE_URL, echo=False, future=True)
AsyncSessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def init_db():
    """Dev convenience: create tables from the SQLAlchemy models directly.
    In production against Supabase, use the Postgres DDL in
    docs/schema.sql (with RLS policies) via Supabase migrations instead —
    this function is for local SQLite bring-up only."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def get_db():
    async with AsyncSessionLocal() as session:
        yield session
