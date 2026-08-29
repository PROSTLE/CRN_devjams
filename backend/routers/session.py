"""
routers/session.py — REST endpoints bracketing a session. The live
per-tick loop itself runs over the WebSocket (routers/websocket.py);
these two endpoints only handle session creation and the end-of-session
aggregation/persistence sequence specified in Section 9.
"""

import statistics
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
from utils.profile_utils import get_or_create_profile, require_profile
from utils.time_utils import as_utc, utcnow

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
    # First check-in after signing up: Supabase has the identity, CRN does
    # not have the profile yet. Provisioning it here is what makes "Begin
    # check-in" work for a new user — this lookup used to 404 and no code
    # path anywhere could create the row it wanted.
    profile = await get_or_create_profile(db, user)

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
    # OWNERSHIP. This route used to look the session up by id alone and
    # never read `user` at all, so any account could end, aggregate over
    # and write a reflection onto any other patient's session by guessing
    # its id — and would get that session's averages back in the response.
    # A session belonging to someone else is reported as absent, not
    # forbidden, so ids cannot be probed for existence.
    profile = await require_profile(db, user)
    session_q = await db.execute(
        select(SessionModel).where(
            SessionModel.id == body.session_id,
            SessionModel.user_id == profile.id,
        )
    )
    session = session_q.scalar_one_or_none()
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")

    # Ending twice would double-increment cfc_session_count and write a
    # second trajectory row for one session, corrupting the longitudinal
    # record the CfC model reads back (Section 12).
    if session.ended_at is not None:
        raise HTTPException(status_code=409, detail="Session has already ended.")

    tension_q = await db.execute(
        select(SessionEvent.tension_pose_at_event).where(SessionEvent.session_id == session.id)
    )
    tension_values = [row[0] for row in tension_q.all()]

    glove_rows_q = await db.execute(select(GloveTick).where(GloveTick.session_id == session.id))
    glove_rows = list(glove_rows_q.scalars())

    session.ended_at = utcnow()
    if session.started_at:
        session.duration_seconds = int(
            (session.ended_at - as_utc(session.started_at)).total_seconds()
        )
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

    profile.cfc_session_count += 1
    profile.last_session_at = session.ended_at
    if session.glove_connected:
        profile.glove_enrolled = True
    if profile.cfc_session_count > settings.CFC_BASELINE_SESSION_COUNT:
        profile.population_prior_applied = False

    # A session the model never scored records NO resilience, not zero.
    # `cfc_trajectory_log.resilience_score` is NOT NULL and this used to
    # coalesce a missing output to 0.0 — the minimum possible resilience —
    # which then fed the trend line, the clinician graph and Check B's seed
    # as though a patient had been measured at rock bottom. Section 0.4:
    # never round up a clinical claim, and "we have a number" is one.
    resilience_available = session.cfc_output is not None
    if resilience_available:
        db.add(
            CfcTrajectoryLog(
                user_id=profile.id,
                session_id=session.id,
                session_number=profile.cfc_session_count,
                resilience_score=session.cfc_output,
                delta_R=session.delta_R,
                delta2_R=session.delta2_R,
                session_gap_hours=None,  # computed live during the WS loop; not recomputed here
                is_baseline=session.is_baseline_period,
                input_vector=session.cfc_input_vector,
                suppression_index=session.avg_suppression_index,
            )
        )

    await db.commit()

    summary = await recompute_pattern_summary(db, profile.id)
    # Caller (a background job or this same request) is responsible
    # for upserting this into pattern_summaries — kept as a discrete
    # step so tests can assert on `summary` directly.
    return {
        "session_id": session.id,
        "avg_merged_tension": session.avg_merged_tension,
        "avg_suppression_index": session.avg_suppression_index,
        "suppression_events_count": session.suppression_events_count,
        "resilience_score": session.cfc_output,
        "resilience_available": resilience_available,
        "pattern_summary_preview": summary.__dict__,
    }
