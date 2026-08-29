import { useEffect, useState } from "react";
import { Navigate, useLocation } from "react-router-dom";

import { useMode } from "../lib/mode";
import { supabase } from "../lib/supabase";

/**
 * components/RequireAuth.tsx — gate for routes that call authenticated
 * backend endpoints.
 *
 * Without this, a signed-out visitor reached the check-in screen, pressed
 * "Begin check-in", and got `HTTP 401` from the backend — a failure
 * reported in the vocabulary of the transport rather than "you need to be
 * signed in". The check belongs in front of the screen, not after the
 * request.
 *
 * Three states, not two: session / no session / not yet known. Rendering
 * the redirect during the third would bounce an already-signed-in user to
 * the login screen on every refresh, because reading the stored session is
 * asynchronous.
 *
 * `onAuthStateChange` keeps this live, so a sign-out in another tab or an
 * unrenewable token takes the user out of a protected screen rather than
 * leaving them on one where every request fails.
 *
 * DEMO MODE IS NOT GATED
 * ----------------------
 * Demo mode reaches only `routers/demo.py`, which requires no token and
 * touches no database. Requiring an account to view simulated signals
 * would put a login in front of the one part of the system that exists to
 * be shown without one.
 */
export default function RequireAuth({ children }: { children: React.ReactNode }) {
  const location = useLocation();
  const { isDemo } = useMode();
  const [signedIn, setSignedIn] = useState<boolean | null>(null);

  useEffect(() => {
    let active = true;

    supabase.auth
      .getSession()
      .then(({ data }) => {
        if (active) setSignedIn(!!data?.session);
      })
      .catch(() => {
        if (active) setSignedIn(false);
      });

    try {
      const { data: subscription } = supabase.auth.onAuthStateChange((_event, session) => {
        if (active) setSignedIn(!!session);
      });

      return () => {
        active = false;
        subscription?.subscription?.unsubscribe();
      };
    } catch {
      return () => {
        active = false;
      };
    }
  }, []);

  if (isDemo) return <>{children}</>;

  if (signedIn === null) {
    return (
      <div className="min-h-[60vh] flex items-center justify-center">
        <p className="text-sm text-ink-3">Checking your session…</p>
      </div>
    );
  }

  if (!signedIn) {
    // Carry the intended destination so logging in resumes it, rather than
    // dropping the person on a generic screen having forgotten what they
    // came to do.
    const next = encodeURIComponent(location.pathname + location.search);
    return <Navigate to={`/login?next=${next}`} replace />;
  }

  return <>{children}</>;
}
