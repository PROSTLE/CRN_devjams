import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import DemoCheckIn from "./DemoCheckIn";
import HelloHero from "../components/landing/HelloHero";
import { useGlove } from "../hooks/useGlove";
import { useMode } from "../lib/mode";
import { apiJson, NotAuthenticatedError } from "../lib/api";

/**
 * pages/StartScreen.tsx — Dedicated Check-in Landing & Light-Themed Walkthrough Experience.
 *
 * Sequence:
 * 1. Opens exclusively on /checkin with interactive WebGL HelloHero (hello.mp4).
 * 2. On clicking "Share a thought →" or "Start Session ↗", triggers a smooth cinematic
 *    fade & reveal transition into the original light-colored Check-in Walkthrough.
 */
export default function StartScreen() {
  const navigate = useNavigate();
  const { isDemo } = useMode();
  const [view, setView] = useState<"greeting" | "walkthrough">("greeting");
  const [transitionState, setTransitionState] = useState<"idle" | "exiting" | "entering">("idle");
  const [micGranted, setMicGranted] = useState(false);
  const [camGranted, setCamGranted] = useState(false);
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<string | null>(null);

  const glove = useGlove(() => {});

  async function requestPermissions() {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true, video: true });
      stream.getTracks().forEach((t) => t.stop());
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

  // Smooth cinematic transition from Greeting -> Light Walkthrough
  const handleStartTransition = () => {
    setTransitionState("exiting");
    setTimeout(() => {
      setView("walkthrough");
      setTransitionState("entering");
      setTimeout(() => {
        setTransitionState("idle");
      }, 500);
    }, 450);
  };

  // Smooth transition back to Greeting
  const handleBackToGreeting = () => {
    setTransitionState("exiting");
    setTimeout(() => {
      setView("greeting");
      setTransitionState("entering");
      setTimeout(() => {
        setTransitionState("idle");
      }, 500);
    }, 400);
  };

  return (
    <div
      className={`relative min-h-screen transition-colors duration-500 overflow-x-hidden ${
        view === "walkthrough" ? "bg-canvas text-ink" : "bg-[#0E1111] text-[#CFD0CD]"
      }`}
    >
      {/* Dynamic Cinematic Dissolve Shroud */}
      <div
        className={`fixed inset-0 z-40 pointer-events-none transition-opacity duration-500 ease-in-out ${
          transitionState === "exiting" ? "opacity-100 bg-[#0E1111]" : "opacity-0"
        }`}
      />

      {/* 1. Landing Hero for the Check-in Page */}
      {view === "greeting" && (
        <div
          className={`transition-all duration-500 ease-out ${
            transitionState === "exiting"
              ? "opacity-0 scale-[0.98] blur-[4px]"
              : "opacity-100 scale-100 blur-0"
          }`}
        >
          <HelloHero onStart={handleStartTransition} />
        </div>
      )}

      {/* 2. Original Light Walkthrough Content */}
      {view === "walkthrough" && (
        <div
          className={`pt-16 bg-canvas text-ink transition-all duration-600 ease-out ${
            transitionState === "entering"
              ? "opacity-0 translate-y-6"
              : "opacity-100 translate-y-0"
          }`}
        >
          {isDemo ? (
            <div className="relative">
              <div className="max-w-[1680px] mx-auto px-6 pt-4 pb-2">
                <button
                  type="button"
                  onClick={handleBackToGreeting}
                  className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full bg-white hover:bg-canvas-subtle border border-line text-xs font-sans-ui text-ink-2 hover:text-ink shadow-sm transition-all cursor-pointer"
                >
                  <span>←</span>
                  <span>Back to greeting</span>
                </button>
              </div>
              <DemoCheckIn />
            </div>
          ) : (
            <div className="relative mx-auto max-w-xl px-5 py-12">
              <div className="mb-6">
                <button
                  type="button"
                  onClick={handleBackToGreeting}
                  className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full bg-white hover:bg-canvas-subtle border border-line text-xs font-sans-ui text-ink-2 hover:text-ink shadow-sm transition-all cursor-pointer"
                >
                  <span>←</span>
                  <span>Back to greeting</span>
                </button>
              </div>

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
                      <Link to="/device" className="btn-ghost !py-2 !text-xs">
                        {glove.gloveConnected ? "Inspect" : "Connect"}
                      </Link>
                    }
                  />
                </div>

                {startError && (
                  <p className="text-xs text-rose-700 bg-rose-50 border border-rose-200 rounded p-3 mt-4">
                    {startError}
                  </p>
                )}

                <div className="mt-8 flex items-center justify-between pt-6 border-t border-line-subtle">
                  <p className="text-2xs text-ink-3">Takes about 10–15 minutes.</p>
                  <button
                    className="btn-primary"
                    disabled={!micGranted || !camGranted || starting}
                    onClick={beginSession}
                  >
                    {starting ? "Starting…" : "Begin check-in"}
                  </button>
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function SetupRow({
  done,
  optional,
  title,
  detail,
  action,
}: {
  done: boolean;
  optional?: boolean;
  title: string;
  detail: string;
  action: React.ReactNode;
}) {
  return (
    <div className="flex items-start justify-between gap-4 p-4 rounded-md border border-line bg-canvas">
      <div>
        <div className="flex items-center gap-2">
          <span
            className={`w-2 h-2 rounded-full ${
              done ? "bg-emerald-600" : optional ? "bg-line-strong" : "bg-amber-600"
            }`}
          />
          <h2 className="text-sm font-medium">{title}</h2>
          {optional && <span className="badge">Optional</span>}
        </div>
        <p className="text-xs text-ink-2 mt-1 leading-relaxed">{detail}</p>
      </div>
      <div>{action}</div>
    </div>
  );
}
