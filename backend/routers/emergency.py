"""
routers/emergency.py — the emergency contact has NO platform login
(Section 2). This router intentionally exposes almost nothing: only an
internal endpoint clinicians/admins can use to mark a fired crisis event
as resolved or a false alarm, for audit purposes. There is no
patient-data-exposing endpoint here for the emergency contact themselves
— they only ever receive the one SMS (services/twilio_service.py).
"""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from models.db_models import CrisisEvent
from utils.auth_utils import AuthedUser, get_current_user
from utils.profile_utils import require_profile_role

router = APIRouter(prefix="/emergency", tags=["emergency"])


class ResolveCrisisRequest(BaseModel):
    crisis_event_id: str
    false_alarm: bool
    resolution_note: str | None = None


@router.post("/resolve")
async def resolve_crisis_event(
    body: ResolveCrisisRequest,
    user: AuthedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Stored role, not the token claim. See routers/clinician.py.
    resolver = await require_profile_role(db, user, "clinician", "admin")
    crisis_q = await db.execute(select(CrisisEvent).where(CrisisEvent.id == body.crisis_event_id))
    crisis = crisis_q.scalar_one_or_none()
    if crisis is None:
        raise HTTPException(status_code=404, detail="Crisis event not found")

    crisis.resolved_at = datetime.now(timezone.utc)
    # The CRN profile id, matching every other user reference in this
    # schema. Storing the raw Supabase auth id here made this the one
    # column that pointed at a different identity space than the rest.
    crisis.resolved_by = resolver.id
    crisis.false_alarm = body.false_alarm
    if body.resolution_note:
        detail = crisis.trigger_detail or {}
        detail["resolution_note"] = body.resolution_note
        crisis.trigger_detail = detail

    await db.commit()
    return {"crisis_event_id": crisis.id, "resolved": True}
