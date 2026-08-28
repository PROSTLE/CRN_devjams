import { useEffect, useRef, useState } from "react";

import { FacialChannel, computeFacialChannel } from "../lib/faceMath";
import { VISION_CONFIG } from "../lib/visionConfig";

/**
 * hooks/useFaceChannel.ts — the facial channel during a live session.
 *
 * Attaches the Face Landmarker to a video element someone else already owns
 * (usePose's hidden element), so a session runs ONE camera stream for both
 * pose and face.
 *
 * INVISIBLE BY DESIGN
 * -------------------
 * Nothing here renders. Section 7 keeps the patient's session screen free of
 * overlays and numbers, and that is unchanged — the observer effect is about
 * what the patient can SEE, not about what is computed. The derived scalars
 * go to the backend as the CfC's fifth input; the landmarks never leave the
 * browser and no frame is ever transmitted.
 *
 * If the model or its WASM runtime cannot be fetched, this reports the error
 * and the session continues without a facial channel — `facial_tension`
 * reaches the model as absent, which is a state it is built to handle. A
 * failed face tracker must never take a check-in down with it.
 */
export function useFaceChannel(
  videoEl: HTMLVideoElement | null,
  enabled: boolean
): { facial: FacialChannel | null; error: string | null } {
  const [facial, setFacial] = useState<FacialChannel | null>(null);
  const [error, setError] = useState<string | null>(null);
  const landmarker = useRef<any>(null);
  const raf = useRef(0);
  const frame = useRef(0);
  const running = useRef(false);

  useEffect(() => {
    if (!enabled || !videoEl) return;
    let cancelled = false;

    (async () => {
      try {
        const { FilesetResolver, FaceLandmarker } = await import("@mediapipe/tasks-vision");
        const fileset = await FilesetResolver.forVisionTasks(VISION_CONFIG.FACE_WASM_BASE);
        const lm = await FaceLandmarker.createFromOptions(fileset, {
          baseOptions: {
            modelAssetPath: VISION_CONFIG.FACE_LANDMARKER_MODEL_PATH,
            delegate: "GPU",
          },
          outputFaceBlendshapes: true,
          outputFacialTransformationMatrixes: true,
          runningMode: "VIDEO",
          numFaces: 1,
          minFaceDetectionConfidence: VISION_CONFIG.FACE_MIN_DETECTION_CONFIDENCE,
        });
        if (cancelled) {
          lm.close?.();
          return;
        }
        landmarker.current = lm;
        running.current = true;

        const loop = () => {
          if (!running.current) return;
          raf.current = requestAnimationFrame(loop);
          const v = videoEl;
          if (!v || v.readyState < 2) return;
          frame.current++;
          if (frame.current % VISION_CONFIG.FACE_EVERY_NTH_FRAME !== 0) return;
          try {
            const res = landmarker.current.detectForVideo(v, performance.now());
            const lms = res?.faceLandmarks?.[0];
            if (!lms || !lms.length) {
              // Face left frame. Report absence — never carry the last values
              // forward as though they were still current.
              setFacial(null);
              return;
            }
            const map: Record<string, number> = {};
            (res?.faceBlendshapes?.[0]?.categories ?? []).forEach((c: any) => {
              map[c.categoryName] = c.score;
            });
            setFacial(
              computeFacialChannel(
                map,
                lms,
                res?.facialTransformationMatrixes?.[0]?.data ?? null,
                {
                  brow: VISION_CONFIG.FACE_BROW_WEIGHT,
                  eye: VISION_CONFIG.FACE_EYE_WEIGHT,
                  mouth: VISION_CONFIG.FACE_MOUTH_WEIGHT,
                  gazeConeDeg: VISION_CONFIG.FACE_GAZE_ON_CAMERA_DEGREES,
                }
              )
            );
          } catch {
            /* a dropped face frame is not a session-ending event */
          }
        };
        raf.current = requestAnimationFrame(loop);
      } catch (err: any) {
        setError(
          `Facial channel unavailable: ${err?.message ?? err}. The session continues without it.`
        );
      }
    })();

    return () => {
      cancelled = true;
      running.current = false;
      if (raf.current) cancelAnimationFrame(raf.current);
      try {
        landmarker.current?.close?.();
      } catch {
        /* already closed */
      }
      landmarker.current = null;
      setFacial(null);
    };
  }, [videoEl, enabled]);

  return { facial, error };
}
