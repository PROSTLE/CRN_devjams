import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";

import AmbientGlow from "../components/AmbientGlow";
import SuppressionPulse from "../components/SuppressionPulse";
import { useDemoStream } from "../hooks/useDemoStream";
import { useMode } from "../lib/mode";
import { useLiveSignals } from "../hooks/useLiveSignals";
import { DemoScript, DemoTurn, fetchDemoScript, formatDistortion } from "../lib/demoApi";
import { CHANNEL_COLORS, ClientConfig, fetchClientConfig } from "../lib/signals";

/**
 * pages/DemoCheckIn.tsx — a walkthrough of the check-in loop, in demo mode.
 *
 * WHAT THIS IS
 * ------------
 * A scripted conversation from `services/demo_narrative_service.py`, played
 * in real time against a signal stream that is either simulated or the real
 * glove — see the SignalSource note below. The left side is what the PATIENT
 * sees during a live session: an ambient glow and nothing else, per Section
 * 7. The right side is the instrumentation a patient never sees — the
 * transcript, what the classifier would return, and the physiological
 * channels underneath it.
 *
 * Showing both at once is the point. The whole argument for CRN is that the
 * two disagree, and that disagreement is invisible on the patient's screen
 * by design.
 *
 * WHAT IT IS NOT
 * --------------
 * No speech is transcribed and no model classifies anything, in either
 * signal source — the turns and their classifications are always
 * hand-written. Every `evidence_quote` is still a
 * verbatim substring of its own transcript line, asserted at import on the
 * backend, because a demo that showed a quote which was not in the text
 * above it would teach viewers to trust the exact thing the real validator
 * exists to catch.
 *
 * The safety gate is never driven here. The script contains no crisis
 * utterance, and the emergency screen is reachable only from the clearly
 * labelled preview link, which touches no dispatch code path.
 */

/**
 * Where the numbers on the right come from.
 *
 *  simulated — services/demo_signal_service.py, no hardware needed.
 *  glove     — the REAL CRN Glove over Web Serial, with the real camera for
 *              the pose channel, so the suppression index is a genuine
 *              cross-modal measurement.
 *
 * The second option is the demo the glove design note actually describes:
 * a presenter wearing the glove while walking a scripted scenario, with the
 * tension vector responding live on screen. The transcript stays scripted
 * and is labelled as scripted; the signals are real and are labelled as
 * real. Mixing the two is fine precisely because each half says what it is —
 * what would not be fine is one label covering both.
 */
type SignalSource = "simulated" | "glove";

export default function DemoCheckIn() {
  const { setDemoSignalsAreLive } = useMode();
  const [source, setSource] = useState<SignalSource>("simulated");
  const [config, setConfig] = useState<ClientConfig | null>(null);
  const [script, setScript] = useState<DemoScript | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const startedAt = useRef<number | null>(null);

  // The simulated stream runs underneath the conversation, on the scenario
  // whose four conditions actually satisfy the detector.
  const demo = useDemoStream(running && source === "simulated", "suppression_pattern", 60);
  // The live path opens the glove and the camera only when explicitly
  // selected — picking "simulated" must never quietly turn a camera on.
  const live = useLiveSignals(config, source === "glove");

  useEffect(() => {
    fetchDemoScript().then(setScript).catch((e) => setError(e.message));
    fetchClientConfig().then(setConfig).catch(() => setConfig(null));
  }, []);

  // Tell the shell so its banner stops claiming everything is simulated.
  // Cleared on unmount: leaving it set would mislabel every other screen.
  useEffect(() => {
    setDemoSignalsAreLive(source === "glove");
    return () => setDemoSignalsAreLive(false);
  }, [source, setDemoSignalsAreLive]);

  useEffect(() => {
    if (!running || !script) return;
    startedAt.current = performance.now();
    const id = window.setInterval(() => {
      const t = (performance.now() - (startedAt.current ?? 0)) / 1000;
      setElapsed(t);
      if (t > script.duration_seconds) setRunning(false);
    }, 200);
    return () => window.clearInterval(id);
  }, [running, script]);

  const visible = useMemo(
    () => (script ? script.turns.filter((t) => t.at_seconds <= elapsed) : []),
    [script, elapsed]
  );
  const latest = visible[visible.length - 1];
  const glow: "ai_speaking" | "user_speaking" | "idle" = !running
    ? "idle"
    : latest?.speaker === "ai" && elapsed - latest.at_seconds < 4
    ? "ai_speaking"
    : latest?.speaker === "user" && elapsed - latest.at_seconds < 6
    ? "user_speaking"
    : "idle";

  const frame = source === "glove" ? live.frame : demo.frame;
  const finished = !!script && elapsed >= script.duration_seconds;

  if (error) {
    return (
      <div className="mx-auto max-w-xl px-6 py-16">
        <div className="panel p-6">
          <p className="text-sm text-alert font-medium">Could not load the demo script</p>
          <p className="text-xs text-ink-2 mt-1">{error}</p>
        </div>
      </div>
    );
  }

  return (
    <div className="mx-auto w-full max-w-[1680px] px-6 xl:px-10 py-7 space-y-5 animate-fade-up">
      <header className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2">
        <div>
          <h1 className="text-xl font-display leading-tight">Check-in walkthrough</h1>
          <p className="text-sm text-ink-2 mt-0.5 max-w-3xl">
            The patient's screen on the left, the instrumentation on the right. During a real
            session the patient sees only the left side — no scores, no transcript, no index.
          </p>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <div
            className="inline-flex items-center rounded-full border border-line bg-sunken p-0.5"
            role="radiogroup"
            aria-label="Signal source"
          >
            {(["simulated", "glove"] as const).map((sourceOption) => {
              const active = source === sourceOption;
              return (
                <button
                  key={sourceOption}
                  role="radio"
                  aria-checked={active}
                  onClick={() => setSource(sourceOption)}
                  className={`rounded-full px-3 py-1.5 text-2xs font-semibold transition-colors ${
                    active ? "bg-surface text-ink shadow-sm" : "text-ink-3 hover:text-ink-2"
                  }`}
                >
                  {sourceOption === "simulated" ? "Simulated signals" : "Live glove"}
                </button>
              );
            })}
          </div>
          <span className="tabular text-2xs text-ink-3">
            {elapsed.toFixed(0)}s / {script?.duration_seconds ?? "—"}s
          </span>
          <button
            className={running ? "btn-ghost !py-2" : "btn-primary !py-2"}
            onClick={() => {
              if (running) {
                setRunning(false);
              } else {
                setElapsed(0);
                setRunning(true);
              }
            }}
            disabled={!script}
          >
            {running ? "Stop" : finished ? "Play again" : "Play the check-in"}
          </button>
        </div>
      </header>

      {source === "glove" && (
        <div className="rounded-card border border-line bg-sunken px-4 py-3 flex flex-wrap items-center gap-x-4 gap-y-2">
          <p className="text-xs text-ink-2 leading-relaxed flex-1 min-w-[18rem]">
            <strong className="font-semibold">Transcript scripted · signals live.</strong> The
            conversation on the left is hand-written; the numbers on the right are coming from the
            real glove and the real camera on this machine right now. Each half is labelled
            because each half has a different provenance — that is the whole reason this mode is
            allowed to mix them.
          </p>
          {!live.glove.gloveConnected && (
            <button className="btn-primary !py-2 !text-xs shrink-0" onClick={live.glove.connect}>
              Connect the glove
            </button>
          )}
          {live.glove.gloveConnected && (
            <span className="text-2xs text-accent-dark font-semibold shrink-0">Glove connected</span>
          )}
        </div>
      )}

      <div className="grid gap-5 grid-cols-1 lg:grid-cols-[minmax(0,0.85fr)_minmax(0,1.3fr)_minmax(280px,0.75fr)]">
        {/* ---------- What the patient sees ---------- */}
        <section className="panel flex flex-col">
          <div className="px-5 pt-4">
            <p className="label">Patient's screen</p>
            <p className="text-xs text-ink-2 mt-1 leading-relaxed">
              Section 7: no visible scores of any kind during a session. A patient watching their
              own tension index changes their behaviour, and the measurement degrades.
            </p>
          </div>
          <div className="flex-1 flex flex-col items-center justify-center py-6 relative">
            <div className="relative">
              <AmbientGlow state={glow} intensity={running ? 0.45 : 0} />
              <SuppressionPulse fired={!!frame?.suppressionFired} />
            </div>
            <p className="text-sm text-ink-2 mt-4 h-5">
              {glow === "ai_speaking"
                ? "Listening back to you…"
                : running
                ? "Whenever you're ready…"
                : "Not started"}
            </p>
          </div>
          <div className="border-t border-line bg-sunken px-5 py-3">
            <p className="text-2xs text-ink-3 leading-relaxed">
              The soft ring is the only feedback a suppression event produces on this screen —
              no number, no count, and the same gesture whether one event fired or ten. A patient
              who learned that a particular signal meant "the system thinks you're hiding
              something" would start performing for it.
            </p>
          </div>
        </section>

        {/* ---------- Transcript + classification ---------- */}
        <section className="panel flex flex-col min-h-[420px]">
          <div className="px-5 pt-4 pb-2 flex items-baseline justify-between">
            <p className="label">Transcript &amp; classification</p>
            <span className="text-2xs text-ink-3">clinician-side only</span>
          </div>
          <div className="flex-1 overflow-y-auto px-5 pb-4 space-y-3">
            {visible.length === 0 && (
              <p className="text-sm text-ink-3 py-8 text-center">
                Press play to run the scripted check-in.
              </p>
            )}
            {visible.map((turn, i) => (
              <TurnBlock key={i} turn={turn} threshold={script?.agent_a_confidence_threshold ?? 0.6} />
            ))}
          </div>
          {script && (
            <p className="text-2xs text-ink-3 leading-relaxed border-t border-line px-5 py-3">
              {script.note}
            </p>
          )}
        </section>

        {/* ---------- Signals underneath ---------- */}
        <div className="space-y-5 min-w-0">
          <section className="panel p-5">
            <div className="flex items-baseline justify-between gap-2">
              <p className="label">Underneath, at the same moment</p>
              <span
                className={`rounded-full px-2 py-0.5 text-2xs font-semibold shrink-0 ${
                  source === "glove"
                    ? "bg-accent-soft text-accent-dark"
                    : "bg-demo-soft text-[#4B2E93]"
                }`}
              >
                {source === "glove" ? "LIVE" : "SIMULATED"}
              </span>
            </div>
            <p className="text-xs text-ink-2 mt-1 leading-relaxed">
              The physiological channel the transcript cannot see.
              {source === "glove" && !live.glove.gloveConnected && (
                <>
                  {" "}
                  No glove is connected, so there is nothing here — not a zero, and not a
                  fallback to the simulator.
                </>
              )}
            </p>
            <div className="grid grid-cols-2 gap-3 mt-3.5">
              <Tile label="Clench" v={frame?.clench} color={CHANNEL_COLORS.clench} />
              <Tile label="HRV tension" v={frame?.hrv} color={CHANNEL_COLORS.hrv} />
              <Tile label="Fidget" v={frame?.fidget} color={CHANNEL_COLORS.fidget} />
              <Tile label="Pose tension" v={frame?.tensionPose} color={CHANNEL_COLORS.pose} />
            </div>
            <div className="mt-3.5 pt-3.5 border-t border-line">
              <div className="flex items-baseline justify-between">
                <span className="text-xs text-ink-2">Suppression index</span>
                <span className="tabular text-lg font-semibold text-ink">
                  {frame?.suppressionIndex === null || frame?.suppressionIndex === undefined
                    ? "—"
                    : `${frame.suppressionIndex > 0 ? "+" : ""}${frame.suppressionIndex.toFixed(3)}`}
                </span>
              </div>
              <div className="flex items-baseline justify-between mt-1">
                <span className="text-xs text-ink-2">Events this run</span>
                <span className="tabular text-sm font-semibold text-ink">
                  {frame?.suppressionEventsTotal ?? 0}
                </span>
              </div>
            </div>
          </section>

          <section className="panel p-5">
            <p className="label">What is not running</p>
            <ul className="mt-2 space-y-1.5">
              {[
                "Whisper — the transcript is scripted, not heard",
                "Ollama — the classifications are scripted, not inferred",
                "The safety gate, and any Twilio dispatch",
              ].map((x) => (
                <li key={x} className="flex gap-2 text-xs text-ink-2 leading-relaxed">
                  <span className="text-ink-3 shrink-0">—</span>
                  <span>{x}</span>
                </li>
              ))}
            </ul>
            <p className="text-2xs text-ink-3 mt-3 leading-relaxed border-t border-line pt-2.5">
              The script contains no crisis utterance, so nothing here can drive the safety gate.
              The emergency screen can be previewed, but that preview reaches no dispatch code
              path and sends no message to anyone.
            </p>
            <Link
              to="/emergency?preview=1"
              className="btn-ghost !py-2 !text-xs mt-3 w-full justify-center"
            >
              Preview the emergency screen
            </Link>
          </section>
        </div>
      </div>
    </div>
  );
}

function TurnBlock({ turn, threshold }: { turn: DemoTurn; threshold: number }) {
  const isUser = turn.speaker === "user";
  const uncertain = turn.confidence !== undefined && turn.confidence < threshold;

  return (
    <div className="animate-fade-up">
      <div
        className={`rounded-card border px-3.5 py-2.5 ${
          isUser ? "border-line bg-surface" : "border-accent/25 bg-accent-soft"
        }`}
      >
        <p className="text-2xs font-semibold uppercase tracking-[0.08em] text-ink-3">
          {isUser ? "Patient" : turn.is_socratic ? "Socratic question (Agent B)" : "CRN"}
        </p>
        <p className="text-sm text-ink mt-1 leading-relaxed">{turn.text}</p>
      </div>

      {turn.distortion && (
        <div className="ml-3 mt-1.5 border-l-2 border-line pl-3 py-1">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <span className="text-xs font-semibold text-ink">{formatDistortion(turn.distortion)}</span>
            <span
              className={`rounded-full px-2 py-0.5 text-2xs font-semibold ${
                uncertain ? "bg-sunken text-ink-3" : "bg-accent-soft text-accent-dark"
              }`}
            >
              {uncertain ? "uncertain" : "confirmed"}
            </span>
            <span className="tabular text-2xs text-ink-3">
              severity {turn.severity?.toFixed(2)} · confidence {turn.confidence?.toFixed(2)}
            </span>
          </div>
          {turn.evidence_quote && (
            <p className="text-xs text-ink-2 mt-1.5 leading-relaxed">
              <span className="text-ink-3">evidence: </span>
              <span className="italic">“{turn.evidence_quote}”</span>
            </p>
          )}
          {uncertain && (
            <p className="text-2xs text-ink-3 mt-1.5 leading-relaxed">
              Below the {threshold} confidence threshold, so it is committed but excluded from
              trend calculations, and Agent B is not invoked for this tick. Uncertain
              classifications are kept, not discarded — they are still real data about what the
              model concluded.
            </p>
          )}
          {turn.suppression_moment && (
            <p className="text-2xs text-accent-dark mt-1.5 leading-relaxed font-medium">
              The words are calm and the classifier is unsure — and the glove channel is above the
              four-condition conjunction at this same moment. This is the divergence the system
              exists to catch.
            </p>
          )}
        </div>
      )}
    </div>
  );
}

function Tile({ label, v, color }: { label: string; v: number | null | undefined; color: string }) {
  return (
    <div className="card p-3">
      <div className="flex items-center gap-1.5">
        <span className="h-1.5 w-1.5 rounded-full shrink-0" style={{ backgroundColor: color }} />
        <p className="label truncate">{label}</p>
      </div>
      {v === null || v === undefined ? (
        <p className="not-measured text-xs mt-1.5">—</p>
      ) : (
        <p className="tabular mt-1 text-lg font-semibold text-ink leading-none">{v.toFixed(3)}</p>
      )}
    </div>
  );
}
