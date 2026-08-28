import { API_BASE } from "./signals";

/**
 * lib/demoApi.ts — typed access to the demo-only endpoints.
 *
 * Everything here comes from `routers/demo.py`, which has no database layer,
 * so nothing these calls return has ever touched a patient record. Each
 * response carries `synthetic: true`; `assertSynthetic()` below refuses any
 * payload that does not, rather than rendering it. The producer marks it and
 * the consumer checks — one side alone is not a guarantee.
 */

function assertSynthetic<T extends { synthetic?: boolean }>(payload: T, what: string): T {
  if (payload?.synthetic !== true) {
    throw new Error(
      `${what} came back without synthetic:true. Refusing to render it — a demo ` +
        `surface must never display anything it cannot prove is simulated.`
    );
  }
  return payload;
}

export interface DemoTurn {
  at_seconds: number;
  speaker: "ai" | "user";
  text: string;
  is_socratic?: boolean;
  distortion?: string;
  severity?: number;
  confidence?: number;
  evidence_quote?: string;
  secondary_distortion?: string | null;
  suppression_moment?: boolean;
}

export interface DemoScript {
  synthetic: boolean;
  duration_seconds: number;
  turns: DemoTurn[];
  agent_a_confidence_threshold: number;
  agent_b_invoke_threshold: number;
  note: string;
}

export interface DemoJournal {
  synthetic: boolean;
  primary_distortion: string | null;
  glove_connected: boolean;
  avg_bpm: number | null;
  avg_sdnn: number | null;
  suppression_moments_detected: number;
  resilience_score: number | null;
  utterances: {
    text: string;
    speaker: string;
    distortion: string | null;
    severity: number | null;
    confidence: number | null;
    evidence_quote: string | null;
    classification_status: string | null;
  }[];
}

export interface DemoPatient {
  id: string;
  name: string;
  glove_enrolled: boolean;
  cfc_session_count: number;
  note: string;
}

export interface DemoHeatmapRow {
  session_id: string;
  date: string;
  primary_distortion: string;
  severity: number;
  avg_suppression_index: number | null;
  suppression_events: number;
  glove_connected: boolean;
  crisis_triggered: boolean;
}

export interface DemoDashboard {
  synthetic: boolean;
  patient: DemoPatient;
  session_heatmap: DemoHeatmapRow[];
  trajectory: {
    date: string;
    resilience_score: number;
    suppression_index: number | null;
    suppression_available: boolean;
    crisis_triggered: boolean;
  }[];
  distortion_counts: { type: string; count: number }[];
  suppression_summary: {
    avg_suppression_index: number | null;
    total_events: number;
    sessions_with_glove: number;
    sessions_without_glove: number;
  };
  engagement: { sessions: number; period_days: number; crisis_flags: number };
  mean_delta2_R: number;
}

async function getJson(path: string) {
  const r = await fetch(`${API_BASE}${path}`);
  if (!r.ok) throw new Error(`HTTP ${r.status} for ${path}`);
  return r.json();
}

export async function fetchDemoScript(): Promise<DemoScript> {
  return assertSynthetic(await getJson("/demo/session/script"), "The demo script");
}

export async function fetchDemoJournal(events: number, resilience: number | null): Promise<DemoJournal> {
  const q = `?suppression_events=${events}${resilience === null ? "" : `&resilience=${resilience}`}`;
  return assertSynthetic(await getJson(`/demo/journal${q}`), "The demo journal");
}

export async function fetchDemoPatients(): Promise<DemoPatient[]> {
  const d = assertSynthetic(await getJson("/demo/clinician/patients"), "The demo cohort");
  return d.patients;
}

export async function fetchDemoDashboard(id: string): Promise<DemoDashboard> {
  return assertSynthetic(await getJson(`/demo/clinician/patients/${id}/dashboard`), "The demo dashboard");
}

export function formatDistortion(d: string): string {
  return d.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}
