/**
 * lib/visionConfig.ts — constants for the visible camera panel.
 *
 * Vision Mode is entirely client-side: the overlay and the readouts are
 * computed in the browser and never round-trip to the backend, so these
 * constants live here rather than in `backend/config.py`. Section 4's rule is
 * "one place per runtime", and this is that place for the browser-only half.
 *
 * The pose and glove thresholds that the BACKEND owns are still fetched from
 * `/config/client` and are deliberately not duplicated here.
 *
 * Every value below is overridable through Vite env vars so a deployment can
 * self-host the model and WASM rather than fetching them from a CDN.
 */

const env = import.meta.env;

export const VISION_CONFIG = {
  /**
   * The Face Landmarker model bundle. Fetched at runtime, so an offline or
   * network-restricted deployment must self-host it and point this at the
   * local copy — the panel reports the real fetch error rather than silently
   * showing an empty face column.
   */
  FACE_LANDMARKER_MODEL_PATH:
    env.VITE_CRN_FACE_MODEL_PATH ||
    "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task",

  /** WASM runtime for the Tasks Vision API. */
  FACE_WASM_BASE:
    env.VITE_CRN_FACE_WASM_BASE ||
    "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.22-rc.20250304/wasm",

  /** WASM/asset base for the legacy Pose solution already used by the app. */
  POSE_WASM_BASE: env.VITE_CRN_POSE_WASM_BASE || "https://cdn.jsdelivr.net/npm/@mediapipe/pose",

  /**
   * Face detection runs on every Nth pose frame.
   *
   * Not a guess: running both detectors flat out on the same frame starves
   * the pose channel, and pose is the one that actually feeds `tension_pose`.
   * Throttling the newer, heavier model explicitly is better than letting
   * both degrade unevenly and silently. The panel prints both measured frame
   * rates so this can be re-tuned against real numbers rather than assumed.
   */
  FACE_EVERY_NTH_FRAME: Number(env.VITE_CRN_FACE_EVERY_NTH_FRAME ?? 3),

  /**
   * Pose inference ceiling. requestAnimationFrame fires at ~60 Hz on real
   * hardware, which is roughly twice what the spec targets for pose and more
   * than the model can usefully consume — so the loop is paced explicitly
   * rather than running as fast as the display refreshes.
   */
  POSE_TARGET_FPS: Number(env.VITE_CRN_POSE_TARGET_FPS ?? 30),

  FACE_MIN_DETECTION_CONFIDENCE: Number(env.VITE_CRN_FACE_MIN_DETECTION_CONFIDENCE ?? 0.5),
  POSE_MIN_DETECTION_CONFIDENCE: 0.5,
  POSE_MIN_TRACKING_CONFIDENCE: 0.5,

  /**
   * Facial channel constants, mirroring backend/config.py so the two runtimes
   * agree. The backend copy is authoritative for anything reaching a session.
   *
   * # TODO(clarify): the three weights are PROPOSED, not spec. Pose and glove
   * both have documented weightings from the source documents; facial data
   * has none. Every surface showing the composite labels it provisional.
   */
  FACE_BROW_WEIGHT: 0.4,
  FACE_EYE_WEIGHT: 0.3,
  FACE_MOUTH_WEIGHT: 0.3,
  /** Cone half-angle for "directed at the camera". NOT the same as eye
   *  contact with a person — the camera is not where the other face is. */
  FACE_GAZE_ON_CAMERA_DEGREES: 12,
  FACE_BLINK_THRESHOLD: 0.5,
  FACE_BLINK_REFRACTORY_SECONDS: 0.12,
  FACE_BLINK_MIN_WINDOW_SECONDS: 10,

  /** Mirrors POSE_ROLLING_NORMALIZATION_FRAMES in backend/config.py. */
  POSE_ROLLING_WINDOW_FRAMES: 60,

  /**
   * How often the numeric readouts refresh. The overlay redraws every
   * animation frame (it is only re-rendering geometry that already exists),
   * but numbers flickering at 30 Hz are unreadable.
   */
  READOUT_INTERVAL_MS: Number(env.VITE_CRN_READOUT_INTERVAL_MS ?? 300),

  /**
   * Blendshapes surfaced by default, chosen as the ones plausibly related to
   * facial tension.
   *
   * # TODO(clarify): this is a DISPLAY selection, not a formula. There is no
   * documented facial-tension weighting anywhere in the source documents, the
   * way there is for pose (0.40/0.35/0.25) and glove (0.40/0.35/0.25). No
   * combined "facial tension score" is computed anywhere in this build, and
   * the face channel does not enter merged_tension, suppression_index, the
   * CfC input vector or the clinical PDF. Inventing a weighting and letting
   * it look like spec is exactly the failure mode Section 0 forbids — it
   * needs real weights signed off before it becomes a number.
   *
   * The full set the model returns is still shown in the panel; this is just
   * which ones are promoted to the top.
   */
  SURFACED_BLENDSHAPES: [
    "browDownLeft",
    "browDownRight",
    "browInnerUp",
    "eyeSquintLeft",
    "eyeSquintRight",
    "jawOpen",
    "mouthPressLeft",
    "mouthPressRight",
    "eyeBlinkLeft",
    "eyeBlinkRight",
    "mouthSmileLeft",
    "mouthSmileRight",
  ],
} as const;
