"""
routers/clinician.py — clinician dashboard data. Every query here must
be additionally gated on consent_clinician_access + an active
clinician_patient_links row (Section 5/14), mirroring the Postgres RLS
policy shape so the SQLite dev path enforces the same rule at the
application layer.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from models.db_models import ClinicianPatientLink, Session as SessionModel, User
from utils.auth_utils import AuthedUser, get_current_user
from utils.profile_utils import require_profile_role

router = APIRouter(prefix="/clinician", tags=["clinician"])


async def _assert_consented_link(db: AsyncSession, clinician_profile_id: str, patient_id: str) -> User:
    link_q = await db.execute(
        select(ClinicianPatientLink).where(
            and_(
                ClinicianPatientLink.clinician_id == clinician_profile_id,
                ClinicianPatientLink.patient_id == patient_id,
                ClinicianPatientLink.active == True,  # noqa: E712
            )
        )
    )
    link = link_q.scalar_one_or_none()
    if link is None:
        raise HTTPException(status_code=403, detail="No active clinician-patient link.")

    patient_q = await db.execute(select(User).where(User.id == patient_id))
    patient = patient_q.scalar_one_or_none()
    if patient is None or not patient.consent_clinician_access:
        raise HTTPException(status_code=403, detail="Patient has not consented to clinician access.")
    return patient


@router.get("/patients")
async def list_patients(
    user: AuthedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Authorized on the STORED role, not the token's claim, and in one call
    # rather than a role check followed by a separate profile lookup. Whether
    # someone is a clinician is an administrative fact about the deployment;
    # re-deriving it per request from whatever a token happens to carry means
    # two sources of truth for the same question.
    clinician = await require_profile_role(db, user, "clinician", "admin")

    links_q = await db.execute(
        select(ClinicianPatientLink).where(
            ClinicianPatientLink.clinician_id == clinician.id, ClinicianPatientLink.active == True  # noqa: E712
        )
    )
    links = list(links_q.scalars())
    patient_ids = [l.patient_id for l in links]
    if not patient_ids:
        return {"patients": []}

    patients_q = await db.execute(select(User).where(User.id.in_(patient_ids)))
    patients = [p for p in patients_q.scalars() if p.consent_clinician_access]
    return {
        "patients": [
            {"id": p.id, "name": p.name, "glove_enrolled": p.glove_enrolled, "cfc_session_count": p.cfc_session_count}
            for p in patients
        ]
    }


@router.get("/patients/{patient_id}/dashboard")
async def patient_dashboard(
    patient_id: str,
    user: AuthedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Authorized on the STORED role, not the token's claim, and in one call
    # rather than a role check followed by a separate profile lookup. Whether
    # someone is a clinician is an administrative fact about the deployment;
    # re-deriving it per request from whatever a token happens to carry means
    # two sources of truth for the same question.
    clinician = await require_profile_role(db, user, "clinician", "admin")

    await _assert_consented_link(db, clinician.id, patient_id)

    sessions_q = await db.execute(
        select(SessionModel).where(SessionModel.user_id == patient_id).order_by(SessionModel.started_at)
    )
    sessions = list(sessions_q.scalars())

    return {
        "patient_id": patient_id,
        "session_heatmap": [
            {
                "session_id": s.id,
                "date": s.started_at.date().isoformat() if s.started_at else None,
                "primary_distortion": s.primary_distortion,
                "avg_suppression_index": s.avg_suppression_index,
                "glove_connected": s.glove_connected,
            }
            for s in sessions
        ],
        "trajectory": [
            {"date": s.started_at.date().isoformat() if s.started_at else None, "resilience_score": s.cfc_output}
            for s in sessions
        ],
        "suppression_summary": {
            "avg_suppression_index": _avg([s.avg_suppression_index for s in sessions]),
            "total_events": sum(s.suppression_events_count for s in sessions),
        },
    }


def _avg(values):
    clean = [v for v in values if v is not None]
    return sum(clean) / len(clean) if clean else None
