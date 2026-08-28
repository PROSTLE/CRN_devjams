import { useEffect, useState } from "react";

/**
 * lib/usePrefersReducedMotion.ts — reads the OS "reduce motion" setting and
 * keeps reading it.
 *
 * Subscribed rather than sampled once: the setting can be toggled while the
 * page is open, and a scroll-driven 3D scene that keeps running after someone
 * has just asked the system to stop moving things is the exact failure this
 * hook exists to prevent.
 */
export function usePrefersReducedMotion(): boolean {
  const [reduced, setReduced] = useState(() => {
    if (typeof window === "undefined" || !window.matchMedia) return false;
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  });

  useEffect(() => {
    if (!window.matchMedia) return;
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    const onChange = (e: MediaQueryListEvent) => setReduced(e.matches);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  return reduced;
}
