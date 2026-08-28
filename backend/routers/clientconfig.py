"""
routers/clientconfig.py — serves the constants the browser needs.

Section 0.5 / Section 4 say every numeric threshold lives in config.py
and is sourced from there everywhere, so a recalibration is a one-line
change and never a silent guess embedded somewhere else. The frontend is
a separate runtime, so "imported from config.py" is not literally
possible there — but "fetched from config.py at startup" is, and it is
much closer to the intent than a second hand-typed copy of 0.40 / 0.35 /
0.25 sitting in a TypeScript file waiting to drift.

Everything here is a non-secret display/computation constant. No
credentials, no connection strings, no lexicon content.
"""

from fastapi import APIRouter

from config import settings

router = APIRouter(prefix="/config", tags=["config"])


@router.get("/client")
async def client_config():
    return {
        "tension_pose_weights": {
            "shoulder_elevation": settings.TENSION_POSE_SHOULDER_WEIGHT,
            "forward_head_posture": settings.TENSION_POSE_FORWARD_HEAD_WEIGHT,
            "wrist_velocity": settings.TENSION_POSE_WRIST_VELOCITY_WEIGHT,
        },
        "glove_weights": {
            "hrv": settings.GLOVE_HRV_WEIGHT,
            "clench": settings.GLOVE_CLENCH_WEIGHT,
            "fidget": settings.GLOVE_FIDGET_WEIGHT,
        },
        "merged_tension_weights": {
            "pose": settings.MERGED_TENSION_POSE_WEIGHT,
            "glove": settings.MERGED_TENSION_GLOVE_WEIGHT,
        },
        "suppression_thresholds": {
            "fidget_max": settings.SUPPRESSION_FIDGET_MAX,
            "clench_min": settings.SUPPRESSION_CLENCH_MIN,
            "hrv_min": settings.SUPPRESSION_HRV_MIN,
            "pose_max": settings.SUPPRESSION_POSE_MAX,
        },
        "glove_serial": {
            "baud_rate": settings.GLOVE_BAUD_RATE,
            "emit_interval_ms": settings.GLOVE_EMIT_INTERVAL_MS,
            "telemetry_send_interval_ms": settings.GLOVE_TELEMETRY_SEND_INTERVAL_MS,
            "rolling_buffer_size": settings.GLOVE_ROLLING_BUFFER_SIZE,
            "serial_timeout_seconds": settings.GLOVE_SERIAL_TIMEOUT_SECONDS,
            "calibration_window_seconds": settings.GLOVE_CALIBRATION_WINDOW_SECONDS,
        },
        "pose": {
            "rolling_normalization_frames": settings.POSE_ROLLING_NORMALIZATION_FRAMES,
            "send_interval_ms": settings.POSE_SEND_INTERVAL_MS,
            "send_sample_count": settings.POSE_SEND_SAMPLE_COUNT,
        },
        "glow_colors": {
            "ai_speaking": settings.GLOW_COLOR_AI_SPEAKING,
            "user_speaking": settings.GLOW_COLOR_USER_SPEAKING,
        },
        "crisis_countdown_seconds": settings.CRISIS_COUNTDOWN_SECONDS,
        "demo_mode_enabled": settings.DEMO_MODE_ENABLED,
        "disclaimers": {
            "suppression": settings.PDF_DISCLAIMER_SUPPRESSION,
            "ai": settings.PDF_DISCLAIMER_AI,
        },
    }
