"""
config.py — Single source of truth for every numeric constant in CRN.

Per Section 0 / Section 4 of the build spec: nothing in services/ or
middleware/ may hard-code a magic number that also appears in the source
documents. Every threshold, weight, and latency target lives here, is
read from an environment variable, and falls back to the exact default
documented in the spec.

If a future recalibration is needed, change it here — one line, one place.
"""

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field


class Settings(BaseSettings):
    # ------------------------------------------------------------------
    # Section 8 — Dual-channel tension architecture
    # ------------------------------------------------------------------
    # Channel A: pose-derived tension weights (must sum to 1.0)
    TENSION_POSE_SHOULDER_WEIGHT: float = Field(default=0.40)
    TENSION_POSE_FORWARD_HEAD_WEIGHT: float = Field(default=0.35)
    TENSION_POSE_WRIST_VELOCITY_WEIGHT: float = Field(default=0.25)

    # Channel B: physiological (glove) tension weights (must sum to 1.0)
    GLOVE_HRV_WEIGHT: float = Field(default=0.40)
    GLOVE_CLENCH_WEIGHT: float = Field(default=0.35)
    GLOVE_FIDGET_WEIGHT: float = Field(default=0.25)

    # Merged tension: equal weight between the two channels
    MERGED_TENSION_POSE_WEIGHT: float = Field(default=0.5)
    MERGED_TENSION_GLOVE_WEIGHT: float = Field(default=0.5)

    # Suppression event — four independently-measured conditions,
    # ALL must hold simultaneously on the same tick (Section 8).
    SUPPRESSION_FIDGET_MAX: float = Field(default=0.25)       # fidget_score < this
    SUPPRESSION_CLENCH_MIN: float = Field(default=0.70)       # clench_score > this
    # hrv_tension > this.
    #
    # # TODO(clarify): MEASURED AGAINST REAL DATA, AND IT LOOKS UNDISCRIMINATIVE.
    # This threshold is spec'd (Section 8) so it has NOT been changed here —
    # Section 0.5 is explicit that thresholds do not drift silently. But it
    # should be recalibrated, and there are now real numbers to do it with.
    #
    # Under the firmware's calibrated SDNN normalisation (12-150 ms),
    # hrv_tension >= 0.65 corresponds to SDNN <= 60.3 ms, which is
    # 75.2% of ordinary healthy-adult 30-second windows
    # (21,592 windows, 9 adults aged 24-55, PhysioNet RR-interval database).
    #
    # In other words the "high HRV tension" condition is satisfied by three
    # quarters of ordinary resting physiology. It is close to always-true, so
    # it contributes almost nothing to the four-condition suppression
    # conjunction — the specificity is being carried by the other three.
    # It was 60.9% under the old uncalibrated range, so this is a
    # pre-existing problem that calibration exposed rather than caused.
    #
    # Measured candidates, same data, same normalisation:
    #     hrv_tension >= 0.877  -> bottom 25% of SDNN
    #     hrv_tension >= 0.933  -> bottom 10%
    #     hrv_tension >= 0.960  -> bottom  5%
    #
    # Choosing among these is a clinical decision about how unusual a state
    # should be before it counts, not an engineering one. Flagged for the
    # clinical lead. See tests/test_hrv_calibration.py, which pins the
    # measurement so this cannot be quietly forgotten.
    SUPPRESSION_HRV_MIN: float = Field(default=0.65)
    SUPPRESSION_POSE_MAX: float = Field(default=0.40)         # tension_pose < this

    # Budget: suppression detection must complete within this window of
    # receiving a tension_glove tick (Section 8) — pure arithmetic, no I/O.
    SUPPRESSION_COMPUTE_BUDGET_MS: float = Field(default=5.0)

    # ------------------------------------------------------------------
    # Section 10 — Safety gate
    # ------------------------------------------------------------------
    # Check B — trajectory: fires when delta2_R < this value (per hour^2).
    TRAJECTORY_DELTA2R_THRESHOLD: float = Field(default=-0.15)

    # Check C — physiological suppression co-occurrence. Only enriches an
    # already-fired Check A; never triggers CRISIS_OVERRIDE independently.
    SUPPRESSION_COOCCURRENCE_THRESHOLD: float = Field(default=0.50)

    # Combined budget for all three safety-gate checks (Section 10 / 19).
    SAFETY_GATE_LATENCY_BUDGET_MS: float = Field(default=200.0)

    # Emergency-mode countdown before an uncancelled crisis fires Twilio.
    CRISIS_COUNTDOWN_SECONDS: int = Field(default=3)

    # End-to-end latency targets (Section 10) — asserted in integration
    # tests, not just documented.
    CRISIS_UI_LATENCY_TARGET_SECONDS: float = Field(default=2.0)
    TWILIO_DELIVERY_TARGET_SECONDS: float = Field(default=30.0)

    # ------------------------------------------------------------------
    # Section 11 — Multi-agent CBT pipeline
    # ------------------------------------------------------------------
    AGENT_A_CONFIDENCE_COMMIT_THRESHOLD: float = Field(default=0.6)  # below -> 'uncertain', still committed
    AGENT_B_INVOKE_CONFIDENCE_THRESHOLD: float = Field(default=0.6)  # Agent B only called if Agent A confidence >= this
    AGENT_B_MAX_WORDS: int = Field(default=30)
    # # TODO(clarify): PROPOSED, NOT SPEC. Section 11 gives a maximum and no
    # minimum. A floor is still needed: "Why?" satisfies every stated
    # constraint (ends in '?', under 30 words) and is not a Socratic prompt —
    # it is an interrogation. Three words is the shortest thing that can
    # carry a subject and an object; it has not been validated against
    # anything, and a clinician should set the real number.
    AGENT_B_MIN_WORDS: int = Field(default=3)
    AGENT_B_CONTEXT_WINDOW: int = Field(default=3)  # last N committed Agent A outputs for continuity
    EVIDENCE_QUOTE_MIN_CHARS: int = Field(default=1)
    EVIDENCE_QUOTE_MAX_CHARS: int = Field(default=500)

    OLLAMA_MODEL: str = Field(default="llama3:8b")
    OLLAMA_BASE_URL: str = Field(default="http://localhost:11434")

    CBT_DISTORTION_TYPES: tuple = (
        "all_or_nothing",
        "catastrophizing",
        "overgeneralization",
        "mental_filter",
        "disqualifying_positive",
        "mind_reading",
        "fortune_telling",
        "magnification_minimization",
        "emotional_reasoning",
        "should_statements",
        "labeling",
        "personalization",
    )

    # ------------------------------------------------------------------
    # Section 12 — CfC temporal model
    # ------------------------------------------------------------------
    CFC_HIDDEN_SIZE: int = Field(default=32)
    # [distortion_severity, merged_tension, session_gap_hours,
    #  suppression_index, facial_tension]
    #
    # Section 12 specifies a FOUR-element vector. The fifth element is an
    # addition: the facial channel, requested after the pose-only model was
    # found to ignore the face entirely. It is appended rather than
    # substituted, so the four documented inputs keep their meaning and their
    # positions, and `merged_tension` / `suppression_index` keep the exact
    # Section 8 definitions — the face does not enter either of them.
    #
    # Changing this invalidates any checkpoint trained at the old size, so
    # ml/population_prior.pt was regenerated when it moved.
    CFC_INPUT_SIZE: int = Field(default=5)
    CFC_TAU_SCALE_FACTOR: float = Field(default=0.5)
    CFC_SUPPRESSION_TAU_ROUTING_THRESHOLD: float = Field(default=0.4)  # strict '>' per spec
    CFC_BASELINE_SESSION_COUNT: int = Field(default=5)  # population_prior_applied flips False after this many real sessions
    CFC_POPULATION_PRIOR_PATH: str = Field(default="ml/population_prior.pt")

    # ------------------------------------------------------------------
    # Facial channel (addition — no source-document formula exists)
    # ------------------------------------------------------------------
    #
    # # TODO(clarify): THESE WEIGHTS ARE PROPOSED, NOT SPEC.
    # The pose weights (0.40/0.35/0.25) and glove weights (0.40/0.35/0.25)
    # are fixed numbers from the source documents. Nothing equivalent exists
    # for facial data. The three below are a starting proposal over the
    # blendshape categories most plausibly related to facial tension; they
    # are unvalidated, every UI surface that shows the result labels it
    # provisional, and they need real weights before the channel carries any
    # clinical weight. They sum to 1.0 only by construction, not by evidence.
    FACE_BROW_WEIGHT: float = Field(default=0.40)
    FACE_EYE_WEIGHT: float = Field(default=0.30)
    FACE_MOUTH_WEIGHT: float = Field(default=0.30)

    # Gaze cone half-angle, in degrees, within which the head/eye axis counts
    # as directed at the camera. Scores fall to zero by twice this angle.
    #
    # NOTE: this measures orientation toward the CAMERA, which is not the
    # same as eye contact with a person — the camera sits above or beside the
    # screen the interviewer's face is on. Every surface says "toward the
    # camera" for that reason.
    FACE_GAZE_ON_CAMERA_DEGREES: float = Field(default=12.0)

    # Blink detection: a downward crossing of this coefficient, with a
    # refractory period so one slow closure is not counted several times.
    FACE_BLINK_THRESHOLD: float = Field(default=0.5)
    FACE_BLINK_REFRACTORY_SECONDS: float = Field(default=0.12)
    # A blink RATE means nothing extrapolated from a couple of seconds, so it
    # is reported as unavailable until this much has been observed.
    FACE_BLINK_MIN_WINDOW_SECONDS: float = Field(default=10.0)

    # Face tracking runs at a fraction of the pose rate — see
    # frontend/src/lib/visionConfig.ts for the browser-side pacing.
    FACE_TRACKING_TARGET_FPS: int = Field(default=10)
    FACE_TICK_INTERVAL_MS: int = Field(default=1000)

    # ------------------------------------------------------------------
    # Section 6 — Hardware / glove
    # ------------------------------------------------------------------
    GLOVE_BAUD_RATE: int = Field(default=9600)
    GLOVE_EMIT_INTERVAL_MS: int = Field(default=200)  # 5 Hz firmware emit rate
    GLOVE_TELEMETRY_SEND_INTERVAL_MS: int = Field(default=1000)  # browser -> backend send rate
    GLOVE_ROLLING_BUFFER_SIZE: int = Field(default=5)  # rolling sample buffer per field
    GLOVE_SERIAL_TIMEOUT_SECONDS: float = Field(default=3.0)
    GLOVE_CALIBRATION_WINDOW_SECONDS: int = Field(default=30)
    GLOVE_FLEX_SPIKE_REJECTION_DELTA: float = Field(default=0.4)  # |current - prev| > this -> hold previous value
    GLOVE_HRV_ROLLING_WINDOW_SECONDS: int = Field(default=30)  # SDNN rolling window

    # ------------------------------------------------------------------
    # Section 7 — Pose (frontend) pipeline
    # ------------------------------------------------------------------
    POSE_ROLLING_NORMALIZATION_FRAMES: int = Field(default=60)  # 60-frame rolling min-max normalization
    POSE_SEND_INTERVAL_MS: int = Field(default=1000)
    POSE_SEND_SAMPLE_COUNT: int = Field(default=5)  # "last 5 pose readings" per tick

    # ------------------------------------------------------------------
    # Section 7 — Ambient glow colors (the only two colors given explicitly)
    # ------------------------------------------------------------------
    GLOW_COLOR_AI_SPEAKING: str = Field(default="#4A90D9")   # blue
    GLOW_COLOR_USER_SPEAKING: str = Field(default="#F5A623")  # amber

    # ------------------------------------------------------------------
    # Section 13 — Clinical PDF export
    # ------------------------------------------------------------------
    PDF_EXPORT_LATENCY_TARGET_SECONDS: float = Field(default=10.0)  # for a 90-day range
    PDF_DISCLAIMER_SUPPRESSION: str = Field(
        default="Suppression events are cross-modal physiological observations. Not clinical diagnostic signals."
    )
    PDF_DISCLAIMER_AI: str = Field(
        default="AI-assisted classification, not clinical diagnosis."
    )
    PDF_HEATMAP_TOP_EVIDENCE_COUNT: int = Field(default=5)  # top-5 severity-ranked confirmed events on page 3

    # ------------------------------------------------------------------
    # Section 1 — Motivating-context figures. Reproduced verbatim,
    # attributed, and NEVER restated more dramatically anywhere in the app.
    # ------------------------------------------------------------------
    WHO_PSYCHIATRISTS_PER_100K_INDIA: float = Field(default=0.3)
    WHO_CITATION_YEAR: int = Field(default=2021)
    CLINICAL_COVERAGE_PERCENT_OF_WEEK: float = Field(default=0.6)  # "less than 0.6% of a patient's waking hours"

    # ------------------------------------------------------------------
    # Demo mode — SIMULATED SIGNALS ONLY
    #
    # Section 0.3 ("never blend synthetic data with real data") governs
    # everything below. Demo mode exists so the system can be shown and
    # exercised without the CRN Glove attached; it is NOT a data source.
    # Its telemetry is generated by services/demo_signal_service.py, is
    # served over its own WS route (routers/demo.py), and is NEVER
    # written to sessions / glove_ticks / tension_ticks / session_events
    # / cfc_trajectory_log. routers/demo.py imports no DB layer at all,
    # and tests/test_demo_isolation.py asserts that statically.
    #
    # The MATH demo mode runs is the real math — the same
    # suppression_service.compute_tick and cfc_service code paths the
    # live session uses. Only the inputs are simulated, and every
    # surface that shows them is labelled as such.
    # ------------------------------------------------------------------
    DEMO_MODE_ENABLED: bool = Field(default=True)
    DEMO_TICK_INTERVAL_MS: int = Field(default=1000)   # matches GLOVE_TELEMETRY_SEND_INTERVAL_MS
    DEMO_SEED: int = Field(default=1729)               # deterministic, reproducible demo runs
    DEMO_BANNER_TEXT: str = Field(
        default="DEMO MODE — simulated signals. No sensor is connected and nothing here is recorded."
    )
    # Physiologically-plausible display ranges for the simulated raw
    # MAX30102 outputs. These are DISPLAY-ONLY simulation bounds for demo
    # mode, not calibration constants and not clinical reference ranges.
    # Calibrated against real data (2026-08): p1-p99 of 30-second-window mean
    # heart rate over 21,592 windows from 9 healthy adults aged 24-55
    # (PhysioNet RR-interval database). Previously (58, 104), a guess that
    # excluded both tails of ordinary adult physiology.
    # Reproduce with: python -m ml.validation.hrv_reference
    DEMO_BPM_RANGE: tuple = (50, 110)
    # Same source. Previously (18.0, 92.0). Matches the firmware's calibrated
    # SDNN normalisation range so the simulator and the real device span the
    # same physiology.
    DEMO_SDNN_RANGE_MS: tuple = (12.0, 150.0)
    # The CfC input vector's third element is `session_gap_hours`, which in
    # a live session is measured from users.last_session_at. A demo stream
    # has no previous session, so there is nothing to measure. Rather than
    # leave the element undefined or quietly pass 0.0 (which would make the
    # derivative guard swallow every derivative), demo mode passes this
    # NOMINAL daily-check-in cadence and labels it as nominal wherever it
    # is shown. It is a stand-in, not a measurement.
    DEMO_NOMINAL_SESSION_GAP_HOURS: float = Field(default=24.0)

    # ------------------------------------------------------------------
    # Section 12 — training (population prior + real-data fine-tune)
    # ------------------------------------------------------------------
    CFC_TRAIN_EPOCHS: int = Field(default=400)
    CFC_TRAIN_LR: float = Field(default=1e-3)
    CFC_TRAIN_BATCH_SIZE: int = Field(default=16)
    CFC_TRAIN_VAL_FRACTION: float = Field(default=0.2)
    CFC_TRAIN_EARLY_STOP_PATIENCE: int = Field(default=30)
    CFC_TRAIN_SEED: int = Field(default=42)
    # Minimum number of REAL completed sessions a user must have before
    # ml/cfc_finetune.py will train anything on their data. Below this
    # the fine-tune refuses rather than fitting noise (Section 0.4 —
    # never round up a clinical claim, including a claim of fit).
    CFC_FINETUNE_MIN_REAL_SESSIONS: int = Field(default=10)
    CFC_METRICS_PATH: str = Field(default="ml/population_prior_metrics.json")

    # ------------------------------------------------------------------
    # Whisper / audio
    # ------------------------------------------------------------------
    WHISPER_MODEL_SIZE: str = Field(default="tiny")  # 'tiny' or 'base' per spec
    AUDIO_CHUNK_SECONDS: int = Field(default=5)

    # STT runs on faster-whisper (CTranslate2), NOT openai-whisper. The
    # latter decodes by shelling out to an ffmpeg BINARY that pip cannot
    # install; the first spoken word of any session raised because of it.
    WHISPER_DEVICE: str = Field(default="cpu")
    WHISPER_COMPUTE_TYPE: str = Field(default="int8")  # int8 keeps a tiny model real-time on CPU
    # Pinning the language skips per-chunk language detection, which on a
    # 5-second chunk is both slow and unreliable. Empty means auto-detect.
    WHISPER_LANGUAGE: str = Field(default="en")

    # Decoder guards against hallucinated/looped transcripts. These are
    # faster-whisper's own defaults, named here because this transcript
    # becomes what the safety gate scans and a permanent clinical record —
    # they must not be tuned by accident. See services/whisper_service.py.
    WHISPER_NO_SPEECH_THRESHOLD: float = Field(default=0.6)
    WHISPER_COMPRESSION_RATIO_THRESHOLD: float = Field(default=2.4)  # high gzip ratio == repetition

    # TTS provider: 'pyttsx3' (local OS speech engine — offline, no key, no
    # model download), 'coqui' (local neural TTS), or 'elevenlabs'.
    # ElevenLabs is the ONE exception to this system's local-first design
    # and is demo-only (Section 4), so it is opt-in and never a default.
    #
    # Read from settings rather than os.environ: the .env file is loaded by
    # pydantic-settings and never reaches os.environ, so an os.environ
    # lookup silently ignored whatever CRN_TTS_PROVIDER was set to.
    TTS_PROVIDER: str = Field(default="pyttsx3")

    # ------------------------------------------------------------------
    # Database / auth (dev defaults — never real secrets)
    # ------------------------------------------------------------------
    DATABASE_URL: str = Field(default="sqlite+aiosqlite:///./crn_dev.db")
    SUPABASE_URL: str = Field(default="")
    SUPABASE_JWT_SECRET: str = Field(default="")

    # Twilio — must be supplied by the user; never stubbed with a fake
    # credential that could accidentally ship (Section 17.4).
    TWILIO_ACCOUNT_SID: str = Field(default="")
    TWILIO_AUTH_TOKEN: str = Field(default="")
    TWILIO_FROM_NUMBER: str = Field(default="")

    ELEVENLABS_API_KEY: str = Field(default="")  # demo-only TTS convenience

    model_config = SettingsConfigDict(env_file=".env", env_prefix="CRN_", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
