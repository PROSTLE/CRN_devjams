import { useCallback, useEffect, useRef, useState } from "react";

/**
 * hooks/useAudio.ts — Section 7/14. Drives the ambient glow from mic/TTS
 * RMS, and separately captures 5-second chunks for Whisper. Raw audio is
 * held only in-memory for the duration of one chunk's capture and is
 * handed to the caller's onChunk callback for transmission — never
 * written to disk or IndexedDB anywhere in this hook (Section 14).
 */

const CHUNK_MS = 5000;

export function useAudio(onChunk: (bytes: ArrayBuffer) => void) {
  const [micRms, setMicRms] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const analyserRef = useRef<AnalyserNode | null>(null);
  const rafRef = useRef<number>();
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);

  const start = useCallback(async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;

      const audioCtx = new AudioContext();
      audioCtxRef.current = audioCtx;
      const source = audioCtx.createMediaStreamSource(stream);
      const analyser = audioCtx.createAnalyser();
      analyser.fftSize = 512;
      source.connect(analyser);
      analyserRef.current = analyser;

      const dataArray = new Uint8Array(analyser.frequencyBinCount);
      const tick = () => {
        analyser.getByteTimeDomainData(dataArray);
        let sumSquares = 0;
        for (let i = 0; i < dataArray.length; i++) {
          const norm = (dataArray[i] - 128) / 128;
          sumSquares += norm * norm;
        }
        setMicRms(Math.sqrt(sumSquares / dataArray.length));
        rafRef.current = requestAnimationFrame(tick);
      };
      tick();

      const recorder = new MediaRecorder(stream);
      mediaRecorderRef.current = recorder;
      let chunks: BlobPart[] = [];
      recorder.ondataavailable = (e) => {
        if (e.data.size > 0) chunks.push(e.data);
      };
      recorder.onstop = async () => {
        const blob = new Blob(chunks, { type: chunks[0] instanceof Blob ? undefined : "audio/webm" });
        chunks = []; // discard the in-memory reference immediately after handoff
        const buf = await blob.arrayBuffer();
        onChunk(buf); // caller transmits over WS; never written to disk here
        if (mediaRecorderRef.current && streamRef.current?.active) {
          mediaRecorderRef.current.start();
          window.setTimeout(() => mediaRecorderRef.current?.stop(), CHUNK_MS);
        }
      };
      recorder.start();
      window.setTimeout(() => recorder.stop(), CHUNK_MS);
    } catch (err: any) {
      console.error("useAudio: mic access failed", err);
      setError(err?.message || "Microphone access failed");
    }
  }, [onChunk]);

  const stop = useCallback(() => {
    if (rafRef.current) cancelAnimationFrame(rafRef.current);
    mediaRecorderRef.current?.stop();
    streamRef.current?.getTracks().forEach((t) => t.stop());
    audioCtxRef.current?.close();
  }, []);

  useEffect(() => () => stop(), [stop]);

  return { micRms, error, start, stop };
}

/** Section 7: blue #4A90D9 while the AI speaks, amber #F5A623 while the
 * user speaks — the ONLY two colors the ambient glow ever takes. */
export function glowColorFor(state: "ai_speaking" | "user_speaking" | "idle"): string | null {
  if (state === "ai_speaking") return "#4A90D9";
  if (state === "user_speaking") return "#F5A623";
  return null;
}
