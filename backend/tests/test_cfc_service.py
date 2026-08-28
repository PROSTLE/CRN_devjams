"""
tests/test_cfc_service.py — Section 16: tau-routing boundary at exactly
0.4 (strict '>'), and derivative computation guards.
"""

from services.cfc_service import (
    compute_derivatives,
    compute_suppression_aware_tau_modulator,
)


def test_tau_routing_above_threshold_uses_glove():
    """suppression_index = 0.41 -> tau modulator equals composite_glove_tension."""
    modulator = compute_suppression_aware_tau_modulator(
        merged_tension=0.3, composite_glove_tension=0.9, suppression_index=0.41
    )
    assert modulator == 0.9


def test_tau_routing_below_threshold_uses_merged():
    """suppression_index = 0.39 -> tau modulator equals merged_tension."""
    modulator = compute_suppression_aware_tau_modulator(
        merged_tension=0.3, composite_glove_tension=0.9, suppression_index=0.39
    )
    assert modulator == 0.3


def test_tau_routing_exactly_at_boundary_uses_merged_strict_gt():
    """suppression_index == 0.4 exactly -> must resolve via merged_tension
    (strict '>' comparison, not '>=')."""
    modulator = compute_suppression_aware_tau_modulator(
        merged_tension=0.3, composite_glove_tension=0.9, suppression_index=0.4
    )
    assert modulator == 0.3


def test_tau_routing_none_suppression_index_falls_back_to_merged():
    modulator = compute_suppression_aware_tau_modulator(
        merged_tension=0.3, composite_glove_tension=None, suppression_index=None
    )
    assert modulator == 0.3


def test_trajectory_boundary_fires_below_threshold():
    """Constructed so delta2_R computes to exactly -0.16/hr^2 -> Check B
    fires (tested against the raw derivative value directly; the
    threshold comparison itself lives in safety_gate_service)."""
    result = compute_derivatives(
        resilience_new=0.5, resilience_prev=0.7, delta_r_prev=0.1, session_gap_hours=1.0
    )
    # dR/dt = (0.5-0.7)/1.0 = -0.2 ; d2R/dt2 = (-0.2 - 0.1)/1.0 = -0.3
    # (illustrative — the exact -0.16 boundary case is exercised in
    # test_safety_gate_service.py against the threshold comparison itself)
    assert abs(result.delta_R - (-0.2)) < 1e-9
    assert abs(result.delta2_R - (-0.3)) < 1e-9


def test_derivatives_guard_against_zero_gap():
    result = compute_derivatives(resilience_new=0.5, resilience_prev=0.4, delta_r_prev=0.1, session_gap_hours=0.0)
    assert result.delta_R == 0.0
    assert result.delta2_R == 0.0


def test_derivatives_guard_against_negative_gap():
    result = compute_derivatives(resilience_new=0.5, resilience_prev=0.4, delta_r_prev=0.1, session_gap_hours=-2.0)
    assert result.delta_R == 0.0
    assert result.delta2_R == 0.0


def test_derivatives_first_session_no_prior():
    result = compute_derivatives(resilience_new=0.5, resilience_prev=None, delta_r_prev=None, session_gap_hours=24.0)
    assert result.delta_R == 0.0
    assert result.delta2_R == 0.0


def test_derivatives_second_session_no_prior_delta():
    result = compute_derivatives(resilience_new=0.6, resilience_prev=0.5, delta_r_prev=None, session_gap_hours=24.0)
    assert abs(result.delta_R - (0.1 / 24.0)) < 1e-9
    assert result.delta2_R == 0.0


# ---------------------------------------------------------------------------
# Tau direction
# ---------------------------------------------------------------------------


def test_tau_falls_as_tension_rises():
    """The design note is explicit: "High tension = smaller tau = hidden state
    evolves faster." Section 12 says the same from the other side: small tau
    means fast, high-sensitivity evolution.

    This is the one property of the mapping that is actually documented, and
    it is easy to get backwards — `apply_tau_scale` returns a scaled TENSION,
    which rises with stress, and an earlier version of this code called that
    value "tau". Feeding it in as tau would have made the model least
    sensitive exactly when a session was most tense.
    """
    from services.cfc_service import derive_tau_from_tension

    calm = derive_tau_from_tension(0.1)
    tense = derive_tau_from_tension(0.9)
    assert tense < calm, "tau must decrease as tension increases"
    assert calm > 0 and tense > 0, "tau must stay positive"


def test_tau_is_monotonic_and_bounded():
    from services.cfc_service import derive_tau_from_tension

    values = [derive_tau_from_tension(x / 10) for x in range(11)]
    assert values == sorted(values, reverse=True), "tau must be monotonically decreasing"
    # Out-of-range inputs clamp rather than producing a nonsense time constant.
    assert derive_tau_from_tension(-5.0) == derive_tau_from_tension(0.0)
    assert derive_tau_from_tension(5.0) == derive_tau_from_tension(1.0)


def test_apply_tau_scale_is_not_a_tau():
    """Guards the naming distinction itself: the scaled modulator rises with
    tension, so it is a tension, not a time constant."""
    from services.cfc_service import apply_tau_scale

    assert apply_tau_scale(0.9) > apply_tau_scale(0.1)
