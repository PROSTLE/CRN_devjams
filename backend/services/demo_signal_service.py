"""
services/demo_signal_service.py — SIMULATED sensor signals for demo mode.

WHY THIS EXISTS
---------------
The CRN Glove is real hardware. When it is not attached, Section 0.1
forbids inventing telemetry for the live pipeline: `glove_connected`
goes FALSE, every glove-derived field goes NULL, and `merged_tension`
collapses to `tension_pose`. That rule is not relaxed here.

Demo mode is a SEPARATE thing. It exists so the system can be shown and
exercised end-to-end with no hardware present. What it produces is
explicitly, structurally, and visibly synthetic:

  * It is served only over `WS /demo/stream` (routers/demo.py), which
    imports no database layer at all — statically asserted by
    tests/test_demo_isolation.py.
  * Every payload it emits carries `"synthetic": true` and
    `"source": "demo_signal_service"`. The frontend refuses to render a
    demo payload that lacks them.
  * Nothing it produces is ever written to `sessions`, `glove_ticks`,
    `tension_ticks`, `session_events` or `cfc_trajectory_log`.
  * It never trains anything. The CfC population prior is trained from
    `ml/synthetic/` (Section 12) and only from there; this module is not
    a training data source and must not become one.

What IS real in demo mode is the maths. The demo route runs the same
`suppression_service.compute_tick` and the same `cfc_service` code the
live session uses. Only the inputs are simulated.

SIGNAL SHAPE
------------
Real physiological signals are autocorrelated and drift; white noise
looks obviously fake and, worse, would make the suppression detector
fire and unfire at random. Each channel here is an Ornstein-Uhlenbeck-
style mean-reverting walk toward a scenario target, so the traces move
the way a slow biological signal moves. That is a presentation choice
for a simulator, not a physiological model, and it is not calibrated
against real sensor data.

# TODO(clarify): the source documents specify demo/real switching
# nowhere — this module and the /demo route are an addition requested by
# the user on top of the spec. The design rule applied throughout is the
# strictest reading of Section 0.3: keep synthetic signal on its own
# route, its own service, its own payload shape, and out of every
# production table.
"""

from __future__ import annotations

import math
import random
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional

from config import settings

# ---------------------------------------------------------------------------
# Scenarios
# ---------------------------------------------------------------------------
#
# Targets are expressed in the SAME units as the real channels:
# hrv_tension, clench, fidget, tension_pose all in [0, 1].
#
# The `suppression_pattern` scenario is deliberately parameterised to sit
# inside the Section 8 conjunction (fidget < 0.25, clench > 0.70,
# hrv_tension > 0.65, tension_pose < 0.40) so the demo exercises the real
# detector rather than a special-cased "pretend it fired" branch. The
# detector is never told which scenario is running.


@dataclass(frozen=True)
class ScenarioTargets:
    key: str
    label: str
    description: str
    hrv_tension: float
    clench: float
    fidget: float
    tension_pose: float
    # How strongly each channel is pulled back to target each tick (0-1).
    # Lower = slower drift = more realistic-looking for a slow channel.
    reversion: float = 0.12
    volatility: float = 0.045
    # Optional linear drift applied across the run, per tick, per channel.
    drift: Dict[str, float] = field(default_factory=dict)
    expected_suppression: bool = False


SCENARIOS: Dict[str, ScenarioTargets] = {
    "calm_baseline": ScenarioTargets(
        key="calm_baseline",
        label="Calm baseline",
        description=(
            "Low physiological load, relaxed posture. Nothing should fire. "
            "This is the control case, here so a demo viewer can see that "
            "the detector stays quiet, not only that it can go off."
        ),
        hrv_tension=0.24,
        clench=0.18,
        fidget=0.20,
        tension_pose=0.22,
        expected_suppression=False,
    ),
    "suppression_pattern": ScenarioTargets(
        key="suppression_pattern",
        label="Suppression pattern",
        description=(
            "Composed on camera, activated underneath: low fidget, high "
            "clench, high HRV tension, low postural tension. This is the "
            "cross-modal divergence no single-channel system can see. It "
            "satisfies the four-condition conjunction in Section 8, and the "
            "real detector, not a scripted branch, is what fires."
        ),
        hrv_tension=0.78,
        clench=0.84,
        fidget=0.12,
        tension_pose=0.21,
        reversion=0.16,
        volatility=0.035,
        expected_suppression=True,
    ),
    "overt_distress": ScenarioTargets(
        key="overt_distress",
        label="Overt distress",
        description=(
            "High load on every channel, posture included. Tension is high "
            "but the suppression index sits near zero and no suppression "
            "event fires: the distress is visible, so there is no "
            "divergence to detect. The useful contrast against the "
            "suppression pattern."
        ),
        hrv_tension=0.76,
        clench=0.72,
        fidget=0.68,
        tension_pose=0.79,
        volatility=0.06,
        expected_suppression=False,
    ),
    "recovering": ScenarioTargets(
        key="recovering",
        label="Recovering",
        description=(
            "Starts elevated and settles over the run. Useful for watching "
            "the CfC resilience score and its derivatives respond to a "
            "sustained downward trend in tension."
        ),
        hrv_tension=0.70,
        clench=0.62,
        fidget=0.44,
        tension_pose=0.61,
        reversion=0.10,
        volatility=0.04,
        drift={"hrv_tension": -0.006, "clench": -0.005, "fidget": -0.003, "tension_pose": -0.005},
        expected_suppression=False,
    ),
}

DEFAULT_SCENARIO = "suppression_pattern"


# ---------------------------------------------------------------------------
# Emitted payload
# ---------------------------------------------------------------------------


@dataclass
class DemoTick:
    """One simulated tick.

    Field names mirror the real `tension_glove` WS message (Section 9) so
    the frontend's 3D glove and signal panels can be driven by exactly the
    same props in demo and live mode. `synthetic` and `source` are extra,
    and they are mandatory: they are how a consumer tells the two apart.
    """

    synthetic: bool
    source: str
    scenario: str
    tick_index: int

    # Real-protocol channels (Section 6 firmware CSV):
    hrv: float
    fidget: float
    clench: float
    composite: float
    bpm: int
    sdnn: float

    # Pose channel (Section 8 Channel A) — simulated here too, because in
    # demo mode there is no webcam either.
    tension_pose: float

    # DEMO-ONLY detail, for the 3D glove's per-sensor visualisation.
    #
    # The real firmware transmits the MEAN of the four flex sensors as a
    # single `Clench` field and never sends them individually (Section 6).
    # So this array exists ONLY in demo mode. In live mode the frontend
    # drives all four finger nodes from the single aggregate value and
    # says so on screen, rather than inventing four different numbers.
    flex_per_sensor: List[float]
    # Simulated MPU6050 axes, again demo-only: the firmware sends the RMS
    # magnitude as `Fidget`, not the individual axes.
    imu_axes: List[float]
    # A single simulated PPG waveform sample, for the pulse animation.
    ppg_sample: float


class DemoSignalGenerator:
    """Deterministic given (seed, scenario): the same demo run twice
    produces the same trace. That matters for a demo you have to give
    twice, and for tests."""

    def __init__(self, scenario: str = DEFAULT_SCENARIO, seed: Optional[int] = None):
        if scenario not in SCENARIOS:
            raise ValueError(f"Unknown demo scenario {scenario!r}. Known: {sorted(SCENARIOS)}")
        self.scenario = SCENARIOS[scenario]
        self._rng = random.Random(seed if seed is not None else settings.DEMO_SEED)
        self._tick = 0
        # Start each channel at its target so the trace does not open with
        # a visible settling ramp.
        self._state = {
            "hrv_tension": self.scenario.hrv_tension,
            "clench": self.scenario.clench,
            "fidget": self.scenario.fidget,
            "tension_pose": self.scenario.tension_pose,
        }
        self._flex_offsets = [self._rng.uniform(-0.06, 0.06) for _ in range(4)]

    # -- internals ---------------------------------------------------------

    def _step_channel(self, name: str, target: float) -> float:
        s = self.scenario
        drift = s.drift.get(name, 0.0) * self._tick
        pull = (target + drift) - self._state[name]
        self._state[name] += s.reversion * pull + self._rng.gauss(0.0, s.volatility)
        self._state[name] = max(0.0, min(1.0, self._state[name]))
        return self._state[name]

    def _bpm_from(self, hrv_tension: float) -> int:
        """Map simulated HRV tension onto a plausible display BPM.

        DISPLAY MAPPING FOR A SIMULATOR ONLY. High HRV tension means low
        SDNN (Section 18); heart rate does tend to sit higher under
        sustained autonomic load, so the demo shows that direction. This
        is not a calibration, not a clinical relationship, and is never
        used for anything but drawing the demo readout.
        """
        lo, hi = settings.DEMO_BPM_RANGE
        base = lo + (hi - lo) * hrv_tension
        return int(round(base + self._rng.gauss(0.0, 1.6)))

    def _sdnn_from(self, hrv_tension: float) -> float:
        """Inverse of HRV tension, per Section 6 / Section 18: HRV tension
        is the normalised INVERSE of SDNN, so high tension -> low SDNN."""
        lo, hi = settings.DEMO_SDNN_RANGE_MS
        return round(hi - (hi - lo) * hrv_tension + self._rng.gauss(0.0, 1.5), 1)

    # -- public ------------------------------------------------------------

    def next_tick(self) -> DemoTick:
        s = self.scenario
        hrv = self._step_channel("hrv_tension", s.hrv_tension)
        clench = self._step_channel("clench", s.clench)
        fidget = self._step_channel("fidget", s.fidget)
        pose = self._step_channel("tension_pose", s.tension_pose)

        # composite_glove_tension is recomputed with the REAL weighted
        # formula from ml/tension_utils.py rather than a second hand-typed
        # copy of 0.40/0.35/0.25 — same rule as everywhere else (Sec 0.5).
        from ml.tension_utils import compute_composite_glove_tension

        composite = compute_composite_glove_tension(hrv, clench, fidget)

        flex = [max(0.0, min(1.0, clench + off + self._rng.gauss(0.0, 0.02))) for off in self._flex_offsets]

        # MPU6050 axes whose RMS magnitude lands near the fidget score.
        # Fidget is the RMS of accelerometer magnitude (Section 6), so we
        # go backwards from the scalar to three plausible components.
        phase = self._tick * 0.7
        axes = [
            fidget * math.sin(phase) + self._rng.gauss(0.0, 0.03),
            fidget * math.sin(phase + 2.1) + self._rng.gauss(0.0, 0.03),
            fidget * math.sin(phase + 4.2) + self._rng.gauss(0.0, 0.03),
        ]

        tick = DemoTick(
            synthetic=True,
            source="demo_signal_service",
            scenario=s.key,
            tick_index=self._tick,
            hrv=round(hrv, 4),
            fidget=round(fidget, 4),
            clench=round(clench, 4),
            composite=round(composite, 4),
            bpm=self._bpm_from(hrv),
            sdnn=self._sdnn_from(hrv),
            tension_pose=round(pose, 4),
            flex_per_sensor=[round(f, 4) for f in flex],
            imu_axes=[round(a, 4) for a in axes],
            ppg_sample=round(0.5 + 0.5 * math.sin(self._tick * 1.9), 4),
        )
        self._tick += 1
        return tick

    def calibration_baselines(self) -> List[int]:
        """Simulated equivalent of the firmware's `CALIBRATE,b1,b2,b3,b4`
        line — the per-sensor relaxed-hand ADC baselines (Section 6).
        Demo-only: a real calibration is recorded from a real hand."""
        return [int(round(self._rng.uniform(280, 340))) for _ in range(4)]


def list_scenarios() -> List[dict]:
    """Scenario catalogue for the frontend's scenario picker."""
    return [
        {
            "key": s.key,
            "label": s.label,
            "description": s.description,
            "expected_suppression": s.expected_suppression,
        }
        for s in SCENARIOS.values()
    ]


def tick_to_payload(tick: DemoTick) -> dict:
    return asdict(tick)
