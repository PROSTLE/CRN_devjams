import React, { createContext, useContext, useState, useCallback, useEffect } from "react";
import { useNavigate, useLocation } from "react-router-dom";

/**
 * lib/crisisLock.tsx — Section 7: "This route is forced by React, not
 * merely suggested — the user cannot navigate away from it during the
 * countdown."
 *
 * Implementation note: React Router v6's declarative <Routes> does not
 * expose a built-in "block all navigation" primitive outside of a data
 * router (createBrowserRouter + useBlocker). To keep the app on the
 * simpler declarative router (matching this scaffold's other pages)
 * while still honoring the "forced, not suggested" requirement, this
 * context (a) redirects back to /emergency on any location change while
 * locked, and (b) intercepts the browser back/forward and tab-close
 * paths via popstate/beforeunload. This is a reasonable-effort
 * enforcement, not a guarantee against every conceivable escape route
 * (e.g. a user could still force-quit the browser process) — flagging
 * that limitation explicitly rather than claiming an unconditional lock.
 */

interface CrisisLockContextValue {
  locked: boolean;
  lock: () => void;
  unlock: () => void;
}

const CrisisLockContext = createContext<CrisisLockContextValue | null>(null);

export function CrisisLockProvider({ children }: { children: React.ReactNode }) {
  const [locked, setLocked] = useState(false);
  const navigate = useNavigate();
  const location = useLocation();

  const lock = useCallback(() => setLocked(true), []);
  const unlock = useCallback(() => setLocked(false), []);

  useEffect(() => {
    if (locked && location.pathname !== "/emergency") {
      navigate("/emergency", { replace: true });
    }
  }, [locked, location.pathname, navigate]);

  useEffect(() => {
    if (!locked) return;
    const handleBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    const handlePopState = () => {
      navigate("/emergency", { replace: true });
    };
    window.addEventListener("beforeunload", handleBeforeUnload);
    window.addEventListener("popstate", handlePopState);
    return () => {
      window.removeEventListener("beforeunload", handleBeforeUnload);
      window.removeEventListener("popstate", handlePopState);
    };
  }, [locked, navigate]);

  return (
    <CrisisLockContext.Provider value={{ locked, lock, unlock }}>
      {children}
    </CrisisLockContext.Provider>
  );
}

export function useCrisisLock() {
  const ctx = useContext(CrisisLockContext);
  if (!ctx) throw new Error("useCrisisLock must be used within CrisisLockProvider");
  return ctx;
}
