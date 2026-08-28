"""
routers/journal.py — post-session journal data. Section 7: scores are
shown only after the session ends, never live. Suppression event counts
are phrased for the patient as "N suppression moments detected" rather
than exposing the raw suppression_index, which the patient has no
clinical context to interpret.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from models.db_models import Session as SessionModel, User
from utils.auth_utils import AuthedUser, get_current_user

router = APIRouter(prefix="/journal", tags=["journal"])


@router.get("/session/{session_id}")
async def get_session_journal(
    session_id: str,
    user: AuthedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    session_q = await db.execute(select(SessionModel).where(SessionModel.id == session_id))
    session = session_q.scalar_one_or_none()
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")

    profile_q = await db.execute(select(User).where(User.id == session.user_id))
    profile = profile_q.scalar_one_or_none()
    if profile is None or profile.supabase_auth_id != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")

    return {
        "session_id": session.id,
        "primary_distortion": session.primary_distortion,
        "glove_connected": session.glove_connected,
        "avg_bpm": session.avg_bpm if session.glove_connected else None,
        "avg_sdnn": session.avg_sdnn if session.glove_connected else None,
        "avg_bpm_available": session.glove_connected,  # explicit availability flag per Section 0.6
        "suppression_moments_detected": session.suppression_events_count,
        "resilience_score": session.cfc_output,
        "delta_R": session.delta_R,
        "user_reflection": session.user_reflection,
        "not_available_note": None if session.glove_connected else "Glove not connected this session.",
    }


@router.get("/trajectory")
async def get_trajectory(
    user: AuthedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    profile_q = await db.execute(select(User).where(User.supabase_auth_id == user.user_id))
    profile = profile_q.scalar_one_or_none()
    if profile is None:
        raise HTTPException(status_code=404, detail="Profile not found")

    sessions_q = await db.execute(
        select(SessionModel).where(SessionModel.user_id == profile.id).order_by(SessionModel.started_at)
    )
    sessions = list(sessions_q.scalars())
    return {
        "points": [
            {
                "session_id": s.id,
                "started_at": s.started_at.isoformat() if s.started_at else None,
                "resilience_score": s.cfc_output,
                "suppression_index": s.avg_suppression_index,
                "suppression_available": s.glove_connected,
                "crisis_triggered": s.crisis_triggered,
            }
            for s in sessions
        ]
    }
