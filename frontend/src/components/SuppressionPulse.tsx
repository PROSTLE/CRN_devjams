import { useEffect, useState } from "react";

/**
 * components/SuppressionPulse.tsx — Section 7's "subtle, non-alarming
 * 'noted' pulse" when a suppression event fires server-side.
 *
 * Deliberately shows no number, no count, and no colour that reads as
 * alarm. A patient who learns that a particular ring means "the system
 * thinks you're hiding something" will start performing for it, which is
 * the observer effect the whole patient UI is designed around. So it is a
 * single soft ring that expands once and fades — the same gesture whether
 * one event fired or ten.
 */
export default function SuppressionPulse({ fired }: { fired: boolean }) {
  const [key, setKey] = useState(0);
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    if (!fired) return;
    setKey((k) => k + 1); // restart the animation even if one is running
    setVisible(true);
    const t = setTimeout(() => setVisible(false), 2200);
    return () => clearTimeout(t);
  }, [fired]);

  if (!visible) return null;

  return (
    <div
      className="absolute inset-0 flex items-center justify-center pointer-events-none"
      aria-live="polite"
    >
      <div
        key={key}
        className="h-56 w-56 rounded-full border border-accent/35 animate-ring-out"
      />
      <span className="sr-only">noted</span>
    </div>
  );
}
