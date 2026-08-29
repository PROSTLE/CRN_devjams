import { lazy, Suspense } from "react";
import { Navigate, Route, Routes } from "react-router-dom";

import AppShell from "./components/AppShell";
import RequireAuth from "./components/RequireAuth";
import { CrisisLockProvider } from "./lib/crisisLock";
import { ModeProvider } from "./lib/mode";
import ClinicianDashboard from "./pages/ClinicianDashboard";
import DeviceView from "./pages/DeviceView";
import EmergencyMode from "./pages/EmergencyMode";
import Journal from "./pages/Journal";
import LiveSession from "./pages/LiveSession";
import Login from "./pages/Login";
import StartScreen from "./pages/StartScreen";

// Both of these pull heavy runtime dependencies — three.js for the landing
// scene, the MediaPipe Tasks Vision WASM runtime for the camera panel — and
// neither is on the path a returning patient takes to start a check-in.
const Landing = lazy(() => import("./pages/Landing"));
const VisionMode = lazy(() => import("./pages/VisionMode"));

/**
 * App.tsx — routes.
 *
 * ROUTING NOTE
 * ------------
 * `/` is the landing page and the check-in entry point moved to `/checkin`.
 *
 * # TODO(clarify): this is the "same app, new route" default from the spec,
 * taken because it is the lower-effort and more literal reading. The
 * alternative — keeping the landing page entirely separate, on its own
 * marketing subdomain — is still open. If the landing page should not sit in
 * front of the app, this is a two-line change.
 *
 * A returning patient must not have to scroll a marketing page to reach a
 * session, so `/checkin` is linked directly from the header on every screen.
 *
 * ModeProvider wraps everything so the Live/Demo switch is app-wide state and
 * a demo banner cannot be escaped by navigating. AppShell renders the header
 * and that banner on every route except `/emergency`, which Section 10
 * requires to be forced and unnavigable during its countdown.
 */
export default function App() {
  return (
    <ModeProvider>
      <CrisisLockProvider>
        <AppShell>
          <Suspense
            fallback={
              <div className="min-h-[60vh] flex items-center justify-center">
                <p className="text-sm text-ink-3">Loading…</p>
              </div>
            }
          >
            <Routes>
              <Route path="/" element={<Landing />} />
              <Route path="/login" element={<Login />} />

              {/*
                Everything below calls an authenticated backend route.
                Login.tsx existed and was never routed, so `/login` was a
                404 that fell through to the landing page — including the
                redirect a signed-out check-in attempt makes.

                `/device` and `/vision` are unguarded: both are local
                browser instrumentation (Web Serial, MediaPipe) that talk
                to no authenticated endpoint, and demo mode is meant to be
                reachable without an account.
              */}
              <Route
                path="/checkin"
                element={
                  <RequireAuth>
                    <StartScreen />
                  </RequireAuth>
                }
              />
              <Route path="/device" element={<DeviceView />} />
              <Route path="/vision" element={<VisionMode />} />
              <Route
                path="/session/:sessionId"
                element={
                  <RequireAuth>
                    <LiveSession />
                  </RequireAuth>
                }
              />
              <Route
                path="/journal/:sessionId"
                element={
                  <RequireAuth>
                    <Journal />
                  </RequireAuth>
                }
              />
              <Route path="/emergency" element={<EmergencyMode />} />
              <Route
                path="/clinician"
                element={
                  <RequireAuth>
                    <ClinicianDashboard />
                  </RequireAuth>
                }
              />
              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
          </Suspense>
        </AppShell>
      </CrisisLockProvider>
    </ModeProvider>
  );
}
