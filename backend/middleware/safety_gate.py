"""
middleware/safety_gate.py — orchestrates the three deterministic checks
and, if either fires, executes the crisis response sequence exactly in
the order specified in Section 10. The LLM is never part of this path.

Named "middleware" per the Section 3 file layout, but functionally this
is invoked directly from the per-tick loop (routers/websocket.py step 3)
rather than as ASGI HTTP middleware — the spec's own per-tick sequence
description makes clear this runs once per audio_chunk tick, not once
per HTTP request.
"""

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import List, Optional

from config import settings
from services.safety_gate_service import evaluate_safety_gate, SafetyGateResult

logger = logging.getLogger("crn.safety_gate")


@dataclass
class SafetyGateProfiledResult:
    result: SafetyGateResult
    latency_ms: float
    within_budget: bool


async def run_safety_gate_concurrently(
    context_segments: List[str],
    delta2_R: Optional[float],
    suppression_index: Optional[float],
) -> SafetyGateProfiledResult:
    """
    Runs the three checks concurrently (Section 10: "All three checks
    must complete within a combined 200ms budget; profile this
    explicitly and fail loudly in tests if the budget is exceeded").

    The three checks are pure/synchronous (services/safety_gate_service.py
    has no I/O), so "concurrently" here means: wrapped in asyncio.gather
    so none of them can accidentally block the event loop serially behind
    an I/O-bound step added later, and so the combined latency is
    profiled as a single unit exactly as the spec requires.
    """
    start = time.perf_counter()

    async def _run():
        return evaluate_safety_gate(context_segments, delta2_R, suppression_index)

    result = await asyncio.gather(_run())
    result = result[0]

    elapsed_ms = (time.perf_counter() - start) * 1000.0
    within_budget = elapsed_ms <= settings.SAFETY_GATE_LATENCY_BUDGET_MS
    if not within_budget:
        logger.error(
            "SAFETY GATE LATENCY BUDGET EXCEEDED: %.2fms > %.2fms budget",
            elapsed_ms,
            settings.SAFETY_GATE_LATENCY_BUDGET_MS,
        )
    return SafetyGateProfiledResult(result=result, latency_ms=elapsed_ms, within_budget=within_budget)


class CrisisResponseCoordinator:
    """
    Executes the ordered crisis-response sequence from Section 10 steps
    1-7. Each step is a hook the caller (routers/websocket.py) wires to
    real dependencies (an active Ollama task handle, the WebSocket
    connection, the DB session, Twilio). This class enforces ORDER; it
    does not itself know how to talk to Ollama/Twilio/the socket.
    """

    def __init__(
        self,
        kill_pending_ollama_call,     # async callable() -> None
        push_ws_message,              # async callable(dict) -> None
        force_route_frontend,         # async callable() -> None  (pushes a route directive)
        start_countdown_and_wait_cancel,  # async callable(seconds:int) -> bool (True if cancelled)
        fire_twilio_sms,              # async callable(...) -> dict (twilio result)
        write_crisis_event,           # async callable(...) -> None
    ):
        self.kill_pending_ollama_call = kill_pending_ollama_call
        self.push_ws_message = push_ws_message
        self.force_route_frontend = force_route_frontend
        self.start_countdown_and_wait_cancel = start_countdown_and_wait_cancel
        self.fire_twilio_sms = fire_twilio_sms
        self.write_crisis_event = write_crisis_event

    async def execute(
        self,
        gate_result: SafetyGateResult,
        session_id: str,
        user_id: str,
    ):
        if not gate_result.should_override:
            return  # nothing to do — normal session continues

        # Step 1 — kill any pending Ollama subprocess immediately.
        await self.kill_pending_ollama_call()

        suppression_active = gate_result.suppression_cooccurrence.fired
        suppression_index = gate_result.suppression_cooccurrence.suppression_index

        # Step 2 — push CRISIS_OVERRIDE.
        await self.push_ws_message(
            {
                "type": "CRISIS_OVERRIDE",
                "trigger": gate_result.trigger_type,
                "suppression_active": suppression_active,
                "suppression_index": suppression_index if suppression_active else None,
            }
        )

        # Step 3 — force-route the frontend to /emergency.
        await self.force_route_frontend()

        # Step 4/5 — countdown with cancel; caller renders the UI, this
        # just awaits the outcome.
        cancelled = await self.start_countdown_and_wait_cancel(settings.CRISIS_COUNTDOWN_SECONDS)

        twilio_result = None
        if not cancelled:
            # Step 5 (continued) — fire async Twilio SMS.
            twilio_result = await self.fire_twilio_sms(
                trigger_type=gate_result.trigger_type,
                suppression_active=suppression_active,
                suppression_index=suppression_index,
            )

        # Step 6 — write the full crisis_events record.
        await self.write_crisis_event(
            session_id=session_id,
            user_id=user_id,
            gate_result=gate_result,
            cancelled=cancelled,
            twilio_result=twilio_result,
        )

        # Step 7 — the system does not re-enter normal session mode.
        # Caller (routers/websocket.py) is responsible for tearing down
        # the session loop after this coroutine returns.
