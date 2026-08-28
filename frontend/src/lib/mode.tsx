import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";

/**
 * lib/mode.tsx — the Live / Demo switch.
 *
 * WHY THIS IS A GLOBAL, NOT A PAGE-LOCAL TOGGLE
 * ---------------------------------------------
 * Section 0.3 forbids blending synthetic and real data. The most likely
 * way a UI breaks that rule is not a bad database write — it is a viewer
 * who cannot tell which mode they are looking at. So the mode is app-wide
 * state, it is visible in the shell on every screen, and demo mode paints
 * a persistent banner that no page can suppress.
 *
 * The two modes are genuinely different data paths, not a display flag:
 *
 *   live  Web Serial talks to the real CRN Glove and MediaPipe reads the
 *         real webcam. If the glove is absent, `glove_connected` is FALSE
 *         and every glove-derived value is NULL — it does NOT silently
 *         fall back to demo signal. That fallback would be exactly the
 *         fabrication Section 0.1 prohibits.
 *
 *   demo  `WS /demo/stream` serves simulated telemetry from
 *         services/demo_signal_service.py. Nothing is persisted; the
 *         backend route has no database access at all.
 *
 * A demo session can never become a real session, and a real session can
 * never be topped up with demo signal. Switching modes always starts over.
 */

export type Mode = "live" | "demo";

const STORAGE_KEY = "crn.mode";

interface ModeContextValue {
  mode: Mode;
  setMode: (m: Mode) => void;
  isDemo: boolean;
  /** Scenario key for demo mode; ignored in live mode. */
  scenario: string;
  setScenario: (s: string) => void;
  /**
   * True when a demo-mode screen is showing signals from REAL hardware
   * rather than the simulator — the presenter walkthrough with a glove
   * attached.
   *
   * The shell's demo banner has to know. It otherwise states flatly that
   * "every signal on screen is simulated", which is false on that screen and
   * directly contradicts the page's own label. A banner that is wrong about
   * provenance is worse than no banner: it is the one thing a viewer is
   * meant to be able to trust without reading further.
   */
  demoSignalsAreLive: boolean;
  setDemoSignalsAreLive: (v: boolean) => void;
}

const ModeContext = createContext<ModeContextValue | null>(null);

function readStoredMode(): Mode {
  // localStorage throws outright in some embedded/preview contexts, so
  // every read is guarded and falls back to the safer of the two modes.
  try {
    const stored = window.localStorage.getItem(STORAGE_KEY);
    return stored === "demo" ? "demo" : "live";
  } catch {
    return "live";
  }
}

export function ModeProvider({ children }: { children: React.ReactNode }) {
  const [mode, setModeState] = useState<Mode>(readStoredMode);
  const [scenario, setScenario] = useState<string>("suppression_pattern");
  const [demoSignalsAreLive, setDemoSignalsAreLive] = useState(false);

  useEffect(() => {
    try {
      window.localStorage.setItem(STORAGE_KEY, mode);
    } catch {
      /* a mode that cannot be remembered is not an error worth surfacing */
    }
  }, [mode]);

  const setMode = useCallback((m: Mode) => setModeState(m), []);

  const value = useMemo(
    () => ({
      mode,
      setMode,
      isDemo: mode === "demo",
      scenario,
      setScenario,
      demoSignalsAreLive,
      setDemoSignalsAreLive,
    }),
    [mode, setMode, scenario, demoSignalsAreLive]
  );

  return <ModeContext.Provider value={value}>{children}</ModeContext.Provider>;
}

export function useMode(): ModeContextValue {
  const ctx = useContext(ModeContext);
  if (!ctx) throw new Error("useMode must be used inside <ModeProvider>");
  return ctx;
}
