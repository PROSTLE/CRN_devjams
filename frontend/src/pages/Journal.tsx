import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import TrajectoryGraph from "../components/TrajectoryGraph";
import { API_BASE } from "../lib/signals";

/**
 * pages/Journal.tsx — Section 7, screen 3. The patient's own view, after
 * the session has ended.
 *
 * Two rules shape everything here:
 *
 *  - Section 0.6: a missing value says so. "Not available — glove not
 *    connected this session" is a different fact from a measurement of
 *    zero, and the patient (and later the clinician) has to be able to
 *    tell them apart. Nothing is averaged over a gap or quietly omitted.
 *
 *  - Section 7: suppression is reported as "N suppression moments
 *    detected", never as a raw index. A number between -1 and 1 with no
 *    clinical context is not information to a patient; it is something to
 *    worry about. The index itself belongs on the clinician surfaces.
 */

interface JournalData {
  primary_distortion: string | null;
  glove_connected: boolean;
  avg_bpm: number | null;
  avg_sdnn: number | null;
  suppression_moments_detected: number;
  resilience_score: number | null;
  user_reflection: string | null;
  not_available_note: string | null;
}

interface TrajectoryPoint {
  started_at: string | null;
  resilience_score: number | null;
  suppression_index: number | null;
  suppression_available: boolean;
  crisis_triggered: boolean;
}

export default function Journal() {
  const { sessionId } = useParams();
  const [data, setData] = useState<JournalData | null>(null);
  const [trajectory, setTrajectory] = useState<TrajectoryPoint[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch(`${API_BASE}/journal/session/${sessionId}`)
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then(setData)
      .catch((e) => setError(e.message));

    fetch(`${API_BASE}/journal/trajectory`)
      .then((r) => r.json())
      .then((d) => setTrajectory(d.points || []))
      .catch(() => {
        /* the trajectory is supplementary; the session summary still renders */
      });
  }, [sessionId]);

  if (error) {
    return (
      <div className="mx-auto max-w-lg px-5 py-16">
        <div className="panel p-6">
          <p className="text-sm text-alert font-medium">Could not load this check-in</p>
          <p className="text-xs text-ink-2 mt-1">{error}</p>
        </div>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="mx-auto max-w-lg px-5 py-24 text-center">
        <p className="text-sm text-ink-3">Loading your summary…</p>
      </div>
    );
  }

  const gloveOff = !data.glove_connected;

  return (
    <div className="mx-auto max-w-2xl px-5 py-12 space-y-6 animate-fade-up">
      <header>
        <h1 className="text-2xl font-display">Today's check-in</h1>
        <p className="text-sm text-ink-2 mt-1">A short summary of what came up. Nothing here is a diagnosis.</p>
      </header>

      <section className="panel p-6">
        <p className="label">What came up</p>
        <p className="text-lg font-display mt-1.5">
          {data.primary_distortion ? formatDistortion(data.primary_distortion) : "Nothing flagged today"}
        </p>
        {data.primary_distortion && (
          <p className="text-xs text-ink-3 mt-2 leading-relaxed">
            A pattern the classifier noticed in how today's session was worded. It is an
            observation to talk over, not a conclusion about you.
          </p>
        )}
      </section>

      <section className="panel divide-y divide-line">
        <div className="px-6 py-4">
          <p className="label">Body signals</p>
          {gloveOff && (
            <p className="text-xs text-ink-3 mt-1">
              The glove wasn't connected for this session, so there's nothing physiological to
              report. The check-in itself worked normally.
            </p>
          )}
        </div>

        <Row
          label="Heart rate"
          value={
            data.glove_connected && data.avg_bpm !== null ? `${Math.round(data.avg_bpm)} bpm avg` : null
          }
        />
        <Row
          label="Heart rate variability"
          value={
            data.glove_connected && data.avg_sdnn !== null ? `${data.avg_sdnn.toFixed(0)} ms SDNN avg` : null
          }
        />
        <Row
          label="Suppression moments detected"
          value={data.glove_connected ? String(data.suppression_moments_detected) : null}
          hint={
            data.glove_connected && data.suppression_moments_detected > 0
              ? "Moments where your body registered more tension than your posture showed."
              : undefined
          }
        />
      </section>

      <section className="panel p-6">
        <p className="label">Your trajectory</p>
        <p className="text-xs text-ink-3 mt-1 mb-4">
          One point per check-in. The small marks underneath show suppression; a dashed mark means
          the glove wasn't connected that day, not that there was nothing to see.
        </p>
        <TrajectoryGraph
          points={trajectory.map((t) => ({
            date: t.started_at,
            resilience_score: t.resilience_score,
            suppression_index: t.suppression_index,
            suppression_available: t.suppression_available,
            crisis_triggered: t.crisis_triggered,
          }))}
        />
      </section>

      {data.user_reflection && (
        <section className="panel p-6">
          <p className="label">Your note</p>
          <p className="text-sm text-ink mt-2 leading-relaxed whitespace-pre-wrap">
            {data.user_reflection}
          </p>
        </section>
      )}

      <Link to="/checkin" className="inline-block text-sm text-accent hover:text-accent-dark">
        ← Back to check-in
      </Link>
    </div>
  );
}

function Row({ label, value, hint }: { label: string; value: string | null; hint?: string }) {
  return (
    <div className="px-6 py-3.5 flex items-baseline justify-between gap-4">
      <div className="min-w-0">
        <span className="text-sm text-ink-2">{label}</span>
        {hint && <p className="text-2xs text-ink-3 mt-0.5">{hint}</p>}
      </div>
      {value === null ? (
        <span className="not-measured text-xs shrink-0 text-right">
          Not available — glove not connected this session
        </span>
      ) : (
        <span className="tabular text-sm font-semibold text-ink shrink-0">{value}</span>
      )}
    </div>
  );
}

function formatDistortion(d: string): string {
  return d.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}
