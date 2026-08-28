import { Suspense, lazy, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";

import { usePrefersReducedMotion } from "../lib/usePrefersReducedMotion";
import { CHANNEL_COLORS, SUPPRESSION_DIVERGING } from "../lib/signals";

// three.js is ~830 kB and only this scene and the glove need it. Lazy-loading
// keeps it off the first paint of the hero copy.
const InterviewScene = lazy(() => import("../components/landing/InterviewScene"));

/**
 * pages/Landing.tsx — the orientation page.
 *
 * GROUNDING
 * ---------
 * This is a marketing surface, but it inherits CRN's rule: nothing on it
 * states a fact that is not traceable to something real.
 *
 *  - The WHO figure and the 0.6%-of-waking-hours figure are the ones already
 *    in the build spec, reproduced with their attribution and not restated
 *    more dramatically.
 *  - The mechanics in the solution section (two channels, the suppression
 *    index, the three input streams) are real and implemented —
 *    `backend/ml/tension_utils.py`, Section 8 — so the copy uses them
 *    verbatim rather than reaching for a generic "AI-powered" description.
 *  - There is no achievements module, no user count, no accuracy claim and
 *    no "clinically validated" language, because none of those exist yet.
 *
 * # TODO(clarify) — content the team still owes this page. Deliberately left
 * OUT rather than filled with plausible placeholders:
 *   1. Final marketing title / tagline. The working title is the product
 *      name from the spec.
 *   2. Target audience. Clinicians, patients, investors/judges, or a mix?
 *      This decides the CTA structure — right now both CTAs are shown
 *      neutrally rather than one being promoted on a guess.
 *   3. Achievements. The module is absent, not stubbed. Add it when there is
 *      something real to put in it.
 *   4. The "Additional materials" slot. Not built; no placeholder shipped.
 */

/** The beat table, kept in one place so the copy, the aria text and the
 *  scene's progress thresholds cannot drift apart. */
const BEATS = [
  {
    from: 0.0,
    to: 0.14,
    title: "A clinical interview",
    body: "Forty-five minutes a week. Someone asks how you have been, and you answer.",
    alt: "Two people sit across a table in a plain room. One holds a microphone; the other sits with his hands on the table.",
  },
  {
    from: 0.14,
    to: 0.36,
    title: "He says he's fine",
    body: "Composed posture, level voice. A camera reads shoulder elevation, forward head, wrist velocity — and finds very little.",
    alt: "The camera moves in on the seated man's face. He looks calm, and a bead of sweat runs down his temple.",
  },
  {
    from: 0.36,
    to: 0.6,
    title: "Underneath, he isn't",
    body: "Heart rate up, variability down. Autonomic load a conversation cannot hear and a webcam cannot see.",
    alt: "The view passes through his chest. His heart is beating quickly.",
  },
  {
    from: 0.6,
    to: 0.76,
    title: "And his hand is gripping",
    body: "Below the table, out of everyone's eyeline. Four flex sensors and an IMU read what the room does not.",
    alt: "The camera drops to his gloved hand resting on the table. The fingers tighten, and sensors along them light up.",
  },
  {
    from: 0.76,
    to: 0.9,
    title: "The gap between them",
    body: "suppression_index = composite_glove_tension − tension_pose. Calm on camera, activated underneath.",
    alt: "Two lines, one from his chest and one from his hand, draw together into a single point.",
  },
  {
    from: 0.9,
    to: 1.0,
    title: "That divergence is the signal",
    body: "It is what CRN measures, and what it hands to a clinician.",
    alt: "The camera pulls back to the room, with the merged signal held at the centre.",
  },
];

function beatFor(p: number) {
  return BEATS.find((b) => p >= b.from && p < b.to) ?? BEATS[BEATS.length - 1];
}

export default function Landing() {
  const reducedMotion = usePrefersReducedMotion();
  const [progress, setProgress] = useState(0);
  const [webglOk, setWebglOk] = useState(true);
  const pinRef = useRef<HTMLDivElement>(null);

  // Feature-detect WebGL once. Some devices genuinely cannot run the scene,
  // and a blank canvas is worse than an honest static alternative.
  useEffect(() => {
    try {
      const c = document.createElement("canvas");
      setWebglOk(!!(c.getContext("webgl2") || c.getContext("webgl")));
    } catch {
      setWebglOk(false);
    }
  }, []);

  // Scroll progress across the pinned section. Native sticky positioning
  // rather than a scroll-hijacking library: it keeps the page scrollable the
  // way every other page is, lets the DOM copy overlays sit in normal flow,
  // and adds no dependency.
  useEffect(() => {
    const el = pinRef.current;
    if (!el) return;
    let raf = 0;
    const onScroll = () => {
      if (raf) return;
      raf = requestAnimationFrame(() => {
        raf = 0;
        const rect = el.getBoundingClientRect();
        const total = rect.height - window.innerHeight;
        if (total <= 0) return;
        setProgress(Math.max(0, Math.min(1, -rect.top / total)));
      });
    };
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll);
    return () => {
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onScroll);
      if (raf) cancelAnimationFrame(raf);
    };
  }, []);

  const beat = beatFor(progress);
  const showScene = webglOk && !reducedMotion;

  return (
    <div>
      {/* ---------------- Hero ---------------- */}
      <section className="mx-auto w-full max-w-[1680px] px-6 xl:px-10 pt-20 pb-24">
        <div className="max-w-3xl">
          <p className="label">Cognitive Resilience Nexus</p>
          <h1 className="text-4xl sm:text-5xl font-display leading-[1.08] tracking-tight mt-3">
            The week your clinician never sees.
          </h1>
          <p className="text-lg text-ink-2 mt-5 leading-relaxed">
            A daily 10–15 minute check-in that gives clinicians structured, evidence-grounded
            signal about the 99.4% of the week they never see.
          </p>
          <p className="text-sm text-ink-3 mt-4 leading-relaxed max-w-2xl">
            India has roughly 0.3 psychiatrists per 100,000 people (WHO, 2021), and standard
            clinical care — a 45–60 minute session once a week — covers less than 0.6% of a
            patient's waking hours.
          </p>

          <div className="flex flex-wrap items-center gap-3 mt-8">
            <Link to="/checkin" className="btn-primary !px-6 !py-3">
              Start a check-in
            </Link>
            <Link to="/clinician" className="btn-ghost !px-6 !py-3">
              Clinician dashboard
            </Link>
            <Link to="/device" className="btn-quiet !px-5 !py-3 !text-sm">
              See the hardware
            </Link>
          </div>

          <p className="text-xs text-ink-3 mt-6 max-w-2xl leading-relaxed">
            CRN observes, structures and communicates. It does not diagnose, does not treat, and
            is not a medical device.
          </p>
        </div>

        <div className="mt-16 flex items-center gap-2 text-ink-3">
          <span className={`text-xs ${reducedMotion ? "" : "animate-soft-pulse"}`}>
            Scroll to see how it works
          </span>
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
            <path d="M6 9l6 6 6-6" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
          </svg>
        </div>
      </section>

      {/* ---------------- Pinned scroll scene ---------------- */}
      <div ref={pinRef} className="relative" style={{ height: showScene ? "420vh" : "auto" }}>
        <div
          className={
            showScene
              ? "sticky top-14 h-[calc(100vh-3.5rem)] overflow-hidden"
              : "relative py-16"
          }
        >
          {showScene ? (
            <>
              <Suspense
                fallback={
                  <div className="absolute inset-0 flex items-center justify-center">
                    <p className="text-xs text-ink-3">Loading the scene…</p>
                  </div>
                }
              >
                <div className="absolute inset-0">
                  <InterviewScene progress={progress} reducedMotion={reducedMotion} />
                </div>
              </Suspense>

              {/* Copy overlay — normal DOM, not drawn into the canvas, so it
                  is selectable and readable by a screen reader. */}
              <div className="absolute inset-x-0 bottom-0 pointer-events-none">
                <div className="mx-auto w-full max-w-[1680px] px-6 xl:px-10 pb-14">
                  <div className="max-w-md rounded-panel border border-line bg-surface/85 backdrop-blur-md shadow-card p-5">
                    <p className="label">
                      Beat {BEATS.indexOf(beat) + 1} of {BEATS.length}
                    </p>
                    <h2 className="text-xl font-display mt-1.5 leading-tight">{beat.title}</h2>
                    <p className="text-sm text-ink-2 mt-1.5 leading-relaxed">{beat.body}</p>
                  </div>
                  {/* Progress rail */}
                  <div className="mt-4 flex gap-1.5 max-w-md" aria-hidden="true">
                    {BEATS.map((b) => (
                      <span
                        key={b.from}
                        className={`h-0.5 flex-1 rounded-full transition-colors ${
                          progress >= b.from ? "bg-accent" : "bg-line"
                        }`}
                      />
                    ))}
                  </div>
                </div>
              </div>

              {/* Non-visual alternative. A <canvas> is invisible to a screen
                  reader, so each beat announces itself as it becomes current. */}
              <p className="sr-only" aria-live="polite">
                {beat.title}. {beat.alt} {beat.body}
              </p>
            </>
          ) : (
            /* Reduced-motion / no-WebGL path: the same six beats as static
               text. Not a degraded teaser — the whole sequence, readable. */
            <div className="mx-auto w-full max-w-[1680px] px-6 xl:px-10">
              <p className="label">How it works</p>
              <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3 mt-4">
                {BEATS.map((b, i) => (
                  <div key={b.from} className="panel p-5">
                    <p className="label">Step {i + 1}</p>
                    <h2 className="text-lg font-display mt-1.5 leading-tight">{b.title}</h2>
                    <p className="text-sm text-ink-2 mt-1.5 leading-relaxed">{b.body}</p>
                    <p className="text-xs text-ink-3 mt-2 leading-relaxed">{b.alt}</p>
                  </div>
                ))}
              </div>
              <p className="text-xs text-ink-3 mt-5">
                {reducedMotion
                  ? "Animation is off because your system is set to reduce motion."
                  : "Your browser does not support WebGL, so the animated scene has been replaced with its text."}
              </p>
            </div>
          )}
        </div>
      </div>

      {/* ---------------- Solution reveal ---------------- */}
      <section className="mx-auto w-full max-w-[1680px] px-6 xl:px-10 py-24">
        <div className="grid gap-10 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] items-center">
          <div>
            <p className="label">The signal</p>
            <h2 className="text-3xl font-display leading-tight mt-3">
              Two channels, and the gap between them.
            </h2>
            <p className="text-base text-ink-2 mt-4 leading-relaxed">
              CRN reads two channels at once: what a webcam sees in your posture, and what a
              wearable glove reads in your physiology. The gap between them — calm on camera,
              activated underneath — is a pattern no single-channel system can see.
            </p>
            <p className="text-sm text-ink-3 mt-4 leading-relaxed">
              A suppression event is logged only when four independently measured conditions hold
              at the same moment: low fidget, high clench, high HRV tension, and low postural
              tension. Not one blended score — a conjunction, because that specific pattern is
              what carries the meaning.
            </p>
            <div className="flex flex-wrap gap-3 mt-7">
              <Link to="/device" className="btn-primary !px-5 !py-2.5">
                Watch it run
              </Link>
              <Link to="/vision" className="btn-ghost !px-5 !py-2.5">
                See the camera logic
              </Link>
            </div>
          </div>

          {/* The same visual language as beat 5, in 2D. */}
          <div className="panel p-7">
            <ChannelDiagram />
            <p className="font-mono text-xs text-ink-2 mt-5 text-center">
              suppression_index = composite_glove_tension − tension_pose
            </p>
            <p className="text-2xs text-ink-3 mt-2 text-center leading-relaxed">
              The formula the backend actually computes, in{" "}
              <code className="font-mono">ml/tension_utils.py</code> — not a simplification for
              the page.
            </p>
          </div>
        </div>
      </section>

      {/*
        "Additional materials" section is deliberately not built. Per the
        spec's own non-goals, no placeholder content ships for a slot whose
        content has not been decided.
      */}
    </div>
  );
}

/** The two channels merging, drawn with the same colours the app uses. */
function ChannelDiagram() {
  return (
    <svg viewBox="0 0 320 180" className="w-full h-auto" role="img">
      <title>Two input channels converging into the suppression index</title>
      {/* Pose channel */}
      <circle cx="46" cy="42" r="17" fill={CHANNEL_COLORS.pose} opacity={0.14} />
      <circle cx="46" cy="42" r="6" fill={CHANNEL_COLORS.pose} />
      <text x="72" y="38" fontSize="11" fill="#1B1B19" fontWeight="600">
        Pose
      </text>
      <text x="72" y="51" fontSize="9" fill="#8B8A81">
        webcam · 33 landmarks
      </text>

      {/* Glove channel */}
      <circle cx="46" cy="138" r="17" fill={CHANNEL_COLORS.composite} opacity={0.14} />
      <circle cx="46" cy="138" r="6" fill={CHANNEL_COLORS.composite} />
      <text x="72" y="134" fontSize="11" fill="#1B1B19" fontWeight="600">
        Glove
      </text>
      <text x="72" y="147" fontSize="9" fill="#8B8A81">
        HRV · clench · fidget
      </text>

      {/* Converging paths */}
      <path
        d="M 52 48 C 130 70, 170 80, 236 88"
        fill="none"
        stroke={SUPPRESSION_DIVERGING.negative}
        strokeWidth="2"
        opacity={0.7}
      />
      <path
        d="M 52 132 C 130 110, 170 98, 236 92"
        fill="none"
        stroke={SUPPRESSION_DIVERGING.positive}
        strokeWidth="2"
        opacity={0.7}
      />

      {/* The signal */}
      <circle cx="248" cy="90" r="24" fill={SUPPRESSION_DIVERGING.positive} opacity={0.12} />
      <circle cx="248" cy="90" r="9" fill={SUPPRESSION_DIVERGING.positive} />
      <text x="248" y="132" fontSize="11" fill="#1B1B19" fontWeight="600" textAnchor="middle">
        Suppression index
      </text>
    </svg>
  );
}
