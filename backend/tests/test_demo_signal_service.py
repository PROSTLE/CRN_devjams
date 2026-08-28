"""
tests/test_demo_signal_service.py — the demo simulator must exercise the
REAL detector, not a scripted branch.

The point of these tests is that demo mode is honest: the
`suppression_pattern` scenario fires because the four Section 8
conditions genuinely hold on the simulated values, and the
`overt_distress` scenario does NOT fire even though every channel is
high — because the postural channel is high too, so there is no
divergence. If either of those stopped being true, the demo would be
showing the audience something the system does not actually do.
"""

import pytest

from config import settings
from ml.tension_utils import check_suppression_event, compute_composite_glove_tension
from services.demo_signal_service import (
    SCENARIOS,
    DemoSignalGenerator,
    list_scenarios,
)


def _run(scenario: str, ticks: int = 200, seed: int = 4242):
    gen = DemoSignalGenerator(scenario=scenario, seed=seed)
    return [gen.next_tick() for _ in range(ticks)]


def test_generator_is_deterministic_for_a_given_seed():
    """A demo you have to give twice should look the same twice."""
    a = _run("suppression_pattern", ticks=40, seed=99)
    b = _run("suppression_pattern", ticks=40, seed=99)
    assert [t.composite for t in a] == [t.composite for t in b]
    assert [t.bpm for t in a] == [t.bpm for t in b]


def test_unknown_scenario_is_rejected_rather_than_defaulted():
    with pytest.raises(ValueError):
        DemoSignalGenerator(scenario="not_a_real_scenario")


def test_all_channels_stay_in_range():
    for key in SCENARIOS:
        for tick in _run(key, ticks=120):
            for value in (tick.hrv, tick.fidget, tick.clench, tick.composite, tick.tension_pose):
                assert 0.0 <= value <= 1.0, f"{key} produced out-of-range {value}"
            for flex in tick.flex_per_sensor:
                assert 0.0 <= flex <= 1.0


def test_composite_matches_the_real_weighted_formula():
    """The simulator must not carry its own copy of the 0.40/0.35/0.25
    weights — it recomputes through ml/tension_utils.py (Section 0.5)."""
    for tick in _run("overt_distress", ticks=60):
        expected = compute_composite_glove_tension(tick.hrv, tick.clench, tick.fidget)
        assert tick.composite == pytest.approx(expected, abs=1e-4)


def test_suppression_scenario_actually_fires_the_real_detector():
    """Fires because the four conditions hold — the detector is never
    told which scenario is running."""
    ticks = _run("suppression_pattern", ticks=200)
    fired = [
        t
        for t in ticks
        if check_suppression_event(t.fidget, t.clench, t.hrv, t.tension_pose).fired
    ]
    assert len(fired) > 0.5 * len(ticks), (
        f"suppression_pattern only fired on {len(fired)}/{len(ticks)} ticks — "
        "the scenario targets have drifted outside the Section 8 conjunction"
    )


def test_calm_baseline_never_fires():
    ticks = _run("calm_baseline", ticks=200)
    assert not any(
        check_suppression_event(t.fidget, t.clench, t.hrv, t.tension_pose).fired for t in ticks
    )


def test_overt_distress_is_high_tension_but_never_a_suppression_event():
    """The clinically meaningful contrast: visible distress is not
    suppression, no matter how high the physiological load goes."""
    ticks = _run("overt_distress", ticks=200)
    assert not any(
        check_suppression_event(t.fidget, t.clench, t.hrv, t.tension_pose).fired for t in ticks
    )
    mean_composite = sum(t.composite for t in ticks) / len(ticks)
    assert mean_composite > 0.6, "overt_distress should still be a high-tension trace"


def test_hrv_tension_and_sdnn_move_in_opposite_directions():
    """Section 6/18: HRV tension is the normalised INVERSE of SDNN, so a
    simulator that let them rise together would be teaching the wrong
    relationship to anyone watching the demo."""
    ticks = _run("recovering", ticks=200)
    highest = max(ticks, key=lambda t: t.hrv)
    lowest = min(ticks, key=lambda t: t.hrv)
    assert highest.sdnn < lowest.sdnn


def test_scenario_catalogue_declares_expected_suppression_correctly():
    """The catalogue's `expected_suppression` flag drives UI copy, so it
    must match what the real detector does, not what we intended."""
    for entry in list_scenarios():
        ticks = _run(entry["key"], ticks=200)
        fired_any = any(
            check_suppression_event(t.fidget, t.clench, t.hrv, t.tension_pose).fired for t in ticks
        )
        assert fired_any == entry["expected_suppression"], (
            f"scenario {entry['key']} advertises expected_suppression="
            f"{entry['expected_suppression']} but the real detector says {fired_any}"
        )


def test_demo_thresholds_come_from_config_not_hardcoded_in_the_simulator():
    """If someone recalibrates config.py, the demo must follow. This is
    checked by moving a threshold and confirming the detector's verdict
    on a fixed simulated trace moves with it."""
    ticks = _run("suppression_pattern", ticks=50)
    original = settings.SUPPRESSION_CLENCH_MIN
    try:
        settings.SUPPRESSION_CLENCH_MIN = 0.999  # unreachable
        assert not any(
            check_suppression_event(t.fidget, t.clench, t.hrv, t.tension_pose).fired for t in ticks
        )
    finally:
        settings.SUPPRESSION_CLENCH_MIN = original
