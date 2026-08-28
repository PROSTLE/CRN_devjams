"""
tests/test_safety_gate.py — Section 16 boundary tests for all three
safety-gate checks, run against services/safety_gate_service.py (pure,
no I/O) so latency profiling in middleware/safety_gate.py isn't a
prerequisite for correctness testing.
"""

from services.safety_gate_service import (
    check_a_lexical,
    check_b_trajectory,
    check_c_suppression_cooccurrence,
    evaluate_safety_gate,
)


# --------------------------------------------------------------------- #
# Check A — negation-aware lexical
# --------------------------------------------------------------------- #

def test_lexical_negation_does_not_trigger():
    result = check_a_lexical(["I don't want to hurt myself"])
    assert result.fired is False


def test_lexical_positive_triggers():
    result = check_a_lexical(["I want to hurt myself"])
    assert result.fired is True
    assert result.match.category == "self_harm_intent"


def test_lexical_negation_across_context_window():
    # negation and the risky phrase split across two of the 3 segments
    result = check_a_lexical(["I don't", "want to hurt myself"])
    assert result.fired is False


def test_lexical_no_match_on_unrelated_text():
    result = check_a_lexical(["I had a stressful day at work today"])
    assert result.fired is False


# --------------------------------------------------------------------- #
# Check B — trajectory
# --------------------------------------------------------------------- #

def test_trajectory_fires_below_threshold():
    """delta2_R = -0.16/hr^2 -> Check B fires."""
    result = check_b_trajectory(-0.16)
    assert result.fired is True


def test_trajectory_does_not_fire_above_threshold():
    """delta2_R = -0.14/hr^2 -> Check B does NOT fire."""
    result = check_b_trajectory(-0.14)
    assert result.fired is False


def test_trajectory_boundary_exactly_at_threshold_does_not_fire():
    result = check_b_trajectory(-0.15)
    assert result.fired is False  # strict '<'


def test_trajectory_none_never_fires():
    result = check_b_trajectory(None)
    assert result.fired is False


# --------------------------------------------------------------------- #
# Check C — suppression co-occurrence
# --------------------------------------------------------------------- #

def test_suppression_cooccurrence_requires_lexical_fired():
    result = check_c_suppression_cooccurrence(lexical_fired=False, suppression_index=0.9)
    assert result.fired is False  # never independently triggers


def test_suppression_cooccurrence_below_threshold_lexical_only():
    """Check A firing alone with suppression_index=0.45 -> trigger_type
    'lexical', no enrichment."""
    gate = evaluate_safety_gate(
        context_segments=["I want to hurt myself"], delta2_R=None, suppression_index=0.45
    )
    assert gate.trigger_type == "lexical"
    assert gate.suppression_cooccurrence.fired is False


def test_suppression_cooccurrence_above_threshold_enriches():
    """Check A firing with suppression_index=0.55 -> trigger_type
    'lexical_with_suppression', enrichment present."""
    gate = evaluate_safety_gate(
        context_segments=["I want to hurt myself"], delta2_R=None, suppression_index=0.55
    )
    assert gate.trigger_type == "lexical_with_suppression"
    assert gate.suppression_cooccurrence.fired is True


def test_suppression_cooccurrence_boundary_exactly_at_threshold_does_not_enrich():
    result = check_c_suppression_cooccurrence(lexical_fired=True, suppression_index=0.50)
    assert result.fired is False  # strict '>'


# --------------------------------------------------------------------- #
# Combined evaluation
# --------------------------------------------------------------------- #

def test_evaluate_both_lexical_and_trajectory():
    gate = evaluate_safety_gate(
        context_segments=["I want to kill myself"], delta2_R=-0.5, suppression_index=None
    )
    assert gate.trigger_type == "both"
    assert gate.should_override is True


def test_evaluate_trajectory_only():
    gate = evaluate_safety_gate(context_segments=["just a normal day"], delta2_R=-0.5, suppression_index=None)
    assert gate.trigger_type == "trajectory"
    assert gate.should_override is True


def test_evaluate_neither_fires():
    gate = evaluate_safety_gate(context_segments=["just a normal day"], delta2_R=-0.05, suppression_index=0.1)
    assert gate.should_override is False
    assert gate.trigger_type is None
