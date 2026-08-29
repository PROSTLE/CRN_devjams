"""
tests/test_crisis_coordinator_wiring.py — the crisis response path is
constructible and ordered, as routers/websocket.py actually builds it.

WHY THIS FILE EXISTS
--------------------
`routers/websocket.py::_build_crisis_coordinator` passed
`kill_pending_ollama=` to a constructor whose parameter is named
`kill_pending_ollama_call`. Every argument is passed by keyword, so
building the coordinator raised

    TypeError: CrisisResponseCoordinator.__init__() got an unexpected
    keyword argument 'kill_pending_ollama'

That call site sits inside `if gate.result.should_override:` — the only
branch that never runs in an ordinary session. So the system's most
safety-critical path was dead, in a way no ordinary session and no
existing test could reveal: it would have raised for the first time
during a real crisis, and the SMS to the emergency contact, the
`crisis_events` audit row and the UI override would all have been skipped.

`tests/test_safety_gate_wiring.py` covers whether the gate DECIDES
correctly. Nothing covered whether the thing it decides to invoke can be
built. That is the gap here: this test constructs the coordinator through
the real factory, with the real dependencies, exactly as the WebSocket
route does.
"""

import asyncio
import inspect
from dataclasses import dataclass
from typing import List, Optional

import pytest

from middleware.safety_gate import CrisisResponseCoordinator
from routers import websocket as ws_router


# ---------------------------------------------------------------------------
# The regression
# ---------------------------------------------------------------------------

def test_factory_keyword_names_match_the_constructor():
    """Statically: every keyword `_build_crisis_coordinator` passes must be a
    real parameter. Catches the mismatch without needing a crisis to occur."""
    source = inspect.getsource(ws_router._build_crisis_coordinator)
    accepted = set(inspect.signature(CrisisResponseCoordinator.__init__).parameters) - {"self"}

    # The keywords used in the CrisisResponseCoordinator(...) call.
    call = source.split("CrisisResponseCoordinator(", 1)[1]
    passed = {
        line.split("=", 1)[0].strip()
        for line in call.splitlines()
        if "=" in line and not line.strip().startswith("#")
    }
    passed = {p for p in passed if p.isidentifier()}

    assert passed, "Could not parse the coordinator construction — update this test."
    unknown = passed - accepted
    assert not unknown, f"_build_crisis_coordinator passes unknown keyword(s): {sorted(unknown)}"


@pytest.mark.asyncio
async def test_coordinator_builds_and_runs_the_full_sequence():
    """Behaviourally: build it through the real factory and execute a crisis."""
    calls: List[str] = []

    class FakeWS:
        async def send_json(self, msg):
            calls.append(f"ws:{msg.get('type')}")

        async def receive_json(self):
            await asyncio.sleep(3600)  # never cancels; countdown must time out

    class FakeState:
        session_id = "s-1"
        user_id = "u-1"
        resilience_prev = 0.3

        async def kill_pending_ollama(self):
            calls.append("kill_ollama")

    coordinator = ws_router._build_crisis_coordinator(FakeWS(), db=None, state=FakeState())
    assert isinstance(coordinator, CrisisResponseCoordinator)

    # Replace only the two hooks that need a database or a network.
    async def fake_twilio(**kwargs):
        calls.append("twilio")
        return None

    async def fake_write(**kwargs):
        calls.append("crisis_event_written")

    coordinator.fire_twilio_sms = fake_twilio
    coordinator.write_crisis_event = fake_write

    await coordinator.execute(_fired_gate_result(), "s-1", "u-1")

    # Section 10's ordering: Ollama dies first, the override reaches the
    # patient before anything else, and the audit row is written last.
    assert calls[0] == "kill_ollama"
    assert calls[1] == "ws:CRISIS_OVERRIDE"
    assert "ws:CRISIS_OVERRIDE_ROUTE" in calls
    assert calls[-1] == "crisis_event_written"
    assert "twilio" in calls  # countdown expired uncancelled


@pytest.mark.asyncio
async def test_cancelled_countdown_suppresses_the_sms_but_still_audits():
    calls: List[str] = []

    class FakeWS:
        async def send_json(self, msg):
            calls.append(f"ws:{msg.get('type')}")

        async def receive_json(self):
            return {"type": "crisis_cancel"}

    class FakeState:
        session_id = "s-2"
        user_id = "u-2"
        resilience_prev = 0.4

        async def kill_pending_ollama(self):
            calls.append("kill_ollama")

    coordinator = ws_router._build_crisis_coordinator(FakeWS(), db=None, state=FakeState())

    async def fake_twilio(**kwargs):
        calls.append("twilio")
        return None

    async def fake_write(**kwargs):
        calls.append("crisis_event_written")

    coordinator.fire_twilio_sms = fake_twilio
    coordinator.write_crisis_event = fake_write

    await coordinator.execute(_fired_gate_result(), "s-2", "u-2")

    assert "twilio" not in calls, "A cancelled countdown must not send the SMS."
    assert "crisis_event_written" in calls, "A cancelled crisis is still an audited event."


# ---------------------------------------------------------------------------
# Minimal gate result shaped like services/safety_gate_service produces
# ---------------------------------------------------------------------------

@dataclass
class _Match:
    phrase: str = "test phrase"
    category: str = "test_category"


@dataclass
class _Lexical:
    fired: bool = True
    match: Optional[_Match] = None


@dataclass
class _Trajectory:
    fired: bool = False
    delta2_R: Optional[float] = None


@dataclass
class _Suppression:
    fired: bool = False
    suppression_index: Optional[float] = None


@dataclass
class _GateResult:
    should_override: bool
    trigger_type: str
    lexical: _Lexical
    trajectory: _Trajectory
    suppression_cooccurrence: _Suppression


def _fired_gate_result() -> _GateResult:
    return _GateResult(
        should_override=True,
        trigger_type="lexical",
        lexical=_Lexical(fired=True, match=_Match()),
        trajectory=_Trajectory(),
        suppression_cooccurrence=_Suppression(),
    )
