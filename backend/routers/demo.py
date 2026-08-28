"""
routers/demo.py — the demo-mode signal route.

ISOLATION IS THE POINT OF THIS FILE
-----------------------------------
This module deliberately imports NO database layer:

    no `database`, no `models.db_models`, no session factory, no ORM.

That omission is the enforcement mechanism for Section 0.3 ("never blend
synthetic data with real data"), exactly as `ml/cfc_train.py` uses the
same trick for the synthetic pretraining set.
`tests/test_demo_isolation.py` parses this file's AST and fails the build
if a DB import ever appears here. If you find yourself needing to persist
something from a demo run, that is the signal that it should not be a
demo run.

WHAT IS REAL HERE
-----------------
The maths. `suppression_service.compute_tick` and `services.cfc_service`
are the same code objects the live `/session/stream` loop calls. The
suppression detector is never told which scenario is running, so when it
fires in the demo it is because the four Section 8 conditions actually
held on that tick.

WHAT IS SIMULATED
-----------------
The inputs, and only the inputs. Every frame emitted carries
`synthetic: true` and `source: "demo_signal_service"`.

WHAT IS ABSENT
--------------
Demo mode runs no Whisper, no Ollama, no safety gate and no Twilio.

The check-in and clinician demos serve SCRIPTED content from
`services/demo_narrative_service.py` — a hand-written conversation and a
hand-built cohort. Nothing is transcribed and no model is asked to
classify anything; the classifications shown are illustrative of the
pipeline's shape.

The safety gate is never driven from here. The scripted content contains
no crisis utterance, and the emergency screen is reachable only as an
explicit, labelled preview that touches no dispatch code path. A demo
that appeared to message someone's emergency contact is the one thing in
this system that must never look real. The gate itself is exercised by
`tests/test_safety_gate.py` against explicit constructed inputs.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Optional

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from config import settings
from services import cfc_service
from services.demo_narrative_service import (
    DEMO_SESSION_SECONDS,
    demo_dashboard,
    demo_journal,
    demo_patients,
    demo_turns,
)
from services.demo_signal_service import (
    DEFAULT_SCENARIO,
    DemoSignalGenerator,
    list_scenarios,
    tick_to_payload,
)
from services.suppression_service import compute_tick

logger = logging.getLogger("crn.demo")

router = APIRouter(prefix="/demo", tags=["demo"])


@router.get("/scenarios")
async def get_scenarios():
    """Scenario catalogue plus everything the frontend needs to label the
    mode honestly. `banner` is served from config so the wording cannot
    drift between the API and the UI."""
    return {
        "enabled": settings.DEMO_MODE_ENABLED,
        "banner": settings.DEMO_BANNER_TEXT,
        "default_scenario": DEFAULT_SCENARIO,
        "tick_interval_ms": settings.DEMO_TICK_INTERVAL_MS,
        "nominal_session_gap_hours": settings.DEMO_NOMINAL_SESSION_GAP_HOURS,
        "scenarios": list_scenarios(),
        "thresholds": {
            # Sent so the demo UI can draw the threshold lines on its
            # charts from the single source of truth (config.py) rather
            # than a second hard-coded copy in the frontend (Section 0.5).
            "suppression_fidget_max": settings.SUPPRESSION_FIDGET_MAX,
            "suppression_clench_min": settings.SUPPRESSION_CLENCH_MIN,
            "suppression_hrv_min": settings.SUPPRESSION_HRV_MIN,
            "suppression_pose_max": settings.SUPPRESSION_POSE_MAX,
            "tau_routing_threshold": settings.CFC_SUPPRESSION_TAU_ROUTING_THRESHOLD,
        },
        "not_included": [
            "Whisper transcription (the demo transcript is scripted, not heard)",
            "Ollama / Llama-3-8B (the demo classifications are scripted, not inferred)",
            "The safety gate and any Twilio dispatch",
        ],
        "not_included_reason": (
            "Demo mode runs the real suppression detector and the real CfC over "
            "simulated signals, and plays a scripted conversation past them. No "
            "speech is transcribed and no model is asked to classify anything. "
            "The safety gate is never driven: the scripted content contains no "
            "crisis utterance, and the emergency screen is reachable only as an "
            "explicit, labelled preview that touches no dispatch code path. A "
            "demo that appeared to message someone's emergency contact is the "
            "one thing here that must never look real."
        ),
    }


class _DemoCfC:
    """Lazily-instantiated CfC runtime shared across demo connections.

    If torch/ncps are not installed the demo still runs — it just reports
    `resilience_available: false` and says why, rather than substituting a
    plausible-looking number (Section 0.1 applies to model outputs as much
    as to sensor values).
    """

    def __init__(self):
        self._runtime: Optional[cfc_service.CfCRuntime] = None
        self._unavailable_reason: Optional[str] = None

    def get(self) -> Optional[cfc_service.CfCRuntime]:
        if self._runtime is not None:
            return self._runtime
        if self._unavailable_reason is not None:
            return None
        try:
            runtime = cfc_service.CfCRuntime()
            runtime._ensure_loaded()  # surface an ImportError here, not mid-stream
            if not runtime.is_trained:
                # Demo mode may simulate its inputs, but it must not quietly
                # present a random network's output as the real model's.
                logger.error("Demo CfC loaded UNTRAINED weights — resilience output is meaningless.")
            self._runtime = runtime
            return runtime
        except Exception as exc:  # noqa: BLE001 - reported to the client verbatim
            self._unavailable_reason = f"{type(exc).__name__}: {exc}"
            logger.warning("Demo CfC unavailable: %s", self._unavailable_reason)
            return None

    @property
    def reason(self) -> Optional[str]:
        return self._unavailable_reason


_demo_cfc = _DemoCfC()


@router.websocket("/stream")
async def demo_stream(
    ws: WebSocket,
    scenario: str = DEFAULT_SCENARIO,
    seed: Optional[int] = None,
):
    """Stream simulated telemetry, run the real suppression detector and
    the real CfC over it, and push the results.

    Client -> server messages (all optional):
        {"type": "set_scenario", "scenario": "<key>"}  switch mid-stream
        {"type": "pause"} / {"type": "resume"}
    """
    await ws.accept()

    if not settings.DEMO_MODE_ENABLED:
        await ws.send_json({"type": "demo_disabled", "reason": "DEMO_MODE_ENABLED is false"})
        await ws.close(code=4403)
        return

    try:
        generator = DemoSignalGenerator(scenario=scenario, seed=seed)
    except ValueError as exc:
        await ws.send_json({"type": "error", "error": str(exc)})
        await ws.close(code=4400)
        return

    runtime = _demo_cfc.get()

    await ws.send_json(
        {
            "type": "demo_hello",
            "synthetic": True,
            "source": "demo_signal_service",
            "banner": settings.DEMO_BANNER_TEXT,
            "scenario": generator.scenario.key,
            "scenario_label": generator.scenario.label,
            "scenario_description": generator.scenario.description,
            "tick_interval_ms": settings.DEMO_TICK_INTERVAL_MS,
            # Simulated stand-in for the firmware's CALIBRATE line.
            "calibration_baselines": generator.calibration_baselines(),
            "resilience_available": runtime is not None,
            "resilience_unavailable_reason": _demo_cfc.reason,
            # What weights are actually running, so the UI can say so rather
            # than implying a trained model when there is none.
            "weights_source": runtime.weights_source if runtime else None,
            "session_gap_hours_is_nominal": True,
            "nominal_session_gap_hours": settings.DEMO_NOMINAL_SESSION_GAP_HOURS,
        }
    )

    paused = False
    hidden_state = None
    resilience_prev: Optional[float] = None
    delta_r_prev: Optional[float] = None
    suppression_events = 0

    async def _drain_client_messages():
        """Read control messages without blocking the tick loop."""
        nonlocal paused, generator, hidden_state, resilience_prev, delta_r_prev, suppression_events
        while True:
            payload = await ws.receive_json()
            kind = payload.get("type")
            if kind == "pause":
                paused = True
            elif kind == "resume":
                paused = False
            elif kind == "set_scenario":
                try:
                    generator = DemoSignalGenerator(scenario=payload.get("scenario", DEFAULT_SCENARIO), seed=seed)
                except ValueError as exc:
                    await ws.send_json({"type": "error", "error": str(exc)})
                    continue
                # A scenario switch is a new run: the CfC hidden state and
                # the derivative history belong to the previous trace and
                # carrying them across would misrepresent both.
                hidden_state = None
                resilience_prev = None
                delta_r_prev = None
                suppression_events = 0
                await ws.send_json(
                    {
                        "type": "scenario_changed",
                        "synthetic": True,
                        "scenario": generator.scenario.key,
                        "scenario_label": generator.scenario.label,
                        "scenario_description": generator.scenario.description,
                    }
                )

    reader = asyncio.create_task(_drain_client_messages())

    try:
        while True:
            await asyncio.sleep(settings.DEMO_TICK_INTERVAL_MS / 1000.0)
            if paused:
                continue

            tick = generator.next_tick()

            # --- REAL detector, real code path, simulated inputs ---------
            result = compute_tick(
                tension_pose=tick.tension_pose,
                hrv_tension=tick.hrv,
                clench_score=tick.clench,
                fidget_score=tick.fidget,
                glove_connected=True,  # a simulated glove IS "connected" to this simulated stream
            )

            fired = bool(result.suppression_check and result.suppression_check.fired)
            if fired:
                suppression_events += 1

            tau_modulator = cfc_service.compute_suppression_aware_tau_modulator(
                result.merged_tension,
                result.composite_glove_tension,
                result.suppression_index,
            )
            tau_routed_to_glove = tau_modulator == result.composite_glove_tension and (
                result.suppression_index is not None
                and result.suppression_index > settings.CFC_SUPPRESSION_TAU_ROUTING_THRESHOLD
            )

            frame = {
                "type": "demo_tick",
                **tick_to_payload(tick),
                "merged_tension": round(result.merged_tension, 4),
                "suppression_index": round(result.suppression_index, 4)
                if result.suppression_index is not None
                else None,
                "suppression_fired": fired,
                "suppression_events_total": suppression_events,
                "compute_ms": round(result.compute_ms, 4),
                "within_compute_budget": result.within_budget,
                "tau_modulator": round(tau_modulator, 4),
                "tau_scaled": round(cfc_service.apply_tau_scale(tau_modulator), 4),
                "tau_routed_to_glove_channel": tau_routed_to_glove,
                # Per-condition breakdown, so the UI can show WHICH of the
                # four conditions is satisfied at any moment rather than
                # only the boolean outcome.
                "conditions": {
                    "fidget_below_max": tick.fidget < settings.SUPPRESSION_FIDGET_MAX,
                    "clench_above_min": tick.clench > settings.SUPPRESSION_CLENCH_MIN,
                    "hrv_above_min": tick.hrv > settings.SUPPRESSION_HRV_MIN,
                    "pose_below_max": tick.tension_pose < settings.SUPPRESSION_POSE_MAX,
                },
                "resilience_score": None,
                "delta_R": None,
                "delta2_R": None,
            }

            if runtime is not None:
                # Demo mode has no previous real session, so there is no
                # measured gap. The nominal cadence is passed instead and
                # flagged as nominal in demo_hello — see config.py.
                gap = settings.DEMO_NOMINAL_SESSION_GAP_HOURS
                score, hidden_state = runtime.step(
                    distortion_severity=0.0,  # no transcript in demo mode -> no classification
                    merged_tension=result.merged_tension,
                    session_gap_hours=gap,
                    suppression_index=result.suppression_index,
                    composite_glove_tension=result.composite_glove_tension,
                    hidden_state=hidden_state,
                )
                derivatives = cfc_service.compute_derivatives(
                    resilience_new=score,
                    resilience_prev=resilience_prev,
                    delta_r_prev=delta_r_prev,
                    session_gap_hours=gap,
                )
                resilience_prev = score
                delta_r_prev = derivatives.delta_R
                frame["resilience_score"] = round(score, 4)
                frame["delta_R"] = derivatives.delta_R
                frame["delta2_R"] = derivatives.delta2_R
                frame["weights_source"] = runtime.weights_source
                frame["distortion_severity_note"] = (
                    "0.0 — demo mode runs no transcript and no classifier, "
                    "so there is no distortion severity to feed the model."
                )

            await ws.send_json(frame)

    except WebSocketDisconnect:
        logger.info("Demo stream disconnected.")
    finally:
        reader.cancel()

# ---------------------------------------------------------------------------
# Demo check-in and demo clinician surfaces
#
# Same isolation rules as the signal stream: no database, nothing persisted,
# every payload marked synthetic.
# ---------------------------------------------------------------------------


@router.get("/session/script")
async def demo_session_script():
    """The scripted check-in, as data.

    Returned whole rather than streamed so the client can show the whole
    conversation afterwards. Timing is driven client-side from `at_seconds`.
    """
    return {
        "synthetic": True,
        "source": "demo_narrative_service",
        "banner": settings.DEMO_BANNER_TEXT,
        "duration_seconds": DEMO_SESSION_SECONDS,
        "turns": demo_turns(),
        "agent_a_confidence_threshold": settings.AGENT_A_CONFIDENCE_COMMIT_THRESHOLD,
        "agent_b_invoke_threshold": settings.AGENT_B_INVOKE_CONFIDENCE_THRESHOLD,
        "note": (
            "Scripted content. No speech was transcribed and no model was asked "
            "to classify anything — these are illustrative of the pipeline's "
            "shape. Every evidence_quote is still a verbatim substring of its "
            "own transcript line, checked at import."
        ),
    }


@router.get("/journal")
async def demo_journal_view(suppression_events: int = 3, resilience: float | None = 0.52):
    return demo_journal(suppression_events=suppression_events, resilience=resilience)


@router.get("/clinician/patients")
async def demo_clinician_patients():
    return {"synthetic": True, "source": "demo_narrative_service", "patients": demo_patients()}


@router.get("/clinician/patients/{patient_id}/dashboard")
async def demo_clinician_dashboard(patient_id: str):
    try:
        return demo_dashboard(patient_id)
    except KeyError:
        return {"error": f"Unknown demo patient {patient_id!r}"}
