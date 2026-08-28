import { useCallback, useRef, useState } from "react";

import { useGlove } from "./useGlove";
import { usePose } from "./usePose";
import { ClientConfig, SignalFrame } from "../lib/signals";

/**
 * hooks/useLiveSignals.ts — real hardware, shaped into the same
 * `SignalFrame` the demo stream produces, so the 3D glove and the signal
 * panels render both without branching internally.
 *
 * WHAT IS AND ISN'T AUTHORITATIVE HERE
 * ------------------------------------
 * This hook computes composite / merged tension and the suppression index
 * IN THE BROWSER, for the device view's local readout. Those values are a
 * preview. During an actual session the backend recomputes all of them
 * from the same formulas in `ml/tension_utils.py`, and the backend's
 * numbers are the ones that reach the database, the safety gate and the
 * clinical PDF. Nothing here is persisted.
 *
 * The weights are fetched from `/config/client` rather than typed here.
 * Section 0.5 wants one place a threshold can be changed; a second copy
 * of 0.40 / 0.35 / 0.25 sitting in this file would silently disagree with
 * the backend after any recalibration. If the config has not loaded, this
 * hook returns nulls rather than computing with guessed weights.
 *
 * WHEN THE GLOVE IS ABSENT
 * ------------------------
 * `glove_connected` is false, every physiological field stays null, and
 * `mergedTension` collapses to `tensionPose` alone — the exact Section 8
 * fallback, with no substitute value anywhere. It does NOT quietly borrow
 * demo signal to fill the gap; that is what demo mode is for, and demo
 * mode is a different mode on purpose.
 */

const HISTORY_LENGTH = 90;

export function useLiveSignals(
  config: ClientConfig | null,
  /**
   * False in demo mode. When disabled, the webcam is never opened and no
   * permission is requested — demo mode simulates the pose channel too,
   * so there is nothing for a real camera to contribute.
   */
  enabled: boolean = true,
  historyLength = HISTORY_LENGTH
) {
  const [frame, setFrame] = useState<SignalFrame | null>(null);
  const [history, setHistory] = useState<SignalFrame[]>([]);
  const tickIndex = useRef(0);
  const latestPose = useRef<number | null>(null);
  const suppressionCount = useRef(0);

  // Pose components arrive as raw normalised components; the weighted
  // combination uses the fetched weights, never a local copy.
  const handlePoseBatch = useCallback(
    (batch: { shoulder: number; forwardHead: number; wristVelocity: number }[]) => {
      if (!config || batch.length === 0) return;
      const w = config.tension_pose_weights;
      const scalars = batch.map(
        (c) =>
          w.shoulder_elevation * c.shoulder +
          w.forward_head_posture * c.forwardHead +
          w.wrist_velocity * c.wristVelocity
      );
      latestPose.current = scalars.reduce((a, b) => a + b, 0) / scalars.length;
    },
    [config]
  );

  const pose = usePose(handlePoseBatch, enabled);

  const handleTelemetry = useCallback(
    (t: { hrv: number; fidget: number; clench: number; composite: number; bpm: number; sdnn: number }) => {
      if (!config) return; // no weights loaded -> compute nothing rather than guess

      const pose = latestPose.current;
      const th = config.suppression_thresholds;
      const mw = config.merged_tension_weights;

      const suppressionIndex = pose === null ? null : t.composite - pose;
      const mergedTension =
        pose === null ? null : mw.pose * pose + mw.glove * t.composite;

      const conditions =
        pose === null
          ? null
          : {
              fidgetBelowMax: t.fidget < th.fidget_max,
              clenchAboveMin: t.clench > th.clench_min,
              hrvAboveMin: t.hrv > th.hrv_min,
              poseBelowMax: pose < th.pose_max,
            };
      const fired = conditions
        ? conditions.fidgetBelowMax &&
          conditions.clenchAboveMin &&
          conditions.hrvAboveMin &&
          conditions.poseBelowMax
        : false;
      if (fired) suppressionCount.current += 1;

      const next: SignalFrame = {
        synthetic: false,
        source: "crn_glove_web_serial",
        tickIndex: tickIndex.current++,
        hrv: t.hrv,
        fidget: t.fidget,
        clench: t.clench,
        composite: t.composite,
        bpm: t.bpm,
        sdnn: t.sdnn,
        tensionPose: pose,
        suppressionIndex,
        mergedTension,
        suppressionFired: fired,
        suppressionEventsTotal: suppressionCount.current,
        conditions,
        // The CfC runs server-side over the session WebSocket. The device
        // view is a hardware check, not a session, so there is no
        // resilience score to show here — and null is the honest value,
        // not a placeholder.
        resilienceScore: null,
        deltaR: null,
        delta2R: null,
        tauRoutedToGloveChannel: false,
        computeMs: null,
        withinComputeBudget: true,
        tauModulator: null,
        // The firmware sends the four-sensor MEAN as one Clench field and
        // the accelerometer RMS as one Fidget field. It does not transmit
        // them individually (Section 6), so there is genuinely no
        // per-sensor data in live mode.
        perSensorAvailable: false,
        flexPerSensor: null,
        imuAxes: null,
        ppgSample: null,
      };

      setFrame(next);
      setHistory((prev) => {
        const arr = [...prev, next];
        return arr.length > historyLength ? arr.slice(arr.length - historyLength) : arr;
      });
    },
    [config, historyLength]
  );

  const glove = useGlove(handleTelemetry);

  return { glove, pose, frame, history };
}
