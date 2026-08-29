import { NavLink, useLocation } from "react-router-dom";
import { useMode } from "../lib/mode";

/**
 * components/AppShell.tsx — luxury editorial persistent header and navigation.
 *
 * Fixed top navbar with backdrop blur:
 * - Left: Brand badge `CRN` + `Cognitive Resilience Nexus`.
 * - Center: Floating pill navbar (Overview, Check in, Device & signals, Vision, Clinician).
 * - Right: Action pills (Live, Demo).
 */

const NAV = [
  { to: "/", label: "Overview", end: true },
  { to: "/checkin", label: "Check in" },
  { to: "/device", label: "Device & signals" },
  { to: "/vision", label: "Vision" },
  { to: "/clinician", label: "Clinician" },
];

export default function AppShell({ children }: { children: React.ReactNode }) {
  const { mode, setMode, isDemo, demoSignalsAreLive } = useMode();
  const location = useLocation();
  const isOverview = location.pathname === "/";
  const isCleanHeroRoute = location.pathname === "/" || location.pathname.startsWith("/checkin");

  // Section 10: emergency route is forced and unnavigable.
  if (location.pathname.startsWith("/emergency")) return <>{children}</>;

  return (
    <div className={`min-h-screen flex flex-col ${isOverview ? "bg-[#0E1415] text-[#CFD0CD]" : "bg-canvas text-ink"}`}>
      {/* Persistent Header */}
      <header className="fixed top-0 inset-x-0 z-50 bg-gradient-to-b from-black/80 via-black/40 to-transparent backdrop-blur-[6px] transition-all duration-300">
        <div className="mx-auto w-full max-w-[1680px] px-6 sm:px-10 lg:px-16 h-16 flex items-center justify-between gap-4">
          {/* Brand */}
          <NavLink to="/" className="flex items-baseline gap-2 shrink-0 group">
            <span className="font-sans-ui text-base sm:text-lg font-bold tracking-tight text-white">CRN</span>
            <span className="text-xs font-sans-ui text-white/60 tracking-normal font-normal">
              Cognitive Resilience Nexus
            </span>
          </NavLink>

          {/* Center Floating Pill Navbar */}
          <nav className="flex items-center gap-1 p-1 rounded-full bg-black/40 border border-white/10 shadow-lg backdrop-blur-md overflow-x-auto no-scrollbar">
            {NAV.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                className={({ isActive }) =>
                  `rounded-full px-3.5 py-1 text-xs font-sans-ui transition-all whitespace-nowrap ${
                    isActive
                      ? "bg-white/15 text-white font-medium shadow-sm border border-white/10"
                      : "text-white/60 hover:text-white"
                  }`
                }
              >
                {item.label}
              </NavLink>
            ))}
          </nav>

          {/* Action Pills */}
          <div className="shrink-0 flex items-center gap-1.5">
            <div
              className="inline-flex items-center rounded-full border border-white/10 bg-black/35 p-0.5 shadow-sm backdrop-blur-md"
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
                    className={`rounded-full px-3 py-0.5 text-xs font-sans-ui transition-all ${
                      active
                        ? "bg-white/15 text-white font-medium shadow-sm border border-white/10"
                        : "text-white/40 hover:text-white/80"
                    }`}
                  >
                    {m === "live" ? "Live" : "Demo"}
                  </button>
                );
              })}
            </div>
          </div>
        </div>

        {/* Demo Mode Sub-banner (hidden on clean hero routes) */}
        {isDemo && !isCleanHeroRoute && (
          <div className="border-t border-purple-500/20 bg-purple-950/40 backdrop-blur-md">
            <div className="mx-auto w-full max-w-[1680px] px-4 sm:px-6 xl:px-10 py-2 flex items-start gap-2.5">
              <span
                className="mt-1 h-1.5 w-1.5 rounded-full bg-purple-400 shrink-0 animate-soft-pulse shadow-[0_0_8px_rgba(168,85,247,0.8)]"
                aria-hidden="true"
              />
              <p className="text-xs text-purple-200">
                <strong className="font-semibold text-white">Demo mode.</strong>{" "}
                {demoSignalsAreLive ? (
                  <>
                    The conversation on this screen is scripted, but the signals are{" "}
                    <strong className="font-semibold text-purple-100">live from real hardware</strong> — the glove
                    and camera on this machine.
                  </>
                ) : (
                  <>
                    Every signal on screen is simulated by{" "}
                    <span className="font-mono text-[11px] text-purple-300">demo_signal_service.py</span>. No sensor
                    is connected, nothing is recorded. The suppression detector and CfC model running over these signals are real.
                  </>
                )}
              </p>
            </div>
          </div>
        )}
      </header>

      {/* Main Content Area */}
      <main className={`flex-1 ${isOverview ? "" : "pt-16 sm:pt-20"}`}>{children}</main>

      {!isOverview && (
        <footer className="border-t border-line mt-16 bg-white/50">
          <div className="mx-auto w-full max-w-[1680px] px-6 xl:px-10 py-6 flex flex-wrap items-center justify-between gap-x-6 gap-y-2">
            <p className="text-2xs text-ink-3">
              CRN observes, structures and communicates. It does not diagnose, does not treat, and is not a medical device.
            </p>
            <p className="text-2xs text-ink-3">AI-assisted classification, not clinical diagnosis.</p>
          </div>
        </footer>
      )}
    </div>
  );
}
