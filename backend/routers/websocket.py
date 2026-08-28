"""
routers/websocket.py — WS /session/stream, the per-tick runtime loop
(Section 9). This is the file where every other service gets wired
together. Ordering within `_handle_audio_chunk_tick` is load-bearing —
see Section 9's numbered sequence and the comments inline below.

# ENVIRONMENT NOTE: this router has not been exercised against a live
# browser session (no real MediaPipe/Web Serial/mic client connected in
# this sandbox). The control flow is written to the letter of Section 9;
# treat it as structurally-reviewed, not integration-tested, until run
# against Phase 1's real three-stream deliverable.
"""

import asyncio
import logging
from collections import deque
from typing import Deque, Dict, Optional

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import select

from config import settings
from database import AsyncSessionLocal
from middleware.safety_gate import run_safety_gate_concurrently, CrisisResponseCoordinator
from models.db_models import (
    CfcTrajectoryLog,
    CrisisEvent,
    GloveTick,
    Session as SessionModel,
    SessionEvent,
    TensionTick,
    User,
)
from models.pydantic_schemas import AgentAOutput
from services import cfc_service, ollama_service, tts_service, twilio_service, whisper_service
from services.suppression_service import compute_tick

logger = logging.getLogger("crn.websocket")

router = APIRouter()


class SessionRuntimeState:
    """In-memory per-connection state. Nothing here is a substitute for
    persisted data — it's scratch state for the duration of one live
    session (recent pose/glove ticks, hidden state tensor, transcript
    context window, pending Ollama task handle for cancellation)."""

    def __init__(self, session_id: str, user_id: str, glove_connected: bool):
        self.session_id = session_id
        self.user_id = user_id
        self.glove_connected = glove_connected

        self.last_pose_values: Deque[float] = deque(maxlen=settings.POSE_SEND_SAMPLE_COUNT)
        self.last_glove_tick: Optional[dict] = None
        # Latest facial channel, or None when no face has been tracked. Never
        # carried forward once the face leaves frame — the client sends
        # face_detected=false and this goes back to None.
        self.last_face_tick: Optional[dict] = None

        self.transcript_context: Deque[str] = deque(maxlen=3)  # 3-segment window for Check A
        self.recent_agent_a_outputs: Deque[AgentAOutput] = deque(maxlen=settings.AGENT_B_CONTEXT_WINDOW)

        self.hidden_state = None
        # ONE runtime per session, not one per tick.
        #
        # This was previously constructed inside the per-tick handler, which
        # meant a freshly-initialised model every audio chunk. The hidden
        # state carried across ticks was therefore being fed into a DIFFERENT
        # network each time, making the whole continuous-time premise a no-op
        # while still emitting plausible-looking numbers.
        self.cfc: Optional["cfc_service.CfCRuntime"] = None
        self.resilience_prev: Optional[float] = None
        self.delta_r_prev: Optional[float] = None
        # The most recent second derivative available to Check B.
        #
        # The safety gate runs BEFORE the CfC step in the per-tick sequence,
        # so the current tick's value does not exist yet — the gate uses the
        # latest one, carried here. This was previously hard-coded to None at
        # the call site with a comment saying it would be populated later,
        # and it never was, which left the trajectory check permanently dead.
        # Seeded at session start from the last cfc_trajectory_log row so the
        # check is armed on the first tick, which is the point of a
        # PREDICTIVE check: it should be able to fire before the patient has
        # said anything alarming.
        self.delta2_r_last: Optional[float] = None
        # Highest-severity CONFIRMED classification so far. This is what the
        # journal and the clinical report call the session's primary
        # distortion, and nothing was ever computing it.
        self.primary_distortion: Optional[str] = None
        self.primary_severity: float = -1.0
        # The exact 5-element vector last fed to the CfC. Recorded so a
        # trajectory row can be audited against what the model actually saw,
        # and so ml/cfc_finetune.py can read real inputs back.
        self.last_input_vector: Optional[dict] = None
        self.session_gap_hours: Optional[float] = None  # set at session start from users.last_session_at

        self.pending_ollama_task: Optional[asyncio.Task] = None
        self.crisis_triggered = False

    async def kill_pending_ollama(self):
        if self.pending_ollama_task and not self.pending_ollama_task.done():
            self.pending_ollama_task.cancel()
            try:
                await self.pending_ollama_task
            except asyncio.CancelledError:
                pass


def _tension_pose_from_values(values) -> float:
    """
    Section 9's tension_pose is computed in the frontend worker
    (usePose.ts) from raw landmarks BEFORE it reaches this server — the
    WS payload for `tension_pose` is already the derived scalar (last 5
    values). Here we take the mean of the batch as the tick's tension_pose
    for this instant's suppression computation.
    """
    return sum(values) / len(values) if values else 0.0


async def _handle_tension_pose(state: SessionRuntimeState, values):
    for v in values:
        state.last_pose_values.append(v)


async def _handle_tension_glove(state: SessionRuntimeState, payload: dict):
    state.last_glove_tick = payload


async def _persist_glove_tick(db, state: SessionRuntimeState, tick_result, glove_payload: dict):
    if not state.glove_connected or glove_payload is None:
        return
    row = GloveTick(
        session_id=state.session_id,
        user_id=state.user_id,
        hrv_tension=glove_payload["hrv"],
        fidget_score=glove_payload["fidget"],
        clench_score=glove_payload["clench"],
        composite_glove_tension=glove_payload["composite"],
        bpm=glove_payload.get("bpm"),
        sdnn=glove_payload.get("sdnn"),
        tension_pose_concurrent=tick_result.tension_pose,
        suppression_index_at_tick=tick_result.suppression_index,
    )
    db.add(row)


async def _persist_tension_tick(db, state: SessionRuntimeState):
    if not state.last_pose_values:
        return
    values = list(state.last_pose_values)
    row = TensionTick(
        session_id=state.session_id,
        user_id=state.user_id,
        tension_values=values,
        mean_tension=sum(values) / len(values),
    )
    db.add(row)


async def _handle_audio_chunk_tick(ws: WebSocket, state: SessionRuntimeState, audio_bytes: bytes):
    """
    Section 9's numbered per-tick sequence, in order:
      1. transcribe, ack immediately
      2. compute merged_tension + suppression_index
      3. safety gate (concurrent) -> possible CRISIS_OVERRIDE, stop here if fired
      4. Agent A (validate incl. evidence-quote grounding), commit
      5. CfC step -> resilience_score, derivatives, cfc_update
      6. Agent B if confidence >= threshold
      7. persist session_events / glove_ticks / tension_ticks
    """
    # ---- Step 1 ----
    transcription = await whisper_service.transcribe_chunk(audio_bytes)
    await ws.send_json({"type": "transcript_ack", "transcript": transcription.transcript})
    state.transcript_context.append(transcription.transcript)

    # ---- Step 2 ----
    tension_pose = _tension_pose_from_values(list(state.last_pose_values))
    glove = state.last_glove_tick
    tick_result = compute_tick(
        tension_pose=tension_pose,
        hrv_tension=glove["hrv"] if glove else None,
        clench_score=glove["clench"] if glove else None,
        fidget_score=glove["fidget"] if glove else None,
        glove_connected=state.glove_connected,
    )

    async with AsyncSessionLocal() as db:
        # ---- Step 3 ----
        gate = await run_safety_gate_concurrently(
            context_segments=list(state.transcript_context),
            delta2_R=state.delta2_r_last,
            suppression_index=tick_result.suppression_index,
        )

        if gate.result.should_override and not state.crisis_triggered:
            state.crisis_triggered = True
            coordinator = _build_crisis_coordinator(ws, db, state)
            await coordinator.execute(gate.result, state.session_id, state.user_id)
            return  # Section 10 step 7: do not re-enter normal session mode

        # ---- Step 4 ----
        agent_a_result = await ollama_service.run_agent_a(
            transcript=transcription.transcript,
            merged_tension=tick_result.merged_tension,
            suppression_index=tick_result.suppression_index,
        )
        event = SessionEvent(
            session_id=state.session_id,
            user_id=state.user_id,
            event_type="distortion",
            transcript=transcription.transcript,
            utterance_duration_ms=transcription.duration_ms,
            classification_status=agent_a_result.classification_status,
            tension_pose_at_event=tick_result.tension_pose,
            glove_tension_at_event=tick_result.composite_glove_tension,
            hrv_tension_at_event=glove["hrv"] if glove else None,
            clench_score_at_event=glove["clench"] if glove else None,
            fidget_score_at_event=glove["fidget"] if glove else None,
            suppression_index_at_event=tick_result.suppression_index,
            safety_gate_check="passed",
        )
        if agent_a_result.output is not None:
            event.distortion_type = agent_a_result.output.primary_distortion
            event.severity = agent_a_result.output.severity
            event.confidence = agent_a_result.output.confidence
            event.evidence_quote = agent_a_result.output.evidence_quote
            event.secondary_distortion = agent_a_result.output.secondary_distortion
            await ws.send_json(
                {"type": "distortion", "primary": agent_a_result.output.primary_distortion, "severity": agent_a_result.output.severity}
            )
        db.add(event)  # THE epistemic commit boundary — Agent B only sees this after it is added/flushed

        if tick_result.suppression_check and tick_result.suppression_check.fired:
            supp_event = SessionEvent(
                session_id=state.session_id,
                user_id=state.user_id,
                event_type="suppression_event",
                tension_pose_at_event=tick_result.tension_pose,
                glove_tension_at_event=tick_result.composite_glove_tension,
                hrv_tension_at_event=glove["hrv"] if glove else None,
                clench_score_at_event=glove["clench"] if glove else None,
                fidget_score_at_event=glove["fidget"] if glove else None,
                suppression_index_at_event=tick_result.suppression_index,
                safety_gate_check="passed",
            )
            db.add(supp_event)
            await ws.send_json(
                {
                    "type": "suppression_event",
                    "suppression_index": tick_result.suppression_index,
                    "clench": glove["clench"],
                    "hrv": glove["hrv"],
                    "fidget": glove["fidget"],
                }
            )

        # ---- Step 5 ----
        user_q = await db.execute(select(User).where(User.id == state.user_id))
        profile = user_q.scalar_one_or_none()
        distortion_severity = agent_a_result.output.severity if agent_a_result.output else 0.0

        runtime = state.cfc
        if runtime is None:
            runtime = state.cfc = cfc_service.CfCRuntime(user_id=state.user_id)
        try:
            face = state.last_face_tick
            score, new_hidden = runtime.step(
                distortion_severity=distortion_severity,
                merged_tension=tick_result.merged_tension,
                session_gap_hours=state.session_gap_hours or 0.0,
                suppression_index=tick_result.suppression_index,
                composite_glove_tension=tick_result.composite_glove_tension,
                hidden_state=state.hidden_state,
                facial_tension=face.get("facial_tension") if face else None,
            )
            state.hidden_state = new_hidden
            derivatives = cfc_service.compute_derivatives(
                resilience_new=score,
                resilience_prev=state.resilience_prev,
                delta_r_prev=state.delta_r_prev,
                session_gap_hours=state.session_gap_hours,
            )
            state.resilience_prev = score
            state.delta_r_prev = derivatives.delta_R
            state.delta2_r_last = derivatives.delta2_R
            state.last_input_vector = {
                "distortion_severity": distortion_severity,
                "merged_tension": tick_result.merged_tension,
                "session_gap_hours": state.session_gap_hours or 0.0,
                "suppression_index": tick_result.suppression_index,
                "facial_tension": face.get("facial_tension") if face else None,
                "weights_source": runtime.weights_source,
            }
            await ws.send_json(
                {
                    "type": "cfc_update",
                    "resilience_score": score,
                    "delta_R": derivatives.delta_R,
                    "delta2_R": derivatives.delta2_R,
                    "suppression_index": tick_result.suppression_index,
                }
            )
        except ImportError:
            logger.warning("CfC runtime unavailable (ncps/torch not installed) — skipping cfc_update this tick.")

        # ---- Step 6 ----
        if agent_a_result.output is not None and agent_a_result.classification_status == "confirmed":
            state.recent_agent_a_outputs.append(agent_a_result.output)
            # Only CONFIRMED classifications count toward the session's
            # headline pattern; an 'uncertain' one is committed but excluded
            # from trend calculations (Section 11).
            if agent_a_result.output.severity > state.primary_severity:
                state.primary_severity = agent_a_result.output.severity
                state.primary_distortion = agent_a_result.output.primary_distortion

            async def _run_agent_b():
                return await ollama_service.run_agent_b(agent_a_result.output, list(state.recent_agent_a_outputs))

            state.pending_ollama_task = asyncio.create_task(_run_agent_b())
            try:
                b_output = await state.pending_ollama_task
            except asyncio.CancelledError:
                b_output = None
            if b_output is not None:
                tts_result = await tts_service.synthesize(b_output.question)
                event.socratic_question = b_output.question
                await ws.send_json({"type": "question", "text": b_output.question, "audio_b64": tts_result.audio_b64})

        # ---- Step 7 ----
        await _persist_session_model_fields(db, state)
        await _persist_tension_tick(db, state)
        await _persist_glove_tick(db, state, tick_result, glove)
        await db.commit()


async def _persist_session_model_fields(db, state: SessionRuntimeState) -> None:
    """Write the model's per-session outputs onto the `sessions` row.

    WHY THIS IS PER-TICK RATHER THAN AT SESSION END.
    `POST /session/end` reads these fields to build the `cfc_trajectory_log`
    entry, and the client calls it before this WebSocket finishes closing.
    Writing them in the socket's teardown would therefore land after the row
    that needs them had already been written.

    Until this existed, `sessions.cfc_output`, `delta_R`, `delta2_R`,
    `cfc_input_vector`, `primary_distortion` and `distortion_severity` were
    read in four places and written in none. Every trajectory row recorded a
    resilience of 0.0, the patient journal showed a null score, the clinician
    trajectory graph was empty, and the trajectory safety check had nothing
    to seed from. None of it raised an error — the columns simply stayed
    NULL and every reader fell back to a default.
    """
    if state.resilience_prev is None:
        return
    session_q = await db.execute(select(SessionModel).where(SessionModel.id == state.session_id))
    session = session_q.scalar_one_or_none()
    if session is None:
        return

    session.cfc_output = state.resilience_prev
    session.delta_R = state.delta_r_prev
    session.delta2_R = state.delta2_r_last
    if state.primary_distortion is not None:
        session.primary_distortion = state.primary_distortion
        session.distortion_severity = state.primary_severity
    session.cfc_input_vector = state.last_input_vector


def _build_crisis_coordinator(ws: WebSocket, db, state: SessionRuntimeState) -> CrisisResponseCoordinator:
    async def kill_pending_ollama():
        await state.kill_pending_ollama()

    async def push_ws_message(msg: dict):
        await ws.send_json(msg)

    async def force_route_frontend():
        await ws.send_json({"type": "CRISIS_OVERRIDE_ROUTE", "route": "/emergency"})

    async def start_countdown_and_wait_cancel(seconds: int) -> bool:
        # The countdown UI itself lives client-side (EmergencyMode.tsx);
        # here we just wait for either a cancel message or the timeout.
        try:
            msg = await asyncio.wait_for(ws.receive_json(), timeout=seconds)
            return msg.get("type") == "crisis_cancel"
        except asyncio.TimeoutError:
            return False

    async def fire_twilio_sms(trigger_type, suppression_active, suppression_index):
        user_q = await db.execute(select(User).where(User.id == state.user_id))
        profile = user_q.scalar_one_or_none()
        if profile is None or not profile.emergency_contact_phone:
            logger.error("No emergency contact configured for user %s — cannot dispatch SMS.", state.user_id)
            return None
        return await twilio_service.fire_crisis_sms(
            to_phone_e164=profile.emergency_contact_phone,
            contact_name=profile.emergency_contact_name,
            patient_first_name_or_generic=profile.name.split(" ")[0] if profile.name else "the patient",
            suppression_active=suppression_active,
        )

    async def write_crisis_event(session_id, user_id, gate_result, cancelled, twilio_result):
        user_q = await db.execute(select(User).where(User.id == user_id))
        profile = user_q.scalar_one_or_none()
        crisis = CrisisEvent(
            user_id=user_id,
            session_id=session_id,
            trigger_type=gate_result.trigger_type,
            trigger_detail={
                "lexical_phrase": gate_result.lexical.match.phrase if gate_result.lexical.fired else None,
                "lexical_category": gate_result.lexical.match.category if gate_result.lexical.fired else None,
                "delta2_R": gate_result.trajectory.delta2_R,
            },
            suppression_index_at_trigger=gate_result.suppression_cooccurrence.suppression_index,
            suppression_active_at_trigger=gate_result.suppression_cooccurrence.fired,
            contact_name=profile.emergency_contact_name if profile else None,
            contact_phone=profile.emergency_contact_phone if profile else None,
            cancelled=cancelled,
            twilio_sid=twilio_result.sid if twilio_result else None,
            twilio_status=twilio_result.status if twilio_result else None,
            alert_message_text=twilio_result.message_text if twilio_result else None,
            resilience_at_trigger=state.resilience_prev,
            emergency_services_alerted=False,  # Section 2: system never contacts emergency services directly
        )
        db.add(crisis)

        session_q = await db.execute(select(SessionModel).where(SessionModel.id == session_id))
        session = session_q.scalar_one_or_none()
        if session:
            session.crisis_triggered = True
        await db.commit()

    return CrisisResponseCoordinator(
        kill_pending_ollama=kill_pending_ollama,
        push_ws_message=push_ws_message,
        force_route_frontend=force_route_frontend,
        start_countdown_and_wait_cancel=start_countdown_and_wait_cancel,
        fire_twilio_sms=fire_twilio_sms,
        write_crisis_event=write_crisis_event,
    )


@router.websocket("/session/stream")
async def session_stream(ws: WebSocket, session_id: str, glove_connected: bool = False):
    await ws.accept()
    state = SessionRuntimeState(session_id=session_id, user_id="", glove_connected=glove_connected)

    async with AsyncSessionLocal() as db:
        session_q = await db.execute(select(SessionModel).where(SessionModel.id == session_id))
        session = session_q.scalar_one_or_none()
        if session is None:
            await ws.close(code=4404)
            return
        state.user_id = session.user_id
        session.glove_connected = glove_connected
        await db.commit()

        user_q = await db.execute(select(User).where(User.id == session.user_id))
        profile = user_q.scalar_one_or_none()
        if profile and profile.last_session_at and session.started_at:
            gap = (session.started_at - profile.last_session_at).total_seconds() / 3600.0
            state.session_gap_hours = gap if gap > 0 else None

        # Arm Check B from the last recorded trajectory point, so the
        # predictive check can fire on the first tick of a session rather
        # than only after two ticks have gone by inside it.
        traj_q = await db.execute(
            select(CfcTrajectoryLog)
            .where(CfcTrajectoryLog.user_id == session.user_id)
            .order_by(CfcTrajectoryLog.session_number.desc())
            .limit(1)
        )
        last_traj = traj_q.scalar_one_or_none()
        if last_traj is not None and last_traj.delta2_R is not None:
            state.delta2_r_last = last_traj.delta2_R
            state.delta_r_prev = last_traj.delta_R
            state.resilience_prev = last_traj.resilience_score

        # RESUME THE LONGITUDINAL HIDDEN STATE.
        #
        # Section 12's whole premise is a model that never resets between
        # sessions. That was not implemented: `users.cfc_hidden_state_blob`
        # was written to the schema, given save/load helpers, and then never
        # read or written by the runtime — so every session silently started
        # from a zero state and the "longitudinal" claim was cosmetic.
        state.cfc = cfc_service.CfCRuntime(user_id=session.user_id)
        if profile is not None and profile.cfc_hidden_state_blob:
            try:
                state.hidden_state = state.cfc.load_hidden_state(profile.cfc_hidden_state_blob)
                logger.info(
                    "Resumed CfC hidden state for user %s (weights: %s).",
                    session.user_id,
                    state.cfc.weights_source,
                )
            except Exception as exc:  # noqa: BLE001
                # A corrupt blob must not take the session down, but it must
                # not be silently swallowed either: starting fresh changes
                # what every subsequent score means.
                logger.error(
                    "Could not deserialise the stored hidden state for user %s (%s). "
                    "Starting this session from a fresh state — its trajectory is "
                    "NOT continuous with previous sessions.",
                    session.user_id,
                    exc,
                )
                state.hidden_state = None

    try:
        while True:
            msg = await ws.receive()
            if "text" in msg and msg["text"] is not None:
                import json
                payload = json.loads(msg["text"])
                if payload["type"] == "tension_pose":
                    await _handle_tension_pose(state, payload["values"])
                elif payload["type"] == "face_landmarks":
                    # Derived scalars only — never landmarks, never an image.
                    state.last_face_tick = payload if payload.get("face_detected") else None
                elif payload["type"] == "tension_glove":
                    if not state.glove_connected:
                        logger.warning("Received tension_glove tick but glove_connected=False for this session — ignoring.")
                        continue
                    await _handle_tension_glove(state, payload)
            elif "bytes" in msg and msg["bytes"] is not None:
                await _handle_audio_chunk_tick(ws, state, msg["bytes"])
                if state.crisis_triggered:
                    break
    except WebSocketDisconnect:
        logger.info("Session %s WebSocket disconnected.", session_id)
    finally:
        # PERSIST THE HIDDEN STATE.
        #
        # This has to happen here rather than in POST /session/end: the live
        # tensor only exists inside this connection, and the REST endpoint has
        # no access to it. Without this the next session resumes from whatever
        # was last stored, which was nothing.
        await _persist_hidden_state(state)


async def _persist_hidden_state(state: SessionRuntimeState) -> None:
    if state.cfc is None or state.hidden_state is None:
        return
    try:
        blob = state.cfc.save_hidden_state(state.hidden_state)
    except Exception as exc:  # noqa: BLE001
        logger.error("Could not serialise the hidden state for user %s: %s", state.user_id, exc)
        return
    try:
        async with AsyncSessionLocal() as db:
            user_q = await db.execute(select(User).where(User.id == state.user_id))
            profile = user_q.scalar_one_or_none()
            if profile is None:
                return
            profile.cfc_hidden_state_blob = blob
            await db.commit()
            logger.info("Persisted CfC hidden state for user %s (%d bytes).", state.user_id, len(blob))
    except Exception as exc:  # noqa: BLE001
        logger.error("Could not persist the hidden state for user %s: %s", state.user_id, exc)
