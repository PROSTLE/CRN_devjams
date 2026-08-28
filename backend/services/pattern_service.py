"""
services/pattern_service.py — recomputes the rolling 14-day
pattern_summaries window (Section 5/9) at session end.

Only 'confirmed' classification_status events count toward
distortion_frequency / avg_severity trend numbers — 'uncertain' events
are excluded from trend calculations per Section 11 (still stored, just
not trended), and 'failed' events (rejected evidence-quote grounding,
etc.) never reach session_events at all.
"""

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.db_models import SessionEvent, GloveTick, Session as SessionModel


PATTERN_WINDOW_DAYS = 14


@dataclass
class PatternSummaryResult:
    window_start: datetime
    window_end: datetime
    top_distortion_type: Optional[str]
    distortion_frequency: dict
    avg_severity: Optional[float]
    session_count: int
    avg_suppression_index: Optional[float]
    suppression_event_count: int


async def recompute_pattern_summary(db: AsyncSession, user_id: str) -> PatternSummaryResult:
    window_end = datetime.now(timezone.utc)
    window_start = window_end - timedelta(days=PATTERN_WINDOW_DAYS)

    sessions_q = await db.execute(
        select(SessionModel).where(
            SessionModel.user_id == user_id,
            SessionModel.started_at >= window_start,
            SessionModel.started_at <= window_end,
        )
    )
    sessions: List[SessionModel] = list(sessions_q.scalars())
    session_ids = [s.id for s in sessions]

    distortion_counter: Counter = Counter()
    severities: List[float] = []
    suppression_event_count = 0
    suppression_indices: List[float] = []

    if session_ids:
        events_q = await db.execute(
            select(SessionEvent).where(SessionEvent.session_id.in_(session_ids))
        )
        events: List[SessionEvent] = list(events_q.scalars())
        for e in events:
            if e.event_type == "distortion" and e.classification_status == "confirmed":
                if e.distortion_type:
                    distortion_counter[e.distortion_type] += 1
                if e.severity is not None:
                    severities.append(e.severity)
            if e.event_type == "suppression_event":
                suppression_event_count += 1
            if e.suppression_index_at_event is not None:
                suppression_indices.append(e.suppression_index_at_event)

    top_distortion = distortion_counter.most_common(1)[0][0] if distortion_counter else None
    avg_severity = sum(severities) / len(severities) if severities else None
    avg_suppression = sum(suppression_indices) / len(suppression_indices) if suppression_indices else None

    return PatternSummaryResult(
        window_start=window_start,
        window_end=window_end,
        top_distortion_type=top_distortion,
        distortion_frequency=dict(distortion_counter),
        avg_severity=avg_severity,
        session_count=len(sessions),
        avg_suppression_index=avg_suppression,
        suppression_event_count=suppression_event_count,
    )
