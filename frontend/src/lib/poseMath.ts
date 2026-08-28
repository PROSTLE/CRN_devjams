/**
 * lib/poseMath.ts — the MediaPipe-landmarks-to-tension-components maths, in
 * exactly one place.
 *
 * WHY THIS FILE EXISTS
 * --------------------
 * Two client surfaces now need the pose components: the hidden worker that
 * feeds a live session (`hooks/usePose.ts`) and the visible Vision Panel
 * (`hooks/useVisionTracking.ts`). Writing the landmark maths twice is how the
 * panel ends up quietly disagreeing with the session about what the camera
 * saw — the panel would look authoritative and be wrong, which is worse than
 * not having it. One implementation, imported by both.
 *
 * WHAT THIS FILE DOES *NOT* DO
 * ----------------------------
 * It does not apply the 0.40 / 0.35 / 0.25 weights. Those live in
 * `backend/config.py` and are fetched at runtime from `/config/client`, so a
 * recalibration is still a one-line change in one file (Section 0.5). This
 * module produces the three normalised component scores; the caller combines
 * them with the fetched weights.
 *
 * The backend recomputes all of this authoritatively during a real session.
 * Anything computed here is a client-side preview.
 */

/** MediaPipe Pose landmark indices used by the Section 8 formula. */
export const LANDMARK = {
  leftEar: 7,
  rightEar: 8,
  leftShoulder: 11,
  rightShoulder: 12,
  leftWrist: 15,
  rightWrist: 16,
  leftHip: 23,
  rightHip: 24,
} as const;

export interface PoseComponents {
  shoulder: number;
  forwardHead: number;
  wristVelocity: number;
}

export interface Landmark {
  x: number;
  y: number;
  z?: number;
  visibility?: number;
}

/**
 * A rolling min-max window, per component.
 *
 * Returns 0.5 for a degenerate window (no variation seen yet) rather than 0
 * or 1: a fresh window has no basis for calling the current value extreme in
 * either direction, and 0.5 is the only honest answer until it does.
 */
export function createRollingMinMax(size: number) {
  const values: number[] = [];
  return {
    values,
    push(v: number): number {
      values.push(v);
      if (values.length > size) values.shift();
      const min = Math.min(...values);
      const max = Math.max(...values);
      if (max - min < 1e-6) return 0.5;
      return (v - min) / (max - min);
    },
  };
}

export type RollingMinMax = ReturnType<typeof createRollingMinMax>;

export interface PoseNormalizers {
  shoulder: RollingMinMax;
  head: RollingMinMax;
  wrist: RollingMinMax;
  prevWrists: { x: number; y: number }[] | null;
}

export function createPoseNormalizers(windowFrames: number): PoseNormalizers {
  return {
    shoulder: createRollingMinMax(windowFrames),
    head: createRollingMinMax(windowFrames),
    wrist: createRollingMinMax(windowFrames),
    prevWrists: null,
  };
}

/**
 * Compute the three normalised component scores for one frame of landmarks.
 *
 * Mutates `norm` — it carries the rolling windows and the previous wrist
 * positions between frames.
 */
export function computePoseComponents(
  lm: Landmark[],
  norm: PoseNormalizers
): PoseComponents | null {
  if (!lm || lm.length <= LANDMARK.rightHip) return null;

  const leftShoulder = lm[LANDMARK.leftShoulder];
  const rightShoulder = lm[LANDMARK.rightShoulder];
  const leftHip = lm[LANDMARK.leftHip];
  const rightHip = lm[LANDMARK.rightHip];
  const leftEar = lm[LANDMARK.leftEar];
  const rightEar = lm[LANDMARK.rightEar];
  const leftWrist = lm[LANDMARK.leftWrist];
  const rightWrist = lm[LANDMARK.rightWrist];
  if (!leftShoulder || !rightShoulder || !leftHip || !rightHip || !leftEar || !rightEar) {
    return null;
  }

  // Shoulder elevation: the vertical shoulder-to-hip gap. Raised shoulders
  // shrink that gap, so the raw value is negated before normalising, giving
  // "more raised" a higher score.
  const shoulderY = (leftShoulder.y + rightShoulder.y) / 2;
  const hipY = (leftHip.y + rightHip.y) / 2;
  const shoulderRaw = Math.max(0, hipY - shoulderY);
  const shoulder = norm.shoulder.push(-shoulderRaw);

  // Forward head posture: horizontal offset of the ears ahead of the
  // shoulders.
  const earX = (leftEar.x + rightEar.x) / 2;
  const shoulderX = (leftShoulder.x + rightShoulder.x) / 2;
  const forwardHead = norm.head.push(Math.abs(earX - shoulderX));

  // Wrist velocity: frame-to-frame displacement of both wrists.
  let wristRaw = 0;
  if (leftWrist && rightWrist) {
    const wrists = [
      { x: leftWrist.x, y: leftWrist.y },
      { x: rightWrist.x, y: rightWrist.y },
    ];
    if (norm.prevWrists) {
      const dl = Math.hypot(wrists[0].x - norm.prevWrists[0].x, wrists[0].y - norm.prevWrists[0].y);
      const dr = Math.hypot(wrists[1].x - norm.prevWrists[1].x, wrists[1].y - norm.prevWrists[1].y);
      wristRaw = (dl + dr) / 2;
    }
    norm.prevWrists = wrists;
  }
  const wristVelocity = norm.wrist.push(wristRaw);

  return { shoulder, forwardHead, wristVelocity };
}

/**
 * Combine the three components into `tension_pose` using weights fetched from
 * the backend. Deliberately takes the weights as an argument rather than
 * importing constants: there is no second copy of 0.40/0.35/0.25 in this
 * bundle to drift out of sync.
 */
export function combinePoseComponents(
  c: PoseComponents,
  weights: { shoulder_elevation: number; forward_head_posture: number; wrist_velocity: number }
): number {
  const raw =
    weights.shoulder_elevation * c.shoulder +
    weights.forward_head_posture * c.forwardHead +
    weights.wrist_velocity * c.wristVelocity;
  return Math.max(0, Math.min(1, raw));
}

/** Skeleton links to draw, using the landmarks the formula actually reads. */
export const POSE_LINKS: [number, number][] = [
  [LANDMARK.leftShoulder, LANDMARK.rightShoulder],
  [LANDMARK.leftShoulder, LANDMARK.leftHip],
  [LANDMARK.rightShoulder, LANDMARK.rightHip],
  [LANDMARK.leftHip, LANDMARK.rightHip],
  [LANDMARK.leftShoulder, 13],
  [13, LANDMARK.leftWrist],
  [LANDMARK.rightShoulder, 14],
  [14, LANDMARK.rightWrist],
  [LANDMARK.leftEar, LANDMARK.leftShoulder],
  [LANDMARK.rightEar, LANDMARK.rightShoulder],
];
