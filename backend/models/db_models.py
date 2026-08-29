"""
models/db_models.py — SQLAlchemy 2.0 async models mirroring Section 5.

Dev target: SQLite + aiosqlite. Prod target: Supabase PostgreSQL + RLS.
Field names are kept EXACT to the source schema so Pydantic schemas and
frontend TypeScript types stay in sync without a translation layer.

Portability notes (SQLite dev vs Postgres prod):
  - UUID primary keys are stored as String(36) here for SQLite
    compatibility; the Postgres DDL (docs/schema.sql) uses native UUID.
  - JSONB columns use SQLAlchemy's JSON type, which maps to TEXT+json
    on SQLite and native JSONB on Postgres.
  - FLOAT[] columns (tension_values, last_3_delta2R) use JSON-encoded
    lists here; Postgres DDL uses ARRAY(Float).
  - BYTEA (cfc_hidden_state_blob) uses LargeBinary.

Row Level Security (Postgres only, see docs/schema.sql):
  - patients see only their own rows
  - clinicians see patient rows only where clinician_patient_links.active
    = TRUE AND users.consent_clinician_access = TRUE
  - glove_ticks follows the exact same policy shape as tension_ticks
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    Index,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def gen_uuid() -> str:
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=gen_uuid)
    supabase_auth_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)  # 'patient'|'clinician'|'admin'

    emergency_contact_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    emergency_contact_phone: Mapped[str | None] = mapped_column(String(20), nullable=True)  # E.164
    emergency_contact_relation: Mapped[str | None] = mapped_column(String(64), nullable=True)

    consent_clinician_access: Mapped[bool] = mapped_column(Boolean, default=False)

    cfc_hidden_state_blob: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    cfc_session_count: Mapped[int] = mapped_column(Integer, default=0)
    last_session_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    population_prior_applied: Mapped[bool] = mapped_column(Boolean, default=True)
    glove_enrolled: Mapped[bool] = mapped_column(Boolean, default=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ClinicianPatientLink(Base):
    __tablename__ = "clinician_patient_links"
    __table_args__ = (UniqueConstraint("clinician_id", "patient_id", name="uq_clinician_patient"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=gen_uuid)
    clinician_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    patient_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    linked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Session(Base):
    __tablename__ = "sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=gen_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    session_type: Mapped[str] = mapped_column(String(20), default="checkin")  # 'checkin'|'extended'|'crisis_recovery'

    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)

    avg_tension_pose: Mapped[float | None] = mapped_column(Float, nullable=True)

    glove_connected: Mapped[bool] = mapped_column(Boolean, default=False)
    avg_glove_tension: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_hrv_tension: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_clench_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_fidget_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_bpm: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_sdnn: Mapped[float | None] = mapped_column(Float, nullable=True)

    avg_merged_tension: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_suppression_index: Mapped[float | None] = mapped_column(Float, nullable=True)
    suppression_events_count: Mapped[int] = mapped_column(Integer, default=0)

    primary_distortion: Mapped[str | None] = mapped_column(String(40), nullable=True)
    distortion_severity: Mapped[float | None] = mapped_column(Float, nullable=True)

    cfc_input_vector: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    cfc_output: Mapped[float | None] = mapped_column(Float, nullable=True)
  # Stored lower-case. An unquoted identifier in Postgres DDL is folded to
    # lower case, but SQLAlchemy emits any mixed-case name QUOTED — so a column
    # declared `delta_R` looks for "delta_R" and never matches the `delta_r`
    # the DDL in docs/schema.sql actually creates. The Python attribute keeps
    # the spec's Section 12 naming; only the storage name changes.
    delta_R: Mapped[float | None] = mapped_column("delta_r", Float, nullable=True)
    delta2_R: Mapped[float | None] = mapped_column("delta2_r", Float, nullable=True)

    is_baseline_period: Mapped[bool] = mapped_column(Boolean, default=False)
    crisis_triggered: Mapped[bool] = mapped_column(Boolean, default=False)

    user_reflection: Mapped[str | None] = mapped_column(Text, nullable=True)
    session_metadata: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # browser_ua, mediapipe_version, whisper_model, glove_firmware_ver


Index("ix_sessions_user_started", Session.user_id, Session.started_at.desc())


class SessionEvent(Base):
    __tablename__ = "session_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=gen_uuid)
    session_id: Mapped[str] = mapped_column(String(36), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    event_type: Mapped[str] = mapped_column(String(24), nullable=False)
    # 'utterance'|'distortion'|'crisis_flag'|'tension_spike'|'socratic_question'|'suppression_event'

    transcript: Mapped[str | None] = mapped_column(Text, nullable=True)
    utterance_duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)

    distortion_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    severity: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    evidence_quote: Mapped[str | None] = mapped_column(String(500), nullable=True)
    secondary_distortion: Mapped[str | None] = mapped_column(String(40), nullable=True)
    classification_status: Mapped[str | None] = mapped_column(String(16), nullable=True)  # 'confirmed'|'uncertain'|'failed'

    socratic_question: Mapped[str | None] = mapped_column(Text, nullable=True)

    tension_pose_at_event: Mapped[float | None] = mapped_column(Float, nullable=True)
    glove_tension_at_event: Mapped[float | None] = mapped_column(Float, nullable=True)
    hrv_tension_at_event: Mapped[float | None] = mapped_column(Float, nullable=True)
    clench_score_at_event: Mapped[float | None] = mapped_column(Float, nullable=True)
    fidget_score_at_event: Mapped[float | None] = mapped_column(Float, nullable=True)
    suppression_index_at_event: Mapped[float | None] = mapped_column(Float, nullable=True)

    safety_gate_check: Mapped[str | None] = mapped_column(String(24), nullable=True)
    # 'passed'|'lexical_flag'|'trajectory_flag'|'lexical_with_suppression'


Index("ix_session_events_type", SessionEvent.event_type)
Index("ix_session_events_distortion", SessionEvent.distortion_type)


class TensionTick(Base):
    """Pose channel only."""
    __tablename__ = "tension_ticks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=gen_uuid)
    session_id: Mapped[str] = mapped_column(String(36), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    tick_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    tension_values: Mapped[list | None] = mapped_column(JSON, nullable=True)  # FLOAT[], last 5 pose readings
    mean_tension: Mapped[float | None] = mapped_column(Float, nullable=True)


Index("ix_tension_ticks_session", TensionTick.session_id)
Index("ix_tension_ticks_tick_at", TensionTick.tick_at)


class GloveTick(Base):
    """Physiological channel — separate table for write efficiency.
    A session with no glove simply has NO ROWS here (never NULL rows)."""
    __tablename__ = "glove_ticks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=gen_uuid)
    session_id: Mapped[str] = mapped_column(String(36), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    tick_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    # NOT NULL when a row exists — a session with no glove has no rows.
    hrv_tension: Mapped[float] = mapped_column(Float, nullable=False)
    fidget_score: Mapped[float] = mapped_column(Float, nullable=False)
    clench_score: Mapped[float] = mapped_column(Float, nullable=False)
    composite_glove_tension: Mapped[float] = mapped_column(Float, nullable=False)

    bpm: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sdnn: Mapped[float | None] = mapped_column(Float, nullable=True)

    tension_pose_concurrent: Mapped[float | None] = mapped_column(Float, nullable=True)
    suppression_index_at_tick: Mapped[float | None] = mapped_column(Float, nullable=True)


Index("ix_glove_ticks_session", GloveTick.session_id)
Index("ix_glove_ticks_tick_at", GloveTick.tick_at)


class CrisisEvent(Base):
    __tablename__ = "crisis_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=gen_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    session_id: Mapped[str] = mapped_column(String(36), ForeignKey("sessions.id"), nullable=False)
    triggered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    trigger_type: Mapped[str] = mapped_column(String(24), nullable=False)
    # 'lexical'|'trajectory'|'both'|'lexical_with_suppression'
    trigger_detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    suppression_index_at_trigger: Mapped[float | None] = mapped_column(Float, nullable=True)
    suppression_active_at_trigger: Mapped[bool] = mapped_column(Boolean, default=False)

    contact_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    contact_phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    twilio_sid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    twilio_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    twilio_fired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    alert_message_text: Mapped[str | None] = mapped_column(Text, nullable=True)

    cancelled: Mapped[bool] = mapped_column(Boolean, default=False)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancel_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)

    false_alarm: Mapped[bool] = mapped_column(Boolean, default=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by: Mapped[str | None] = mapped_column(String(36), nullable=True)

    last_3_delta2R: Mapped[list | None] = mapped_column("last_3_delta2r", JSON, nullable=True)  # FLOAT[]
    resilience_at_trigger: Mapped[float | None] = mapped_column(Float, nullable=True)
    sessions_trend_label: Mapped[str | None] = mapped_column(String(40), nullable=True)

    emergency_services_alerted: Mapped[bool] = mapped_column(Boolean, default=False)


class CfcTrajectoryLog(Base):
    __tablename__ = "cfc_trajectory_log"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=gen_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    session_id: Mapped[str] = mapped_column(String(36), ForeignKey("sessions.id"), nullable=False)
    logged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    session_number: Mapped[int] = mapped_column(Integer, nullable=False)
    resilience_score: Mapped[float] = mapped_column(Float, nullable=False)
  # Stored lower-case. An unquoted identifier in Postgres DDL is folded to
    # lower case, but SQLAlchemy emits any mixed-case name QUOTED — so a column
    # declared `delta_R` looks for "delta_R" and never matches the `delta_r`
    # the DDL in docs/schema.sql actually creates. The Python attribute keeps
    # the spec's Section 12 naming; only the storage name changes.
    delta_R: Mapped[float | None] = mapped_column("delta_r", Float, nullable=True)
    delta2_R: Mapped[float | None] = mapped_column("delta2_r", Float, nullable=True)
    session_gap_hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_baseline: Mapped[bool] = mapped_column(Boolean, default=False)
    input_vector: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    suppression_index: Mapped[float | None] = mapped_column(Float, nullable=True)  # denormalized for fast querying


class ClinicalReport(Base):
    """Audit log."""
    __tablename__ = "clinical_reports"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=gen_uuid)
    clinician_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    patient_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    report_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    report_to: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    session_count: Mapped[int] = mapped_column(Integer, nullable=False)
    pdf_storage_path: Mapped[str] = mapped_column(String(512), nullable=False)
    report_hash: Mapped[str] = mapped_column(String(128), nullable=False)


class PatternSummary(Base):
    """Rolling 14-day window."""
    __tablename__ = "pattern_summaries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=gen_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    top_distortion_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    distortion_frequency: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # {distortion_type: count}
    avg_severity: Mapped[float | None] = mapped_column(Float, nullable=True)
    session_count: Mapped[int] = mapped_column(Integer, default=0)

    avg_suppression_index: Mapped[float | None] = mapped_column(Float, nullable=True)
    suppression_event_count: Mapped[int] = mapped_column(Integer, default=0)

    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
