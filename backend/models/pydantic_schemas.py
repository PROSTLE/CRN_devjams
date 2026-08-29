"""
models/pydantic_schemas.py — WS protocol (Section 9) + REST payload schemas.

Field names and shapes are reproduced exactly from Section 9 so the
frontend TypeScript types (frontend/src/lib/websocket.ts) and these
models never drift. Literal["..."] is used for `type` discriminators so
FastAPI/uvicorn validation rejects any unrecognized message type rather
than silently accepting an invented one — this is deliberate: Section 6
says the firmware/frontend must not invent additional message types, and
this is where that constraint is enforced at the wire boundary.
"""

from typing import List, Literal, Optional, Union

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Client -> Server
# ---------------------------------------------------------------------------

class TensionPoseMessage(BaseModel):
    type: Literal["tension_pose"] = "tension_pose"
    values: List[float] = Field(..., min_length=5, max_length=5)


class TensionGloveMessage(BaseModel):
    type: Literal["tension_glove"] = "tension_glove"
    hrv: float
    fidget: float
    clench: float
    composite: float
    bpm: int
    sdnn: float


class AudioChunkMessage(BaseModel):
    type: Literal["audio_chunk"] = "audio_chunk"
    data: bytes  # binary frame; represented here for schema completeness —
    # actual WS binary frames bypass JSON encoding, see routers/websocket.py


ClientMessage = Union[TensionPoseMessage, TensionGloveMessage, AudioChunkMessage]


# ---------------------------------------------------------------------------
# Server -> Client
# ---------------------------------------------------------------------------

class QuestionMessage(BaseModel):
    type: Literal["question"] = "question"
    text: str
    audio_b64: str


class DistortionMessage(BaseModel):
    type: Literal["distortion"] = "distortion"
    primary: str
    severity: float


class SuppressionEventMessage(BaseModel):
    type: Literal["suppression_event"] = "suppression_event"
    suppression_index: float
    clench: float
    hrv: float
    fidget: float


class CrisisOverrideMessage(BaseModel):
    type: Literal["CRISIS_OVERRIDE"] = "CRISIS_OVERRIDE"
    trigger: Literal["lexical", "trajectory", "both", "lexical_with_suppression"]
    suppression_active: bool
    suppression_index: Optional[float] = None


class CfcUpdateMessage(BaseModel):
    type: Literal["cfc_update"] = "cfc_update"
    resilience_score: float
    delta_R: Optional[float] = None
    delta2_R: Optional[float] = None
    suppression_index: Optional[float] = None


class TranscriptAckMessage(BaseModel):
    type: Literal["transcript_ack"] = "transcript_ack"
    transcript: str


ServerMessage = Union[
    QuestionMessage,
    DistortionMessage,
    SuppressionEventMessage,
    CrisisOverrideMessage,
    CfcUpdateMessage,
    TranscriptAckMessage,
]


# ---------------------------------------------------------------------------
# Agent A / Agent B contracts (Section 11)
# ---------------------------------------------------------------------------

CBT_DISTORTIONS = Literal[
    "all_or_nothing",
    "catastrophizing",
    "overgeneralization",
    "mental_filter",
    "disqualifying_positive",
    "mind_reading",
    "fortune_telling",
    "magnification_minimization",
    "emotional_reasoning",
    "should_statements",
    "labeling",
    "personalization",
]


class AgentAOutput(BaseModel):
    primary_distortion: CBT_DISTORTIONS
    severity: float = Field(ge=0.0, le=1.0)
    evidence_quote: str = Field(min_length=1, max_length=500)
    confidence: float = Field(ge=0.0, le=1.0)
    secondary_distortion: Optional[CBT_DISTORTIONS] = None


class AgentBOutput(BaseModel):
    question: str = Field(..., description="Single Socratic question, <=30 words, ends in '?'")


# ---------------------------------------------------------------------------
# REST payloads
# ---------------------------------------------------------------------------

class SessionStartRequest(BaseModel):
    session_type: Literal["checkin", "extended", "crisis_recovery"] = "checkin"


class SessionEndRequest(BaseModel):
    session_id: str
    user_reflection: Optional[str] = None


class ProfileUpdateRequest(BaseModel):
    """The fields a patient may change on their own profile.

    `role` is absent by design, and unknown keys are dropped rather than
    rejected (pydantic's default) — so a request carrying `role: admin`
    succeeds and changes nothing, instead of failing in a way that tells a
    prober the field exists. Role is an administrative fact about the
    deployment; nothing a user sends can move it.

    Everything is Optional and only supplied fields are written, so a PATCH
    of one field cannot null out the others.
    """

    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    emergency_contact_name: Optional[str] = Field(default=None, max_length=255)
    # E.164, because Twilio is handed this string verbatim during a crisis
    # (Section 10). A number that only looks right locally — "98765 43210" —
    # is rejected here rather than at the moment it is needed most.
    emergency_contact_phone: Optional[str] = Field(default=None, pattern=r"^\+[1-9]\d{7,14}$")
    emergency_contact_relation: Optional[str] = Field(default=None, max_length=64)
    consent_clinician_access: Optional[bool] = None


class ClinicalReportRequest(BaseModel):
    patient_id: str
    report_from: str  # ISO date
    report_to: str  # ISO date
