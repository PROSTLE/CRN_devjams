interface AmbientGlowProps {
  state: "ai_speaking" | "user_speaking" | "idle";
  /** 0-1 RMS; drives glow size and opacity. */
  intensity: number;
}

/**
 * components/AmbientGlow.tsx — the entire visible feedback surface of a
 * live session, besides the suppression pulse.
 *
 * Section 7: blue while the AI speaks, amber while the user speaks. It
 * carries NO score, no number and no evaluative signal — it exists so the
 * screen feels alive and turn-taking is legible, nothing more.
 *
 * These two colours are reserved for this component. They appear nowhere
 * else in the app, so seeing them always means "the system is listening
 * or speaking" and never anything else.
 */
export default function AmbientGlow({ state, intensity }: AmbientGlowProps) {
  const color =
    state === "ai_speaking" ? "#4A90D9" : state === "user_speaking" ? "#F5A623" : "#D3D1C8";
  const clamped = Math.max(0, Math.min(1, intensity));
  const scale = 1 + clamped * 0.3;
  const opacity = state === "idle" ? 0.3 : 0.5 + clamped * 0.35;

  return (
    <div className="relative flex items-center justify-center h-72 w-72" aria-hidden="true">
      {/* Wide, soft outer bloom. */}
      <div
        className="absolute rounded-full transition-all duration-500 ease-out"
        style={{
          width: 240,
          height: 240,
          backgroundColor: color,
          opacity: opacity * 0.45,
          transform: `scale(${scale * 1.15})`,
          filter: "blur(52px)",
        }}
      />
      {/* Tighter core. */}
      <div
        className="absolute rounded-full transition-all duration-300 ease-out"
        style={{
          width: 150,
          height: 150,
          backgroundColor: color,
          opacity,
          transform: `scale(${scale})`,
          filter: "blur(26px)",
        }}
      />
      {/* A hairline ring gives the bloom an edge to read against pale
          paper — without it the glow dissolves into the background. */}
      <div
        className="absolute rounded-full border transition-all duration-500"
        style={{
          width: 208,
          height: 208,
          borderColor: color,
          opacity: 0.16 + clamped * 0.12,
        }}
      />
    </div>
  );
}
