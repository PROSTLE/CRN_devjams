"""
tests/test_tension_utils.py — Section 16 boundary conditions for the
Section 8 formulas. These are the acceptance criteria given verbatim in
the spec, not invented test cases.
"""

from ml.tension_utils import (
    check_suppression_event,
    compute_composite_glove_tension,
    compute_merged_tension,
    compute_suppression_index,
    compute_tension_pose,
)


def test_suppression_event_positive_case():
    """fidget=0.10, clench=0.90, hrv_tension=0.80, tension_pose=0.20 -> fires."""
    result = check_suppression_event(fidget_score=0.10, clench_score=0.90, hrv_tension=0.80, tension_pose=0.20)
    assert result.fired is True


def test_suppression_event_negative_case_external_restlessness():
    """Same clench/HRV/pose values but fidget=0.40 -> does NOT fire."""
    result = check_suppression_event(fidget_score=0.40, clench_score=0.90, hrv_tension=0.80, tension_pose=0.20)
    assert result.fired is False


def test_suppression_event_boundary_values_do_not_fire_strict_comparison():
    """Exactly-at-threshold values must not fire (< / > are strict)."""
    result = check_suppression_event(fidget_score=0.25, clench_score=0.70, hrv_tension=0.65, tension_pose=0.40)
    assert result.fired is False


def test_suppression_event_requires_all_four_conditions():
    # Only 3 of 4 hold (tension_pose too high) -> must not fire.
    result = check_suppression_event(fidget_score=0.10, clench_score=0.90, hrv_tension=0.80, tension_pose=0.55)
    assert result.fired is False


def test_merged_tension_fallback_when_glove_disconnected():
    """glove_connected=False -> merged_tension == tension_pose EXACTLY."""
    merged = compute_merged_tension(tension_pose=0.42, composite_glove_tension=None, glove_connected=False)
    assert merged == 0.42

    # Even if a stray composite value is passed in, disconnected must win.
    merged2 = compute_merged_tension(tension_pose=0.42, composite_glove_tension=0.9, glove_connected=False)
    assert merged2 == 0.42


def test_merged_tension_blends_when_connected():
    merged = compute_merged_tension(tension_pose=0.4, composite_glove_tension=0.8, glove_connected=True)
    assert merged == 0.5 * 0.4 + 0.5 * 0.8


def test_suppression_index_none_when_glove_disconnected():
    """Must be None, not 0.0 — 0.0 would falsely read as 'measured, zero divergence'."""
    idx = compute_suppression_index(composite_glove_tension=None, tension_pose=0.3, glove_connected=False)
    assert idx is None


def test_suppression_index_computed_when_connected():
    idx = compute_suppression_index(composite_glove_tension=0.8, tension_pose=0.3, glove_connected=True)
    assert abs(idx - 0.5) < 1e-9


def test_composite_glove_tension_formula():
    val = compute_composite_glove_tension(hrv_tension=1.0, clench_score=1.0, fidget_score=1.0)
    assert abs(val - 1.0) < 1e-9  # weights sum to 1.0, all inputs at max
    val2 = compute_composite_glove_tension(hrv_tension=0.5, clench_score=0.5, fidget_score=0.5)
    assert abs(val2 - 0.5) < 1e-9


def test_tension_pose_formula():
    val = compute_tension_pose(shoulder_elevation_score=1.0, forward_head_posture_score=1.0, wrist_velocity_score=1.0)
    assert abs(val - 1.0) < 1e-9


def test_tension_pose_clamped():
    # weights sum to 1.0 so this shouldn't be reachable with in-range
    # inputs, but confirm the clamp holds regardless.
    val = compute_tension_pose(shoulder_elevation_score=2.0, forward_head_posture_score=2.0, wrist_velocity_score=2.0)
    assert val == 1.0
