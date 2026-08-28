"""
routers/session.py — REST endpoints bracketing a session. The live
per-tick loop itself runs over the WebSocket (routers/websocket.py);
these two endpoints only handle session creation and the end-of-session
aggregation/persistence sequence specified in Section 9.
"""

import statistics
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import get_db
from models.db_models import Session as SessionModel, SessionEvent, GloveTick, User, CfcTrajectoryLog
from models.pydantic_schemas import SessionStartRequest, SessionEndRequest
from services.pattern_service import recompute_pattern_summary
from utils.auth_utils import AuthedUser, get_current_user

router = APIRouter(prefix="/session", tags=["session"])


def _avg(values: List[Optional[float]]) -> Optional[float]:
    clean = [v for v in values if v is not None]
    return statistics.mean(clean) if clean else None


@router.post("/start")
async def start_session(
    body: SessionStartRequest,
    user: AuthedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    profile_q = await db.execute(select(User).where(User.supabase_auth_id == user.user_id))
    profile = profile_q.scalar_one_or_none()
    if profile is None:
        raise HTTPException(status_code=404, detail="No CRN profile row for this user.")

    is_baseline = profile.cfc_session_count < settings.CFC_BASELINE_SESSION_COUNT

    session = SessionModel(
        user_id=profile.id,
        session_type=body.session_type,
        is_baseline_period=is_baseline,
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)
    return {"session_id": session.id, "is_baseline_period": is_baseline}


@router.post("/end")
async def end_session(
    body: SessionEndRequest,
    user: AuthedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Implements Section 9's "On session end" sequence exactly:
      - compute + store all session-level averages
      - persist final CfC hidden state (handled by the caller of this
        endpoint via services/cfc_service.CfCRuntime — the blob itself is
        passed in by the WS handler that owns the live hidden state, not
        recomputed here, since this endpoint has no access to the live
        in-memory hidden state tensor)
      - increment cfc_session_count
      - set glove_enrolled=True only if THIS session had glove_connected=True
      - recompute the 14-day pattern_summaries window
      - write one cfc_trajectory_log row
    """
    session_q = await db.execute(select(SessionModel).where(SessionModel.id == body.session_id))
    session = session_q.scalar_one_or_none()
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")

    profile_q = await db.execute(select(User).where(User.id == session.user_id))
    profile = profile_q.scalar_one_or_none()

    tension_q = await db.execute(
        select(SessionEvent.tension_pose_at_event).where(SessionEvent.session_id == session.id)
    )
    tension_values = [row[0] for row in tension_q.all()]

    glove_rows_q = await db.execute(select(GloveTick).where(GloveTick.session_id == session.id))
    glove_rows = list(glove_rows_q.scalars())

    session.ended_at = datetime.now(timezone.utc)
    if session.started_at:
        session.duration_seconds = int((session.ended_at - session.started_at).total_seconds())
    session.avg_tension_pose = _avg(tension_values)
    session.user_reflection = body.user_reflection

    if session.glove_connected and glove_rows:
        session.avg_glove_tension = _avg([g.composite_glove_tension for g in glove_rows])
        session.avg_hrv_tension = _avg([g.hrv_tension for g in glove_rows])
        session.avg_clench_score = _avg([g.clench_score for g in glove_rows])
        session.avg_fidget_score = _avg([g.fidget_score for g in glove_rows])
        session.avg_bpm = _avg([float(g.bpm) if g.bpm is not None else None for g in glove_rows])
        session.avg_sdnn = _avg([g.sdnn for g in glove_rows])
        session.avg_suppression_index = _avg([g.suppression_index_at_tick for g in glove_rows])
    else:
        # No glove-derived fields written for a session with no glove —
        # they remain NULL, per Section 0.1 / 19.
        pass

    merged_q = await db.execute(
        select(SessionEvent.tension_pose_at_event, SessionEvent.glove_tension_at_event).where(
            SessionEvent.session_id == session.id
        )
    )
    merged_rows = merged_q.all()
    merged_values = []
    for pose, glove in merged_rows:
        if pose is None:
            continue
        if session.glove_connected and glove is not None:
            merged_values.append(0.5 * pose + 0.5 * glove)
        else:
            merged_values.append(pose)
    session.avg_merged_tension = _avg(merged_values)

    supp_events_q = await db.execute(
        select(SessionEvent).where(
            SessionEvent.session_id == session.id, SessionEvent.event_type == "suppression_event"
        )
    )
    session.suppression_events_count = len(list(supp_events_q.scalars()))

    if profile is not None:
        profile.cfc_session_count += 1
        profile.last_session_at = session.ended_at
        if session.glove_connected:
            profile.glove_enrolled = True
        if profile.cfc_session_count > settings.CFC_BASELINE_SESSION_COUNT:
            profile.population_prior_applied = False

        trajectory_log = CfcTrajectoryLog(
            user_id=profile.id,
            session_id=session.id,
            session_number=profile.cfc_session_count,
            resilience_score=session.cfc_output or 0.0,
            delta_R=session.delta_R,
            delta2_R=session.delta2_R,
            session_gap_hours=None,  # computed live during the WS loop; not recomputed here
            is_baseline=session.is_baseline_period,
            input_vector=session.cfc_input_vector,
            suppression_index=session.avg_suppression_index,
        )
        db.add(trajectory_log)

    await db.commit()

    if profile is not None:
        summary = await recompute_pattern_summary(db, profile.id)
        # Caller (a background job or this same request) is responsible
        # for upserting this into pattern_summaries — kept as a discrete
        # step so tests can assert on `summary` directly.
        return {
            "session_id": session.id,
            "avg_merged_tension": session.avg_merged_tension,
            "avg_suppression_index": session.avg_suppression_index,
            "suppression_events_count": session.suppression_events_count,
            "pattern_summary_preview": summary.__dict__,
        }

    return {"session_id": session.id}
