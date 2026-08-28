"""
tests/test_session_field_persistence.py — computed values reach the database.

A whole family of bugs shipped together, all with the same shape: a value was
computed correctly, read in several places, and written in none. The columns
stayed NULL, every reader fell back to a default, and nothing raised.

    sessions.cfc_output          read by the journal and the trajectory log
    sessions.delta_R / delta2_R  read by the trajectory log and Check B
    sessions.cfc_input_vector    read by ml/cfc_finetune.py
    sessions.primary_distortion  read by the journal and the clinical PDF
    users.cfc_hidden_state_blob  the entire longitudinal premise

The visible symptoms were a resilience score of 0.0 on every trajectory row,
an empty clinician graph, and a "longitudinal" model that silently restarted
each session. Every unit test passed throughout.

These are static checks on the writer side, deliberately: a behavioural test
needs a full WebSocket session with a mocked Whisper, Ollama and glove, and
would not have caught the original bug anyway — the code path ran fine, it
just never assigned anything.
"""

import ast
import inspect

import pytest

import routers.session as session_router
import routers.websocket as ws


def _assigned_attributes(module, obj_names) -> set:
    """Every `<obj>.<attr> = ...` target in a module."""
    tree = ast.parse(inspect.getsource(module))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name):
                    if t.value.id in obj_names:
                        found.add(t.attr)
    return found


@pytest.fixture(scope="module")
def session_writes():
    return _assigned_attributes(ws, {"session", "profile"})


@pytest.mark.parametrize(
    "field",
    ["cfc_output", "delta_R", "delta2_R", "cfc_input_vector"],
)
def test_cfc_outputs_are_written_to_the_session_row(session_writes, field):
    assert field in session_writes, (
        f"sessions.{field} is read elsewhere but never assigned in the websocket router — "
        "it will stay NULL and every reader will silently fall back to a default"
    )


@pytest.mark.parametrize("field", ["primary_distortion", "distortion_severity"])
def test_classification_summary_is_written(session_writes, field):
    assert field in session_writes, f"sessions.{field} is never assigned"


def test_hidden_state_blob_is_written(session_writes):
    """The Section 12 'never resetting' claim depends entirely on this."""
    assert "cfc_hidden_state_blob" in session_writes


def test_primary_distortion_only_counts_confirmed_classifications():
    """Section 11: an 'uncertain' classification is committed but excluded
    from trend calculations. Letting one become the session's headline
    pattern would put a sub-threshold guess on the clinical report."""
    src = inspect.getsource(ws)
    idx = src.find("state.primary_distortion = ")
    assert idx > 0, "primary distortion is never selected"
    window = src[max(0, idx - 700) : idx]
    assert 'classification_status == "confirmed"' in window, (
        "the primary-distortion selection is not guarded by a confirmed status"
    )


def test_primary_distortion_tracks_the_highest_severity():
    src = inspect.getsource(ws)
    assert "> state.primary_severity" in src, (
        "primary distortion should be the highest-severity confirmed event, "
        "not simply the most recent one"
    )


def test_session_end_reads_the_fields_the_socket_writes():
    """The two halves have to agree on the same column names, or the socket
    writes somewhere the trajectory log never looks."""
    reads = set()
    tree = ast.parse(inspect.getsource(session_router))
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if node.value.id == "session":
                reads.add(node.attr)
    for field in ("cfc_output", "delta_R", "delta2_R", "cfc_input_vector"):
        assert field in reads, f"/session/end no longer reads sessions.{field}"


def test_input_vector_records_all_five_channels():
    """The stored vector is what `ml/cfc_finetune.py` reads back as real
    training data, so it has to be the whole vector the model saw."""
    src = inspect.getsource(ws)
    idx = src.find("state.last_input_vector = {")
    assert idx > 0, "the input vector fed to the model is never recorded"
    block = src[idx : idx + 600]
    for key in (
        "distortion_severity",
        "merged_tension",
        "session_gap_hours",
        "suppression_index",
        "facial_tension",
    ):
        assert key in block, f"the recorded input vector is missing {key}"


def test_recorded_vector_notes_which_weights_produced_it():
    """A trajectory row from an untrained runtime and one from the trained
    prior are not comparable, and nothing else on the row would say which."""
    src = inspect.getsource(ws)
    idx = src.find("state.last_input_vector = {")
    assert "weights_source" in src[idx : idx + 600]
