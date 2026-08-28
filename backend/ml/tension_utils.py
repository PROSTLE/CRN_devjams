"""
ml/tension_utils.py — Dual-channel tension architecture (Section 8).

This is the mathematical core of CRN's novel signal. Every formula here is
reproduced exactly as specified — do not round, rebalance the weights, or
"simplify" the suppression-event conjunction into a threshold on the
suppression index. That conjunction is specifically four independently
measured conditions; collapsing it would throw away the physiological
pattern that gives the signal its clinical meaning.

All values read their weights/thresholds from config.settings — never
inline literals, per Section 4.
"""

from dataclasses import dataclass
from typing import Optional

from config import settings


def clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, value))


# ---------------------------------------------------------------------------
# Channel A — pose-derived tension
# ---------------------------------------------------------------------------

def compute_tension_pose(
    shoulder_elevation_score: float,
    forward_head_posture_score: float,
    wrist_velocity_score: float,
) -> float:
    """
    tension_pose = clamp(
        0.40 * shoulder_elevation_score
      + 0.35 * forward_head_posture_score
      + 0.25 * wrist_velocity_score
    , 0.0, 1.0)

    Component scores are each expected in [0, 1] before this call — the
    60-frame rolling min-max normalization happens upstream in the
    MediaPipe worker (frontend/src/hooks/usePose.ts), not here.
    """
    raw = (
        settings.TENSION_POSE_SHOULDER_WEIGHT * shoulder_elevation_score
        + settings.TENSION_POSE_FORWARD_HEAD_WEIGHT * forward_head_posture_score
        + settings.TENSION_POSE_WRIST_VELOCITY_WEIGHT * wrist_velocity_score
    )
    return clamp(raw)


# ---------------------------------------------------------------------------
# Channel B — physiological (glove) tension
#
# NOTE: composite_glove_tension is computed ON-DEVICE by the firmware
# (Section 6) and transmitted as `composite`. This function exists so the
# backend can independently recompute/validate it from hrv/clench/fidget
# when needed (e.g. for tests, or to detect a firmware/backend drift) —
# it must produce byte-for-byte the same result as the firmware formula.
# ---------------------------------------------------------------------------

def compute_composite_glove_tension(
    hrv_tension: float,
    clench_score: float,
    fidget_score: float,
) -> float:
    """
    composite_glove_tension = clamp(
        0.40 * hrv_tension + 0.35 * clench_score + 0.25 * fidget_score
    , 0.0, 1.0)
    """
    raw = (
        settings.GLOVE_HRV_WEIGHT * hrv_tension
        + settings.GLOVE_CLENCH_WEIGHT * clench_score
        + settings.GLOVE_FIDGET_WEIGHT * fidget_score
    )
    return clamp(raw)


# ---------------------------------------------------------------------------
# Merged tension — primary CfC input and tau modulator
# ---------------------------------------------------------------------------

def compute_merged_tension(
    tension_pose: float,
    composite_glove_tension: Optional[float],
    glove_connected: bool,
) -> float:
    """
    merged_tension = 0.5 * tension_pose + 0.5 * composite_glove_tension

    If glove_connected is False: merged_tension = tension_pose EXACTLY.
    This is not an approximation or a "reasonable fallback" — it is the
    literal spec (Section 8), and it must not silently substitute a
    placeholder for the missing glove channel.
    """
    if not glove_connected or composite_glove_tension is None:
        return tension_pose
    return (
        settings.MERGED_TENSION_POSE_WEIGHT * tension_pose
        + settings.MERGED_TENSION_GLOVE_WEIGHT * composite_glove_tension
    )


# ---------------------------------------------------------------------------
# Suppression index — the novel signal, range [-1.0, 1.0]
# ---------------------------------------------------------------------------

def compute_suppression_index(
    composite_glove_tension: Optional[float],
    tension_pose: float,
    glove_connected: bool,
) -> Optional[float]:
    """
    suppression_index = composite_glove_tension - tension_pose

    Only defined when the glove is connected — with no glove channel there
    is nothing to diverge from, so this returns None (NOT 0.0 — 0.0 would
    falsely read as "measured and found to be zero divergence").
    """
    if not glove_connected or composite_glove_tension is None:
        return None
    return composite_glove_tension - tension_pose


# ---------------------------------------------------------------------------
# Suppression event — conjunction of four independently-measured conditions
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SuppressionCheckResult:
    fired: bool
    fidget_score: float
    clench_score: float
    hrv_tension: float
    tension_pose: float


def check_suppression_event(
    fidget_score: float,
    clench_score: float,
    hrv_tension: float,
    tension_pose: float,
) -> SuppressionCheckResult:
    """
    Fires when ALL FOUR conditions hold simultaneously on the same tick:

        fidget_score  < SUPPRESSION_FIDGET_MAX   (0.25)   AND
        clench_score  > SUPPRESSION_CLENCH_MIN   (0.70)   AND
        hrv_tension   > SUPPRESSION_HRV_MIN       (0.65)   AND
        tension_pose  < SUPPRESSION_POSE_MAX      (0.40)

    This is deliberately NOT `suppression_index > threshold` — see module
    docstring. Boundary comparisons are strict (<, >) as specified; a
    value exactly at a threshold does not fire.

    Must be callable with zero I/O so the caller can satisfy the <5ms
    compute budget (Section 8) — persistence happens after, asynchronously,
    in the caller.
    """
    fired = (
        fidget_score < settings.SUPPRESSION_FIDGET_MAX
        and clench_score > settings.SUPPRESSION_CLENCH_MIN
        and hrv_tension > settings.SUPPRESSION_HRV_MIN
        and tension_pose < settings.SUPPRESSION_POSE_MAX
    )
    return SuppressionCheckResult(
        fired=fired,
        fidget_score=fidget_score,
        clench_score=clench_score,
        hrv_tension=hrv_tension,
        tension_pose=tension_pose,
    )
