/**
 * components/Sparkline.tsx — a small trace of one channel over recent ticks.
 *
 * Plain inline SVG rather than a charting dependency: the maths stays
 * auditable, and a reviewer can check that the y-scale is what it claims to
 * be without reading a library's docs.
 *
 * Three rules this component holds to:
 *
 *  - The y-domain is FIXED to the channel's real range ([0,1], or [-1,1] for
 *    the suppression index) and never auto-fitted to the visible window.
 *    Auto-fitting makes a flat calm trace look like dramatic activity, which
 *    misrepresents a quiet channel as a busy one at exactly the moment that
 *    distinction matters most.
 *
 *  - Gaps are gaps. A null reading breaks the line rather than being bridged
 *    (Section 0.6) — an interpolated segment across a missing measurement is
 *    an invented measurement.
 *
 *  - A diverging series is drawn against a visible zero line with a warm arm
 *    above and a cool arm below, so the sign reads without the number.
 */

interface SparklineProps {
  values: (number | null)[];
  color: string;
  /** Fixed domain. Defaults to the normalised [0,1] channel range. */
  min?: number;
  max?: number;
  /** Optional horizontal rule, e.g. a Section 8 threshold. */
  threshold?: number | null;
  /** Draw the threshold band as "above fires" or "below fires". */
  thresholdDirection?: "above" | "below";
  /** Draw a zero baseline — for signed/diverging series. */
  zeroLine?: boolean;
  /** Warm/cool arms for a diverging series. */
  divergingColors?: { positive: string; negative: string };
  height?: number;
  className?: string;
}

const WIDTH = 240;

export default function Sparkline({
  values,
  color,
  min = 0,
  max = 1,
  threshold = null,
  thresholdDirection = "above",
  zeroLine = false,
  divergingColors,
  height = 40,
  className = "",
}: SparklineProps) {
  const pad = 3;
  const span = max - min || 1;
  const n = Math.max(values.length, 2);
  const xFor = (i: number) => pad + (i * (WIDTH - pad * 2)) / (n - 1);
  const yFor = (v: number) => {
    const clamped = Math.max(min, Math.min(max, v));
    return height - pad - ((clamped - min) / span) * (height - pad * 2);
  };

  // Split into contiguous runs so nulls break the line rather than being
  // bridged across.
  const runs: { i: number; v: number }[][] = [];
  let current: { i: number; v: number }[] = [];
  values.forEach((v, i) => {
    if (v === null || Number.isNaN(v)) {
      if (current.length) runs.push(current);
      current = [];
    } else {
      current.push({ i, v });
    }
  });
  if (current.length) runs.push(current);

  const lastIdx = (() => {
    for (let i = values.length - 1; i >= 0; i--) {
      const v = values[i];
      if (v !== null && !Number.isNaN(v)) return i;
    }
    return -1;
  })();
  const last = lastIdx >= 0 ? (values[lastIdx] as number) : null;
  const zeroY = yFor(0);
  const gradientId = `spark-${Math.abs(hash(`${color}${min}${max}${height}`))}`;

  return (
    <svg
      viewBox={`0 0 ${WIDTH} ${height}`}
      className={`w-full ${className}`}
      preserveAspectRatio="none"
      role="img"
      aria-hidden="true"
    >
      {divergingColors && (
        <defs>
          {/* Warm above zero, cool below — a single stroke that changes hue at
              the baseline, so the sign is carried by the mark itself. */}
          <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor={divergingColors.positive} />
            <stop offset={`${(zeroY / height) * 100}%`} stopColor={divergingColors.positive} />
            <stop offset={`${(zeroY / height) * 100}%`} stopColor={divergingColors.negative} />
            <stop offset="1" stopColor={divergingColors.negative} />
          </linearGradient>
        </defs>
      )}

      {threshold !== null && threshold !== undefined && (
        <>
          <rect
            x={pad}
            y={thresholdDirection === "above" ? pad : yFor(threshold)}
            width={WIDTH - pad * 2}
            height={
              thresholdDirection === "above"
                ? Math.max(0, yFor(threshold) - pad)
                : Math.max(0, height - pad - yFor(threshold))
            }
            fill={color}
            opacity={0.05}
          />
          <line
            x1={pad}
            x2={WIDTH - pad}
            y1={yFor(threshold)}
            y2={yFor(threshold)}
            stroke={color}
            strokeWidth={1}
            strokeDasharray="3 3"
            opacity={0.42}
          />
        </>
      )}

      {zeroLine && (
        <line
          x1={pad}
          x2={WIDTH - pad}
          y1={zeroY}
          y2={zeroY}
          stroke="#D3D1C8"
          strokeWidth={1}
        />
      )}

      {runs.map((run, ri) => (
        <polyline
          key={ri}
          points={run.map((p) => `${xFor(p.i)},${yFor(p.v)}`).join(" ")}
          fill="none"
          stroke={divergingColors ? `url(#${gradientId})` : color}
          strokeWidth={2}
          strokeLinejoin="round"
          strokeLinecap="round"
        />
      ))}

      {last !== null && (
        <circle
          cx={xFor(lastIdx)}
          cy={yFor(last)}
          r={3}
          fill={
            divergingColors ? (last < 0 ? divergingColors.negative : divergingColors.positive) : color
          }
          stroke="#FFFFFF"
          strokeWidth={1.5}
        />
      )}
    </svg>
  );
}

/** Small stable hash so each gradient gets its own id without a uuid dep. */
function hash(s: string): number {
  let h = 0;
  for (let i = 0; i < s.length; i++) h = (h << 5) - h + s.charCodeAt(i);
  return h | 0;
}
