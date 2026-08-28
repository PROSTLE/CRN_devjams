/**
 * lib/faceMath.ts — the facial channel, browser side.
 *
 * Mirrors `backend/ml/facial_utils.py`. The face pipeline is entirely
 * client-side (the panel needs it at frame rate and a round-trip would make
 * it useless), so the derivation lives here and the backend module covers the
 * same quantities for anything that reaches a session.
 *
 * WHAT IS HERE AND WHAT IS DELIBERATELY NOT
 * -----------------------------------------
 * Here: gaze direction, smile, eye openness, blink rate, and a provisional
 * tension composite — all geometry or raw model outputs under their own
 * names.
 *
 * Not here, and not anywhere: a confidence score, a mood label, or anything
 * of the form "the user looks X". There is no validated mapping from facial
 * geometry to confidence; producing one would put an invented number beside
 * two real formulas looking equally official. See the backend module's
 * docstring for the full reasoning.
 */

export interface Landmark {
  x: number;
  y: number;
  z?: number;
}

/** MediaPipe Face Landmarker indices used below. */
export const FACE_IDX = {
  // Iris centres (present only with refined landmarks, which the Task API
  // returns by default for this model).
  leftIris: 468,
  rightIris: 473,
  // Eye corners, used to normalise iris offset against eye width.
  leftEyeInner: 133,
  leftEyeOuter: 33,
  rightEyeInner: 362,
  rightEyeOuter: 263,
  // Eyelids, for the vertical component.
  leftEyeTop: 159,
  leftEyeBottom: 145,
  rightEyeTop: 386,
  rightEyeBottom: 374,
} as const;

/**
 * Head orientation from the Face Landmarker's 4×4 transformation matrix.
 *
 * The matrix is column-major and includes the model-to-camera rotation, so
 * the yaw/pitch fall straight out of it. Deriving head pose from a couple of
 * landmark positions instead — the shortcut — is far noisier and drifts badly
 * as the face moves across the frame.
 */
export function headAnglesFromMatrix(m: number[] | Float32Array | null | undefined): {
  yawDeg: number;
  pitchDeg: number;
} | null {
  if (!m || m.length < 16) return null;
  // Column-major: r[row][col] = m[col * 4 + row].
  const r02 = m[8];
  const r12 = m[9];
  const r22 = m[10];
  const yaw = Math.atan2(r02, r22);
  const pitch = Math.atan2(-r12, Math.hypot(r02, r22));
  return { yawDeg: (yaw * 180) / Math.PI, pitchDeg: (pitch * 180) / Math.PI };
}

/**
 * Where the irises sit within the eye openings, in eye-widths from centre.
 *
 * Head pose alone is not gaze: someone can face the camera squarely and look
 * off to one side. This is the eye-in-socket half, and it is added to the
 * head angle so a sidelong glance is not scored as attention.
 */
export function irisOffset(landmarks: Landmark[] | null): { xOff: number; yOff: number } | null {
  if (!landmarks || landmarks.length <= FACE_IDX.rightIris) return null;
  const g = (i: number) => landmarks[i];
  const li = g(FACE_IDX.leftIris);
  const ri = g(FACE_IDX.rightIris);
  const lin = g(FACE_IDX.leftEyeInner);
  const lout = g(FACE_IDX.leftEyeOuter);
  const rin = g(FACE_IDX.rightEyeInner);
  const rout = g(FACE_IDX.rightEyeOuter);
  const ltop = g(FACE_IDX.leftEyeTop);
  const lbot = g(FACE_IDX.leftEyeBottom);
  const rtop = g(FACE_IDX.rightEyeTop);
  const rbot = g(FACE_IDX.rightEyeBottom);
  if (!li || !ri || !lin || !lout || !rin || !rout || !ltop || !lbot || !rtop || !rbot) return null;

  const per = (
    iris: Landmark,
    inner: Landmark,
    outer: Landmark,
    top: Landmark,
    bottom: Landmark
  ) => {
    const cx = (inner.x + outer.x) / 2;
    const cy = (top.y + bottom.y) / 2;
    const w = Math.abs(outer.x - inner.x) || 1e-6;
    const h = Math.abs(bottom.y - top.y) || 1e-6;
    return { x: (iris.x - cx) / w, y: (iris.y - cy) / h };
  };

  const l = per(li, lin, lout, ltop, lbot);
  const r = per(ri, rin, rout, rtop, rbot);
  return { xOff: (l.x + r.x) / 2, yOff: (l.y + r.y) / 2 };
}

/**
 * Combined gaze angle from the camera axis, in degrees.
 *
 * Head angle plus the eye-in-socket offset converted to degrees. The
 * conversion factors are approximate: an eye rotates roughly ±35° over its
 * usable range and the normalised offset spans about ±0.5, so ~70°/unit
 * horizontally. Vertical travel is smaller.
 *
 * # TODO(clarify): those two constants are geometry-of-the-eye estimates, not
 * measured against this camera or this model. They set how quickly gaze falls
 * off, so they want checking against a real calibration before the number is
 * used for anything beyond a live readout.
 */
export function gazeAngleDeg(
  head: { yawDeg: number; pitchDeg: number } | null,
  iris: { xOff: number; yOff: number } | null
): { yawDeg: number; pitchDeg: number } | null {
  if (!head) return null;
  const EYE_YAW_PER_UNIT = 70;
  const EYE_PITCH_PER_UNIT = 45;
  return {
    yawDeg: head.yawDeg + (iris ? iris.xOff * EYE_YAW_PER_UNIT : 0),
    pitchDeg: head.pitchDeg + (iris ? iris.yOff * EYE_PITCH_PER_UNIT : 0),
  };
}

/** Mirrors `compute_gaze_on_camera` in the backend module. */
export function gazeOnCamera(yawDeg: number, pitchDeg: number, coneDeg: number): number {
  const angle = Math.hypot(yawDeg, pitchDeg);
  if (angle <= coneDeg) return 1;
  const outer = coneDeg * 2;
  if (angle >= outer) return 0;
  return Math.max(0, Math.min(1, 1 - (angle - coneDeg) / (outer - coneDeg)));
}

export const FACIAL_TENSION_GROUPS = {
  brow: ["browDownLeft", "browDownRight", "browInnerUp"],
  eye: ["eyeSquintLeft", "eyeSquintRight"],
  mouth: ["mouthPressLeft", "mouthPressRight", "jawForward"],
} as const;

function meanOf(bs: Record<string, number>, names: readonly string[]): number | null {
  const present = names.filter((n) => n in bs).map((n) => bs[n]);
  return present.length ? present.reduce((a, b) => a + b, 0) / present.length : null;
}

export interface FacialChannel {
  faceDetected: boolean;
  smile: number | null;
  eyeOpenness: number | null;
  gazeOnCamera: number | null;
  gazeYawDeg: number | null;
  gazePitchDeg: number | null;
  /** PROVISIONAL — no documented formula exists. Labelled as such in the UI. */
  facialTension: number | null;
  components: { brow: number | null; eye: number | null; mouth: number | null };
}

export interface FacialWeights {
  brow: number;
  eye: number;
  mouth: number;
  gazeConeDeg: number;
}

export function computeFacialChannel(
  blendshapes: Record<string, number> | null,
  landmarks: Landmark[] | null,
  matrix: number[] | Float32Array | null,
  weights: FacialWeights
): FacialChannel {
  const empty: FacialChannel = {
    faceDetected: false,
    smile: null,
    eyeOpenness: null,
    gazeOnCamera: null,
    gazeYawDeg: null,
    gazePitchDeg: null,
    facialTension: null,
    components: { brow: null, eye: null, mouth: null },
  };
  if (!blendshapes || Object.keys(blendshapes).length === 0) return empty;

  const components = {
    brow: meanOf(blendshapes, FACIAL_TENSION_GROUPS.brow),
    eye: meanOf(blendshapes, FACIAL_TENSION_GROUPS.eye),
    mouth: meanOf(blendshapes, FACIAL_TENSION_GROUPS.mouth),
  };

  // A whole missing group means the composite refuses rather than quietly
  // recomputing over what is left — that would shift every value with
  // nothing on screen looking wrong.
  const facialTension =
    components.brow === null || components.eye === null || components.mouth === null
      ? null
      : Math.max(
          0,
          Math.min(
            1,
            weights.brow * components.brow +
              weights.eye * components.eye +
              weights.mouth * components.mouth
          )
        );

  const gaze = gazeAngleDeg(headAnglesFromMatrix(matrix), irisOffset(landmarks));
  const blink = meanOf(blendshapes, ["eyeBlinkLeft", "eyeBlinkRight"]);

  return {
    faceDetected: true,
    smile: meanOf(blendshapes, ["mouthSmileLeft", "mouthSmileRight"]),
    eyeOpenness: blink === null ? null : Math.max(0, Math.min(1, 1 - blink)),
    gazeOnCamera: gaze ? gazeOnCamera(gaze.yawDeg, gaze.pitchDeg, weights.gazeConeDeg) : null,
    gazeYawDeg: gaze?.yawDeg ?? null,
    gazePitchDeg: gaze?.pitchDeg ?? null,
    facialTension,
    components,
  };
}
