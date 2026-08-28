import { useCallback, useEffect, useRef, useState } from "react";

import { API_BASE, SignalFrame, WS_BASE } from "../lib/signals";

/**
 * hooks/useDemoStream.ts — client for `WS /demo/stream`.
 *
 * Every frame this hook returns has `synthetic: true`. That is not a
 * courtesy flag — `normalise()` below REJECTS any frame from this socket
 * that does not carry `synthetic === true` and `source ===
 * "demo_signal_service"`. If the backend ever started sending something
 * unmarked down this route, the UI would drop it and say so rather than
 * render it as though it were a measurement. Section 0.3 is easier to
 * hold if the consumer refuses to be fooled, not only the producer.
 */

export interface DemoScenario {
  key: string;
  label: string;
  description: string;
  expected_suppression: boolean;
}

export interface DemoMeta {
  banner: string;
  scenarioLabel: string;
  scenarioDescription: string;
  calibrationBaselines: number[];
  resilienceAvailable: boolean;
  resilienceUnavailableReason: string | null;
  nominalSessionGapHours: number;
  notIncluded: string[];
  notIncludedReason: string;
}

type ConnState = "idle" | "connecting" | "streaming" | "paused" | "error" | "closed";

function normalise(raw: any): SignalFrame | null {
  if (raw?.synthetic !== true || raw?.source !== "demo_signal_service") {
    console.error(
      "useDemoStream: dropped a frame from /demo/stream that was not marked synthetic.",
      raw
    );
    return null;
  }
  return {
    synthetic: true,
    source: raw.source,
    tickIndex: raw.tick_index,
    hrv: raw.hrv,
    fidget: raw.fidget,
    clench: raw.clench,
    composite: raw.composite,
    bpm: raw.bpm ?? null,
    sdnn: raw.sdnn ?? null,
    tensionPose: raw.tension_pose ?? null,
    suppressionIndex: raw.suppression_index ?? null,
    mergedTension: raw.merged_tension ?? null,
    suppressionFired: !!raw.suppression_fired,
    suppressionEventsTotal: raw.suppression_events_total ?? 0,
    conditions: raw.conditions
      ? {
          fidgetBelowMax: !!raw.conditions.fidget_below_max,
          clenchAboveMin: !!raw.conditions.clench_above_min,
          hrvAboveMin: !!raw.conditions.hrv_above_min,
          poseBelowMax: !!raw.conditions.pose_below_max,
        }
      : null,
    resilienceScore: raw.resilience_score ?? null,
    deltaR: raw.delta_R ?? null,
    delta2R: raw.delta2_R ?? null,
    tauRoutedToGloveChannel: !!raw.tau_routed_to_glove_channel,
    computeMs: raw.compute_ms ?? null,
    withinComputeBudget: raw.within_compute_budget !== false,
    tauModulator: raw.tau_modulator ?? null,
    // Per-sensor detail exists only in demo mode — see lib/signals.ts.
    perSensorAvailable: Array.isArray(raw.flex_per_sensor),
    flexPerSensor: raw.flex_per_sensor ?? null,
    imuAxes: raw.imu_axes ?? null,
    ppgSample: raw.ppg_sample ?? null,
  };
}

export function useDemoStream(enabled: boolean, scenario: string, historyLength = 90) {
  const [state, setState] = useState<ConnState>("idle");
  const [frame, setFrame] = useState<SignalFrame | null>(null);
  const [history, setHistory] = useState<SignalFrame[]>([]);
  const [meta, setMeta] = useState<DemoMeta | null>(null);
  const [scenarios, setScenarios] = useState<DemoScenario[]>([]);
  const [error, setError] = useState<string | null>(null);
  const wsRef = useRef<WebSocket | null>(null);

  useEffect(() => {
    let cancelled = false;
    fetch(`${API_BASE}/demo/scenarios`)
      .then((r) => r.json())
      .then((d) => {
        if (cancelled) return;
        setScenarios(d.scenarios || []);
      })
      .catch((e) => !cancelled && setError(`Could not load demo scenarios: ${e.message}`));
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!enabled) {
      wsRef.current?.close();
      wsRef.current = null;
      setState("idle");
      return;
    }

    setState("connecting");
    setHistory([]);
    setFrame(null);
    setError(null);

    const ws = new WebSocket(`${WS_BASE}/demo/stream?scenario=${encodeURIComponent(scenario)}`);
    wsRef.current = ws;

    ws.onmessage = (evt) => {
      const raw = JSON.parse(evt.data);
      if (raw.type === "demo_hello" || raw.type === "scenario_changed") {
        setState("streaming");
        // Clear any error from a previous attempt. A stale "could not
        // reach the stream" sitting above a live, streaming readout tells
        // the viewer the opposite of what is true.
        setError(null);
        setMeta((prev) => ({
          banner: raw.banner ?? prev?.banner ?? "",
          scenarioLabel: raw.scenario_label,
          scenarioDescription: raw.scenario_description,
          calibrationBaselines: raw.calibration_baselines ?? prev?.calibrationBaselines ?? [],
          resilienceAvailable: raw.resilience_available ?? prev?.resilienceAvailable ?? false,
          resilienceUnavailableReason:
            raw.resilience_unavailable_reason ?? prev?.resilienceUnavailableReason ?? null,
          nominalSessionGapHours:
            raw.nominal_session_gap_hours ?? prev?.nominalSessionGapHours ?? 0,
          notIncluded: prev?.notIncluded ?? [],
          notIncludedReason: prev?.notIncludedReason ?? "",
        }));
        if (raw.type === "scenario_changed") setHistory([]);
        return;
      }
      if (raw.type === "error") {
        setError(raw.error);
        setState("error");
        return;
      }
      if (raw.type !== "demo_tick") return;

      const normalised = normalise(raw);
      if (!normalised) {
        setError("The demo stream sent an unmarked frame. It was dropped, not displayed.");
        setState("error");
        return;
      }
      setFrame(normalised);
      setHistory((prev) => {
        const next = [...prev, normalised];
        return next.length > historyLength ? next.slice(next.length - historyLength) : next;
      });
    };

    ws.onerror = () => {
      setError("Could not reach the demo stream. Is the backend running on " + WS_BASE + "?");
      setState("error");
    };
    ws.onclose = () => setState((s) => (s === "error" ? s : "closed"));

    return () => ws.close();
  }, [enabled, scenario, historyLength]);

  const pause = useCallback(() => {
    wsRef.current?.send(JSON.stringify({ type: "pause" }));
    setState("paused");
  }, []);

  const resume = useCallback(() => {
    wsRef.current?.send(JSON.stringify({ type: "resume" }));
    setState("streaming");
  }, []);

  return { state, frame, history, meta, scenarios, error, pause, resume };
}
