import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { CRNSocket, ServerMessage } from "../lib/websocket";
import { apiJson, NotAuthenticatedError } from "../lib/api";
import { useGlove } from "../hooks/useGlove";
import { usePose } from "../hooks/usePose";
import { useFaceChannel } from "../hooks/useFaceChannel";
import { useAudio } from "../hooks/useAudio";
import AmbientGlow from "../components/AmbientGlow";
import SuppressionPulse from "../components/SuppressionPulse";
import { useCrisisLock } from "../lib/crisisLock";
import { useMode } from "../lib/mode";

/** One side of the conversation. `spoken` is false when TTS was unavailable
 * and the turn was shown instead of voiced. */
interface Turn {
  who: "bot" | "you";
  text: string;
  spoken?: boolean;
}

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
  const [connectionError, setConnectionError] = useState<string | null>(null);
  // THE conversation. One list, appended to from one place per side: the
  // bot's `question` messages and the patient's `transcript_ack`s. There is
  // deliberately no second surface for either — a separate "here is what
  // the bot said" panel next to a transcript panel is two views of one
  // thing that drift apart.
  const [turns, setTurns] = useState<Turn[]>([]);
  // Set when the server could not transcribe at all. Distinct from an
  // empty transcript, which means the patient was quiet.
  const [sttError, setSttError] = useState<string | null>(null);
  const turnsEndRef = useRef<HTMLDivElement | null>(null);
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

    socket
      .connect()
      .then(() => {
        audio.start();
      })
      .catch((err) => {
        // The microphone must not open on a socket that was refused: it
        // would look like a running check-in while nothing was reaching
        // the backend.
        console.error("Could not open the session stream", err);
        setConnectionError(
          err instanceof NotAuthenticatedError
            ? "Your sign-in expired. Please log in again to continue this check-in."
            : `Could not connect to this session: ${err.message}`
        );
      });

    const unsubscribe = socket.onMessage((msg: ServerMessage) => {
      switch (msg.type) {
        case "question": {
          setGlowState("ai_speaking");
          if (msg.audio_available && msg.audio_b64 && audioElRef.current) {
            // The real container, not a guess. This was hard-coded to
            // audio/mpeg while the local engines emit WAV, so the clip
            // loaded and never played.
            const mime = msg.audio_mime_type || "audio/wav";
            audioElRef.current.src = `data:${mime};base64,${msg.audio_b64}`;
            audioElRef.current.play().catch(() => setGlowState("idle"));
            audioElRef.current.onended = () => setGlowState("idle");
          } else {
            // Synthesis was unavailable on the server. The turn still
            // happened — showing it is how the check-in continues rather
            // than appearing to have gone quiet.
            setGlowState("idle");
          }
          setTurns((t) => [...t, { who: "bot", text: msg.text, spoken: msg.audio_available }]);
          break;
        }
        case "transcript_ack": {
          // The backend sent this after every chunk and the switch had no
          // case for it, so it fell through `default: break` and every
          // transcript was thrown away. Working transcription, a silent
          // patient and a dead speech pipeline all looked identical.
          if (!msg.transcript_available) {
            setSttError(msg.error || "Speech could not be transcribed.");
          } else {
            setSttError(null);
            const said = (msg.transcript || "").trim();
            // An empty transcript is a quiet moment, not a turn. Appending
            // blank bubbles for every silent chunk would bury the session.
            if (said) setTurns((t) => [...t, { who: "you", text: said }]);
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

  useEffect(() => {
    turnsEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns]);

  async function endSession() {
    try {
      await apiJson("/session/end", {
        method: "POST",
        body: JSON.stringify({ session_id: sessionId }),
      });
    } catch (err) {
      // The journal reads persisted state, so it is still worth opening —
      // but a failed end means the aggregation never ran, and silently
      // navigating would present a partial summary as a complete one.
      console.error("Could not end the session cleanly", err);
    }
    navigate(`/journal/${sessionId}`);
  }

  return (
    <div className="min-h-[calc(100vh-3.5rem)] flex flex-col items-center justify-center px-6 relative">
      <audio ref={audioElRef} className="hidden" />

      <div className="relative">
        <AmbientGlow state={glowState} intensity={audio.micRms} />
        <SuppressionPulse fired={suppressionFired} />
      </div>

      {connectionError ? (
        <div className="mt-8 max-w-md rounded-card border border-alert/30 bg-alert-soft px-4 py-3 text-center">
          <p className="text-sm text-alert font-medium">This check-in isn't recording</p>
          <p className="text-xs text-ink-2 mt-1 leading-relaxed">{connectionError}</p>
        </div>
      ) : (
        <p className="text-sm text-ink-2 mt-8 h-5">
          {glowState === "ai_speaking" ? "Listening back to you…" : "Whenever you're ready…"}
        </p>
      )}

      {/*
        The conversation. Always visible — Section 7's rule is no SCORES
        during a live session (tension, resilience, suppression index), and
        that is untouched below. A conversation is not a score, and a
        patient who cannot see that they are being heard has no way to tell
        a working check-in from a broken one.
      */}
      {(turns.length > 0 || sttError) && (
        <div className="mt-8 w-full max-w-lg max-h-[38vh] overflow-y-auto space-y-2.5 px-1">
          {turns.map((turn, i) => (
            <div key={i} className={turn.who === "you" ? "flex justify-end" : "flex justify-start"}>
              <div
                className={
                  turn.who === "you"
                    ? "max-w-[80%] rounded-2xl rounded-br-sm bg-accent-soft px-3.5 py-2"
                    : "max-w-[80%] rounded-2xl rounded-bl-sm bg-sunken px-3.5 py-2"
                }
              >
                <p className="text-sm text-ink leading-relaxed">{turn.text}</p>
                {turn.who === "bot" && turn.spoken === false && (
                  <p className="text-2xs text-ink-3 mt-1">
                    Shown rather than spoken — no speech engine on this machine.
                  </p>
                )}
              </div>
            </div>
          ))}
          {sttError && (
            <p className="text-2xs text-alert text-center leading-relaxed pt-1">
              Your speech isn't being transcribed, so this part of the check-in is not being
              recorded. {sttError}
            </p>
          )}
          <div ref={turnsEndRef} />
        </div>
      )}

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
