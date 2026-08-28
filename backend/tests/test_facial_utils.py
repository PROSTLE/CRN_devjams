"""
tests/test_facial_utils.py — the facial channel.

The properties pinned here are the ones that would fail silently and
misleadingly if they broke: absent data reading as zero, the gaze cone
inverting, and the composite drifting away from its config weights.
"""

import pytest

from config import settings
from ml.facial_utils import (
    BlinkCounter,
    blinks_per_minute,
    compute_eye_openness,
    compute_facial_channel,
    compute_gaze_on_camera,
    compute_smile,
    missing_categories,
)

FULL = {
    "browDownLeft": 0.6,
    "browDownRight": 0.5,
    "browInnerUp": 0.4,
    "eyeSquintLeft": 0.3,
    "eyeSquintRight": 0.5,
    "mouthPressLeft": 0.2,
    "mouthPressRight": 0.4,
    "jawForward": 0.3,
    "mouthSmileLeft": 0.25,
    "mouthSmileRight": 0.35,
    "eyeBlinkLeft": 0.1,
    "eyeBlinkRight": 0.2,
}


# ---------------------------------------------------------------------------
# Absent is not zero
# ---------------------------------------------------------------------------


def test_no_face_yields_none_everywhere_not_zero():
    """Section 0.1/0.6 applied to the face: a channel with nothing behind it
    reports absence, never a measurement of zero. A face that left the frame
    reading as 'facial tension 0.0' is a fabricated calm."""
    c = compute_facial_channel(None)
    assert c.face_detected is False
    assert c.smile is None
    assert c.eye_openness is None
    assert c.gaze_on_camera is None
    assert c.facial_tension is None
    assert all(v is None for v in c.components.values())


def test_empty_blendshapes_is_also_absent():
    assert compute_facial_channel({}).facial_tension is None


def test_partial_categories_do_not_silently_drop_a_term():
    """If a model version stops returning one of the groups entirely, the
    composite must refuse rather than quietly recompute over what is left —
    that would shift every value without anything looking wrong."""
    partial = {k: v for k, v in FULL.items() if not k.startswith("mouthPress")}
    partial.pop("jawForward")
    c = compute_facial_channel(partial)
    assert c.components["mouth"] is None
    assert c.facial_tension is None
    # The channels that ARE fully present still report.
    assert c.smile is not None
    assert c.components["brow"] is not None


# ---------------------------------------------------------------------------
# Raw outputs stay raw
# ---------------------------------------------------------------------------


def test_smile_is_the_plain_mean_of_the_models_own_categories():
    assert compute_smile(FULL) == pytest.approx((0.25 + 0.35) / 2)


def test_eye_openness_is_the_inverse_of_blink():
    assert compute_eye_openness(FULL) == pytest.approx(1.0 - (0.1 + 0.2) / 2)


# ---------------------------------------------------------------------------
# Gaze geometry
# ---------------------------------------------------------------------------


def test_gaze_is_full_inside_the_cone_and_zero_well_outside():
    inner = settings.FACE_GAZE_ON_CAMERA_DEGREES
    assert compute_gaze_on_camera(0.0, 0.0) == 1.0
    assert compute_gaze_on_camera(inner * 0.5, 0.0) == 1.0
    assert compute_gaze_on_camera(inner * 2.5, 0.0) == 0.0


def test_gaze_falls_monotonically_with_angle():
    """The one property that would be catastrophic inverted: looking further
    away must never score as more on-camera."""
    angles = [0, 5, 10, 15, 20, 25, 30]
    scores = [compute_gaze_on_camera(a, 0.0) for a in angles]
    assert scores == sorted(scores, reverse=True)


def test_gaze_combines_yaw_and_pitch():
    """Looking up-and-left is further off-axis than either alone."""
    inner = settings.FACE_GAZE_ON_CAMERA_DEGREES
    diagonal = compute_gaze_on_camera(inner, inner)
    single = compute_gaze_on_camera(inner, 0.0)
    assert diagonal < single


# ---------------------------------------------------------------------------
# Composite
# ---------------------------------------------------------------------------


def test_facial_tension_uses_the_config_weights():
    c = compute_facial_channel(FULL)
    brow = (0.6 + 0.5 + 0.4) / 3
    eye = (0.3 + 0.5) / 2
    mouth = (0.2 + 0.4 + 0.3) / 3
    expected = (
        settings.FACE_BROW_WEIGHT * brow
        + settings.FACE_EYE_WEIGHT * eye
        + settings.FACE_MOUTH_WEIGHT * mouth
    )
    assert c.facial_tension == pytest.approx(expected)


def test_facial_tension_follows_config_not_a_hardcoded_literal():
    """Section 0.5 — recalibrating in config.py must move the output."""
    original = settings.FACE_BROW_WEIGHT
    try:
        before = compute_facial_channel(FULL).facial_tension
        settings.FACE_BROW_WEIGHT = original + 0.2
        after = compute_facial_channel(FULL).facial_tension
        assert after != pytest.approx(before)
    finally:
        settings.FACE_BROW_WEIGHT = original


def test_facial_tension_stays_in_range():
    extreme = {k: 1.0 for k in FULL}
    assert 0.0 <= compute_facial_channel(extreme).facial_tension <= 1.0
    zeros = {k: 0.0 for k in FULL}
    assert compute_facial_channel(zeros).facial_tension == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# Blink counting
# ---------------------------------------------------------------------------


def test_blink_counts_one_per_closure_not_per_frame():
    """A slow closure jitters across the threshold. Counting each crossing
    would report a dozen blinks for one."""
    c = BlinkCounter()
    t = 0.0
    for _ in range(8):  # eight frames held closed
        t += 0.02
        c = c.update(0.9, t)
    assert c.count == 1
    for _ in range(8):  # reopen
        t += 0.02
        c = c.update(0.05, t)
    assert c.count == 1


def test_blink_refractory_period_suppresses_a_double_count():
    c = BlinkCounter()
    c = c.update(0.9, 1.0)
    c = c.update(0.05, 1.01)
    c = c.update(0.9, 1.02)  # inside the refractory window
    assert c.count == 1


def test_blink_rate_is_unavailable_until_the_window_is_long_enough():
    """A rate extrapolated from two seconds is noise wearing a unit."""
    assert blinks_per_minute(2, settings.FACE_BLINK_MIN_WINDOW_SECONDS - 1) is None
    rate = blinks_per_minute(5, 60.0)
    assert rate == pytest.approx(5.0)


# ---------------------------------------------------------------------------
# Model-version drift
# ---------------------------------------------------------------------------


def test_missing_categories_reports_what_a_model_version_dropped():
    """Names are checked against what the model actually returns, so a
    renamed category surfaces instead of silently vanishing from the sum."""
    assert missing_categories(list(FULL)) == {}
    reported = missing_categories([c for c in FULL if c != "browInnerUp"])
    assert reported["brow"] == ["browInnerUp"]


# ---------------------------------------------------------------------------
# What this module must NOT do
# ---------------------------------------------------------------------------


def test_module_exposes_no_confidence_or_emotion_output():
    """There is no validated mapping from facial geometry to confidence or
    mood, so no such output exists here. This test is the guard against one
    being added later because it seemed useful in a demo."""
    import ml.facial_utils as fu

    names = [n.lower() for n in dir(fu)]
    for banned in ("confidence", "confident", "emotion", "mood", "sad", "happy", "stress_level"):
        assert not any(banned in n for n in names), f"facial_utils must not expose '{banned}'"

    fields = [f.lower() for f in compute_facial_channel(FULL).__dataclass_fields__]
    for banned in ("confidence", "emotion", "mood"):
        assert not any(banned in f for f in fields)
