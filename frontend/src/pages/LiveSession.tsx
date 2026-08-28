import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { CRNSocket, ServerMessage } from "../lib/websocket";
import { useGlove } from "../hooks/useGlove";
import { usePose } from "../hooks/usePose";
import { useFaceChannel } from "../hooks/useFaceChannel";
import { useAudio } from "../hooks/useAudio";
import AmbientGlow from "../components/AmbientGlow";
import SuppressionPulse from "../components/SuppressionPulse";
import { useCrisisLock } from "../lib/crisisLock";
import { useMode } from "../lib/mode";

/**
 * pages/LiveSession.tsx — Section 7, screen 2. TTS-voiced greeting and
 * Socratic questions, ambient glow, and NO visible scores of any kind.
 * On CRISIS_OVERRIDE, locks navigation and forces /emergency (Section 10).
 */
export default function LiveSession() {
  const { sessionId } = useParams();
  const [params] = useSearchParams();
  const gloveConnected = params.get("glove") === "true";
  const navigate = useNavigate();
  const { lock } = useCrisisLock();
  const { isDemo } = useMode();

  // A live check-in is never simulated. Demo mode covers the sensor
  // pipeline; it does not stage a conversation, and it must not be able
  // to produce something that looks like a session record. If the mode is
  // flipped to demo while a session screen is open, the session ends.
  useEffect(() => {
    if (isDemo) navigate("/", { replace: true });
  }, [isDemo, navigate]);

  const [glowState, setGlowState] = useState<"ai_speaking" | "user_speaking" | "idle">("idle");
  const [suppressionFired, setSuppressionFired] = useState(false);
  const socketRef = useRef<CRNSocket | null>(null);
  const audioElRef = useRef<HTMLAudioElement | null>(null);

  const glove = useGlove((telemetry) => {
    socketRef.current?.sendJson({ type: "tension_glove", ...telemetry });
  });

  const pose = usePose((batch) => {
    // Section 8: tension_pose weighting happens backend-side; here we
    // send the last-5 normalized component batch as the 5 pose values
    // Section 9 expects on `tension_pose`. We collapse each tick's three
    // components to a single scalar via the SAME weights as
    // backend/ml/tension_utils.py so the value the backend receives is
    // consistent even before its own authoritative computation runs.
    const values = batch.map((c) => 0.4 * c.shoulder + 0.35 * c.forwardHead + 0.25 * c.wristVelocity);
    socketRef.current?.sendJson({ type: "tension_pose", values });
  });

  // The facial channel shares usePose's hidden video, so a session opens one
  // camera stream. Nothing about it is rendered — Section 7 keeps the
  // patient's screen free of overlays and numbers, and that is unchanged.
  // Only derived scalars are sent; no landmark and no frame ever leaves the
  // browser.
  const face = useFaceChannel(pose.videoEl, !isDemo);

  useEffect(() => {
    const id = window.setInterval(() => {
      const f = face.facial;
      socketRef.current?.sendJson({
        type: "face_landmarks",
        face_detected: !!f?.faceDetected,
        facial_tension: f?.facialTension ?? null,
        gaze_on_camera: f?.gazeOnCamera ?? null,
        smile: f?.smile ?? null,
        eye_openness: f?.eyeOpenness ?? null,
      });
    }, 1000);
    return () => window.clearInterval(id);
  }, [face.facial]);

  const handleAudioChunk = useCallback((bytes: ArrayBuffer) => {
    socketRef.current?.sendAudioChunk(bytes);
  }, []);
  const audio = useAudio(handleAudioChunk);

  useEffect(() => {
    if (!sessionId) return;
    const socket = new CRNSocket(sessionId, gloveConnected);
    socketRef.current = socket;

    socket.connect().then(() => {
      audio.start();
    });

    const unsubscribe = socket.onMessage((msg: ServerMessage) => {
      switch (msg.type) {
        case "question": {
          setGlowState("ai_speaking");
          if (audioElRef.current) {
            audioElRef.current.src = `data:audio/mpeg;base64,${msg.audio_b64}`;
            audioElRef.current.play().catch(() => {});
            audioElRef.current.onended = () => setGlowState("idle");
          }
          break;
        }
        case "suppression_event": {
          setSuppressionFired(true);
          setTimeout(() => setSuppressionFired(false), 100); // re-triggerable pulse
          break;
        }
        case "CRISIS_OVERRIDE": {
          lock();
          navigate("/emergency", {
            state: { trigger: msg.trigger, suppressionActive: msg.suppression_active, suppressionIndex: msg.suppression_index },
          });
          break;
        }
        case "CRISIS_OVERRIDE_ROUTE": {
          lock();
          navigate(msg.route);
          break;
        }
        default:
          break;
      }
    });

    return () => {
      unsubscribe();
      socket.close();
      audio.stop();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId]);

  useEffect(() => {
    setGlowState(audio.micRms > 0.02 ? "user_speaking" : "idle");
  }, [audio.micRms]);

  async function endSession() {
    const API_BASE = import.meta.env.VITE_CRN_API_URL || "http://localhost:8000";
    await fetch(`${API_BASE}/session/end`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: sessionId }),
    });
    navigate(`/journal/${sessionId}`);
  }

  return (
    <div className="min-h-[calc(100vh-3.5rem)] flex flex-col items-center justify-center px-6 relative">
      <audio ref={audioElRef} className="hidden" />

      <div className="relative">
        <AmbientGlow state={glowState} intensity={audio.micRms} />
        <SuppressionPulse fired={suppressionFired} />
      </div>

      <p className="text-sm text-ink-2 mt-8 h-5">
        {glowState === "ai_speaking" ? "Listening back to you…" : "Whenever you're ready…"}
      </p>

      {/*
        Section 7: no visible scores of any kind during a live session.
        No tension meter, no resilience number, no suppression index —
        a patient watching their own numbers changes their behaviour and
        the measurement degrades. Everything measured here is shown
        afterwards, in the journal. The only thing on this screen is the
        ambient glow and the "noted" pulse.
      */}

      <button onClick={endSession} className="btn-quiet mt-12 !text-xs">
        End check-in
      </button>
    </div>
  );
}
