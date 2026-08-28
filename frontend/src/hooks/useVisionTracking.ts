import { RefObject, useCallback, useEffect, useRef, useState } from "react";

import {
  Landmark,
  POSE_LINKS,
  PoseComponents,
  combinePoseComponents,
  computePoseComponents,
  createPoseNormalizers,
} from "../lib/poseMath";
import { FacialChannel, computeFacialChannel } from "../lib/faceMath";
import { ClientConfig } from "../lib/signals";
import { VISION_CONFIG } from "../lib/visionConfig";

/**
 * hooks/useVisionTracking.ts — the camera, made visible.
 *
 * Runs MediaPipe Pose and MediaPipe Face Landmarker over ONE camera stream
 * (two streams would double the battery cost and can fight over the device on
 * some hardware) and hands back everything needed to draw an overlay and
 * print live numbers.
 *
 * TWO INDEPENDENT TRACKERS, DELIBERATELY
 * --------------------------------------
 * Pose and face are separate detectors with separate state and separate error
 * handling. A face-tracking failure must never stall pose tracking or vice
 * versa: they measure different things, and the pose channel is the one that
 * actually feeds `tension_pose`. Face runs at a lower cadence than pose
 * (`FACE_EVERY_NTH_FRAME`) rather than letting both degrade unevenly when the
 * two models compete for the same frame budget.
 *
 * WHAT THIS IS NOT
 * ----------------
 * This is facial LANDMARK tracking, not facial recognition. No embeddings, no
 * identity matching, no "who is this" logic — only the geometric position of
 * points on whatever face is currently in frame, the same category of signal
 * as the pose landmarks with more points.
 *
 * And the blendshape values are surfaced raw, under their real model category
 * names. No interpretive layer turns them into "looks stressed" or "looks
 * sad": that would be a clinical-sounding claim with nothing behind it, and
 * it is exactly what Section 0 of the build spec exists to prevent.
 *
 * PRIVACY
 * -------
 * The video element is visible on this screen, but no frame ever leaves it.
 * Nothing here uploads, records or persists an image; only derived landmark
 * and blendshape numbers exist outside the `<video>` tag, matching how pose
 * and glove data are already handled.
 */

export interface Blendshape {
  categoryName: string;
  score: number;
}

export type TrackerState = "idle" | "starting" | "running" | "denied" | "error" | "unsupported";

export interface VisionTrackingResult {
  state: TrackerState;
  error: string | null;
  /** Independent of the face tracker — pose can run when face fails. */
  faceState: TrackerState;
  faceError: string | null;

  poseDetected: boolean;
  /** Set when pose processing is failing, as distinct from finding no body. */
  poseError: string | null;
  poseLandmarks: Landmark[] | null;
  poseComponents: PoseComponents | null;
  tensionPose: number | null;

  faceDetected: boolean;
  faceLandmarks: Landmark[] | null;
  /** Raw model outputs, under their real category names. */
  blendshapes: Blendshape[];
  /** Derived facial channel: gaze, smile, openness, provisional tension. */
  facial: FacialChannel | null;
  /** Blinks per minute. Null until the window is long enough — a rate
   *  extrapolated from two seconds is noise wearing a unit. */
  blinkRate: number | null;
  /** Categories this build expects that the live model did not return. */
  missingCategories: string[];

  /** Measured, not assumed. */
  poseFps: number;
  faceFps: number;

  start: () => void;
  stop: () => void;
}

export function useVisionTracking(
  videoRef: RefObject<HTMLVideoElement>,
  config: ClientConfig | null,
  enabled: boolean
): VisionTrackingResult {
  const [state, setState] = useState<TrackerState>("idle");
  const [error, setError] = useState<string | null>(null);
  const [faceState, setFaceState] = useState<TrackerState>("idle");
  const [faceError, setFaceError] = useState<string | null>(null);

  const [poseDetected, setPoseDetected] = useState(false);
  const [faceDetected, setFaceDetected] = useState(false);
  const [poseComponents, setPoseComponents] = useState<PoseComponents | null>(null);
  const [blendshapes, setBlendshapes] = useState<Blendshape[]>([]);
  const [facial, setFacial] = useState<FacialChannel | null>(null);
  const [blinkRate, setBlinkRate] = useState<number | null>(null);
  const [missingCategories, setMissingCategories] = useState<string[]>([]);
  const [poseFps, setPoseFps] = useState(0);
  const [faceFps, setFaceFps] = useState(0);
  const [poseError, setPoseError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);

  // Landmarks live in refs, not state: they change every frame and the
  // overlay reads them from the animation loop. Putting 478 points through
  // React state 30 times a second would re-render the whole panel for data
  // only the canvas consumes.
  const poseLandmarksRef = useRef<Landmark[] | null>(null);
  const faceLandmarksRef = useRef<Landmark[] | null>(null);

  const normRef = useRef(createPoseNormalizers(VISION_CONFIG.POSE_ROLLING_WINDOW_FRAMES));
  const streamRef = useRef<MediaStream | null>(null);
  const poseRef = useRef<any>(null);
  const faceRef = useRef<any>(null);
  const rafRef = useRef(0);
  const frameCount = useRef(0);
  const poseFrames = useRef(0);
  const faceFrames = useRef(0);
  // Consecutive send() failures. Swallowing these entirely made a completely
  // broken pose channel look identical to "nobody is in frame" — the panel
  // would sit there reporting "No body detected" forever while the real
  // problem was that the model never loaded.
  const poseSendFailures = useRef(0);
  const runningRef = useRef(false);
  // Blink counting: a downward crossing with a refractory window, so one slow
  // closure is not counted several times as the value jitters across the line.
  const blink = useRef({ wasClosed: false, lastAt: -Infinity, count: 0 });
  const startedAt = useRef(0);

  const stop = useCallback(() => {
    runningRef.current = false;
    if (rafRef.current) cancelAnimationFrame(rafRef.current);
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
    try {
      poseRef.current?.close?.();
      faceRef.current?.close?.();
    } catch {
      /* closing an already-closed detector is not an error worth surfacing */
    }
    poseRef.current = null;
    faceRef.current = null;
    poseLandmarksRef.current = null;
    faceLandmarksRef.current = null;
    setPoseDetected(false);
    setFaceDetected(false);
    setBlendshapes([]);
    setFacial(null);
    setBlinkRate(null);
    setState("idle");
  }, []);

  const start = useCallback(async () => {
    if (runningRef.current) return;
    setState("starting");
    setError(null);
    setFaceError(null);

    // --- Camera ----------------------------------------------------------
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        video: { width: { ideal: 960 }, height: { ideal: 720 }, facingMode: "user" },
        audio: false,
      });
    } catch (err: any) {
      setState(err?.name === "NotAllowedError" ? "denied" : "error");
      setError(err?.message || "Could not open the camera.");
      return;
    }
    streamRef.current = stream;

    const video = videoRef.current;
    if (!video) {
      setState("error");
      setError("No video element to attach the camera to.");
      return;
    }
    video.srcObject = stream;
    await video.play().catch(() => {});

    // --- Pose ------------------------------------------------------------
    try {
      const { Pose } = await import("@mediapipe/pose");
      const pose = new Pose({
        locateFile: (file: string) => `${VISION_CONFIG.POSE_WASM_BASE}/${file}`,
      });
      pose.setOptions({
        modelComplexity: 1,
        smoothLandmarks: true,
        minDetectionConfidence: VISION_CONFIG.POSE_MIN_DETECTION_CONFIDENCE,
        minTrackingConfidence: VISION_CONFIG.POSE_MIN_TRACKING_CONFIDENCE,
      });
      pose.onResults((results: any) => {
        poseFrames.current++;
        const lm = results?.poseLandmarks as Landmark[] | undefined;
        if (!lm || lm.length === 0) {
          // No body in frame: clear it. Never leave the last skeleton on
          // screen as though it were still being detected.
          poseLandmarksRef.current = null;
          setPoseDetected(false);
          setPoseComponents(null);
          return;
        }
        poseLandmarksRef.current = lm;
        setPoseDetected(true);
        const c = computePoseComponents(lm, normRef.current);
        if (c) setPoseComponents(c);
      });
      poseRef.current = pose;
    } catch (err: any) {
      setState("error");
      setError(`Pose tracking failed to load: ${err?.message ?? err}`);
      return;
    }

    // --- Face (independent: its failure must not stop pose) ---------------
    setFaceState("starting");
    try {
      const { FilesetResolver, FaceLandmarker } = await import("@mediapipe/tasks-vision");
      const fileset = await FilesetResolver.forVisionTasks(VISION_CONFIG.FACE_WASM_BASE);
      const landmarker = await FaceLandmarker.createFromOptions(fileset, {
        baseOptions: { modelAssetPath: VISION_CONFIG.FACE_LANDMARKER_MODEL_PATH, delegate: "GPU" },
        outputFaceBlendshapes: true,
        outputFacialTransformationMatrixes: true,
        runningMode: "VIDEO",
        numFaces: 1,
        minFaceDetectionConfidence: VISION_CONFIG.FACE_MIN_DETECTION_CONFIDENCE,
      });
      faceRef.current = landmarker;
      setFaceState("running");
    } catch (err: any) {
      // Pose keeps running. The panel shows the face column as unavailable
      // with the real reason, rather than an empty section that reads as a
      // rendering bug.
      setFaceState("error");
      setFaceError(
        `Face landmarker unavailable: ${err?.message ?? err}. The model and WASM runtime are ` +
          `fetched at runtime, so this usually means no network access to the configured host.`
      );
    }

    // --- Loop -------------------------------------------------------------
    runningRef.current = true;
    startedAt.current = performance.now() / 1000;
    blink.current = { wasClosed: false, lastAt: -Infinity, count: 0 };
    setBlinkRate(null);
    setState("running");
    setPoseError(null);
    poseSendFailures.current = 0;
    let lastFpsAt = performance.now();
    let lastPoseAt = 0;
    const minPoseInterval = 1000 / Math.max(1, VISION_CONFIG.POSE_TARGET_FPS);

    const loop = async () => {
      if (!runningRef.current) return;
      const v = videoRef.current;
      const nowTs = performance.now();
      // Pace to the configured ceiling instead of once per animation frame:
      // rAF is ~60 Hz on real hardware, and feeding the detector at that rate
      // buys nothing and starves everything else on the page.
      if (v && v.readyState >= 2 && nowTs - lastPoseAt >= minPoseInterval) {
        lastPoseAt = nowTs;
        frameCount.current++;
        try {
          await poseRef.current?.send({ image: v });
          poseSendFailures.current = 0;
        } catch (err: any) {
          // One dropped frame is not an event. A sustained run of them means
          // the detector is not working, and saying so beats a permanently
          // empty readout that looks like an absent subject.
          poseSendFailures.current++;
          if (poseSendFailures.current === 30) {
            setPoseError(
              `Pose processing has failed on 30 consecutive frames: ${err?.message ?? err}. ` +
                `The Pose model and WASM runtime are fetched at runtime, so this usually means ` +
                `they could not be loaded from the configured host.`
            );
          }
        }

        // Face runs at a fraction of the pose rate. Measured, then throttled:
        // running both flat out on typical hardware starves the pose channel,
        // which is the one that actually feeds tension_pose.
        if (faceRef.current && frameCount.current % VISION_CONFIG.FACE_EVERY_NTH_FRAME === 0) {
          try {
            const res = faceRef.current.detectForVideo(v, performance.now());
            faceFrames.current++;
            const lms = res?.faceLandmarks?.[0];
            if (lms && lms.length) {
              faceLandmarksRef.current = lms;
              setFaceDetected(true);
              const cats = res?.faceBlendshapes?.[0]?.categories ?? [];
              // Category names come from what the model actually returned,
              // never a list hard-coded from memory.
              const list: Blendshape[] = cats.map((c: any) => ({
                categoryName: c.categoryName,
                score: c.score,
              }));
              setBlendshapes(list);

              const map: Record<string, number> = {};
              list.forEach((c) => {
                map[c.categoryName] = c.score;
              });

              // The 4x4 head transform is what makes gaze reliable. Deriving
              // head pose from a couple of landmark positions instead drifts
              // badly as the face moves across the frame.
              const matrix = res?.facialTransformationMatrixes?.[0]?.data ?? null;
              setFacial(
                computeFacialChannel(map, lms, matrix, {
                  brow: VISION_CONFIG.FACE_BROW_WEIGHT,
                  eye: VISION_CONFIG.FACE_EYE_WEIGHT,
                  mouth: VISION_CONFIG.FACE_MOUTH_WEIGHT,
                  gazeConeDeg: VISION_CONFIG.FACE_GAZE_ON_CAMERA_DEGREES,
                })
              );

              // If a model version renames or drops a category this build
              // sums over, say so — otherwise a term silently vanishes and
              // every dependent number shifts with nothing looking wrong.
              const expected = [
                ...VISION_CONFIG.SURFACED_BLENDSHAPES,
                "jawForward",
              ];
              const have = new Set(Object.keys(map));
              setMissingCategories(expected.filter((e) => !have.has(e)));

              // Blink counting.
              const blinkValue = ((map.eyeBlinkLeft ?? 0) + (map.eyeBlinkRight ?? 0)) / 2;
              const nowS = performance.now() / 1000;
              const closed = blinkValue >= VISION_CONFIG.FACE_BLINK_THRESHOLD;
              const b = blink.current;
              if (closed && !b.wasClosed) {
                if (nowS - b.lastAt >= VISION_CONFIG.FACE_BLINK_REFRACTORY_SECONDS) {
                  b.count += 1;
                  b.lastAt = nowS;
                }
              }
              b.wasClosed = closed;
              const elapsed = nowS - startedAt.current;
              setBlinkRate(
                elapsed >= VISION_CONFIG.FACE_BLINK_MIN_WINDOW_SECONDS
                  ? (b.count * 60) / elapsed
                  : null
              );
            } else {
              faceLandmarksRef.current = null;
              setFaceDetected(false);
              // Stale values must not linger: they would read as a current
              // measurement of a face that is no longer there.
              setBlendshapes([]);
              setFacial(null);
            }
          } catch {
            /* a dropped face frame is not fatal */
          }
        }

        const now = performance.now();
        if (now - lastFpsAt >= 1000) {
          setPoseFps(poseFrames.current);
          setFaceFps(faceFrames.current);
          poseFrames.current = 0;
          faceFrames.current = 0;
          lastFpsAt = now;
        }
        setTick((t) => (t + 1) % 1000000);
      }
      rafRef.current = requestAnimationFrame(loop);
    };
    rafRef.current = requestAnimationFrame(loop);
  }, [videoRef]);

  useEffect(() => {
    if (!enabled) stop();
    return () => stop();
  }, [enabled, stop]);

  const tensionPose =
    poseComponents && config ? combinePoseComponents(poseComponents, config.tension_pose_weights) : null;

  return {
    state,
    error,
    faceState,
    faceError,
    poseDetected,
    poseError,
    poseLandmarks: poseLandmarksRef.current,
    poseComponents,
    tensionPose,
    faceDetected,
    faceLandmarks: faceLandmarksRef.current,
    blendshapes,
    facial,
    blinkRate,
    missingCategories,
    poseFps,
    faceFps,
    start,
    stop,
    // `tick` is referenced so the consumer re-renders each frame for the
    // overlay; it carries no meaning of its own.
    ...({ _tick: tick } as {}),
  };
}

export { POSE_LINKS };
