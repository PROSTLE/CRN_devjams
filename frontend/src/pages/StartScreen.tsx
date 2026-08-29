import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import DemoCheckIn from "./DemoCheckIn";
import { useGlove } from "../hooks/useGlove";
import { useMode } from "../lib/mode";
import { apiJson, NotAuthenticatedError } from "../lib/api";

/**
 * pages/StartScreen.tsx — Section 7, screen 1.
 *
 * Deliberately unclinical: no scores, no progress bars, no streaks, no
 * language that frames this as an assessment. The observer effect is a
 * real signal-quality constraint, so the entrance to a session reads like
 * the front of a journal.
 *
 * In demo mode this route renders <DemoCheckIn /> instead — a scripted
 * walkthrough of the same loop. It is a separate screen rather than a
 * flag on this one, because a demo check-in and a real check-in do
 * genuinely different things: this screen negotiates camera, microphone
 * and serial permissions and creates a session row, and none of that
 * happens in a demo.
 */
export default function StartScreen() {
  const navigate = useNavigate();
  const { isDemo } = useMode();
  const [micGranted, setMicGranted] = useState(false);
  const [camGranted, setCamGranted] = useState(false);
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<string | null>(null);

  // Telemetry wiring happens once in LiveSession; here we only track the
  // connection state so the button can report it.
  const glove = useGlove(() => {});

  async function requestPermissions() {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true, video: true });
      stream.getTracks().forEach((t) => t.stop()); // probing for permission only
      setMicGranted(true);
      setCamGranted(true);
    } catch (err) {
      console.error("Permission request failed", err);
    }
  }

  async function beginSession() {
    setStarting(true);
    setStartError(null);
    try {
      const data = await apiJson<{ session_id: string }>("/session/start", {
        method: "POST",
        body: JSON.stringify({ session_type: "checkin" }),
      });
      navigate(`/session/${data.session_id}?glove=${glove.gloveConnected}`);
    } catch (err: any) {
      // A signed-out user gets sent to log in rather than shown an error
      // about it — there is nothing for them to do with the message.
      if (err instanceof NotAuthenticatedError || err?.status === 401) {
        navigate(`/login?next=${encodeURIComponent("/checkin")}`);
        return;
      }
      setStartError(`Could not start a session: ${err.message}`);
      setStarting(false);
    }
  }

  // Demo mode plays the scripted walkthrough instead of trying to start a
  // real session. It is a different screen, not a disabled version of this
  // one: the two do genuinely different things and share no state.
  if (isDemo) return <DemoCheckIn />;

  return (
    <div className="mx-auto max-w-xl px-5 py-16 animate-fade-up">
      <div className="panel p-8">
        <h1 className="text-2xl font-display">Good to see you</h1>
        <p className="text-sm text-ink-2 mt-2 leading-relaxed">
          This is just a space to talk through your day. Nothing here is scored while you're in
          it — you'll see a short summary afterward.
        </p>

        <div className="mt-8 space-y-3">
          <SetupRow
            done={micGranted && camGranted}
            title={micGranted && camGranted ? "Microphone and camera ready" : "Microphone and camera"}
            detail="Audio is transcribed and discarded. Video never leaves your device — only a posture number does."
            action={
              <button className="btn-ghost !py-2 !text-xs" onClick={requestPermissions}>
                {micGranted && camGranted ? "Ready" : "Allow"}
              </button>
            }
          />

          <SetupRow
            done={glove.gloveConnected}
            title={glove.gloveConnected ? "Glove connected" : "Glove"}
            optional
            detail={
              glove.state === "calibrating"
                ? "Calibrating — hold your hand relaxed for a moment."
                : glove.gloveConnected
                ? "Streaming over USB."
                : "Optional. Without it the check-in runs from your posture alone."
            }
            action={
              <button className="btn-ghost !py-2 !text-xs" onClick={glove.connect}>
                {glove.gloveConnected ? "Reconnect" : "Connect"}
              </button>
            }
          />
        </div>

        {(glove.state === "unsupported" || glove.state === "timeout" || glove.state === "denied") && (
          <p className="text-xs text-ink-3 mt-3">
            No glove this time — that's completely fine, the session works from your posture
            alone.
          </p>
        )}

        <button
          disabled={!micGranted || !camGranted || starting}
          onClick={beginSession}
          className="btn-primary w-full mt-8 !py-3"
        >
          {starting ? "Starting…" : "Begin check-in"}
        </button>

        {startError && <p className="text-xs text-alert mt-3">{startError}</p>}

        <p className="text-2xs text-ink-3 mt-6 leading-relaxed">
          Everything runs on this machine. The only thing that ever leaves it is an SMS to your
          emergency contact, and only if a distress event is flagged.
        </p>
      </div>

      <p className="text-2xs text-ink-3 text-center mt-6">
        Want to see the hardware and its signals?{" "}
        <Link to="/device" className="text-accent hover:text-accent-dark underline">
          Device &amp; signals
        </Link>
      </p>
    </div>
  );
}

function SetupRow({
  done,
  title,
  detail,
  action,
  optional = false,
}: {
  done: boolean;
  title: string;
  detail: string;
  action: React.ReactNode;
  optional?: boolean;
}) {
  return (
    <div className="flex items-start gap-3 rounded-card border border-line p-4">
      <span
        className={`mt-1 h-2 w-2 rounded-full shrink-0 ${done ? "bg-accent" : "bg-line-strong"}`}
        aria-hidden="true"
      />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium text-ink">
          {title}
          {optional && !done && (
            <span className="ml-2 text-2xs font-normal text-ink-3">optional</span>
          )}
        </p>
        <p className="text-xs text-ink-3 mt-0.5 leading-relaxed">{detail}</p>
      </div>
      <div className="shrink-0">{action}</div>
    </div>
  );
}
