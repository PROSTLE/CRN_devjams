import { Suspense, lazy, useEffect, useState } from "react";

// three.js and react-three-fiber are ~700 kB of the bundle and only this
// page needs them. Lazy-loading keeps them off the patient's check-in
// screen entirely, which is the one screen that should load instantly.
const GloveModel3D = lazy(() => import("../components/GloveModel3D"));
import ChannelRow from "../components/ChannelRow";
import { useDemoStream } from "../hooks/useDemoStream";
import { useLiveSignals } from "../hooks/useLiveSignals";
import { useMode } from "../lib/mode";
import { CHANNEL_COLORS, ClientConfig, fetchClientConfig } from "../lib/signals";

/**
 * pages/DeviceView.tsx — the CRN Glove, in 3D, with its signals.
 *
 * WHY THIS IS ITS OWN PAGE
 * ------------------------
 * Section 7 forbids showing live scores during a patient's check-in: a
 * patient watching their own tension index changes their behaviour and the
 * measurement degrades. That rule is about the session, not about the
 * hardware. This page is a device view — a hardware check you run before a
 * session, and the surface a demo runs on — so a full readout belongs here
 * and does not belong on `/session/:id`.
 *
 * LAYOUT
 * ------
 * Three columns from `xl` up. The previous two-column version left roughly
 * 700 px of empty margin on a wide display while the channel list scrolled
 * off the bottom; splitting the readout from the channel traces fills the
 * width with content rather than padding, and puts the model, its numbers
 * and its history all above the fold.
 */

export default function DeviceView() {
  const { isDemo, scenario, setScenario, setMode } = useMode();
  const [config, setConfig] = useState<ClientConfig | null>(null);
  const [configError, setConfigError] = useState<string | null>(null);

  useEffect(() => {
    fetchClientConfig()
      .then(setConfig)
      .catch((e) => setConfigError(e.message));
  }, []);

  const demo = useDemoStream(isDemo, scenario);
  // Demo mode must not open the webcam: the pose channel is simulated
  // there too, so there is no reason to ask for the permission.
  const live = useLiveSignals(config, !isDemo);

  const frame = isDemo ? demo.frame : live.frame;
  const history = isDemo ? demo.history : live.history;
  const connected = isDemo
    ? demo.state === "streaming" || demo.state === "paused"
    : live.glove.gloveConnected;

  const activeScenario = demo.scenarios.find((s) => s.key === scenario);
  const th = config?.suppression_thresholds ?? null;

  return (
    <div className="mx-auto w-full max-w-[1680px] px-6 xl:px-10 py-7 space-y-5 animate-fade-up">
      <header className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2">
        <div className="min-w-0">
          <h1 className="text-xl font-display leading-tight">Device &amp; signals</h1>
          <p className="text-sm text-ink-2 mt-0.5">
            The CRN Glove and what it is reporting, right now. A hardware check and a demo
            surface — during an actual check-in the patient sees no numbers at all.
          </p>
        </div>
        <div className="flex items-center gap-3 shrink-0">
          {frame && (
            <span className="tabular text-2xs text-ink-3">
              tick {frame.tickIndex}
              {frame.computeMs !== null && ` · ${frame.computeMs.toFixed(3)} ms compute`}
            </span>
          )}
          <span
            className={`rounded-full px-3 py-1 text-2xs font-semibold ${
              isDemo
                ? "bg-demo-soft text-[#4B2E93] border border-demo-line"
                : "bg-accent-soft text-accent-dark"
            }`}
          >
            {isDemo ? "SIMULATED SIGNAL" : "LIVE HARDWARE"}
          </span>
        </div>
      </header>

      {configError && (
        <div className="rounded-card border border-alert/30 bg-alert-soft px-4 py-3">
          <p className="text-sm text-alert font-medium">Backend unreachable</p>
          <p className="text-xs text-ink-2 mt-1">
            {configError}. Thresholds and weights are served from <code>config.py</code> and are
            deliberately not duplicated in this bundle, so nothing is drawn from stale constants.
            Start the backend with <code className="font-mono">uvicorn main:app --reload</code>.
          </p>
        </div>
      )}

      <div className="grid gap-5 grid-cols-1 lg:grid-cols-2 xl:grid-cols-[minmax(0,1.05fr)_minmax(0,1.15fr)_minmax(320px,0.85fr)]">
        {/* ================= Column 1 — the model ================= */}
        <section className="panel overflow-hidden flex flex-col">
          <div className="px-5 pt-4 pb-2">
            <p className="label">CRN Glove</p>
            <p className="text-xs text-ink-2 mt-1 leading-relaxed">
              Finger curl tracks clench, the hand jitters with fidget, the fingertip bead pulses
              at the reported heart rate, and each spark is one telemetry packet travelling to
              the Nano at the firmware's 5&nbsp;Hz emit rate.
            </p>
          </div>

          <Suspense
            fallback={
              <div className="flex-1 min-h-[300px] w-full flex items-center justify-center">
                <p className="text-xs text-ink-3">Loading the glove…</p>
              </div>
            }
          >
            {/* flex-1 rather than a fixed height: this panel stretches to the
                tallest column in the row, and a fixed-height canvas left the
                model stranded in a tall field of white. */}
            <GloveModel3D frame={frame} connected={connected} className="flex-1 min-h-[320px] w-full" />
          </Suspense>

          <div className="border-t border-line bg-sunken px-5 py-3.5 mt-auto space-y-3">
            <div className="grid grid-cols-3 gap-3">
              <SensorLegend
                color={CHANNEL_COLORS.hrv}
                name="MAX30102"
                where="Index fingertip"
                what="PPG · BPM, SDNN"
              />
              <SensorLegend
                color={CHANNEL_COLORS.clench}
                name="4× flex"
                where="Dorsal finger"
                what="Clench vs. baseline"
              />
              <SensorLegend
                color={CHANNEL_COLORS.fidget}
                name="MPU6050"
                where="Wrist pocket"
                what="6-axis · fidget RMS"
              />
            </div>
            <p className="text-2xs text-ink-3 leading-relaxed border-t border-line pt-2.5">
              {frame?.perSensorAvailable ? (
                <>
                  Each finger sensor shows its own simulated value. In live mode the firmware
                  transmits only the four-sensor <em>mean</em> as one{" "}
                  <code className="font-mono">Clench</code> field, so all four would move
                  together.
                </>
              ) : (
                <>
                  All four finger strips show the same value: the firmware transmits the
                  four-sensor <em>mean</em> as a single <code className="font-mono">Clench</code>{" "}
                  field and never sends them individually, so there is no per-finger reading.
                </>
              )}
            </p>
          </div>
        </section>

        {/* ================= Column 2 — controls + state ================= */}
        <div className="space-y-5 min-w-0">
          {isDemo ? (
            <section className="panel p-5">
              <div className="flex items-center justify-between gap-4">
                <p className="label">Scenario</p>
                <button
                  className="btn-ghost !px-3 !py-1 !text-xs"
                  onClick={demo.state === "paused" ? demo.resume : demo.pause}
                  disabled={demo.state !== "streaming" && demo.state !== "paused"}
                >
                  {demo.state === "paused" ? "Resume" : "Pause"}
                </button>
              </div>

              <div className="grid grid-cols-2 gap-2 mt-3">
                {demo.scenarios.map((s) => {
                  const active = s.key === scenario;
                  return (
                    <button
                      key={s.key}
                      onClick={() => setScenario(s.key)}
                      className={`text-left rounded-lg border px-3 py-2 transition-colors ${
                        active
                          ? "border-demo bg-demo-soft"
                          : "border-line hover:border-line-strong hover:bg-sunken"
                      }`}
                    >
                      <span
                        className={`block text-sm font-medium leading-tight ${
                          active ? "text-[#4B2E93]" : "text-ink"
                        }`}
                      >
                        {s.label}
                      </span>
                      <span className="block text-2xs text-ink-3 mt-0.5">
                        {s.expected_suppression ? "fires the detector" : "stays quiet"}
                      </span>
                    </button>
                  );
                })}
              </div>

              {activeScenario && (
                <p className="text-xs text-ink-2 mt-3 leading-relaxed border-t border-line pt-3">
                  {activeScenario.description}
                </p>
              )}
              {demo.error && <p className="text-xs text-alert mt-3">{demo.error}</p>}
            </section>
          ) : (
            <section className="panel p-5">
              <p className="label">Glove connection</p>
              <p className="text-sm text-ink-2 mt-2">
                {live.glove.gloveConnected
                  ? "Connected. Streaming over Web Serial at 9600 baud."
                  : "No glove connected. The check-in still works from posture alone — the glove is optional."}
              </p>
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <button className="btn-primary !py-2" onClick={live.glove.connect}>
                  {live.glove.state === "connected"
                    ? "Reconnect glove"
                    : live.glove.state === "calibrating"
                    ? "Calibrating — hold your hand relaxed…"
                    : "Connect glove"}
                </button>
                {live.glove.gloveConnected && (
                  <button className="btn-ghost !py-2" onClick={live.glove.disconnect}>
                    Disconnect
                  </button>
                )}
                <button className="btn-quiet !py-2 !text-xs" onClick={() => setMode("demo")}>
                  No hardware? Switch to demo
                </button>
              </div>
              {(live.glove.state === "unsupported" ||
                live.glove.state === "denied" ||
                live.glove.state === "timeout" ||
                live.glove.state === "error") && (
                <p className="text-xs text-ink-2 mt-3">
                  {live.glove.state === "unsupported"
                    ? "This browser does not support Web Serial. Chrome 89+ is required for the glove; the rest of CRN works without it."
                    : live.glove.state === "timeout"
                    ? "The serial port did not open in time. Continuing pose-only."
                    : live.glove.state === "denied"
                    ? "Serial access was declined. Continuing pose-only."
                    : "The serial read failed. Continuing pose-only — no stale glove values are reused past this point."}
                </p>
              )}
              {live.pose.error && (
                <p className="text-xs text-ink-2 mt-3">
                  Camera unavailable ({live.pose.error}), so there is no postural channel. Without
                  it the suppression index is undefined — it is the divergence between two
                  channels and one is missing — so it reads as not measured, never as zero.
                </p>
              )}
              {live.glove.calibration && (
                <p className="tabular text-2xs text-ink-3 mt-3">
                  Relaxed-hand baselines from the firmware's CALIBRATE line:{" "}
                  {live.glove.calibration.join(" · ")}
                </p>
              )}
            </section>
          )}

          {/* Headline readouts */}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <Readout label="Heart rate" value={frame?.bpm ?? null} unit="bpm" digits={0} color={CHANNEL_COLORS.hrv} />
            <Readout label="SDNN" value={frame?.sdnn ?? null} unit="ms" digits={1} color={CHANNEL_COLORS.hrv} />
            <Readout
              label="Merged tension"
              value={frame?.mergedTension ?? null}
              digits={3}
              color={CHANNEL_COLORS.composite}
            />
            <Readout label="Suppression" value={frame?.suppressionIndex ?? null} digits={3} signed />
          </div>

          {/* The four-condition conjunction */}
          <section className="panel p-5">
            <div className="flex items-start justify-between gap-4">
              <div>
                <p className="label">Suppression event</p>
                <p className="text-xs text-ink-2 mt-1 leading-relaxed">
                  Fires only when all four conditions hold on the same tick — never on the
                  suppression index alone. That conjunction is what carries the clinical meaning.
                </p>
              </div>
              <div className="text-right shrink-0">
                <p
                  className={`text-sm font-semibold ${
                    frame?.suppressionFired ? "text-accent-dark" : "text-ink-3"
                  }`}
                >
                  {frame?.suppressionFired ? "firing" : "quiet"}
                </p>
                <p className="tabular text-2xs text-ink-3">
                  {frame?.suppressionEventsTotal ?? 0} this run
                </p>
              </div>
            </div>

            {frame?.conditions && th ? (
              <div className="grid grid-cols-2 lg:grid-cols-4 gap-2 mt-3.5">
                <ConditionPill label="Low fidget" met={frame.conditions.fidgetBelowMax} rule={`< ${th.fidget_max}`} />
                <ConditionPill label="High clench" met={frame.conditions.clenchAboveMin} rule={`> ${th.clench_min}`} />
                <ConditionPill label="High HRV tension" met={frame.conditions.hrvAboveMin} rule={`> ${th.hrv_min}`} />
                <ConditionPill
                  label="Low postural tension"
                  met={frame.conditions.poseBelowMax}
                  rule={`< ${th.pose_max}`}
                />
              </div>
            ) : (
              <p className="not-measured text-xs mt-3.5">
                {th
                  ? "No signal yet."
                  : "Threshold values unavailable — they are served from config.py and deliberately not hard-coded here."}
              </p>
            )}
          </section>

          {/* CfC output */}
          <section className="panel p-5">
            <p className="label">CfC model output</p>
            <p className="text-xs text-ink-2 mt-1 leading-relaxed">
              {isDemo
                ? "The continuous-time model is the real one — same weights, same code path as a live session. Only its inputs are simulated."
                : "The CfC runs server-side over the session WebSocket. This device view is a hardware check, not a session, so there is no resilience score to show here."}
            </p>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mt-3.5">
              <Metric label="Resilience" value={frame?.resilienceScore ?? null} digits={4} />
              <Metric label="dR/dt" value={frame?.deltaR ?? null} digits={5} unit="/hr" />
              <Metric label="d²R/dt²" value={frame?.delta2R ?? null} digits={5} unit="/hr²" />
              <div className="card p-3">
                <p className="label">τ routing</p>
                <p className="text-sm font-semibold text-ink mt-1 leading-tight">
                  {frame?.tauRoutedToGloveChannel ? "Glove channel" : "Merged tension"}
                </p>
                <p className="text-2xs text-ink-3 mt-0.5">
                  {frame?.tauRoutedToGloveChannel ? "index > 0.4 — pose underreads" : "index ≤ 0.4"}
                </p>
              </div>
            </div>
            {isDemo && (
              <p className="text-2xs text-ink-3 mt-3 leading-relaxed border-t border-line pt-2.5">
                Demo mode runs no transcript and no classifier, so{" "}
                <code className="font-mono">distortion_severity</code> is 0.0, and the session gap
                is a nominal 24&nbsp;h stand-in rather than a measured interval. Both are labelled
                as such in <code className="font-mono">config.py</code>.
              </p>
            )}
          </section>
        </div>

        {/* ================= Column 3 — channel traces ================= */}
        <div className="space-y-5 min-w-0">
          <section className="panel">
            <div className="px-5 pt-4 pb-1 flex items-baseline justify-between">
              <p className="label">Channels</p>
              <span className="text-2xs text-ink-3">last {history.length} ticks</span>
            </div>
            {frame ? (
              <div className="px-5 pb-2 divide-y divide-line">
                <ChannelRow name="hrv" frame={frame} history={history} threshold={th?.hrv_min} direction="above" />
                <ChannelRow
                  name="clench"
                  frame={frame}
                  history={history}
                  threshold={th?.clench_min}
                  direction="above"
                />
                <ChannelRow
                  name="fidget"
                  frame={frame}
                  history={history}
                  threshold={th?.fidget_max}
                  direction="below"
                />
                <ChannelRow name="composite" frame={frame} history={history} />
                <ChannelRow name="pose" frame={frame} history={history} threshold={th?.pose_max} direction="below" />
                <ChannelRow name="suppression" frame={frame} history={history} diverging />
              </div>
            ) : (
              <div className="px-5 pb-5">
                <p className="text-sm text-ink-2">
                  {isDemo
                    ? demo.state === "connecting"
                      ? "Connecting to the demo stream…"
                      : "The demo stream is not running. Check that the backend is up."
                    : "No glove connected, so there is no physiological channel to show."}
                </p>
                <p className="text-xs text-ink-3 mt-2 leading-relaxed">
                  No placeholder values are shown while there is no signal. A session without a
                  glove records <code className="font-mono">glove_connected = false</code> and
                  leaves every physiological field null, rather than carrying a last-known value
                  forward.
                </p>
              </div>
            )}
          </section>

          {/* Protocol reference — genuinely useful during a hardware check,
              and it fills width the page previously left empty. */}
          {config && (
            <section className="panel p-5">
              <p className="label">Firmware protocol</p>
              <dl className="mt-2.5 space-y-1.5">
                <Spec k="Line format" v="HRV,Fidget,Clench,Composite,BPM,SDNN" mono />
                <Spec k="Baud" v={`${config.glove_serial.baud_rate}`} />
                <Spec k="Emit rate" v={`${config.glove_serial.emit_interval_ms} ms · 5 Hz`} />
                <Spec k="Browser → backend" v={`${config.glove_serial.telemetry_send_interval_ms} ms`} />
                <Spec k="Rolling buffer" v={`${config.glove_serial.rolling_buffer_size} samples`} />
                <Spec k="Calibration" v={`${config.glove_serial.calibration_window_seconds} s relaxed hand`} />
              </dl>
              <p className="text-2xs text-ink-3 mt-3 leading-relaxed border-t border-line pt-2.5">
                Composite ={" "}
                <span className="tabular">
                  {config.glove_weights.hrv} HRV + {config.glove_weights.clench} clench +{" "}
                  {config.glove_weights.fidget} fidget
                </span>
                . Merged ={" "}
                <span className="tabular">
                  {config.merged_tension_weights.pose} pose + {config.merged_tension_weights.glove} glove
                </span>
                , collapsing to pose alone when no glove is connected.
              </p>
            </section>
          )}
        </div>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */

function Spec({ k, v, mono = false }: { k: string; v: string; mono?: boolean }) {
  return (
    <div className="flex items-baseline justify-between gap-3 text-xs">
      <dt className="text-ink-3 shrink-0">{k}</dt>
      <dd className={`text-ink text-right min-w-0 ${mono ? "font-mono text-2xs" : "tabular"}`}>{v}</dd>
    </div>
  );
}

function SensorLegend({
  color,
  name,
  where,
  what,
}: {
  color: string;
  name: string;
  where: string;
  what: string;
}) {
  return (
    <div className="min-w-0">
      <div className="flex items-center gap-1.5">
        <span className="h-2 w-2 rounded-full shrink-0" style={{ backgroundColor: color }} />
        <span className="text-xs font-semibold text-ink truncate">{name}</span>
      </div>
      <p className="text-2xs text-ink-3 mt-0.5 ml-3.5 truncate">{where}</p>
      <p className="text-2xs text-ink-3 ml-3.5 truncate">{what}</p>
    </div>
  );
}

function ConditionPill({ label, met, rule }: { label: string; met: boolean; rule: string }) {
  return (
    <div
      className={`rounded-lg border px-2.5 py-1.5 transition-colors ${
        met ? "border-accent/40 bg-accent-soft" : "border-line bg-sunken"
      }`}
    >
      <div className="flex items-center gap-1.5">
        <span
          className={`h-1.5 w-1.5 rounded-full shrink-0 ${met ? "bg-accent" : "bg-ink-3/40"}`}
          aria-hidden="true"
        />
        <span className={`text-2xs font-semibold leading-tight ${met ? "text-accent-dark" : "text-ink-3"}`}>
          {label}
        </span>
      </div>
      <p className="tabular mt-0.5 text-2xs text-ink-3 ml-3">{rule}</p>
    </div>
  );
}

function Readout({
  label,
  value,
  unit = "",
  digits,
  color,
  signed = false,
}: {
  label: string;
  value: number | null;
  unit?: string;
  digits: number;
  color?: string;
  signed?: boolean;
}) {
  // The suppression index is diverging, so its sign is the first thing to
  // read. Its dot follows the sign rather than a fixed channel hue.
  const dot =
    signed && value !== null ? (value >= 0 ? "#e34948" : "#2a78d6") : color ?? CHANNEL_COLORS.composite;
  return (
    <div className="card p-3.5">
      <div className="flex items-center gap-1.5">
        <span className="h-1.5 w-1.5 rounded-full shrink-0" style={{ backgroundColor: dot }} />
        <p className="label truncate">{label}</p>
      </div>
      {value === null ? (
        <p className="not-measured text-sm mt-1.5">not measured</p>
      ) : (
        <p className="tabular mt-1 text-2xl font-semibold text-ink leading-none">
          {signed && value > 0 ? "+" : ""}
          {value.toFixed(digits)}
          {unit && <span className="text-sm font-normal text-ink-3 ml-1">{unit}</span>}
        </p>
      )}
    </div>
  );
}

function Metric({
  label,
  value,
  digits,
  unit = "",
}: {
  label: string;
  value: number | null;
  digits: number;
  unit?: string;
}) {
  return (
    <div className="card p-3">
      <p className="label truncate">{label}</p>
      {value === null ? (
        <p className="not-measured text-sm mt-1.5">not available</p>
      ) : (
        <p className="tabular mt-1 text-lg font-semibold text-ink leading-none">
          {value.toFixed(digits)}
          {unit && <span className="text-2xs font-normal text-ink-3 ml-1">{unit}</span>}
        </p>
      )}
    </div>
  );
}
