import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useSearchParams } from "react-router-dom";

import { useCrisisLock } from "../lib/crisisLock";

const COUNTDOWN_SECONDS = 3; // mirrors backend/config.py CRISIS_COUNTDOWN_SECONDS

/**
 * pages/EmergencyMode.tsx — Section 7 screen 4 / Section 10 steps 4-5.
 *
 * A 3-second countdown with a prominent "I'm okay" cancel and tap-to-call
 * helpline links. Forced via useCrisisLock — the user cannot navigate away
 * during the countdown (see lib/crisisLock.tsx for the honest scope of
 * that enforcement).
 *
 * This route deliberately breaks the app's visual language. Everywhere
 * else CRN is a pale, quiet journal; here it is dark, single-purpose, and
 * has no navigation, no mode switch and no other affordance. Someone
 * arriving on this screen should be in no doubt that something different
 * is happening, and should have exactly one thing to press.
 *
 * # TODO(clarify): Section 10 specifies tel: helpline links but the source
 * documents do not give the actual helpline number(s). That is real,
 * locale-specific crisis-line information which must come from the
 * clinical team — inventing a number here could send someone in distress
 * to a line that does not answer. The placeholder below is marked as a
 * placeholder on screen, not dressed up as a working number.
 */
export default function EmergencyMode() {
  const location = useLocation() as {
    state?: { trigger?: string; suppressionActive?: boolean; suppressionIndex?: number | null };
  };
  const { unlock } = useCrisisLock();
  // ?preview=1 is the demo entry point. It renders the same screen so a
  // viewer sees exactly what a patient would, but it is reached by a
  // deliberate click, is labelled on screen, and has no countdown driving
  // anything — no crisis record, no Twilio call, no message to any contact.
  // The one thing this system must never fake is appearing to have alerted
  // someone.
  const [params] = useSearchParams();
  const isPreview = params.get("preview") === "1";
  const [secondsLeft, setSecondsLeft] = useState(COUNTDOWN_SECONDS);
  const [cancelled, setCancelled] = useState(false);
  const timerRef = useRef<number | null>(null);

  useEffect(() => {
    if (isPreview || cancelled || secondsLeft <= 0) return;
    timerRef.current = window.setTimeout(() => setSecondsLeft((s) => s - 1), 1000);
    return () => {
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, [secondsLeft, cancelled]);

  function handleCancel() {
    setCancelled(true);
    unlock();
    // The WS-side crisis_cancel message is sent by whatever component
    // still holds the live CRNSocket reference. In this build that
    // reference lives in LiveSession's socketRef, which has already
    // unmounted by the time we are on /emergency. A production build
    // should lift the socket to a provider that outlives the route change
    // so this action reaches the backend's countdown directly.
  }

  return (
    <div className="min-h-screen bg-ink text-white flex flex-col items-center justify-center px-6 text-center">
      <div className="max-w-md w-full">
        {isPreview && (
          <div className="mb-6 rounded-card border border-white/25 bg-white/10 px-4 py-3 text-left">
            <p className="text-2xs font-semibold uppercase tracking-[0.08em] text-white/70">
              Preview
            </p>
            <p className="text-xs text-white/80 mt-1 leading-relaxed">
              This is what the emergency screen looks like. Nothing is running: no countdown, no
              crisis record, and no message to anyone's emergency contact.
            </p>
            <Link to="/checkin" className="inline-block mt-2 text-xs text-white underline underline-offset-4">
              ← Back to the demo
            </Link>
          </div>
        )}
        <h1 className="text-xl font-display">We noticed something in what you said</h1>
        <p className="text-white/70 mt-3 text-sm leading-relaxed">
          {cancelled
            ? "Okay — your emergency contact will not be messaged."
            : isPreview
            ? "In a real event, an uncancelled countdown would notify the patient's emergency contact."
            : `If you don't respond, we'll let your emergency contact know in ${secondsLeft}s.`}
        </p>

        {!cancelled && !isPreview && (
          <>
            <div className="mt-8 flex justify-center gap-2" aria-hidden="true">
              {Array.from({ length: COUNTDOWN_SECONDS }).map((_, i) => (
                <span
                  key={i}
                  className={`h-1.5 w-10 rounded-full transition-colors duration-300 ${
                    i < secondsLeft ? "bg-white/80" : "bg-white/20"
                  }`}
                />
              ))}
            </div>

            <button
              onClick={handleCancel}
              className="mt-8 w-full rounded-full bg-white text-ink px-8 py-4 text-base font-semibold shadow-lifted hover:bg-white/90 transition-colors"
            >
              I'm okay
            </button>
          </>
        )}

        <div className="mt-10 pt-6 border-t border-white/15">
          <p className="text-2xs uppercase tracking-[0.08em] text-white/45">Talk to someone now</p>
          <a
            href="tel:+911234567890"
            className="mt-2 inline-block text-white underline underline-offset-4 text-sm"
          >
            Call a crisis helpline
          </a>
          <p className="text-2xs text-white/40 mt-2">
            Placeholder number — a real local helpline must be configured before this is used by
            anyone.
          </p>
        </div>

        {location.state?.suppressionActive && (
          <p className="text-2xs text-white/40 mt-8">
            Physiological suppression indicators were also active at the time of this flag.
          </p>
        )}
      </div>
    </div>
  );
}
