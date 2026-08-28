"""
ml/facial_utils.py — the facial channel.

WHAT THIS MODULE WILL AND WILL NOT PRODUCE
------------------------------------------
It produces geometric and raw-model quantities:

  gaze_on_camera   how far the head/eye axis is from the camera axis, as a
                   0-1 score derived from an angle in degrees
  smile            the mean of the model's own `mouthSmileLeft/Right`
                   blendshape coefficients
  blink_rate       blinks per minute, counted from `eyeBlinkLeft/Right`
  facial_tension   a PROVISIONAL weighted composite of brow, eye-squint,
                   jaw and lip-press coefficients

It does NOT produce a confidence score, a mood label, or any statement of
the form "the user looks X".

That is not squeamishness, it is the difference between a measurement and a
guess. `mouthSmileLeft = 0.42` is a documented output of an actual model.
"the patient appears 42% confident" is a claim with nothing behind it — no
validated mapping from facial geometry to confidence exists, the research
that is cited for it is contested, and in a mental-health tool it is
precisely the number a clinician would be most tempted to act on and least
able to check. Section 0 of the build spec exists to stop exactly this.

If a confidence measure is genuinely wanted later, it needs a labelled
instrument and clinician sign-off, at which point it becomes a real target
for `ml/cfc_finetune.py --target clinician_labels`. Until then the honest
move is to surface the observable parts and let a human do the inferring.

# TODO(clarify): FACIAL_TENSION IS PROVISIONAL.
# The pose formula (0.40 shoulder + 0.35 forward-head + 0.25 wrist) and the
# glove formula (0.40 HRV + 0.35 clench + 0.25 fidget) both come from the
# source documents as fixed numbers. There is NO equivalent documented
# formula for facial data. The weights below are a proposal built from the
# blendshape categories most plausibly related to facial tension, they are
# not validated against anything, and every surface that shows the result
# labels it as provisional. They need real weights before this channel
# carries any clinical weight.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Optional, Sequence

from config import settings


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def _mean_of(blendshapes: Dict[str, float], names: Sequence[str]) -> Optional[float]:
    """Mean of the named categories that are actually present.

    Returns None when none of them are — a face that was never detected must
    not read as a face with a score of zero.
    """
    present = [blendshapes[n] for n in names if n in blendshapes]
    if not present:
        return None
    return sum(present) / len(present)


# ---------------------------------------------------------------------------
# Individual channels
# ---------------------------------------------------------------------------


def compute_smile(blendshapes: Dict[str, float]) -> Optional[float]:
    """Mean of the model's own left/right smile coefficients, unmodified.

    This is a raw model output reported under its own name. It is NOT
    "happiness" and is not labelled as such anywhere.
    """
    return _mean_of(blendshapes, ("mouthSmileLeft", "mouthSmileRight"))


def compute_eye_openness(blendshapes: Dict[str, float]) -> Optional[float]:
    """1 − mean blink coefficient. 1.0 is wide open, 0.0 is fully closed."""
    blink = _mean_of(blendshapes, ("eyeBlinkLeft", "eyeBlinkRight"))
    return None if blink is None else _clamp01(1.0 - blink)


def compute_gaze_on_camera(yaw_deg: float, pitch_deg: float) -> float:
    """How close the gaze axis is to the camera axis, as a 0-1 score.

    Purely geometric: the angular distance of the combined head-and-eye
    direction from straight ahead, mapped through a cone whose half-angle is
    `FACE_GAZE_ON_CAMERA_DEGREES`. Inside the cone scores 1.0, and it falls
    to 0.0 by twice that angle.

    IMPORTANT CAVEAT, and it is not a small one: this measures orientation
    toward THE CAMERA, which is not the same thing as eye contact with a
    person. In a real check-in the camera sits above or beside a screen, so
    someone looking directly at the interviewer's face on that screen will
    measure as looking slightly away. Calling this "eye contact" without
    that qualification would overstate it, which is why every surface that
    shows it says "toward the camera".
    """
    angle = math.hypot(yaw_deg, pitch_deg)
    inner = settings.FACE_GAZE_ON_CAMERA_DEGREES
    if angle <= inner:
        return 1.0
    outer = inner * 2.0
    if angle >= outer:
        return 0.0
    return _clamp01(1.0 - (angle - inner) / (outer - inner))


@dataclass(frozen=True)
class BlinkCounter:
    """Blink counting is stateful; the caller owns the state.

    A blink is a downward crossing of the blink coefficient through
    `FACE_BLINK_THRESHOLD`, with a refractory period so one slow closure is
    not counted several times as the value jitters across the line.
    """

    was_closed: bool = False
    # -inf, not 0.0. Initialising to zero makes it look as though a blink
    # just happened at t=0, so the refractory check swallows the very first
    # blink of every session — a silent off-by-one that only shows up as a
    # rate that reads slightly low forever.
    last_blink_at: float = float("-inf")
    count: int = 0

    def update(self, blink_value: float, now_seconds: float) -> "BlinkCounter":
        closed = blink_value >= settings.FACE_BLINK_THRESHOLD
        if closed and not self.was_closed:
            if now_seconds - self.last_blink_at >= settings.FACE_BLINK_REFRACTORY_SECONDS:
                return BlinkCounter(True, now_seconds, self.count + 1)
            return BlinkCounter(True, self.last_blink_at, self.count)
        return BlinkCounter(closed, self.last_blink_at, self.count)


def blinks_per_minute(count: int, elapsed_seconds: float) -> Optional[float]:
    """None until there is enough elapsed time for the figure to mean
    anything — a rate extrapolated from two seconds of observation is noise
    wearing a unit."""
    if elapsed_seconds < settings.FACE_BLINK_MIN_WINDOW_SECONDS:
        return None
    return count * 60.0 / elapsed_seconds


# ---------------------------------------------------------------------------
# The provisional composite
# ---------------------------------------------------------------------------

#: Blendshape categories feeding each component of the provisional composite.
#: Names must match what the model actually returns; they are checked against
#: the live category list at runtime rather than assumed.
FACIAL_TENSION_GROUPS: Dict[str, tuple] = {
    "brow": ("browDownLeft", "browDownRight", "browInnerUp"),
    "eye": ("eyeSquintLeft", "eyeSquintRight"),
    "mouth": ("mouthPressLeft", "mouthPressRight", "jawForward"),
}


@dataclass(frozen=True)
class FacialChannel:
    """Everything the facial channel produces for one frame."""

    face_detected: bool
    smile: Optional[float]
    eye_openness: Optional[float]
    gaze_on_camera: Optional[float]
    #: PROVISIONAL. See the module docstring — no documented formula exists.
    facial_tension: Optional[float]
    #: Per-group values, so a reader can see what the composite is made of
    #: rather than being handed one number to trust.
    components: Dict[str, Optional[float]]


def compute_facial_channel(
    blendshapes: Optional[Dict[str, float]],
    yaw_deg: Optional[float] = None,
    pitch_deg: Optional[float] = None,
) -> FacialChannel:
    """Derive the facial channel for one frame.

    Every field is None when there is nothing to derive it from. A face that
    left the frame produces None, never a zero — the same rule the glove
    channel follows when it is unplugged (Section 0.1/0.6).
    """
    if not blendshapes:
        return FacialChannel(
            face_detected=False,
            smile=None,
            eye_openness=None,
            gaze_on_camera=None,
            facial_tension=None,
            components={k: None for k in FACIAL_TENSION_GROUPS},
        )

    components = {
        name: _mean_of(blendshapes, cats) for name, cats in FACIAL_TENSION_GROUPS.items()
    }

    brow = components["brow"]
    eye = components["eye"]
    mouth = components["mouth"]

    if brow is None or eye is None or mouth is None:
        facial_tension = None
    else:
        facial_tension = _clamp01(
            settings.FACE_BROW_WEIGHT * brow
            + settings.FACE_EYE_WEIGHT * eye
            + settings.FACE_MOUTH_WEIGHT * mouth
        )

    gaze = (
        compute_gaze_on_camera(yaw_deg, pitch_deg)
        if yaw_deg is not None and pitch_deg is not None
        else None
    )

    return FacialChannel(
        face_detected=True,
        smile=compute_smile(blendshapes),
        eye_openness=compute_eye_openness(blendshapes),
        gaze_on_camera=gaze,
        facial_tension=facial_tension,
        components=components,
    )


def missing_categories(available: Sequence[str]) -> Dict[str, list]:
    """Which categories this module expects that the live model did not
    return.

    Called at startup against the model's actual category list, so a model
    version that renames or drops a category surfaces as a warning instead
    of silently dropping a term out of the composite and shifting every
    number that depends on it.
    """
    have = set(available)
    out: Dict[str, list] = {}
    for group, cats in FACIAL_TENSION_GROUPS.items():
        gone = [c for c in cats if c not in have]
        if gone:
            out[group] = gone
    for extra in ("mouthSmileLeft", "mouthSmileRight", "eyeBlinkLeft", "eyeBlinkRight"):
        if extra not in have:
            out.setdefault("_standalone", []).append(extra)
    return out
