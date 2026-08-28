/**
 * lib/signals.ts — the one shape the signal UI consumes, and the client
 * config fetch that supplies its thresholds.
 *
 * The 3D glove and the signal panels are driven by `SignalFrame` in both
 * modes, so the same components render live hardware and demo signal with
 * no branching inside them. `synthetic` is a required field, not an
 * optional one: a component can therefore never render a frame without
 * having been told which kind it is.
 *
 * The per-sensor arrays are the honest part of that shared shape. The real
 * firmware sends the MEAN of the four flex sensors as one `Clench` value
 * and the RMS of the accelerometer as one `Fidget` value; it never
 * transmits them individually (Section 6). So `flexPerSensor` and
 * `imuAxes` are populated only in demo mode, and `perSensorAvailable`
 * says which case you are in. In live mode the glove's four finger nodes
 * are all driven from the single aggregate and the UI says so, rather
 * than inventing four different numbers to look busier.
 */

export interface SignalFrame {
  /** TRUE only for frames from services/demo_signal_service.py. */
  synthetic: boolean;
  /** Provenance string, carried through from the backend. */
  source: string;
  tickIndex: number;

  // Channels present in the real firmware protocol (Section 6):
  hrv: number;
  fidget: number;
  clench: number;
  composite: number;
  bpm: number | null;
  sdnn: number | null;

  /** MediaPipe-derived (Section 8, Channel A). */
  tensionPose: number | null;

  /** Section 8. Null when there is no glove channel to diverge from. */
  suppressionIndex: number | null;
  mergedTension: number | null;
  suppressionFired: boolean;
  suppressionEventsTotal: number;

  /** Which of the four Section 8 conditions currently hold. */
  conditions: {
    fidgetBelowMax: boolean;
    clenchAboveMin: boolean;
    hrvAboveMin: boolean;
    poseBelowMax: boolean;
  } | null;

  /** CfC output. Null when torch/ncps is unavailable — never substituted. */
  resilienceScore: number | null;
  deltaR: number | null;
  delta2R: number | null;
  tauRoutedToGloveChannel: boolean;
  /** Measured, not assumed: how long the tick's maths actually took. */
  computeMs: number | null;
  withinComputeBudget: boolean;
  tauModulator: number | null;

  /**
   * Demo-only per-sensor detail. See module docstring: the real firmware
   * does not transmit these, so they are absent in live mode by design.
   */
  perSensorAvailable: boolean;
  flexPerSensor: number[] | null;
  imuAxes: number[] | null;
  ppgSample: number | null;
}

export interface SuppressionThresholds {
  fidget_max: number;
  clench_min: number;
  hrv_min: number;
  pose_max: number;
}

export interface ClientConfig {
  tension_pose_weights: { shoulder_elevation: number; forward_head_posture: number; wrist_velocity: number };
  glove_weights: { hrv: number; clench: number; fidget: number };
  merged_tension_weights: { pose: number; glove: number };
  suppression_thresholds: SuppressionThresholds;
  glove_serial: Record<string, number>;
  pose: Record<string, number>;
  glow_colors: { ai_speaking: string; user_speaking: string };
  crisis_countdown_seconds: number;
  demo_mode_enabled: boolean;
  disclaimers: { suppression: string; ai: string };
}

export const API_BASE = import.meta.env.VITE_CRN_API_URL || "http://localhost:8000";
export const WS_BASE = import.meta.env.VITE_CRN_WS_URL || "ws://localhost:8000";

/**
 * Fetch the constants the browser needs from config.py.
 *
 * Section 0.5 asks for one config module that everything sources from. The
 * frontend is a separate runtime so it cannot literally import it — but
 * fetching beats keeping a second hand-typed copy of 0.40 / 0.35 / 0.25
 * here, waiting to drift out of sync with the backend after a
 * recalibration.
 *
 * There is deliberately no hard-coded fallback. If the backend is
 * unreachable, the signal views say the thresholds are unavailable rather
 * than drawing threshold lines from stale constants baked into the bundle.
 */
export async function fetchClientConfig(): Promise<ClientConfig> {
  const resp = await fetch(`${API_BASE}/config/client`);
  if (!resp.ok) throw new Error(`Client config unavailable (HTTP ${resp.status})`);
  return resp.json();
}

/**
 * Channel colours.
 *
 * These were re-derived with the data-viz validator rather than picked by eye,
 * and the first attempt FAILED it: the old composite green and fidget teal sat
 * ΔE 7.5 apart in normal vision (floor is 15 — hard to tell apart even with
 * full colour vision), and the old pose grey fell under the chroma floor and
 * read as neutral. Both are the kind of thing that looks fine to the person who
 * chose it and is unreadable to someone else.
 *
 * The split below is by the JOB each colour does, which is also what fixed it:
 *
 *  CATEGORICAL — the three physical sensors. These co-occur in the legend and
 *  on the 3D glove, so they need all-pairs separation, and they are the
 *  validated trio (all-pairs PASS on the light surface, normal-vision ΔE 31.3
 *  at worst). The CVD warning on aqua↔red is relieved by secondary encoding:
 *  every one is labelled in text and placed distinctly on the model.
 *
 *  SEQUENTIAL — composite / merged tension is a magnitude, not an identity, so
 *  it takes the sequential blue rather than burning a categorical slot.
 *
 *  NEUTRAL — tension_pose is a lone series in its own plot with its own label,
 *  so it does not need a categorical hue and reads better as ink.
 *
 *  DIVERGING — the suppression index is genuinely diverging: positive means
 *  physiologically stressed but posturally calm, negative the reverse, and zero
 *  means the two channels agree. Drawing it as one hue threw the sign away.
 *  It now uses the warm/cool pair with a grey midpoint, so the sign is visible
 *  before you read the number.
 */
export const CHANNEL_COLORS = {
  hrv: "#e34948", // categorical · red
  clench: "#4a3aa7", // categorical · violet
  fidget: "#1baf7a", // categorical · aqua
  composite: "#2a78d6", // sequential · blue
  pose: "#57574f", // neutral ink
  suppression: "#e34948", // diverging · positive arm (see SUPPRESSION_DIVERGING)
} as const;

/** Diverging scale for the suppression index. Grey midpoint = channels agree. */
export const SUPPRESSION_DIVERGING = {
  positive: "#e34948", // glove above pose — stressed under a calm surface
  negative: "#2a78d6", // pose above glove — visible tension, calm physiology
  midpoint: "#f0efec",
} as const;

export type ChannelKey = keyof typeof CHANNEL_COLORS;

export const CHANNEL_LABELS: Record<ChannelKey, string> = {
  hrv: "HRV tension",
  clench: "Clench",
  fidget: "Fidget",
  composite: "Composite glove tension",
  pose: "Tension (pose)",
  suppression: "Suppression index",
};

/** What each channel is actually measuring, in one line, for tooltips. */
export const CHANNEL_SOURCES: Record<ChannelKey, string> = {
  hrv: "MAX30102 · normalised inverse SDNN over a 30s window",
  clench: "4× flex sensors · mean deflection vs. relaxed-hand baseline",
  fidget: "MPU6050 · accelerometer RMS over 200 ms",
  composite: "0.40 HRV + 0.35 clench + 0.25 fidget",
  pose: "MediaPipe · shoulder elevation, forward head, wrist velocity",
  suppression: "composite glove tension − pose tension",
};
