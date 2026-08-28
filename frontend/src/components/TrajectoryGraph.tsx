import { CHANNEL_COLORS, SUPPRESSION_DIVERGING } from "../lib/signals";

interface Point {
  date?: string | null;
  started_at?: string | null;
  resilience_score: number | null;
  crisis_triggered?: boolean;
  suppression_available?: boolean;
  suppression_index?: number | null;
}

/**
 * components/TrajectoryGraph.tsx — resilience over sessions, with the
 * suppression trend underneath.
 *
 * Plain inline SVG rather than a charting dependency, so the maths stays
 * auditable — a reviewer can confirm the y-scale is the fixed [0,1]
 * resilience range and not an auto-fit that would exaggerate a flat line.
 *
 * Sessions with no resilience score break the line rather than being
 * bridged across, and sessions without a glove get no suppression dot at
 * all (Section 0.6: absent is not zero). A crisis-flagged session is
 * marked but not colour-screamed — the patient sees this graph too.
 */
export default function TrajectoryGraph({
  points,
  height = 200,
  showSuppression = true,
}: {
  points: Point[];
  height?: number;
  showSuppression?: boolean;
}) {
  const scored = points.filter((p) => p.resilience_score !== null);
  if (scored.length === 0) {
    return (
      <div className="rounded-card bg-sunken px-4 py-8 text-center">
        <p className="text-sm text-ink-3">Not enough sessions yet to show a trajectory.</p>
      </div>
    );
  }

  const width = 640;
  const padL = 34;
  const padR = 14;
  const padT = 14;
  const padB = showSuppression ? 54 : 22;
  const plotH = height - padT - padB;
  const n = Math.max(points.length, 2);

  const xFor = (i: number) => padL + (i * (width - padL - padR)) / (n - 1);
  const yFor = (score: number) => padT + (1 - Math.max(0, Math.min(1, score))) * plotH;

  // Contiguous runs so a null score breaks the line instead of being
  // interpolated across.
  const runs: { i: number; v: number }[][] = [];
  let run: { i: number; v: number }[] = [];
  points.forEach((p, i) => {
    if (p.resilience_score === null) {
      if (run.length) runs.push(run);
      run = [];
    } else {
      run.push({ i, v: p.resilience_score });
    }
  });
  if (run.length) runs.push(run);

  const suppressionBaseline = padT + plotH + 22;

  return (
    <svg viewBox={`0 0 ${width} ${height}`} className="w-full h-auto" role="img">
      <title>Resilience score by session</title>

      {/* Gridlines at 0.0 / 0.5 / 1.0 with labels, so the fixed domain is
          visible rather than something the reader has to assume. */}
      {[0, 0.5, 1].map((v) => (
        <g key={v}>
          <line
            x1={padL}
            x2={width - padR}
            y1={yFor(v)}
            y2={yFor(v)}
            stroke="#E6E4DE"
            strokeWidth={1}
          />
          <text x={padL - 8} y={yFor(v) + 3.5} textAnchor="end" fontSize={9} fill="#8B8A81">
            {v.toFixed(1)}
          </text>
        </g>
      ))}

      {/* Soft area under the resilience line. */}
      {runs.map((r, ri) => (
        <path
          key={`area-${ri}`}
          d={
            `M ${xFor(r[0].i)} ${yFor(0)} ` +
            r.map((p) => `L ${xFor(p.i)} ${yFor(p.v)}`).join(" ") +
            ` L ${xFor(r[r.length - 1].i)} ${yFor(0)} Z`
          }
          fill={CHANNEL_COLORS.composite}
          opacity={0.07}
        />
      ))}

      {runs.map((r, ri) => (
        <polyline
          key={`line-${ri}`}
          points={r.map((p) => `${xFor(p.i)},${yFor(p.v)}`).join(" ")}
          fill="none"
          stroke={CHANNEL_COLORS.composite}
          strokeWidth={2}
          strokeLinejoin="round"
          strokeLinecap="round"
        />
      ))}

      {points.map((p, i) =>
        p.resilience_score === null ? null : (
          <g key={`pt-${i}`}>
            <circle
              cx={xFor(i)}
              cy={yFor(p.resilience_score)}
              r={p.crisis_triggered ? 4.5 : 2.8}
              fill={p.crisis_triggered ? "#B54A3F" : CHANNEL_COLORS.composite}
            />
            {p.crisis_triggered && (
              <circle
                cx={xFor(i)}
                cy={yFor(p.resilience_score)}
                r={8}
                fill="none"
                stroke="#B54A3F"
                strokeWidth={1}
                opacity={0.45}
              />
            )}
          </g>
        )
      )}

      {showSuppression && (
        <>
          <line
            x1={padL}
            x2={width - padR}
            y1={suppressionBaseline}
            y2={suppressionBaseline}
            stroke="#E6E4DE"
            strokeWidth={1}
          />
          <text x={padL - 8} y={suppressionBaseline + 3.5} textAnchor="end" fontSize={9} fill="#8B8A81">
            sup
          </text>
          {points.map((p, i) => {
            // No glove that session means no suppression measurement —
            // nothing is drawn, rather than a dot at zero.
            if (!p.suppression_available || p.suppression_index === null || p.suppression_index === undefined) {
              return (
                <line
                  key={`sup-${i}`}
                  x1={xFor(i)}
                  x2={xFor(i)}
                  y1={suppressionBaseline - 3}
                  y2={suppressionBaseline + 3}
                  stroke="#D3D1C8"
                  strokeWidth={1}
                  strokeDasharray="1 2"
                />
              );
            }
            // Diverging: size carries magnitude, hue carries sign, and the
            // marks sit above or below the baseline accordingly. A single
            // hue here threw away the sign, which is the informative half.
            const magnitude = Math.max(0, Math.min(1, Math.abs(p.suppression_index)));
            const positive = p.suppression_index > 0;
            return (
              <circle
                key={`sup-${i}`}
                cx={xFor(i)}
                cy={suppressionBaseline + (positive ? -magnitude * 7 : magnitude * 7)}
                r={2 + magnitude * 3.5}
                fill={positive ? SUPPRESSION_DIVERGING.positive : SUPPRESSION_DIVERGING.negative}
                opacity={0.3 + magnitude * 0.55}
              />
            );
          })}
        </>
      )}
    </svg>
  );
}
