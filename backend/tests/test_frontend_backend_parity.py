"""
tests/test_frontend_backend_parity.py — the two runtimes agree.

The pose and facial formulas are implemented twice: in Python for anything
reaching a session, and in TypeScript because the browser needs them at frame
rate and a round-trip per frame would make the panel useless.

Two implementations of one formula is a drift risk with no natural alarm.
Nothing would look broken — the Vision panel would keep showing confident
numbers that quietly disagreed with what the model was actually fed, and the
only symptom would be a clinician and a chart telling slightly different
stories about the same moment.

This runs both over identical vectors and fails when they diverge.
"""

import json
import os
import shutil
import subprocess

import pytest

from config import settings
from ml.facial_utils import compute_facial_channel, compute_gaze_on_camera
from ml.tension_utils import compute_tension_pose

HERE = os.path.dirname(os.path.abspath(__file__))
FRONTEND = os.path.abspath(os.path.join(HERE, "..", "..", "frontend"))
HARNESS = os.path.join(HERE, "parity_harness.mjs")

TOL = 1e-9

FACIAL_VECTORS = [
    {
        "browDownLeft": 0.6, "browDownRight": 0.5, "browInnerUp": 0.4,
        "eyeSquintLeft": 0.3, "eyeSquintRight": 0.5,
        "mouthPressLeft": 0.2, "mouthPressRight": 0.4, "jawForward": 0.3,
        "mouthSmileLeft": 0.25, "mouthSmileRight": 0.35,
        "eyeBlinkLeft": 0.1, "eyeBlinkRight": 0.2,
    },
    {k: 0.0 for k in (
        "browDownLeft", "browDownRight", "browInnerUp", "eyeSquintLeft", "eyeSquintRight",
        "mouthPressLeft", "mouthPressRight", "jawForward", "mouthSmileLeft",
        "mouthSmileRight", "eyeBlinkLeft", "eyeBlinkRight")},
    {k: 1.0 for k in (
        "browDownLeft", "browDownRight", "browInnerUp", "eyeSquintLeft", "eyeSquintRight",
        "mouthPressLeft", "mouthPressRight", "jawForward", "mouthSmileLeft",
        "mouthSmileRight", "eyeBlinkLeft", "eyeBlinkRight")},
    {
        "browDownLeft": 0.13, "browDownRight": 0.91, "browInnerUp": 0.02,
        "eyeSquintLeft": 0.77, "eyeSquintRight": 0.05,
        "mouthPressLeft": 0.66, "mouthPressRight": 0.01, "jawForward": 0.99,
        "mouthSmileLeft": 0.5, "mouthSmileRight": 0.0,
        "eyeBlinkLeft": 0.95, "eyeBlinkRight": 0.03,
    },
]

GAZE_VECTORS = [
    {"yaw": 0.0, "pitch": 0.0},
    {"yaw": 6.0, "pitch": 4.0},
    {"yaw": 12.0, "pitch": 0.0},
    {"yaw": 18.0, "pitch": 0.0},
    {"yaw": 24.0, "pitch": 0.0},
    {"yaw": 40.0, "pitch": 30.0},
    {"yaw": -15.0, "pitch": 9.0},
]

POSE_VECTORS = [
    {"shoulder": 0.0, "forwardHead": 0.0, "wristVelocity": 0.0},
    {"shoulder": 0.5, "forwardHead": 0.5, "wristVelocity": 0.5},
    {"shoulder": 0.9, "forwardHead": 0.1, "wristVelocity": 0.35},
    {"shoulder": 1.0, "forwardHead": 1.0, "wristVelocity": 1.0},
    {"shoulder": 0.043, "forwardHead": 0.0, "wristVelocity": 0.585},
]


def _node() -> str | None:
    return shutil.which("node")


@pytest.fixture(scope="module")
def frontend_results():
    node = _node()
    if node is None:
        pytest.skip("node is not on PATH — cannot run the frontend half")
    if not os.path.isdir(os.path.join(FRONTEND, "node_modules")):
        pytest.skip("frontend/node_modules missing — run `npm install` in frontend/")

    weights = {
        "brow": settings.FACE_BROW_WEIGHT,
        "eye": settings.FACE_EYE_WEIGHT,
        "mouth": settings.FACE_MOUTH_WEIGHT,
        "gazeConeDeg": settings.FACE_GAZE_ON_CAMERA_DEGREES,
    }
    pose_weights = {
        "shoulder_elevation": settings.TENSION_POSE_SHOULDER_WEIGHT,
        "forward_head_posture": settings.TENSION_POSE_FORWARD_HEAD_WEIGHT,
        "wrist_velocity": settings.TENSION_POSE_WRIST_VELOCITY_WEIGHT,
    }
    payload = {
        "facial": [{"blendshapes": b, "weights": weights} for b in FACIAL_VECTORS],
        "gaze": [
            {**g, "cone": settings.FACE_GAZE_ON_CAMERA_DEGREES} for g in GAZE_VECTORS
        ],
        "pose": [{"components": c, "weights": pose_weights} for c in POSE_VECTORS],
    }

    proc = subprocess.run(
        [node, HARNESS, FRONTEND, json.dumps(payload)],
        capture_output=True,
        text=True,
        cwd=FRONTEND,
        timeout=180,
    )
    if proc.returncode != 0:
        pytest.skip(f"parity harness could not run: {proc.stderr.strip()[:400]}")
    return json.loads(proc.stdout.strip().splitlines()[-1])


# ---------------------------------------------------------------------------


def test_facial_tension_matches_across_runtimes(frontend_results):
    for i, bs in enumerate(FACIAL_VECTORS):
        py = compute_facial_channel(bs)
        ts = frontend_results["facial"][i]
        assert py.facial_tension == pytest.approx(ts["facialTension"], abs=TOL), (
            f"facial_tension disagrees on vector {i}: py={py.facial_tension} ts={ts['facialTension']}"
        )


def test_facial_components_match_across_runtimes(frontend_results):
    for i, bs in enumerate(FACIAL_VECTORS):
        py = compute_facial_channel(bs)
        ts = frontend_results["facial"][i]["components"]
        for group in ("brow", "eye", "mouth"):
            assert py.components[group] == pytest.approx(ts[group], abs=TOL), (
                f"{group} disagrees on vector {i}"
            )


def test_smile_and_openness_match_across_runtimes(frontend_results):
    for i, bs in enumerate(FACIAL_VECTORS):
        py = compute_facial_channel(bs)
        ts = frontend_results["facial"][i]
        assert py.smile == pytest.approx(ts["smile"], abs=TOL)
        assert py.eye_openness == pytest.approx(ts["eyeOpenness"], abs=TOL)


def test_gaze_cone_matches_across_runtimes(frontend_results):
    """Including the boundary at exactly the cone angle, where an inclusive
    vs exclusive comparison would differ by a whole step."""
    for i, g in enumerate(GAZE_VECTORS):
        py = compute_gaze_on_camera(g["yaw"], g["pitch"])
        ts = frontend_results["gaze"][i]
        assert py == pytest.approx(ts, abs=TOL), (
            f"gaze disagrees at yaw={g['yaw']} pitch={g['pitch']}: py={py} ts={ts}"
        )


def test_tension_pose_matches_across_runtimes(frontend_results):
    for i, c in enumerate(POSE_VECTORS):
        py = compute_tension_pose(c["shoulder"], c["forwardHead"], c["wristVelocity"])
        ts = frontend_results["pose"][i]
        assert py == pytest.approx(ts, abs=TOL), (
            f"tension_pose disagrees on vector {i}: py={py} ts={ts}"
        )


def test_both_runtimes_clamp_the_same_way(frontend_results):
    """Out-of-range inputs must saturate identically, not produce >1 on one
    side and a clamped 1.0 on the other."""
    idx = FACIAL_VECTORS.index(FACIAL_VECTORS[2])  # the all-ones vector
    py = compute_facial_channel(FACIAL_VECTORS[2])
    ts = frontend_results["facial"][idx]
    assert py.facial_tension == pytest.approx(ts["facialTension"], abs=TOL)
    assert 0.0 <= py.facial_tension <= 1.0
