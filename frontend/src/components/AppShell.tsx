import { NavLink, useLocation } from "react-router-dom";

import { useMode } from "../lib/mode";

/**
 * components/AppShell.tsx — header, navigation, and the Live/Demo switch.
 *
 * The mode switch lives in the shell, not on a settings page, because
 * "which mode am I looking at" is the single most important thing a
 * viewer of this system can be wrong about. In demo mode a banner is
 * pinned under the header on every route and no page can suppress it.
 *
 * The shell hides itself on `/emergency`. Section 10 requires that route
 * to be forced and unnavigable during the countdown, so it gets no
 * navigation chrome, no mode switch, and no way out except the cancel
 * button.
 */

const NAV = [
  { to: "/", label: "Overview", end: true },
  // Direct, always-visible: a returning patient must never have to scroll a
  // marketing page to reach a session.
  { to: "/checkin", label: "Check in" },
  { to: "/device", label: "Device & signals" },
  { to: "/vision", label: "Vision" },
  { to: "/clinician", label: "Clinician" },
];

function ModeSwitch() {
  const { mode, setMode } = useMode();
  return (
    <div
      className="inline-flex items-center rounded-full border border-line bg-sunken p-0.5"
      role="radiogroup"
      aria-label="Data mode"
    >
      {(["live", "demo"] as const).map((m) => {
        const active = mode === m;
        return (
          <button
            key={m}
            role="radio"
            aria-checked={active}
            onClick={() => setMode(m)}
            className={`rounded-full px-3.5 py-1.5 text-xs font-semibold transition-colors ${
              active
                ? m === "demo"
                  ? "bg-demo text-white shadow-sm"
                  : "bg-surface text-ink shadow-sm"
                : "text-ink-3 hover:text-ink-2"
            }`}
          >
            {m === "live" ? "Live" : "Demo"}
          </button>
        );
      })}
    </div>
  );
}

export default function AppShell({ children }: { children: React.ReactNode }) {
  const { isDemo, demoSignalsAreLive } = useMode();
  const location = useLocation();

  // Section 10: the emergency route is forced and must not offer an exit.
  if (location.pathname.startsWith("/emergency")) return <>{children}</>;

  return (
    <div className="min-h-screen flex flex-col">
      <header className="sticky top-0 z-30 border-b border-line bg-canvas/85 backdrop-blur-md">
        <div className="mx-auto w-full max-w-[1680px] px-6 xl:px-10 h-14 flex items-center gap-6">
          <div className="flex items-baseline gap-2.5 shrink-0">
            <span className="font-display text-lg font-semibold tracking-tight">CRN</span>
            <span className="hidden sm:inline text-2xs text-ink-3">
              Cognitive Resilience Nexus
            </span>
          </div>

          <nav className="flex items-center gap-1 min-w-0">
            {NAV.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                className={({ isActive }) =>
                  `rounded-full px-3 py-1.5 text-sm transition-colors whitespace-nowrap ${
                    isActive ? "bg-accent-soft text-accent-dark font-medium" : "text-ink-2 hover:bg-sunken"
                  }`
                }
              >
                {item.label}
              </NavLink>
            ))}
          </nav>

          <div className="ml-auto shrink-0">
            <ModeSwitch />
          </div>
        </div>

        {isDemo && (
          <div className="border-t border-demo-line bg-demo-soft">
            <div className="mx-auto w-full max-w-[1680px] px-6 xl:px-10 py-2 flex items-start gap-2.5">
              <span
                className="mt-1 h-1.5 w-1.5 rounded-full bg-demo shrink-0 animate-soft-pulse"
                aria-hidden="true"
              />
              <p className="text-xs text-[#4B2E93]">
                <strong className="font-semibold">Demo mode.</strong>{" "}
                {demoSignalsAreLive ? (
                  <>
                    The conversation on this screen is scripted, but the signals are{" "}
                    <strong className="font-semibold">live from real hardware</strong> — the glove
                    and the camera on this machine. Nothing is recorded either way: the demo route
                    has no database access at all.
                  </>
                ) : (
                  <>
                    Every signal on screen is simulated by{" "}
                    <span className="font-mono text-2xs">demo_signal_service.py</span>. No sensor
                    is connected, nothing is recorded, and no demo value can reach a patient
                    record — the demo route has no database access at all. The suppression
                    detector and the CfC model running over these signals are the real ones.
                  </>
                )}
              </p>
            </div>
          </div>
        )}
      </header>

      <main className="flex-1">{children}</main>

      <footer className="border-t border-line mt-16">
        <div className="mx-auto w-full max-w-[1680px] px-6 xl:px-10 py-6 flex flex-wrap items-center gap-x-6 gap-y-2">
          <p className="text-2xs text-ink-3">
            CRN observes, structures and communicates. It does not diagnose, does not treat, and
            is not a medical device.
          </p>
          <p className="text-2xs text-ink-3 ml-auto">AI-assisted classification, not clinical diagnosis.</p>
        </div>
      </footer>
    </div>
  );
}
