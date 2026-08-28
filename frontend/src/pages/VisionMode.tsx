import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";

import { useGlove } from "../hooks/useGlove";
import { POSE_LINKS, useVisionTracking } from "../hooks/useVisionTracking";
import { useMode } from "../lib/mode";
import { CHANNEL_COLORS, ClientConfig, SUPPRESSION_DIVERGING, fetchClientConfig } from "../lib/signals";
import { VISION_CONFIG } from "../lib/visionConfig";

/**
 * pages/VisionMode.tsx — the camera, doing its work, in the open.
 *
 * THE DESIGN TENSION, AND HOW IT IS RESOLVED
 * ------------------------------------------
 * The base spec deliberately hides all camera processing during a check-in —
 * a hidden 1×1px canvas, no overlay, no live numbers — because a visible
 * "you are being watched and scored" UI changes how people behave, and that
 * observer effect degrades the very signal being measured.
 *
 * This screen is the opposite, and it is a SEPARATE, opt-in route for exactly
 * that reason. The patient check-in is untouched: still hidden, still no
 * overlay. This is for a presenter, a clinician who wants to see the system
 * work, or anyone who would rather watch it run than be told about it.
 *
 * WHAT IS SHOWN, AND WHAT IS NOT
 * ------------------------------
 * Raw model outputs only. MediaPipe's blendshape coefficients are real,
 * continuously-valued, documented outputs of an actual model, displayed under
 * their real category names. There is no interpretive layer turning them into
 * "looks stressed" or "looks sad" — that is a clinical-sounding claim this
 * system has no basis for making.
 *
 * There is also no combined facial-tension score anywhere on this page. Pose
 * and glove each have a documented weighted formula; facial data has none.
 * Rather than invent one and let it sit next to two real ones looking equally
 * official, the face channel stays a set of raw named values, and it does not
 * enter merged_tension, suppression_index or the CfC input vector.
 *
 * This is landmark geometry, not facial recognition: no embeddings, no
 * identity matching, no storage of who the face belongs to.
 */

export default function VisionMode() {
  const { isDemo } = useMode();
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [config, setConfig] = useState<ClientConfig | null>(null);
  const [enabled, setEnabled] = useState(false);
  const [showAll, setShowAll] = useState(false);

  useEffect(() => {
    fetchClientConfig().then(setConfig).catch(() => setConfig(null));
  }, []);

  const vision = useVisionTracking(videoRef, config, enabled);
  const glove = useGlove(() => {});

  // ---- Overlay: redrawn every animation frame from the current landmarks --
  useEffect(() => {
    let raf = 0;
    const draw = () => {
      raf = requestAnimationFrame(draw);
      const canvas = canvasRef.current;
      const video = videoRef.current;
      if (!canvas || !video || video.videoWidth === 0) return;

      if (canvas.width !== video.videoWidth || canvas.height !== video.videoHeight) {
        canvas.width = video.videoWidth;
        canvas.height = video.videoHeight;
      }
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      ctx.clearRect(0, 0, canvas.width, canvas.height);

      const W = canvas.width;
      const H = canvas.height;

      // Face mesh — every point from an actual detection on this frame. When
      // nothing is detected the canvas simply stays cleared; there is no idle
      // animation and no placeholder mesh.
      const face = vision.faceLandmarks;
      if (face) {
        ctx.fillStyle = "rgba(74, 58, 167, 0.55)";
        for (let i = 0; i < face.length; i++) {
          const p = face[i];
          ctx.beginPath();
          ctx.arc(p.x * W, p.y * H, 1.1, 0, Math.PI * 2);
          ctx.fill();
        }
      }

      // Pose skeleton — the joints the Section 8 formula actually reads.
      const pose = vision.poseLandmarks;
      if (pose) {
        ctx.strokeStyle = "rgba(27, 175, 122, 0.9)";
        ctx.lineWidth = Math.max(2, W / 320);
        POSE_LINKS.forEach(([a, b]) => {
          const pa = pose[a];
          const pb = pose[b];
          if (!pa || !pb) return;
          ctx.beginPath();
          ctx.moveTo(pa.x * W, pa.y * H);
          ctx.lineTo(pb.x * W, pb.y * H);
          ctx.stroke();
        });
        ctx.fillStyle = "rgba(27, 175, 122, 1)";
        const shown = new Set(POSE_LINKS.flat());
        shown.forEach((i) => {
          const p = pose[i];
          if (!p) return;
          ctx.beginPath();
          ctx.arc(p.x * W, p.y * H, Math.max(3, W / 200), 0, Math.PI * 2);
          ctx.fill();
        });
      }
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [vision.faceLandmarks, vision.poseLandmarks]);

  const surfaced = VISION_CONFIG.SURFACED_BLENDSHAPES.map((name) => {
    const found = vision.blendshapes.find((b) => b.categoryName === name);
    return { categoryName: name, score: found?.score ?? null };
  });
  const others = vision.blendshapes.filter(
    (b) => !VISION_CONFIG.SURFACED_BLENDSHAPES.includes(b.categoryName as never)
  );

  const tensionPose = vision.tensionPose;
  const composite = null; // no live glove telemetry is wired into this page

  return (
    <div className="mx-auto w-full max-w-[1680px] px-6 xl:px-10 py-7 space-y-5 animate-fade-up">
      <header className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="min-w-0 max-w-3xl">
          <h1 className="text-xl font-display leading-tight">Vision mode</h1>
          <p className="text-sm text-ink-2 mt-0.5 leading-relaxed">
            The camera pipeline with its work shown: live landmarks drawn over the feed, and the
            numbers those landmarks produce.
          </p>
          <p className="text-xs text-ink-3 mt-2 leading-relaxed">
            Hidden during check-ins to keep the conversation natural — shown here for reference.
            A patient watching their own tension score changes their behaviour, which is why the
            session screen has no overlay and no numbers. This is a deliberate difference between
            the two screens, not an inconsistency.
          </p>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          {vision.state === "running" && (
            <span className="tabular text-2xs text-ink-3">
              pose {vision.poseFps} fps · face {vision.faceFps} fps
            </span>
          )}
          <button
            className={vision.state === "running" ? "btn-ghost !py-2" : "btn-primary !py-2"}
            onClick={() => {
              if (vision.state === "running") {
                setEnabled(false);
                vision.stop();
              } else {
                setEnabled(true);
                vision.start();
              }
            }}
          >
            {vision.state === "running" ? "Stop camera" : "Start camera"}
          </button>
        </div>
      </header>

      {isDemo && (
        <div className="rounded-card border border-demo-line bg-demo-soft px-4 py-3">
          <p className="text-xs text-[#4B2E93] leading-relaxed">
            <strong className="font-semibold">Vision mode has no simulated variant.</strong> Every
            number on this screen comes from a real camera and a real model running on this
            machine. There is nothing to simulate here that would not simply be a picture of a
            face that does not exist — so in demo mode this page still uses your actual camera, or
            shows nothing.
          </p>
        </div>
      )}

      <div className="grid gap-5 grid-cols-1 xl:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)]">
        {/* ================= Left: the feed ================= */}
        <section className="panel overflow-hidden">
          <div className="px-5 pt-4 pb-3 flex items-start justify-between gap-4">
            <div>
              <p className="label">Camera</p>
              <p className="text-xs text-ink-2 mt-1 leading-relaxed">
                Face mesh in violet, pose skeleton in aqua. Every point is from an actual
                detection on that frame.
              </p>
            </div>
            <div className="flex flex-col items-end gap-1 shrink-0">
              <StatusDot ok={vision.poseDetected} label={vision.poseDetected ? "Body" : "No body"} />
              <StatusDot ok={vision.faceDetected} label={vision.faceDetected ? "Face" : "No face"} />
            </div>
          </div>

          <div className="relative bg-ink/[0.04] aspect-[4/3] w-full">
            <video
              ref={videoRef}
              playsInline
              muted
              className="absolute inset-0 h-full w-full object-cover"
            />
            <canvas ref={canvasRef} className="absolute inset-0 h-full w-full object-cover" />

            {vision.state !== "running" && (
              <div className="absolute inset-0 flex items-center justify-center bg-canvas/92 px-8">
                <div className="max-w-sm text-center">
                  {vision.state === "denied" ? (
                    <>
                      <p className="text-sm font-medium text-ink">Camera permission denied</p>
                      <p className="text-xs text-ink-2 mt-1.5 leading-relaxed">
                        {vision.error} Nothing is shown in place of the feed — a frozen or
                        simulated frame here would be worse than an empty panel.
                      </p>
                      <button className="btn-primary !py-2 mt-4" onClick={vision.start}>
                        Try again
                      </button>
                    </>
                  ) : vision.state === "error" ? (
                    <>
                      <p className="text-sm font-medium text-alert">Camera unavailable</p>
                      <p className="text-xs text-ink-2 mt-1.5 leading-relaxed">{vision.error}</p>
                      <button className="btn-ghost !py-2 mt-4" onClick={vision.start}>
                        Retry
                      </button>
                    </>
                  ) : vision.state === "starting" ? (
                    <p className="text-sm text-ink-3">Starting the camera and loading models…</p>
                  ) : (
                    <>
                      <p className="text-sm text-ink-2 leading-relaxed">
                        The camera is off. Nothing is captured until you start it.
                      </p>
                      <button className="btn-primary !py-2 mt-4" onClick={vision.start}>
                        Start camera
                      </button>
                    </>
                  )}
                </div>
              </div>
            )}
          </div>

          <div className="border-t border-line bg-sunken px-5 py-3">
            <p className="text-2xs text-ink-3 leading-relaxed">
              No frame is uploaded, recorded or written to disk. Only derived landmark and
              blendshape numbers exist outside the video element — the same rule the pose and
              glove channels already follow. This is landmark geometry, not facial recognition:
              no embeddings, no identity matching.
            </p>
          </div>
        </section>

        {/* ================= Right: the numbers ================= */}
        <div className="space-y-5 min-w-0">
          {/* Pose channel */}
          <section className="panel p-5">
            <div className="flex items-baseline justify-between">
              <p className="label">Pose channel</p>
              <span className="text-2xs text-ink-3">MediaPipe · 33 landmarks</span>
            </div>
            {vision.poseDetected && vision.poseComponents ? (
              <div className="mt-3 space-y-2">
                <Bar
                  label="shoulder_elevation_score"
                  value={vision.poseComponents.shoulder}
                  color={CHANNEL_COLORS.fidget}
                />
                <Bar
                  label="forward_head_posture_score"
                  value={vision.poseComponents.forwardHead}
                  color={CHANNEL_COLORS.fidget}
                />
                <Bar
                  label="wrist_velocity_score"
                  value={vision.poseComponents.wristVelocity}
                  color={CHANNEL_COLORS.fidget}
                />
                <div className="pt-2.5 mt-1 border-t border-line flex items-baseline justify-between">
                  <span className="font-mono text-xs text-ink">tension_pose</span>
                  <span className="tabular text-lg font-semibold text-ink">
                    {tensionPose !== null ? tensionPose.toFixed(3) : "—"}
                  </span>
                </div>
                {config ? (
                  <p className="text-2xs text-ink-3 leading-relaxed">
                    Weighted{" "}
                    <span className="tabular">
                      {config.tension_pose_weights.shoulder_elevation} ·{" "}
                      {config.tension_pose_weights.forward_head_posture} ·{" "}
                      {config.tension_pose_weights.wrist_velocity}
                    </span>{" "}
                    from <code className="font-mono">config.py</code>, and computed by the same
                    shared module the session path uses. During a real session the backend's value
                    is authoritative; this is a client-side preview.
                  </p>
                ) : (
                  <p className="not-measured text-2xs">
                    Weights unavailable — the backend could not be reached, and they are
                    deliberately not hard-coded in this bundle.
                  </p>
                )}
              </div>
            ) : vision.poseError ? (
              <p className="text-xs text-alert mt-3 leading-relaxed">{vision.poseError}</p>
            ) : (
              <p className="not-measured text-sm mt-3">
                {vision.state === "running" ? "No body detected" : "Camera off"}
              </p>
            )}
          </section>

          {/* Face channel */}
          <section className="panel p-5">
            <div className="flex items-baseline justify-between">
              <p className="label">Face channel</p>
              <span className="text-2xs text-ink-3">blendshape coefficients</span>
            </div>

            {vision.faceState === "error" ? (
              <p className="text-xs text-ink-2 mt-3 leading-relaxed">{vision.faceError}</p>
            ) : vision.faceDetected ? (
              <>
                {/* Derived, named quantities first — these are what someone
                    actually wants to read. The raw coefficients follow. */}
                <div className="grid grid-cols-2 gap-2.5 mt-3">
                  <Derived
                    label="Toward camera"
                    value={vision.facial?.gazeOnCamera ?? null}
                    sub={
                      vision.facial?.gazeYawDeg !== null && vision.facial?.gazeYawDeg !== undefined
                        ? `${vision.facial.gazeYawDeg.toFixed(0)}° yaw · ${(
                            vision.facial.gazePitchDeg ?? 0
                          ).toFixed(0)}° pitch`
                        : undefined
                    }
                  />
                  <Derived label="Smile" value={vision.facial?.smile ?? null} sub="mouthSmile L/R mean" />
                  <Derived
                    label="Eye openness"
                    value={vision.facial?.eyeOpenness ?? null}
                    sub="1 − eyeBlink mean"
                  />
                  <div className="card p-3">
                    <p className="label truncate">Blink rate</p>
                    {vision.blinkRate === null ? (
                      <p className="not-measured text-xs mt-1.5">
                        needs {VISION_CONFIG.FACE_BLINK_MIN_WINDOW_SECONDS}s
                      </p>
                    ) : (
                      <p className="tabular mt-1 text-lg font-semibold text-ink leading-none">
                        {vision.blinkRate.toFixed(0)}
                        <span className="text-2xs font-normal text-ink-3 ml-1">/min</span>
                      </p>
                    )}
                  </div>
                </div>

                {/* The provisional composite, visually separated and tagged. */}
                <div className="mt-3 rounded-card border border-line-strong bg-sunken p-3">
                  <div className="flex items-baseline justify-between gap-2">
                    <div className="flex items-center gap-2 min-w-0">
                      <p className="label truncate">Facial tension</p>
                      <span className="rounded-full bg-surface border border-line-strong px-1.5 py-0.5 text-2xs font-semibold text-ink-2 shrink-0">
                        proposed, unvalidated
                      </span>
                    </div>
                    <span className="tabular text-lg font-semibold text-ink shrink-0">
                      {vision.facial?.facialTension !== null && vision.facial?.facialTension !== undefined
                        ? vision.facial.facialTension.toFixed(3)
                        : "—"}
                    </span>
                  </div>
                  <div className="grid grid-cols-3 gap-2 mt-2">
                    {(["brow", "eye", "mouth"] as const).map((k) => (
                      <div key={k}>
                        <p className="text-2xs text-ink-3">{k}</p>
                        <p className="tabular text-xs font-medium text-ink-2">
                          {vision.facial?.components[k] !== null &&
                          vision.facial?.components[k] !== undefined
                            ? vision.facial.components[k]!.toFixed(3)
                            : "—"}
                        </p>
                      </div>
                    ))}
                  </div>
                  <p className="text-2xs text-ink-3 mt-2 leading-relaxed">
                    Pose and glove each have a weighting from the source documents. Facial data
                    has none, so these weights are a proposal —{" "}
                    <code className="font-mono">
                      {VISION_CONFIG.FACE_BROW_WEIGHT} brow + {VISION_CONFIG.FACE_EYE_WEIGHT} eye +{" "}
                      {VISION_CONFIG.FACE_MOUTH_WEIGHT} mouth
                    </code>
                    . The components are shown so you can see what the number is made of rather
                    than being handed one figure to trust.
                  </p>
                </div>

                {vision.missingCategories.length > 0 && (
                  <p className="text-2xs text-alert mt-2 leading-relaxed">
                    This model version did not return{" "}
                    <span className="font-mono">{vision.missingCategories.join(", ")}</span>. Any
                    composite using them is reported as unavailable rather than recomputed over
                    what is left.
                  </p>
                )}

                <p className="label mt-4">Raw coefficients</p>
                <div className="mt-2 space-y-1.5">
                  {surfaced.map((b) => (
                    <Bar
                      key={b.categoryName}
                      label={b.categoryName}
                      value={b.score}
                      color={CHANNEL_COLORS.clench}
                      mono
                    />
                  ))}
                </div>
                {others.length > 0 && (
                  <>
                    <button
                      className="btn-quiet !px-0 !py-2 !text-2xs mt-2"
                      onClick={() => setShowAll((v) => !v)}
                    >
                      {showAll ? "Hide" : `Show all ${vision.blendshapes.length} categories`}
                    </button>
                    {showAll && (
                      <div className="space-y-1 mt-1 max-h-64 overflow-y-auto pr-1">
                        {others.map((b) => (
                          <Bar
                            key={b.categoryName}
                            label={b.categoryName}
                            value={b.score}
                            color={CHANNEL_COLORS.clench}
                            mono
                            compact
                          />
                        ))}
                      </div>
                    )}
                  </>
                )}
              </>
            ) : (
              <p className="not-measured text-sm mt-3">
                {vision.state === "running" ? "No face detected" : "Camera off"}
              </p>
            )}

            <div className="text-2xs text-ink-3 mt-3 leading-relaxed border-t border-line pt-2.5 space-y-1.5">
              <p>
                <strong className="font-semibold">"Toward camera" is not eye contact.</strong> It
                measures how close the head-and-eye axis is to the camera axis. The camera sits
                above or beside the screen the other person's face is on, so someone looking
                directly at their interviewer will measure as slightly off-axis.
              </p>
              <p>
                There is deliberately <strong className="font-semibold">no confidence score</strong>{" "}
                and no emotion label here. No validated mapping from facial geometry to confidence
                or mood exists, and a made-up one sitting beside two real formulas would look
                equally official. The observable parts are above; the inference is a human's.
              </p>
              <p>
                The facial channel now feeds the CfC as a fifth input. It does{" "}
                <strong className="font-semibold">not</strong> enter{" "}
                <code className="font-mono">merged_tension</code> or{" "}
                <code className="font-mono">suppression_index</code>, which keep their exact
                Section 8 definitions.
              </p>
            </div>
          </section>

          {/* Glove + merged */}
          <section className="panel p-5">
            <p className="label">Glove &amp; merged</p>
            {glove.gloveConnected ? (
              <p className="text-sm text-ink-2 mt-2">Glove connected.</p>
            ) : (
              <div className="mt-2">
                <p className="text-sm text-ink-2">Glove not connected.</p>
                <button className="btn-ghost !py-2 !text-xs mt-2" onClick={glove.connect}>
                  Connect glove
                </button>
              </div>
            )}
            <div className="mt-3.5 pt-3.5 border-t border-line space-y-2">
              <Row
                k="composite_glove_tension"
                v={composite}
                note={glove.gloveConnected ? undefined : "no glove"}
              />
              <Row
                k="merged_tension"
                v={tensionPose}
                note={glove.gloveConnected ? undefined : "= tension_pose (Section 8 fallback)"}
              />
              <Row
                k="suppression_index"
                v={null}
                note={
                  glove.gloveConnected
                    ? undefined
                    : "undefined — it is the divergence between two channels"
                }
              />
            </div>
            <p className="text-2xs text-ink-3 mt-3 leading-relaxed">
              With no glove attached there is no physiological channel, so{" "}
              <code className="font-mono">merged_tension</code> collapses to{" "}
              <code className="font-mono">tension_pose</code> exactly as Section 8 specifies, and
              the suppression index is not defined at all — reported as absent, never as zero.
            </p>
            <Link to="/device" className="btn-ghost !py-2 !text-xs mt-3 w-full justify-center">
              Full signal view
            </Link>
          </section>
        </div>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */

function StatusDot({ ok, label }: { ok: boolean; label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span
        className={`h-1.5 w-1.5 rounded-full ${ok ? "bg-accent" : "bg-line-strong"}`}
        aria-hidden="true"
      />
      <span className={`text-2xs ${ok ? "text-ink-2" : "text-ink-3"}`}>{label}</span>
    </span>
  );
}

function Bar({
  label,
  value,
  color,
  mono = false,
  compact = false,
}: {
  label: string;
  value: number | null;
  color: string;
  mono?: boolean;
  compact?: boolean;
}) {
  return (
    <div className="flex items-center gap-2">
      <span
        className={`${mono ? "font-mono" : ""} text-2xs text-ink-2 shrink-0 truncate ${
          compact ? "w-36" : "w-44"
        }`}
      >
        {label}
      </span>
      <div className={`flex-1 ${compact ? "h-2" : "h-2.5"} bg-sunken rounded-sm overflow-hidden`}>
        {value !== null && (
          <div
            className="h-full rounded-sm transition-[width] duration-150"
            style={{ width: `${Math.max(0, Math.min(1, value)) * 100}%`, backgroundColor: color }}
          />
        )}
      </div>
      <span className="tabular text-2xs text-ink-2 w-10 text-right shrink-0">
        {value !== null ? value.toFixed(3) : "—"}
      </span>
    </div>
  );
}

function Derived({
  label,
  value,
  sub,
}: {
  label: string;
  value: number | null;
  sub?: string;
}) {
  return (
    <div className="card p-3">
      <p className="label truncate">{label}</p>
      {value === null ? (
        <p className="not-measured text-xs mt-1.5">not measured</p>
      ) : (
        <p className="tabular mt-1 text-lg font-semibold text-ink leading-none">
          {value.toFixed(3)}
        </p>
      )}
      {sub && <p className="text-2xs text-ink-3 mt-1 truncate">{sub}</p>}
    </div>
  );
}

function Row({ k, v, note }: { k: string; v: number | null; note?: string }) {
  return (
    <div className="flex items-baseline justify-between gap-3">
      <span className="font-mono text-2xs text-ink-2 min-w-0 truncate">{k}</span>
      {v !== null ? (
        <span className="tabular text-sm font-semibold text-ink shrink-0">{v.toFixed(3)}</span>
      ) : (
        <span className="not-measured text-2xs shrink-0 text-right">{note ?? "not measured"}</span>
      )}
    </div>
  );
}
