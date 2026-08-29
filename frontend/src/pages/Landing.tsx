import { useEffect, useRef, useState } from "react";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import Lenis from "lenis";

import { usePrefersReducedMotion } from "../lib/usePrefersReducedMotion";

gsap.registerPlugin(ScrollTrigger);

/**
 * pages/Landing.tsx — Ultra-Smooth Editorial Video Scroll Experience
 *
 * Sequence Order:
 * 1. gelo.mp4 (#hero-track)
 * 2. 1-MERGE-Videobolt.net.mp4 (#after-hero-track)
 * 3. Blue_ink_writing_on_paper.mp4 (#ink-track)
 */

export default function Landing() {
  const reducedMotion = usePrefersReducedMotion();

  const mainRef = useRef<HTMLDivElement>(null);

  // Video Element Refs
  const heroVideoRef = useRef<HTMLVideoElement>(null);
  const afterVideoRef = useRef<HTMLVideoElement>(null);
  const inkVideoRef = useRef<HTMLVideoElement>(null);

  // Track & Container Refs
  const heroTrackRef = useRef<HTMLDivElement>(null);
  const heroContainerRef = useRef<HTMLDivElement>(null);
  const heroFlashRef = useRef<HTMLDivElement>(null);

  const afterTrackRef = useRef<HTMLDivElement>(null);
  const afterContainerRef = useRef<HTMLDivElement>(null);
  const afterFlashRef = useRef<HTMLDivElement>(null);

  const inkTrackRef = useRef<HTMLDivElement>(null);
  const inkContainerRef = useRef<HTMLDivElement>(null);

  // Text Stage Refs (Hero)
  const heroStage1Ref = useRef<HTMLDivElement>(null);
  const heroStage2Ref = useRef<HTMLDivElement>(null);
  const heroStage3Ref = useRef<HTMLDivElement>(null);
  const heroStage4Ref = useRef<HTMLDivElement>(null);

  // Text Stage Refs (After-Hero)
  const afterStage1Ref = useRef<HTMLDivElement>(null);
  const afterStage2Ref = useRef<HTMLDivElement>(null);
  const afterStage3Ref = useRef<HTMLDivElement>(null);

  // Target and Current scrub positions (seconds)
  const heroTarget = useRef(0);
  const heroCurrent = useRef(0);
  const afterTarget = useRef(0);
  const afterCurrent = useRef(0);
  const inkTarget = useRef(0);
  const inkCurrent = useRef(0);

  // Seeking locks to prevent hardware decoder queue congestion
  const heroSeeking = useRef(false);
  const afterSeeking = useRef(false);
  const inkSeeking = useRef(false);

  // Video Durations
  const [durations, setDurations] = useState({ hero: 0, after: 0, ink: 0 });

  const [videoSrcs, setVideoSrcs] = useState<{
    hero: string;
    after: string;
    ink: string;
  }>({
    hero: "/gelo.mp4",
    after: "/1-MERGE-Videobolt.net.mp4",
    ink: "/Blue_ink_writing_on_paper.mp4",
  });

  // 1. In-Memory Video Preloading as Blobs for instant seeks
  useEffect(() => {
    let isCancelled = false;

    const loadBlob = async (url: string) => {
      try {
        const res = await fetch(encodeURI(url));
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const blob = await res.blob();
        return URL.createObjectURL(blob);
      } catch (e) {
        console.warn("Direct video URL fallback for:", url, e);
        return url;
      }
    };

    Promise.all([
      loadBlob("/gelo.mp4"),
      loadBlob("/1-MERGE-Videobolt.net.mp4"),
      loadBlob("/Blue_ink_writing_on_paper.mp4"),
    ]).then(([heroUrl, afterUrl, inkUrl]) => {
      if (!isCancelled) {
        setVideoSrcs({
          hero: heroUrl,
          after: afterUrl,
          ink: inkUrl,
        });
      }
    });

    return () => {
      isCancelled = true;
    };
  }, []);

  // Prime initial frame & refresh ScrollTrigger on metadata load
  const handleLoadedMetadata = (key: "hero" | "after" | "ink", el: HTMLVideoElement) => {
    if (el && !isNaN(el.duration) && el.duration > 0) {
      setDurations((prev) => ({ ...prev, [key]: el.duration }));
      try {
        el.pause();
        el.currentTime = 0.001;
      } catch {}
      ScrollTrigger.refresh();
    }
  };

  // 2. Lenis Smooth Scroll + Hardware-Synced Video Scrubbing Loop
  useEffect(() => {
    if (reducedMotion) return;

    // High-performance Lenis smooth scroll
    const lenis = new Lenis({
      lerp: 0.09,
      wheelMultiplier: 0.9,
      smoothWheel: true,
    });

    lenis.on("scroll", ScrollTrigger.update);

    const tickerCallback = (time: number) => {
      lenis.raf(time * 1000);
    };
    gsap.ticker.add(tickerCallback);
    gsap.ticker.lagSmoothing(0);

    // Continuous Sub-Frame RAF loop with decoder backpressure management
    let rafId: number;
    const applyScrub = () => {
      // 1. Hero Video (gelo.mp4)
      const hVid = heroVideoRef.current;
      if (hVid && !isNaN(hVid.duration) && hVid.duration > 0) {
        const target = Math.max(0, Math.min(hVid.duration - 0.02, heroTarget.current));
        const diff = target - heroCurrent.current;
        if (Math.abs(diff) > 0.002) {
          heroCurrent.current += diff * 0.28;
          if (!heroSeeking.current && !hVid.seeking) {
            heroSeeking.current = true;
            hVid.currentTime = heroCurrent.current;
          }
        }
      }

      // 2. After-Hero Video (1-MERGE)
      const aVid = afterVideoRef.current;
      if (aVid && !isNaN(aVid.duration) && aVid.duration > 0) {
        const target = Math.max(0, Math.min(aVid.duration - 0.02, afterTarget.current));
        const diff = target - afterCurrent.current;
        if (Math.abs(diff) > 0.002) {
          afterCurrent.current += diff * 0.28;
          if (!afterSeeking.current && !aVid.seeking) {
            afterSeeking.current = true;
            aVid.currentTime = afterCurrent.current;
          }
        }
      }

      // 3. Ink Video (Blue ink writing on paper)
      const iVid = inkVideoRef.current;
      if (iVid && !isNaN(iVid.duration) && iVid.duration > 0) {
        const target = Math.max(0, Math.min(iVid.duration - 0.02, inkTarget.current));
        const diff = target - inkCurrent.current;
        if (Math.abs(diff) > 0.002) {
          inkCurrent.current += diff * 0.28;
          if (!inkSeeking.current && !iVid.seeking) {
            inkSeeking.current = true;
            iVid.currentTime = inkCurrent.current;
          }
        }
      }

      rafId = requestAnimationFrame(applyScrub);
    };

    rafId = requestAnimationFrame(applyScrub);

    // GSAP ScrollTrigger Context
    const ctx = gsap.context(() => {
      // ---------------- 1. HERO TRACK (gelo.mp4) ----------------
      if (heroTrackRef.current && heroContainerRef.current) {
        const heroTl = gsap.timeline({
          scrollTrigger: {
            trigger: heroTrackRef.current,
            start: "top top",
            end: "bottom bottom",
            scrub: true,
            pin: heroContainerRef.current,
            pinSpacing: true,
            anticipatePin: 1,
            onUpdate: (self) => {
              const p = self.progress;
              const dur = heroVideoRef.current?.duration || durations.hero || 5.0;
              const videoProgress = Math.min(1, Math.max(0, p / 0.8));
              heroTarget.current = videoProgress * (dur * 0.98);
            },
          },
        });

        // Stage 1 (0.00 -> 0.22)
        heroTl.fromTo(
          heroStage1Ref.current,
          { opacity: 1, y: 0 },
          { opacity: 0, y: -20, duration: 0.12, ease: "power1.in" },
          0.08
        );

        // Stage 2 (0.22 -> 0.46)
        heroTl.fromTo(
          heroStage2Ref.current,
          { opacity: 0, y: 25 },
          { opacity: 1, y: 0, duration: 0.12, ease: "power2.out" },
          0.18
        );
        heroTl.to(
          heroStage2Ref.current,
          { opacity: 0, y: -20, duration: 0.12, ease: "power1.in" },
          0.38
        );

        // Stage 3 (0.46 -> 0.70)
        heroTl.fromTo(
          heroStage3Ref.current,
          { opacity: 0, y: 25 },
          { opacity: 1, y: 0, duration: 0.12, ease: "power2.out" },
          0.44
        );
        heroTl.to(
          heroStage3Ref.current,
          { opacity: 0, y: -20, duration: 0.12, ease: "power1.in" },
          0.62
        );

        // Stage 4 (0.70 -> 0.84)
        heroTl.fromTo(
          heroStage4Ref.current,
          { opacity: 0, y: 25 },
          { opacity: 1, y: 0, duration: 0.1, ease: "power2.out" },
          0.66
        );
        heroTl.to(
          heroStage4Ref.current,
          { opacity: 0, y: -15, duration: 0.08, ease: "power1.in" },
          0.80
        );

        // Zoom into laptop screen at 80%
        if (heroVideoRef.current) {
          heroTl.fromTo(
            heroVideoRef.current,
            { scale: 1.08, transformOrigin: "50% 48%" },
            { scale: 4.2, duration: 0.2, ease: "power2.inOut" },
            0.80
          );
        }

        // White Flash Transition (88% -> 100%)
        if (heroFlashRef.current) {
          heroTl.fromTo(
            heroFlashRef.current,
            { opacity: 0 },
            { opacity: 1, duration: 0.12, ease: "power3.in" },
            0.88
          );
        }
      }

      // ---------------- 2. AFTER-HERO TRACK (1-MERGE) ----------------
      if (afterTrackRef.current && afterContainerRef.current) {
        const afterTl = gsap.timeline({
          scrollTrigger: {
            trigger: afterTrackRef.current,
            start: "top top",
            end: "bottom bottom",
            scrub: true,
            pin: afterContainerRef.current,
            pinSpacing: true,
            anticipatePin: 1,
            onUpdate: (self) => {
              const p = self.progress;
              const dur = afterVideoRef.current?.duration || durations.after || 6.0;
              afterTarget.current = p * (dur * 0.98);
            },
          },
        });

        // Flash reveal overlay
        if (afterFlashRef.current) {
          afterTl.fromTo(
            afterFlashRef.current,
            { opacity: 1 },
            { opacity: 0, duration: 0.12, ease: "power2.out" },
            0.0
          );
        }

        // Stage 1 (0.06 -> 0.36)
        afterTl.fromTo(
          afterStage1Ref.current,
          { opacity: 0, y: 25 },
          { opacity: 1, y: 0, duration: 0.12, ease: "power2.out" },
          0.06
        );
        afterTl.to(
          afterStage1Ref.current,
          { opacity: 0, y: -20, duration: 0.12, ease: "power1.in" },
          0.32
        );

        // Stage 2 (0.36 -> 0.66)
        afterTl.fromTo(
          afterStage2Ref.current,
          { opacity: 0, y: 25 },
          { opacity: 1, y: 0, duration: 0.12, ease: "power2.out" },
          0.36
        );
        afterTl.to(
          afterStage2Ref.current,
          { opacity: 0, y: -20, duration: 0.12, ease: "power1.in" },
          0.62
        );

        // Stage 3 (0.66 -> 0.96)
        afterTl.fromTo(
          afterStage3Ref.current,
          { opacity: 0, y: 25 },
          { opacity: 1, y: 0, duration: 0.12, ease: "power2.out" },
          0.66
        );
        afterTl.to(
          afterStage3Ref.current,
          { opacity: 0, y: -20, duration: 0.1, ease: "power1.in" },
          0.92
        );
      }

      // ---------------- 3. CLINICAL SYNTHESIS TRACK (Blue ink writing) ----------------
      if (inkTrackRef.current && inkContainerRef.current) {
        gsap.timeline({
          scrollTrigger: {
            trigger: inkTrackRef.current,
            start: "top top",
            end: "bottom bottom",
            scrub: true,
            pin: inkContainerRef.current,
            pinSpacing: true,
            anticipatePin: 1,
            onUpdate: (self) => {
              const p = self.progress;
              const dur = inkVideoRef.current?.duration || durations.ink || 5.0;
              inkTarget.current = p * (dur * 0.98);
            },
          },
        });
      }
    }, mainRef);

    return () => {
      cancelAnimationFrame(rafId);
      ctx.revert();
      gsap.ticker.remove(tickerCallback);
      lenis.destroy();
    };
  }, [reducedMotion, durations]);

  return (
    <div ref={mainRef} className="relative bg-[#0E1415] text-[#CFD0CD] selection:bg-[#2B3738] selection:text-white">
      {/* ---------------- 1. HERO TRACK (gelo.mp4) ---------------- */}
      <section
        id="hero-track"
        ref={heroTrackRef}
        className="relative w-full"
        style={{ height: reducedMotion ? "auto" : "450vh" }}
      >
        <div
          ref={heroContainerRef}
          className={`${
            reducedMotion ? "relative min-h-screen py-24" : "h-screen w-full"
          } overflow-hidden bg-[#0E1415] relative flex items-start`}
        >
          {/* Background Video */}
          <div className="absolute inset-0 z-0 overflow-hidden pointer-events-none">
            <video
              ref={heroVideoRef}
              src={videoSrcs.hero}
              playsInline
              muted
              preload="auto"
              onLoadedMetadata={(e) => handleLoadedMetadata("hero", e.currentTarget)}
              onSeeked={() => {
                heroSeeking.current = false;
              }}
              className="scrub-video scale-[1.08] transition-transform will-change-transform"
            />
            <div className="absolute inset-0 subtle-side-vignette pointer-events-none" />
            <div className="absolute inset-0 subtle-left-atmosphere pointer-events-none" />
          </div>

          {/* Staggered Narrative Overlays */}
          <div className="relative z-10 w-full max-w-[1680px] mx-auto px-8 sm:px-14 lg:px-20 pt-32 sm:pt-36 lg:pt-40 pointer-events-none">
            <div className="relative max-w-2xl min-h-[360px]">
              {/* Stage 1 */}
              <div ref={heroStage1Ref} className="absolute top-0 left-0 w-full pointer-events-auto">
                <span className="font-sans-ui text-[11px] font-medium uppercase tracking-[0.22em] text-[#8E9F97] mb-3 block">
                  COGNITIVE RESILIENCE NEXUS
                </span>
                <h1 className="text-4xl sm:text-5xl lg:text-[62px] font-editorial font-normal leading-[1.06] tracking-[-0.015em] text-[#E8EAE6] editorial-shadow">
                  The week your clinician<br />
                  never sees.
                </h1>
                <p className="mt-5 text-sm sm:text-[15px] font-sans-ui text-[#9CA9A3] leading-[1.65] max-w-[490px] font-normal editorial-shadow">
                  A daily 10–15 minute check-in that gives clinicians structured, evidence-grounded
                  signal about the 99.4% of the week they never see.
                </p>
              </div>

              {/* Stage 2 (The Care Gap / 0.6%) */}
              <div
                ref={heroStage2Ref}
                className={`absolute top-0 left-0 w-full ${reducedMotion ? "" : "opacity-0"} pointer-events-auto`}
              >
                <span className="font-sans-ui text-[11px] font-medium uppercase tracking-[0.22em] text-[#8E9F97] mb-2.5 block">
                  THE CARE GAP
                </span>
                <div className="font-editorial text-6xl sm:text-7xl lg:text-[84px] font-normal leading-none text-[#E7E8E4] tracking-tight mb-2.5">
                  0.6%
                </div>
                <div className="w-24 h-[1px] bg-[#55443A]/80 mb-4" />
                <h2 className="text-2xl sm:text-3xl lg:text-[36px] font-editorial font-normal leading-[1.14] tracking-[-0.01em] text-[#E7E8E4] editorial-shadow">
                  Standard clinical care covers less than<br />
                  0.6% of a patient’s waking hours.
                </h2>
                <p className="mt-4 text-xs sm:text-[14px] font-sans-ui text-[#9CA9A3] leading-[1.65] max-w-[480px] font-normal editorial-shadow">
                  India has roughly 0.3 psychiatrists per 100,000 people (WHO, 2021), and standard clinical care —
                  a 45–60 minute session once a week — leaves the remaining 99.4% unobserved.
                </p>
              </div>

              {/* Stage 3 (Device & Signals) */}
              <div
                ref={heroStage3Ref}
                className={`absolute top-0 left-0 w-full ${reducedMotion ? "" : "opacity-0"} pointer-events-auto`}
              >
                <span className="font-sans-ui text-[11px] font-medium uppercase tracking-[0.22em] text-[#8E9F97] mb-3.5 block">
                  DEVICE & SIGNALS
                </span>
                <h2 className="text-3xl sm:text-5xl lg:text-[54px] font-editorial font-normal leading-[1.08] tracking-[-0.015em] text-[#E7E8E4] editorial-shadow">
                  Structured longitudinal<br />
                  telemetry.
                </h2>
                <p className="mt-5 text-xs sm:text-[14px] font-sans-ui text-[#9CA9A3] leading-[1.65] max-w-[490px] font-normal editorial-shadow">
                  Continuous passive & active signal capture translates everyday behavioral patterns into structured
                  clinical insight before the next appointment.
                </p>
              </div>

              {/* Stage 4 (Responsible AI in Healthcare) */}
              <div
                ref={heroStage4Ref}
                className={`absolute top-0 left-0 w-full ${reducedMotion ? "" : "opacity-0"} pointer-events-auto`}
              >
                <span className="font-sans-ui text-[11px] font-medium uppercase tracking-[0.22em] text-[#8E9F97] mb-3.5 block">
                  RESPONSIBLE AI IN HEALTHCARE
                </span>
                <h2 className="text-3xl sm:text-5xl lg:text-[54px] font-editorial font-normal leading-[1.08] tracking-[-0.015em] text-[#E7E8E4] editorial-shadow">
                  Empowering clinicians.<br />
                  Grounding outcomes.
                </h2>
                <p className="mt-5 text-xs sm:text-[14px] font-sans-ui text-[#9CA9A3] leading-[1.65] max-w-[480px] font-normal editorial-shadow">
                  CRN observes, structures and communicates. It does not diagnose, does not treat, and is not a medical device.
                </p>
              </div>
            </div>
          </div>

          {/* Hero Transition Flash Overlay */}
          <div
            id="hero-flash"
            ref={heroFlashRef}
            className="absolute inset-0 z-30 pointer-events-none opacity-0 bg-[radial-gradient(ellipse_at_center,_var(--tw-gradient-stops))] from-white via-[#CFD0CD] to-white"
          />
        </div>
      </section>

      {/* ---------------- 2. AFTER-HERO TRACK (1-MERGE) ---------------- */}
      <section
        id="after-hero-track"
        ref={afterTrackRef}
        className="relative w-full"
        style={{ height: reducedMotion ? "auto" : "450vh" }}
      >
        <div
          ref={afterContainerRef}
          className={`${
            reducedMotion ? "relative min-h-screen py-24" : "h-screen w-full"
          } overflow-hidden bg-[#0E1415] relative flex items-start`}
        >
          {/* Background Video */}
          <div className="absolute inset-0 z-0 overflow-hidden pointer-events-none">
            <video
              ref={afterVideoRef}
              src={videoSrcs.after}
              playsInline
              muted
              preload="auto"
              onLoadedMetadata={(e) => handleLoadedMetadata("after", e.currentTarget)}
              onSeeked={() => {
                afterSeeking.current = false;
              }}
              className="scrub-video scale-[1.15] transition-transform will-change-transform"
            />
            <div className="absolute inset-0 subtle-side-vignette pointer-events-none" />
            <div className="absolute inset-0 subtle-left-atmosphere pointer-events-none" />
          </div>

          {/* After-Hero Flash Reveal Overlay */}
          <div
            id="after-flash"
            ref={afterFlashRef}
            className="absolute inset-0 z-30 pointer-events-none bg-white opacity-0 transition-opacity"
          />

          {/* Staggered Narrative Overlays */}
          <div className="relative z-10 w-full max-w-[1680px] mx-auto px-8 sm:px-14 lg:px-20 pt-32 sm:pt-36 lg:pt-40 pointer-events-none">
            <div className="relative max-w-2xl min-h-[360px]">
              {/* Narrative Stage 1 */}
              <div ref={afterStage1Ref} className="absolute top-0 left-0 w-full pointer-events-auto">
                <span className="font-sans-ui text-[11px] font-medium uppercase tracking-[0.22em] text-[#8E9F97] mb-3.5 block">
                  THE UNHEARD SIGNAL
                </span>
                <h2 className="text-3xl sm:text-5xl lg:text-[54px] font-editorial font-normal leading-[1.08] tracking-[-0.015em] text-[#E7E8E4] editorial-shadow">
                  Measuring What People<br />
                  Hold Back.
                </h2>
                <p className="mt-5 text-xs sm:text-[14px] font-sans-ui text-[#9CA9A3] leading-[1.65] max-w-[480px] font-normal editorial-shadow">
                  Quantifying physiological suppression when calm external posture masks internal autonomic strain.
                </p>
              </div>

              {/* Narrative Stage 2 */}
              <div
                ref={afterStage2Ref}
                className={`absolute top-0 left-0 w-full ${reducedMotion ? "" : "opacity-0"} pointer-events-auto`}
              >
                <span className="font-sans-ui text-[11px] font-medium uppercase tracking-[0.22em] text-[#8E9F97] mb-3.5 block">
                  LIQUID NEURAL CONTINUITY
                </span>
                <h2 className="text-3xl sm:text-5xl lg:text-[54px] font-editorial font-normal leading-[1.08] tracking-[-0.015em] text-[#E7E8E4] editorial-shadow">
                  Continuous Mind<br />
                  Modeling.
                </h2>
                <p className="mt-5 text-xs sm:text-[14px] font-sans-ui text-[#9CA9A3] leading-[1.65] max-w-[480px] font-normal editorial-shadow">
                  Closed-form Continuous-time (CfC) neural models adapt to patient-specific trajectories across irregular
                  intervals without discrete sampling artifacts.
                </p>
              </div>

              {/* Narrative Stage 3 */}
              <div
                ref={afterStage3Ref}
                className={`absolute top-0 left-0 w-full ${reducedMotion ? "" : "opacity-0"} pointer-events-auto`}
              >
                <span className="font-sans-ui text-[11px] font-medium uppercase tracking-[0.22em] text-[#8E9F97] mb-3.5 block">
                  CLINICAL DECISION SUPPORT
                </span>
                <h2 className="text-3xl sm:text-5xl lg:text-[54px] font-editorial font-normal leading-[1.08] tracking-[-0.015em] text-[#E7E8E4] editorial-shadow">
                  The 99.4% Therapy<br />
                  Cannot Reach.
                </h2>
                <p className="mt-5 text-xs sm:text-[14px] font-sans-ui text-[#9CA9A3] leading-[1.65] max-w-[480px] font-normal editorial-shadow">
                  Structured longitudinal synthesis and early decompensation detection delivered directly to the
                  clinician dashboard for timely, targeted intervention.
                </p>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* ---------------- 3. CLINICAL SYNTHESIS TRACK (Blue ink writing on paper) ---------------- */}
      <section
        id="ink-track"
        ref={inkTrackRef}
        className="relative w-full"
        style={{ height: reducedMotion ? "auto" : "450vh" }}
      >
        <div
          ref={inkContainerRef}
          className={`${
            reducedMotion ? "relative min-h-screen py-24" : "h-screen w-full"
          } overflow-hidden bg-[#0E1415] relative flex items-center justify-center`}
        >
          {/* Background Video (Blue ink writing on paper) */}
          <div className="absolute inset-0 z-0 overflow-hidden pointer-events-none">
            <video
              ref={inkVideoRef}
              src={videoSrcs.ink}
              playsInline
              muted
              preload="auto"
              onLoadedMetadata={(e) => handleLoadedMetadata("ink", e.currentTarget)}
              onSeeked={() => {
                inkSeeking.current = false;
              }}
              className="scrub-video scale-[1.12] transition-transform will-change-transform"
            />
            <div className="absolute inset-0 subtle-side-vignette pointer-events-none" />
            <div className="absolute inset-0 bg-gradient-to-b from-[#0E1415]/40 via-transparent to-[#0E1415]/70 pointer-events-none" />
          </div>
        </div>
      </section>
    </div>
  );
}
