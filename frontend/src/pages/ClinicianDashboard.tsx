import { useEffect, useMemo, useState } from "react";

import TrajectoryGraph from "../components/TrajectoryGraph";
import {
  DemoDashboard,
  DemoHeatmapRow,
  DemoPatient,
  fetchDemoDashboard,
  fetchDemoPatients,
  formatDistortion,
} from "../lib/demoApi";
import { useMode } from "../lib/mode";
import { API_BASE, SUPPRESSION_DIVERGING } from "../lib/signals";

/**
 * pages/ClinicianDashboard.tsx — Section 7 screen 5, plus the Section 13
 * PDF export.
 *
 * Unlike the patient's journal, this surface is allowed to be data-dense: it
 * is a clinician's tool, not a therapy room, and the observer effect that
 * shapes the patient UI does not apply to the person reading it.
 *
 * What does apply is Section 0.6. Every cell with no measurement says so — a
 * session with no glove shows "no glove", never a blank that reads as zero
 * and never a value carried over from a neighbouring session. One of the
 * three demo patients exists specifically to put that case on screen.
 *
 * DEMO MODE
 * ---------
 * The demo cohort comes from `routers/demo.py`, which has no database access,
 * and every payload is checked for `synthetic: true` before it is rendered
 * (`lib/demoApi.ts`). The patients are named for the trajectory they
 * demonstrate — "Demo · deteriorating trajectory" — rather than given
 * plausible human names, because a clinician screen full of realistic-looking
 * people is the thing most likely to be mistaken for real records.
 */

const DISTORTION_TYPES = [
  "all_or_nothing",
  "catastrophizing",
  "overgeneralization",
  "mental_filter",
  "disqualifying_positive",
  "mind_reading",
  "fortune_telling",
  "magnification_minimization",
  "emotional_reasoning",
  "should_statements",
  "labeling",
  "personalization",
];

const SHORT: Record<string, string> = {
  all_or_nothing: "All/none",
  catastrophizing: "Catastr.",
  overgeneralization: "Overgen.",
  mental_filter: "Filter",
  disqualifying_positive: "Disq.+",
  mind_reading: "Mind rd.",
  fortune_telling: "Fortune",
  magnification_minimization: "Mag/min",
  emotional_reasoning: "Emo. rsn",
  should_statements: "Should",
  labeling: "Label",
  personalization: "Personal",
};

interface Patient {
  id: string;
  name: string;
  glove_enrolled: boolean;
  cfc_session_count: number;
  note?: string;
}

export default function ClinicianDashboard() {
  const { isDemo } = useMode();
  const [patients, setPatients] = useState<Patient[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [dashboard, setDashboard] = useState<DemoDashboard | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);
  const [exportResult, setExportResult] = useState<string | null>(null);
  const [reportFrom, setReportFrom] = useState(() =>
    new Date(Date.now() - 90 * 86400000).toISOString().slice(0, 10)
  );
  const [reportTo, setReportTo] = useState(() => new Date().toISOString().slice(0, 10));

  useEffect(() => {
    setSelected(null);
    setDashboard(null);
    setError(null);
    const load = isDemo
      ? fetchDemoPatients()
      : fetch(`${API_BASE}/clinician/patients`)
          .then((r) => r.json())
          .then((d: { patients: DemoPatient[] }) => d.patients || []);
    load
      .then((p) => {
        setPatients(p);
        if (isDemo && p.length) setSelected(p[0].id);
      })
      .catch((e) => setError(e.message));
  }, [isDemo]);

  useEffect(() => {
    if (!selected) return;
    setError(null);
    const load = isDemo
      ? fetchDemoDashboard(selected)
      : fetch(`${API_BASE}/clinician/patients/${selected}/dashboard`).then((r) => r.json());
    load.then(setDashboard).catch((e) => setError(e.message));
  }, [selected, isDemo]);

  async function exportPdf() {
    if (!selected) return;
    if (isDemo) {
      setExportResult(
        "Export is disabled in demo mode. The PDF generator queries the database directly, " +
          "and a clinical report built from simulated sessions is a document that could outlive " +
          "the screen it was labelled on."
      );
      return;
    }
    setExporting(true);
    setExportResult(null);
    try {
      const resp = await fetch(`${API_BASE}/export/clinical-pdf`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ patient_id: selected, report_from: reportFrom, report_to: reportTo }),
      });
      const data = await resp.json();
      setExportResult(`Report generated: ${data.pdf_path} (${data.session_count} sessions)`);
    } catch (err: any) {
      setExportResult(`Export failed: ${err.message}`);
    } finally {
      setExporting(false);
    }
  }

  const trendLabel = useMemo(() => {
    if (!dashboard) return null;
    const d2 = dashboard.mean_delta2_R ?? 0;
    // Buckets around zero. The trajectory safety check watches the second
    // derivative, so the headline follows the same quantity.
    if (d2 < -0.0005) return { text: "Decline accelerating", tone: "warn" as const };
    if (d2 > 0.0005) return { text: "Recovery accelerating", tone: "good" as const };
    return { text: "Steady", tone: "neutral" as const };
  }, [dashboard]);

  return (
    <div className="mx-auto w-full max-w-[1680px] px-6 xl:px-10 py-7 animate-fade-up">
      <div className="grid gap-5 lg:grid-cols-[260px_minmax(0,1fr)] items-start">
        {/* ---------------- Patient list ---------------- */}
        <aside className="panel p-3 lg:sticky lg:top-24">
          <p className="label px-2 py-1">{isDemo ? "Demo cohort" : "Patients"}</p>
          {patients.length === 0 && (
            <p className="text-xs text-ink-3 px-2 py-3 leading-relaxed">
              {isDemo
                ? "Loading the demo cohort…"
                : "No consented, linked patients yet. A patient appears here only once they are linked and have granted clinician access."}
            </p>
          )}
          <div className="space-y-0.5 mt-1">
            {patients.map((p) => {
              const active = selected === p.id;
              return (
                <button
                  key={p.id}
                  onClick={() => setSelected(p.id)}
                  className={`w-full text-left px-3 py-2.5 rounded-lg transition-colors ${
                    active ? "bg-accent-soft" : "hover:bg-sunken"
                  }`}
                >
                  <span
                    className={`block text-sm font-medium leading-tight ${
                      active ? "text-accent-dark" : "text-ink"
                    }`}
                  >
                    {p.name}
                  </span>
                  <span className="block text-2xs text-ink-3 mt-0.5">
                    {p.cfc_session_count} sessions ·{" "}
                    {p.glove_enrolled ? "glove enrolled" : "no glove enrolment"}
                  </span>
                </button>
              );
            })}
          </div>
          {isDemo && (
            <p className="text-2xs text-ink-3 px-2 pt-3 mt-2 border-t border-line leading-relaxed">
              Named for what they demonstrate, not given human names — a clinician screen full of
              realistic-looking people is the thing most likely to be mistaken for a real record.
            </p>
          )}
        </aside>

        {/* ---------------- Dashboard ---------------- */}
        <main className="space-y-5 min-w-0">
          {error && (
            <div className="rounded-card border border-alert/30 bg-alert-soft px-4 py-3">
              <p className="text-sm text-alert font-medium">Could not load the dashboard</p>
              <p className="text-xs text-ink-2 mt-1">{error}</p>
            </div>
          )}

          {!selected && !error && (
            <div className="panel p-10 text-center">
              <p className="text-sm text-ink-3">Select a patient to view their dashboard.</p>
            </div>
          )}

          {selected && dashboard && (
            <>
              <header className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
                <div className="min-w-0">
                  <h1 className="text-xl font-display leading-tight">
                    {dashboard.patient?.name ?? "Longitudinal dashboard"}
                  </h1>
                  <p className="text-sm text-ink-2 mt-0.5">
                    Structured observations between appointments. Not a diagnosis.
                  </p>
                  {dashboard.patient?.note && (
                    <p className="text-xs text-ink-3 mt-1.5 max-w-3xl leading-relaxed">
                      {dashboard.patient.note}
                    </p>
                  )}
                </div>
                <div className="flex flex-wrap items-center gap-2 shrink-0">
                  <input
                    type="date"
                    value={reportFrom}
                    onChange={(e) => setReportFrom(e.target.value)}
                    className="rounded-lg border border-line-strong bg-surface px-2.5 py-1.5 text-xs"
                  />
                  <span className="text-xs text-ink-3">to</span>
                  <input
                    type="date"
                    value={reportTo}
                    onChange={(e) => setReportTo(e.target.value)}
                    className="rounded-lg border border-line-strong bg-surface px-2.5 py-1.5 text-xs"
                  />
                  <button onClick={exportPdf} disabled={exporting} className="btn-primary !py-2 !text-xs">
                    {exporting ? "Generating…" : "Export clinical PDF"}
                  </button>
                </div>
              </header>

              {exportResult && (
                <p className="text-xs text-ink-2 rounded-card bg-sunken px-4 py-2.5 leading-relaxed">
                  {exportResult}
                </p>
              )}

              {/* Summary tiles */}
              <section className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3">
                <Tile label="Sessions" value={String(dashboard.engagement.sessions)} />
                <Tile
                  label="Trend"
                  value={trendLabel?.text ?? "—"}
                  tone={trendLabel?.tone}
                  sub={`mean d²R/dt² ${dashboard.mean_delta2_R}`}
                />
                <Tile
                  label="Avg suppression"
                  value={
                    dashboard.suppression_summary.avg_suppression_index !== null
                      ? dashboard.suppression_summary.avg_suppression_index.toFixed(3)
                      : null
                  }
                />
                <Tile label="Suppression events" value={String(dashboard.suppression_summary.total_events)} />
                <Tile
                  label="Glove coverage"
                  value={`${dashboard.suppression_summary.sessions_with_glove}/${
                    dashboard.suppression_summary.sessions_with_glove +
                    dashboard.suppression_summary.sessions_without_glove
                  }`}
                  sub={
                    dashboard.suppression_summary.sessions_without_glove > 0
                      ? `${dashboard.suppression_summary.sessions_without_glove} pose-only`
                      : "all sessions"
                  }
                />
                <Tile
                  label="Crisis flags"
                  value={String(dashboard.engagement.crisis_flags)}
                  tone={dashboard.engagement.crisis_flags > 0 ? "warn" : undefined}
                />
              </section>

              <div className="grid gap-5 xl:grid-cols-[minmax(0,1.4fr)_minmax(300px,0.75fr)]">
                <section className="panel p-5">
                  <p className="label">Resilience trajectory</p>
                  <p className="text-xs text-ink-3 mt-1 mb-3 leading-relaxed">
                    One point per session. The marks underneath show the suppression index; a
                    dashed mark means the glove was not connected that day, not that there was
                    nothing to see.
                  </p>
                  <TrajectoryGraph points={dashboard.trajectory} height={230} />
                </section>

                <section className="panel p-5">
                  <p className="label">Distortion frequency</p>
                  <p className="text-xs text-ink-3 mt-1 mb-3 leading-relaxed">
                    Primary classification per session, over the period.
                  </p>
                  <div className="space-y-1.5">
                    {dashboard.distortion_counts.slice(0, 8).map((d) => {
                      const max = dashboard.distortion_counts[0]?.count || 1;
                      return (
                        <div key={d.type} className="flex items-center gap-2">
                          <span className="text-2xs text-ink-2 w-24 shrink-0 truncate">
                            {formatDistortion(d.type)}
                          </span>
                          <div className="flex-1 h-3 bg-sunken rounded-sm overflow-hidden">
                            <div
                              className="h-full rounded-sm"
                              style={{
                                width: `${(d.count / max) * 100}%`,
                                backgroundColor: "#2a78d6",
                              }}
                            />
                          </div>
                          <span className="tabular text-2xs text-ink-2 w-5 text-right shrink-0">
                            {d.count}
                          </span>
                        </div>
                      );
                    })}
                  </div>
                </section>
              </div>

              {/* Heatmap */}
              <section className="panel p-5">
                <p className="label">Session heatmap</p>
                <p className="text-xs text-ink-3 mt-1 mb-3 leading-relaxed">
                  One row per session. The suppression column is a diverging scale — warm above
                  zero (physiology above posture), cool below — and a session without a glove is
                  marked as such, never left blank.
                </p>
                <div className="overflow-x-auto -mx-1 px-1">
                  <table className="text-2xs w-full border-collapse min-w-[860px]">
                    <thead>
                      <tr className="bg-sunken">
                        <th className="text-left px-2 py-2 font-semibold text-ink-2 rounded-l-md">Date</th>
                        {DISTORTION_TYPES.map((d) => (
                          <th
                            key={d}
                            className="px-1 py-2 font-medium text-ink-3 whitespace-nowrap"
                            title={d.replace(/_/g, " ")}
                          >
                            {SHORT[d]}
                          </th>
                        ))}
                        <th className="px-2 py-2 font-semibold text-ink-2 whitespace-nowrap">Sev.</th>
                        <th className="px-2 py-2 font-semibold text-ink-2 rounded-r-md whitespace-nowrap">
                          Suppression
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {dashboard.session_heatmap.map((s: DemoHeatmapRow) => (
                        <tr key={s.session_id} className="border-b border-line last:border-0">
                          <td className="px-2 py-1.5 tabular text-ink-2 whitespace-nowrap">
                            {s.date}
                            {s.crisis_triggered && (
                              <span
                                className="ml-1.5 inline-block h-1.5 w-1.5 rounded-full bg-alert align-middle"
                                title="Crisis flag on this session"
                              />
                            )}
                          </td>
                          {DISTORTION_TYPES.map((d) => (
                            <td key={d} className="px-1 py-1.5 text-center">
                              {s.primary_distortion === d ? (
                                <span
                                  className="inline-block h-2 w-2 rounded-full bg-accent"
                                  aria-label={d}
                                />
                              ) : (
                                ""
                              )}
                            </td>
                          ))}
                          <td className="px-2 py-1.5 tabular text-center text-ink-2">
                            {s.severity?.toFixed(2) ?? "—"}
                          </td>
                          <td className="px-1.5 py-1 text-center">
                            {s.glove_connected && s.avg_suppression_index !== null ? (
                              <span
                                className="tabular inline-block w-full rounded px-1.5 py-1 text-ink"
                                style={{
                                  backgroundColor: divergingFill(s.avg_suppression_index),
                                }}
                              >
                                {s.avg_suppression_index > 0 ? "+" : ""}
                                {s.avg_suppression_index.toFixed(2)}
                              </span>
                            ) : (
                              <span className="not-measured">no glove</span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                <div className="mt-4 pt-3 border-t border-line flex flex-wrap items-center gap-x-6 gap-y-2">
                  <div className="flex items-center gap-2">
                    <span className="text-2xs text-ink-3">Suppression</span>
                    <span className="flex items-center gap-0.5">
                      {[-0.6, -0.3, 0, 0.3, 0.6].map((v) => (
                        <span
                          key={v}
                          className="h-3 w-6 rounded-sm"
                          style={{ backgroundColor: divergingFill(v) }}
                          title={v.toFixed(1)}
                        />
                      ))}
                    </span>
                    <span className="tabular text-2xs text-ink-3">−0.6 → +0.6</span>
                  </div>
                  <p className="text-2xs text-ink-3">
                    Suppression events are cross-modal physiological observations. Not clinical
                    diagnostic signals.
                  </p>
                  <p className="text-2xs text-ink-3">
                    AI-assisted classification, not clinical diagnosis.
                  </p>
                </div>
              </section>
            </>
          )}
        </main>
      </div>
    </div>
  );
}

/**
 * Diverging fill for the suppression column: warm above zero, cool below,
 * near-transparent at the midpoint so "the channels agree" reads as absence
 * of colour rather than as its own hue.
 */
function divergingFill(v: number): string {
  const m = Math.max(0, Math.min(1, Math.abs(v)));
  const hex = v >= 0 ? SUPPRESSION_DIVERGING.positive : SUPPRESSION_DIVERGING.negative;
  const r = parseInt(hex.slice(1, 3), 16);
  const g = parseInt(hex.slice(3, 5), 16);
  const b = parseInt(hex.slice(5, 7), 16);
  return `rgba(${r},${g},${b},${(0.06 + m * 0.68).toFixed(3)})`;
}

function Tile({
  label,
  value,
  sub,
  tone,
}: {
  label: string;
  value: string | null;
  sub?: string;
  tone?: "good" | "warn" | "neutral";
}) {
  const toneClass =
    tone === "warn" ? "text-alert" : tone === "good" ? "text-accent-dark" : "text-ink";
  return (
    <div className="card p-3.5">
      <p className="label truncate">{label}</p>
      {value === null ? (
        <p className="not-measured text-sm mt-1.5">Not available</p>
      ) : (
        <p className={`tabular text-lg font-semibold mt-1 leading-tight ${toneClass}`}>{value}</p>
      )}
      {sub && <p className="tabular text-2xs text-ink-3 mt-0.5 truncate">{sub}</p>}
    </div>
  );
}
