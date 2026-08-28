"""
tests/test_safety_gate_wiring.py — the safety gate is actually fed.

`tests/test_safety_gate.py` proves the three checks work as pure functions.
It cannot catch the failure that actually shipped: Check B was correct and
permanently dead, because the call site passed a literal `None` for
`delta2_R` with a comment promising it would be populated later.

Every check passed. The predictive half of the safety gate had never fired
and never could. These tests inspect the wiring, not the logic.
"""

import ast
import inspect

import pytest

import routers.websocket as ws
from services.safety_gate_service import check_b_trajectory


def _gate_call(tree: ast.AST) -> ast.Call:
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            name = getattr(fn, "id", None) or getattr(fn, "attr", None)
            if name == "run_safety_gate_concurrently":
                return node
    raise AssertionError("the websocket router never calls run_safety_gate_concurrently")


def test_gate_is_called_at_all():
    _gate_call(ast.parse(inspect.getsource(ws)))


def test_delta2r_is_not_hardcoded_none_at_the_call_site():
    """The exact bug: a constant None here disables Check B entirely while
    every unit test on the check itself keeps passing."""
    call = _gate_call(ast.parse(inspect.getsource(ws)))
    kw = {k.arg: k.value for k in call.keywords}
    assert "delta2_R" in kw, "delta2_R must be passed to the safety gate"
    value = kw["delta2_R"]
    assert not (
        isinstance(value, ast.Constant) and value.value is None
    ), "delta2_R is hard-coded to None — Check B can never fire"


def test_delta2r_comes_from_runtime_state():
    call = _gate_call(ast.parse(inspect.getsource(ws)))
    expr = ast.unparse(({k.arg: k.value for k in call.keywords})["delta2_R"])
    assert "state." in expr, f"delta2_R should come from session state, got {expr!r}"


def test_suppression_index_is_also_wired_not_constant():
    """Check C enriches the crisis record with physiological context. A
    constant here would silently strip that enrichment from every alert."""
    call = _gate_call(ast.parse(inspect.getsource(ws)))
    kw = {k.arg: k.value for k in call.keywords}
    assert "suppression_index" in kw
    assert not isinstance(kw["suppression_index"], ast.Constant)


def test_runtime_state_carries_and_updates_the_second_derivative():
    """The field has to exist and be assigned somewhere, or the value passed
    to the gate is always its initial None."""
    source = inspect.getsource(ws)
    assert "delta2_r_last" in source
    # Assigned from a computed derivative, not just declared.
    assert "state.delta2_r_last = derivatives.delta2_R" in source


def test_check_b_would_fire_on_the_value_the_state_carries():
    """End-to-end sanity on the contract between the two: a stored second
    derivative past the threshold must actually trip the check."""
    state = ws.SessionRuntimeState(session_id="s", user_id="u", glove_connected=False)
    assert state.delta2_r_last is None
    assert check_b_trajectory(state.delta2_r_last).fired is False

    state.delta2_r_last = -0.16
    assert check_b_trajectory(state.delta2_r_last).fired is True
    state.delta2_r_last = -0.14
    assert check_b_trajectory(state.delta2_r_last).fired is False


def test_session_state_starts_with_no_cfc_runtime_and_gains_one():
    """Guards the other half of the same family of bug: a per-tick runtime.
    The field must exist on the session so a single runtime can be reused."""
    state = ws.SessionRuntimeState(session_id="s", user_id="u", glove_connected=False)
    assert hasattr(state, "cfc")
    assert state.cfc is None


def test_runtime_is_not_constructed_inside_the_per_tick_handler():
    """A `CfCRuntime()` built inside the tick handler means a fresh random
    model every audio chunk, which is how this shipped."""
    tree = ast.parse(inspect.getsource(ws))
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "_handle_audio_chunk_tick":
            for inner in ast.walk(node):
                if isinstance(inner, ast.Call):
                    name = getattr(inner.func, "attr", None)
                    if name == "CfCRuntime":
                        # Allowed only as a lazy assignment onto the session
                        # state, never as a bare per-tick construction.
                        src = ast.unparse(inner)
                        assert "state.cfc" in ast.unparse(node), (
                            f"CfCRuntime constructed per tick: {src}"
                        )
            return
    pytest.fail("_handle_audio_chunk_tick not found")


def test_hidden_state_is_persisted_somewhere_in_the_router():
    """The longitudinal claim depends on this actually being written."""
    source = inspect.getsource(ws)
    assert "cfc_hidden_state_blob" in source, (
        "the websocket router never writes users.cfc_hidden_state_blob — "
        "the hidden state does not survive a session"
    )
    assert "save_hidden_state" in source
