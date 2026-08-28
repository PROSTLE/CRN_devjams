"""
main.py — CRN FastAPI app entrypoint.

Async throughout, per Section 4: "the safety gate must never queue
behind a slow LLM call." The WebSocket route handles its own per-tick
concurrency (routers/websocket.py); this file just wires routers + dev
DB bring-up.
"""

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from database import init_db
from routers import auth, session, websocket, journal, clinician, export, emergency, demo, clientconfig

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("crn.main")

app = FastAPI(
    title="CRN — Cognitive Resilience Nexus",
    description=(
        "Local-first, multimodal clinical decision-support system. "
        "CRN observes, structures, and communicates — it does not diagnose "
        "or treat, and is not a medical device."
    ),
    version="2.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],  # Vite dev server
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(session.router)
app.include_router(websocket.router)
app.include_router(journal.router)
app.include_router(clinician.router)
app.include_router(export.router)
app.include_router(emergency.router)
# Demo mode. Isolated by construction: routers/demo.py imports no DB layer
# and nothing it produces is persisted (Section 0.3). See that module's
# docstring and tests/test_demo_isolation.py.
app.include_router(demo.router)
# Non-secret display/computation constants, so the browser reads its
# thresholds from config.py instead of keeping a second copy (Section 0.5).
app.include_router(clientconfig.router)


@app.on_event("startup")
async def on_startup():
    # Dev convenience only — see database.py docstring for the Supabase
    # production migration path (Postgres DDL + RLS in docs/schema.sql).
    await init_db()
    logger.info("CRN backend started. Dev DB initialized.")


@app.get("/health")
async def health():
    return {"status": "ok", "positioning": "decision-support tool, not a medical device"}
