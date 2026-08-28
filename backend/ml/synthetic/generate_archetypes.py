"""
ml/synthetic/generate_archetypes.py — generates the four synthetic
trajectory archetypes used ONLY to warm-start population_prior.pt
(Section 12) before any real user has a hidden-state history.

HARD RULE (Section 0.3): this script's output lives ONLY in
ml/synthetic/. It must never be imported by, or written into, any of
sessions / glove_ticks / tension_ticks / session_events /
cfc_trajectory_log. ml/cfc_train.py enforces this by reading exclusively
from this directory.

Archetypes (Section 12):
  - stable:        resilience oscillates narrowly around a set point
  - improving:      resilience trends upward over the session sequence
  - deteriorating:  resilience trends downward
  - cycling:        resilience oscillates with a longer period (mood-cycle-like)

suppression_index is sampled so deteriorating trajectories correlate
more suppression events with high-severity distortion sessions, per
Section 12's explicit requirement.
"""

import json
import os
import random
from dataclasses import asdict, dataclass
from typing import List

random.seed(42)  # deterministic synthetic data — reproducibility, not realism

OUTPUT_PATH = os.path.join(os.path.dirname(__file__), "synthetic_trajectories.json")
SESSIONS_PER_TRAJECTORY = 30
TRAJECTORIES_PER_ARCHETYPE = 25


@dataclass
class SyntheticTick:
    session_number: int
    distortion_severity: float
    merged_tension: float
    session_gap_hours: float
    suppression_index: float
    # Fifth channel, added when the facial pipeline was wired into the model.
    # Correlated with severity but deliberately NOT a copy of it — a channel
    # that just restates an existing input teaches the network nothing and
    # would make the extra dimension look useful when it is not.
    facial_tension: float
    resilience_target: float  # used only as a training target, never as a "real" resilience_score


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def _gen_stable(n=SESSIONS_PER_TRAJECTORY) -> List[SyntheticTick]:
    ticks = []
    base = random.uniform(0.55, 0.7)
    for i in range(n):
        severity = _clamp01(random.gauss(0.3, 0.1))
        tension = _clamp01(random.gauss(0.35, 0.1))
        supp = _clamp01(random.gauss(0.05, 0.15))
        facial = _clamp01(random.gauss(0.25 + 0.25 * severity, 0.12))
        resilience = _clamp01(base + random.gauss(0, 0.03))
        ticks.append(SyntheticTick(i, severity, tension, 24.0, supp, facial, resilience))
    return ticks


def _gen_improving(n=SESSIONS_PER_TRAJECTORY) -> List[SyntheticTick]:
    ticks = []
    start = random.uniform(0.3, 0.45)
    for i in range(n):
        progress = i / max(1, n - 1)
        severity = _clamp01(random.gauss(0.5 - 0.3 * progress, 0.08))
        tension = _clamp01(random.gauss(0.5 - 0.25 * progress, 0.08))
        supp = _clamp01(random.gauss(0.1 - 0.05 * progress, 0.1))
        facial = _clamp01(random.gauss(0.45 - 0.25 * progress + 0.2 * severity, 0.1))
        resilience = _clamp01(start + 0.4 * progress + random.gauss(0, 0.03))
        ticks.append(SyntheticTick(i, severity, tension, 24.0, supp, facial, resilience))
    return ticks


def _gen_deteriorating(n=SESSIONS_PER_TRAJECTORY) -> List[SyntheticTick]:
    ticks = []
    start = random.uniform(0.55, 0.7)
    for i in range(n):
        progress = i / max(1, n - 1)
        severity = _clamp01(random.gauss(0.3 + 0.45 * progress, 0.08))
        tension = _clamp01(random.gauss(0.35 + 0.4 * progress, 0.08))
        # suppression correlates more strongly with high-severity sessions
        # as the trajectory worsens — per Section 12's explicit requirement.
        supp_bias = 0.5 * severity if severity > 0.6 else 0.1
        supp = _clamp01(random.gauss(supp_bias, 0.12))
        # A deteriorating, suppressing person tends to hold the face STILL —
        # brow and jaw loaded while the rest of the picture stays composed. So
        # facial tension tracks the suppression bias here rather than the
        # overall tension, which is the whole reason the channel is separate.
        facial = _clamp01(random.gauss(0.3 + 0.5 * supp + 0.2 * severity, 0.1))
        resilience = _clamp01(start - 0.45 * progress + random.gauss(0, 0.03))
        ticks.append(SyntheticTick(i, severity, tension, 24.0, supp, facial, resilience))
    return ticks


def _gen_cycling(n=SESSIONS_PER_TRAJECTORY) -> List[SyntheticTick]:
    import math

    ticks = []
    base = random.uniform(0.45, 0.55)
    period = random.uniform(8, 14)
    for i in range(n):
        phase = math.sin(2 * math.pi * i / period)
        severity = _clamp01(random.gauss(0.4 - 0.2 * phase, 0.08))
        tension = _clamp01(random.gauss(0.4 - 0.15 * phase, 0.08))
        supp = _clamp01(random.gauss(0.15 - 0.1 * phase, 0.12))
        facial = _clamp01(random.gauss(0.35 - 0.15 * phase + 0.2 * severity, 0.11))
        resilience = _clamp01(base + 0.25 * phase + random.gauss(0, 0.03))
        ticks.append(SyntheticTick(i, severity, tension, 24.0, supp, facial, resilience))
    return ticks


ARCHETYPE_GENERATORS = {
    "stable": _gen_stable,
    "improving": _gen_improving,
    "deteriorating": _gen_deteriorating,
    "cycling": _gen_cycling,
}


def generate_all():
    dataset = {"archetypes": {}}
    for name, gen_fn in ARCHETYPE_GENERATORS.items():
        trajectories = []
        for _ in range(TRAJECTORIES_PER_ARCHETYPE):
            ticks = gen_fn()
            trajectories.append([asdict(t) for t in ticks])
        dataset["archetypes"][name] = trajectories
    return dataset


if __name__ == "__main__":
    data = generate_all()
    with open(OUTPUT_PATH, "w") as f:
        json.dump(data, f, indent=2)
    total = sum(len(v) for v in data["archetypes"].values())
    print(f"Wrote {total} synthetic trajectories ({TRAJECTORIES_PER_ARCHETYPE} each x 4 archetypes) to {OUTPUT_PATH}")
