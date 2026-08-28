"""
tests/test_hrv_calibration.py — the physiological constants match real data.

Every number the glove produces depends on one uncalibrated guess: the SDNN
range the firmware normalises against. It was 20-100 ms, chosen because it
looked reasonable, and it clipped 13.6% of real adult readings to a rail —
8.1% of them stuck at maximum tension, which is precisely the state the
system exists to notice.

Nothing about that was visible from the output. `hrv_tension` still came out
a well-behaved number in [0, 1].

These tests re-derive the reference distribution from real recordings
(PhysioNet "RR interval time series from healthy subjects", adults only) and
assert the shipped constants still match it. They skip when the cached data
is absent, so an offline checkout is not blocked — run
`python -m ml.validation.hrv_reference` to populate it.
"""

import json
import os

import pytest

from config import settings
from ml.validation.hrv_reference import (
    DATA_DIR,
    REPORT_PATH,
    MIN_AGE_YEARS,
    load_rr,
    rolling_windows,
)

FIRMWARE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "firmware",
    "crn_glove",
    "crn_glove.ino",
)

#: The calibrated range, shared by the firmware and the demo simulator.
SDNN_LOW = 12.0
SDNN_HIGH = 150.0


@pytest.fixture(scope="module")
def real_sdnn():
    if not os.path.isdir(DATA_DIR):
        pytest.skip("no cached reference data — run `python -m ml.validation.hrv_reference`")
    values = []
    for name in sorted(os.listdir(DATA_DIR)):
        if not name.endswith(".txt"):
            continue
        values += [w["sdnn_ms"] for w in rolling_windows(load_rr(os.path.join(DATA_DIR, name)))]
    if len(values) < 1000:
        pytest.skip("too little cached reference data to be meaningful")
    return sorted(values)


def _tension(sdnn: float) -> float:
    clamped = min(max(sdnn, SDNN_LOW), SDNN_HIGH)
    return max(0.0, min(1.0, 1.0 - (clamped - SDNN_LOW) / (SDNN_HIGH - SDNN_LOW)))


# ---------------------------------------------------------------------------
# The report exists and describes the right cohort
# ---------------------------------------------------------------------------


def test_reference_report_exists_and_names_its_source():
    if not os.path.exists(REPORT_PATH):
        pytest.skip("no reference report — run `python -m ml.validation.hrv_reference`")
    report = json.load(open(REPORT_PATH))
    assert "physionet.org" in report["source"]
    assert report["cohort"]["min_age_years"] == MIN_AGE_YEARS
    assert report["cohort"]["adults_used"] >= 5, "too few adults for a stable reference"
    # The caveat has to travel with the numbers.
    assert "not a labelled stress protocol" in report["caveat"].lower()


def test_report_excludes_the_infant_cohort():
    """The dataset is mostly infants. Pooling them produced a 50-166 bpm
    'reference range' that describes nobody, and made the adult config look
    wrong for the wrong reason."""
    if not os.path.exists(REPORT_PATH):
        pytest.skip("no reference report")
    report = json.load(open(REPORT_PATH))
    assert report["cohort"]["excluded_under_age"] > 0
    for s in report["per_subject"]:
        assert s["age"] >= MIN_AGE_YEARS


# ---------------------------------------------------------------------------
# The shipped constants match the measured distribution
# ---------------------------------------------------------------------------


def test_configured_sdnn_range_covers_real_adult_physiology(real_sdnn):
    n = len(real_sdnn)
    p1 = real_sdnn[int(0.01 * n)]
    p99 = real_sdnn[int(0.99 * n)]
    lo, hi = settings.DEMO_SDNN_RANGE_MS
    assert lo <= p1 + 1.0, f"configured low {lo} does not reach real p1 {p1:.1f}"
    assert hi >= p99 - 1.0, f"configured high {hi} does not reach real p99 {p99:.1f}"


def test_firmware_and_config_use_the_same_sdnn_range():
    """The simulator and the real device must span the same physiology, or a
    demo and a live session mean different things by the same number."""
    if not os.path.exists(FIRMWARE):
        pytest.skip("firmware sketch not found")
    src = open(FIRMWARE, encoding="utf-8").read()
    assert f"SDNN_LOW = {SDNN_LOW}" in src, "firmware SDNN_LOW drifted from the calibrated value"
    assert f"SDNN_HIGH = {SDNN_HIGH}" in src, "firmware SDNN_HIGH drifted from the calibrated value"
    assert settings.DEMO_SDNN_RANGE_MS == (SDNN_LOW, SDNN_HIGH)


def test_calibrated_range_clips_far_less_than_the_old_guess(real_sdnn):
    """The measured improvement, pinned so a revert is visible."""
    n = len(real_sdnn)

    def clipped(lo, hi):
        return sum(1 for v in real_sdnn if v <= lo or v >= hi) / n

    old = clipped(20.0, 100.0)
    new = clipped(SDNN_LOW, SDNN_HIGH)
    assert old > 0.10, f"expected the old 20-100 guess to clip heavily, got {old:.3f}"
    assert new < 0.05, f"calibrated range still clips {new:.3f} of real readings"
    assert new < old / 3


def test_configured_bpm_range_covers_real_adult_heart_rates():
    if not os.path.exists(REPORT_PATH):
        pytest.skip("no reference report")
    report = json.load(open(REPORT_PATH))
    lo, hi = settings.DEMO_BPM_RANGE
    assert lo <= report["bpm"]["p1"] + 1.0
    assert hi >= report["bpm"]["p99"] - 1.0


# ---------------------------------------------------------------------------
# The finding that is NOT fixed, pinned so it is not forgotten
# ---------------------------------------------------------------------------


def test_suppression_hrv_threshold_is_measured_to_be_undiscriminative(real_sdnn):
    """SUPPRESSION_HRV_MIN is spec'd, so it has not been changed. But it
    selects most of ordinary resting adult physiology, which means the "high
    HRV tension" leg of the four-condition conjunction is close to always
    true and contributes little.

    This test does not demand a fix — it records the measurement, and fails
    only if someone changes the threshold without revisiting the note in
    config.py. Recalibration is a clinical decision, not an engineering one.
    """
    n = len(real_sdnn)
    frac = sum(1 for v in real_sdnn if _tension(v) >= settings.SUPPRESSION_HRV_MIN) / n

    if settings.SUPPRESSION_HRV_MIN == 0.65:
        assert frac > 0.5, (
            "the documented finding was that hrv_tension >= 0.65 selects ~75% of "
            f"ordinary adult windows; measured {frac:.1%}"
        )
    else:
        # Threshold was changed — that is allowed, but it should now be
        # selective, or the change did not achieve anything.
        assert frac < 0.35, (
            f"SUPPRESSION_HRV_MIN was changed to {settings.SUPPRESSION_HRV_MIN} but still "
            f"selects {frac:.1%} of ordinary adult physiology"
        )


def test_a_genuinely_selective_threshold_exists_in_this_range(real_sdnn):
    """Sanity on the candidates recorded in config.py: the mapping does have
    thresholds that isolate an unusual state, so the problem is the chosen
    value rather than the channel being useless."""
    n = len(real_sdnn)
    frac = sum(1 for v in real_sdnn if _tension(v) >= 0.933) / n
    assert 0.05 < frac < 0.18, f"expected ~10% at hrv_tension>=0.933, measured {frac:.1%}"
