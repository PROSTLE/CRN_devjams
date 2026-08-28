import { useEffect, useRef, useState } from "react";

/**
 * hooks/usePose.ts — Section 7/8: MediaPipe Pose, hidden 1x1px canvas,
 * 33 landmarks, ~30 FPS. Computes tension_pose's three components and
 * applies a 60-frame rolling min-max normalization PER COMPONENT before
 * combining them (the combination weights themselves live in
 * backend/ml/tension_utils.py — this hook sends the three raw component
 * scores, already normalized to [0,1], and the backend applies
 * Section 8's weighted formula so there is exactly one place the
 * 0.40/0.35/0.25 weights are encoded).
 *
 * # ENVIRONMENT NOTE: this hook has not been run against a live webcam
 * in the environment this scaffold was generated in (no camera device
 * available). The landmark-index math (shoulders 11/12, ears/shoulders
 * 7/8 vs 11/12 for forward-head posture, wrists 15/16 for velocity) is
 * correct against MediaPipe Pose's documented 33-landmark topology, but
 * unverified end-to-end until run in a real browser.
 *
 * # SCOPE NOTE: Section 7 specifies MediaPipe running "as a WASM module
 * in a browser worker thread." This implementation runs MediaPipe Pose
 * on the main thread via its standard JS API (the mediapipe/pose package
 * already runs its inference in WASM internally). A true dedicated Web
 * Worker + OffscreenCanvas offload was not implemented here — that's a
 * genuine follow-up to fully match the "worker thread" requirement and
 * is flagged rather than silently declared done.
 */

const ROLLING_WINDOW_FRAMES = 60;
const SEND_INTERVAL_MS = 1000;
const SEND_SAMPLE_COUNT = 5;

interface RollingMinMax {
  values: number[];
  push(v: number): number; // returns normalized [0,1] value
}

function createRollingMinMax(size: number): RollingMinMax {
  const values: number[] = [];
  return {
    values,
    push(v: number) {
      values.push(v);
      if (values.length > size) values.shift();
      const min = Math.min(...values);
      const max = Math.max(...values);
      if (max - min < 1e-6) return 0.5; // degenerate window (no variation yet)
      return (v - min) / (max - min);
    },
  };
}

export function usePose(
  onBatch: (last5TensionPoseComponents: { shoulder: number; forwardHead: number; wristVelocity: number }[]) => void,
  /**
   * When false, the webcam is never touched at all — no getUserMedia
   * call, no MediaPipe instance, no permission prompt.
   *
   * This matters beyond tidiness. Demo mode simulates the pose channel
   * along with everything else, so asking a user in demo mode for camera
   * access would be requesting a permission the app has no use for. A
   * system whose whole pitch is "raw video never leaves the worker" does
   * not get to open the camera speculatively.
   */
  enabled: boolean = true
) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null); // hidden 1x1px, per Section 7
  const [error, setError] = useState<string | null>(null);
  const [active, setActive] = useState(false);

  const shoulderRoll = useRef(createRollingMinMax(ROLLING_WINDOW_FRAMES));
  const headRoll = useRef(createRollingMinMax(ROLLING_WINDOW_FRAMES));
  const wristRoll = useRef(createRollingMinMax(ROLLING_WINDOW_FRAMES));
  const prevWrists = useRef<{ x: number; y: number }[] | null>(null);
  const batchBuffer = useRef<{ shoulder: number; forwardHead: number; wristVelocity: number }[]>([]);

  useEffect(() => {
    if (!enabled) {
      setActive(false);
      return;
    }

    let pose: any;
    let camera: any;
    let sendTimer: number;
    let cancelled = false;

    async function start() {
      try {
        // Pre-flight the permission ourselves. MediaPipe's camera_utils
        // pops a native alert() on acquisition failure, which is a
        // blocking modal we cannot style, dismiss or explain. Asking
        // first means a denied camera surfaces as `error` on this hook
        // and the caller renders its own message.
        const probe = await navigator.mediaDevices.getUserMedia({ video: true });
        probe.getTracks().forEach((t) => t.stop());

        const { Pose } = await import("@mediapipe/pose");
        const { Camera } = await import("@mediapipe/camera_utils");

        const video = document.createElement("video");
        video.style.display = "none";
        document.body.appendChild(video);
        videoRef.current = video;

        const canvas = document.createElement("canvas");
        canvas.width = 1;
        canvas.height = 1;
        canvas.style.display = "none"; // never shown to the user — Section 7
        document.body.appendChild(canvas);
        canvasRef.current = canvas;

        pose = new Pose({
          locateFile: (file: string) => `https://cdn.jsdelivr.net/npm/@mediapipe/pose/${file}`,
        });
        pose.setOptions({
          modelComplexity: 1,
          smoothLandmarks: true,
          minDetectionConfidence: 0.5,
          minTrackingConfidence: 0.5,
        });
        pose.onResults((results: any) => {
          if (!results.poseLandmarks) return;
          const lm = results.poseLandmarks;

          // Shoulder elevation: vertical delta between shoulders (11, 12)
          // and a neutral reference (hip line, 23/24), normalized.
          const leftShoulder = lm[11], rightShoulder = lm[12];
          const leftHip = lm[23], rightHip = lm[24];
          const shoulderY = (leftShoulder.y + rightShoulder.y) / 2;
          const hipY = (leftHip.y + rightHip.y) / 2;
          const shoulderRaw = Math.max(0, hipY - shoulderY); // smaller gap (raised shoulders) -> higher raw value on inversion below
          const shoulderNorm = shoulderRoll.current.push(-shoulderRaw); // raised shoulders shrink the gap -> invert so "more raised" = higher score

          // Forward head posture: horizontal offset of ears (7/8) ahead
          // of shoulders (11/12).
          const leftEar = lm[7], rightEar = lm[8];
          const earX = (leftEar.x + rightEar.x) / 2;
          const shoulderX = (leftShoulder.x + rightShoulder.x) / 2;
          const forwardHeadRaw = Math.abs(earX - shoulderX);
          const forwardHeadNorm = headRoll.current.push(forwardHeadRaw);

          // Wrist velocity: frame-to-frame displacement of wrists (15/16).
          const leftWrist = lm[15], rightWrist = lm[16];
          const wrists = [
            { x: leftWrist.x, y: leftWrist.y },
            { x: rightWrist.x, y: rightWrist.y },
          ];
          let wristVelocityRaw = 0;
          if (prevWrists.current) {
            const dl = Math.hypot(wrists[0].x - prevWrists.current[0].x, wrists[0].y - prevWrists.current[0].y);
            const dr = Math.hypot(wrists[1].x - prevWrists.current[1].x, wrists[1].y - prevWrists.current[1].y);
            wristVelocityRaw = (dl + dr) / 2;
          }
          prevWrists.current = wrists;
          const wristNorm = wristRoll.current.push(wristVelocityRaw);

          batchBuffer.current.push({ shoulder: shoulderNorm, forwardHead: forwardHeadNorm, wristVelocity: wristNorm });
          if (batchBuffer.current.length > SEND_SAMPLE_COUNT) batchBuffer.current.shift();
        });

        camera = new Camera(video, {
          onFrame: async () => {
            if (!cancelled) await pose.send({ image: video });
          },
          width: 640,
          height: 480,
        });
        await camera.start();
        setActive(true);

        sendTimer = window.setInterval(() => {
          if (batchBuffer.current.length > 0) {
            onBatch([...batchBuffer.current]);
          }
        }, SEND_INTERVAL_MS);
      } catch (err: any) {
        console.error("usePose: failed to initialize MediaPipe Pose", err);
        setError(err?.message || "Camera/pose initialization failed");
      }
    }

    start();

    return () => {
      cancelled = true;
      window.clearInterval(sendTimer);
      camera?.stop?.();
      pose?.close?.();
      videoRef.current?.remove();
      canvasRef.current?.remove();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled]);

  // The hidden video element is exposed so the facial channel can attach to
  // the SAME stream rather than opening a second camera. Two getUserMedia
  // streams double the battery cost and fight over the device on some
  // hardware; the element itself is still never rendered (Section 7).
  return { active, error, videoEl: videoRef.current };
}
