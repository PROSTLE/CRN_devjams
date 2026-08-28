"""
routers/export.py — clinical PDF export. Fetches everything from the DB
live for the requested range, then calls services/pdf_service.py — this
router owns the DB access so pdf_service.py stays independently testable
against a fixture.
"""

import os
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from models.db_models import (
    ClinicalReport,
    ClinicianPatientLink,
    CrisisEvent,
    Session as SessionModel,
    SessionEvent,
    User,
)
from models.pydantic_schemas import ClinicalReportRequest
from services.pdf_service import generate_clinical_pdf
from utils.auth_utils import AuthedUser, get_current_user, require_role

router = APIRouter(prefix="/export", tags=["export"])

OUTPUT_DIR = os.environ.get("CRN_PDF_OUTPUT_DIR", "/tmp/crn_reports")
os.makedirs(OUTPUT_DIR, exist_ok=True)


@router.post("/clinical-pdf")
async def export_clinical_pdf(
    body: ClinicalReportRequest,
    user: AuthedUser = Depends(require_role("clinician", "admin")),
    db: AsyncSession = Depends(get_db),
):
    clinician_q = await db.execute(select(User).where(User.supabase_auth_id == user.user_id))
    clinician = clinician_q.scalar_one_or_none()
    if clinician is None:
        raise HTTPException(status_code=404, detail="Clinician profile not found")

    link_q = await db.execute(
        select(ClinicianPatientLink).where(
            and_(
                ClinicianPatientLink.clinician_id == clinician.id,
                ClinicianPatientLink.patient_id == body.patient_id,
                ClinicianPatientLink.active == True,  # noqa: E712
            )
        )
    )
    if link_q.scalar_one_or_none() is None:
        raise HTTPException(status_code=403, detail="No active clinician-patient link.")

    patient_q = await db.execute(select(User).where(User.id == body.patient_id))
    patient = patient_q.scalar_one_or_none()
    if patient is None or not patient.consent_clinician_access:
        raise HTTPException(status_code=403, detail="Patient has not consented to clinician access.")

    report_from = datetime.fromisoformat(body.report_from)
    report_to = datetime.fromisoformat(body.report_to)

    sessions_q = await db.execute(
        select(SessionModel).where(
            SessionModel.user_id == body.patient_id,
            SessionModel.started_at >= report_from,
            SessionModel.started_at <= report_to,
        ).order_by(SessionModel.started_at)
    )
    sessions = list(sessions_q.scalars())
    session_ids = [s.id for s in sessions]

    top_evidence = []
    suppression_events = []
    if session_ids:
        events_q = await db.execute(
            select(SessionEvent).where(SessionEvent.session_id.in_(session_ids))
        )
        events = list(events_q.scalars())
        confirmed = [e for e in events if e.event_type == "distortion" and e.classification_status == "confirmed" and e.evidence_quote]
        confirmed.sort(key=lambda e: e.severity or 0, reverse=True)
        for e in confirmed[:5]:
            top_evidence.append(
                {
                    "session_date": e.timestamp.date().isoformat() if e.timestamp else "",
                    "distortion_type": e.distortion_type,
                    "severity": e.severity or 0.0,
                    "evidence_quote": e.evidence_quote,
                }
            )
        for e in [ev for ev in events if ev.event_type == "suppression_event"]:
            suppression_events.append(
                {
                    "session_date": e.timestamp.date().isoformat() if e.timestamp else "",
                    "suppression_index": e.suppression_index_at_event or 0.0,
                    "clench_score": e.clench_score_at_event or 0.0,
                    "hrv_tension": e.hrv_tension_at_event or 0.0,
                    "fidget_score": e.fidget_score_at_event or 0.0,
                    "concurrent_transcript": e.transcript,
                }
            )

    crisis_q = await db.execute(select(CrisisEvent).where(CrisisEvent.session_id.in_(session_ids))) if session_ids else None
    crisis_by_type = {}
    if crisis_q is not None:
        for c in crisis_q.scalars():
            crisis_by_type[c.trigger_type] = crisis_by_type.get(c.trigger_type, 0) + 1

    trajectory_points = [
        {
            "resilience_score": s.cfc_output or 0.0,
            "crisis_triggered": s.crisis_triggered,
            "suppression_event_at_tick": s.suppression_events_count > 0,
        }
        for s in sessions
    ]

    session_dicts = [
        {
            "started_at_date": s.started_at.date().isoformat() if s.started_at else "",
            "primary_distortion": s.primary_distortion,
            "avg_suppression_index": s.avg_suppression_index,
            "delta2_R": s.delta2_R,
            "ended_at": s.ended_at,
            "is_baseline_period": s.is_baseline_period,
            "glove_connected": s.glove_connected,
            "suppression_events_count": s.suppression_events_count,
        }
        for s in sessions
    ]

    filename = f"crn_clinical_report_{body.patient_id}_{uuid.uuid4().hex[:8]}.pdf"
    output_path = os.path.join(OUTPUT_DIR, filename)

    result = generate_clinical_pdf(
        output_path=output_path,
        patient_name=patient.name,
        report_from=report_from,
        report_to=report_to,
        sessions=session_dicts,
        top_evidence_events=top_evidence,
        suppression_events=suppression_events,
        trajectory_points=trajectory_points,
        crisis_events_by_type=crisis_by_type,
        glove_enrolled=patient.glove_enrolled,
    )

    audit = ClinicalReport(
        clinician_id=clinician.id,
        patient_id=body.patient_id,
        report_from=report_from,
        report_to=report_to,
        session_count=len(sessions),
        pdf_storage_path=output_path,
        report_hash=result["content_hash"],
    )
    db.add(audit)
    await db.commit()

    return {"pdf_path": output_path, "content_hash": result["content_hash"], "session_count": len(sessions)}
