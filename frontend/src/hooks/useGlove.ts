import { useCallback, useRef, useState } from "react";

/**
 * hooks/useGlove.ts — Section 6 browser-side reader. Mirrors:
 *   - CRN_GLOVE_SERIAL_TIMEOUT_SECONDS (backend/config.py default 3s)
 *   - CRN_GLOVE_ROLLING_BUFFER_SIZE (default 5)
 *   - CRN_GLOVE_TELEMETRY_SEND_INTERVAL_MS (default 1000ms)
 * These are duplicated here as constants rather than imported (frontend
 * and backend are separate runtimes) — keeping them named identically
 * to config.py is the intended mechanism for catching drift in review.
 *
 * # ENVIRONMENT NOTE: not exercised against a real Arduino/glove in this
 * sandbox (no Web Serial device available). Written to the letter of
 * Section 6's protocol; treat as unverified until run against real
 * firmware output.
 */

const SERIAL_TIMEOUT_MS = 3000;
const ROLLING_BUFFER_SIZE = 5;
const SEND_INTERVAL_MS = 1000;
const BAUD_RATE = 9600;

export interface GloveTelemetry {
  hrv: number;
  fidget: number;
  clench: number;
  composite: number;
  bpm: number;
  sdnn: number;
}

type ConnectionState = "idle" | "connecting" | "calibrating" | "connected" | "unsupported" | "denied" | "timeout" | "error";

export function useGlove(onTelemetry: (t: GloveTelemetry) => void) {
  const [state, setState] = useState<ConnectionState>("idle");
  const [calibration, setCalibration] = useState<number[] | null>(null);
  const portRef = useRef<any>(null);
  const readerRef = useRef<ReadableStreamDefaultReader<string> | null>(null);
  const rollingBuffers = useRef<Record<keyof Omit<GloveTelemetry, "bpm" | "sdnn">, number[]>>({
    hrv: [],
    fidget: [],
    clench: [],
    composite: [],
  });
  const lastBpm = useRef(0);
  const lastSdnn = useRef(0);
  const sendTimerRef = useRef<number | null>(null);

  const connect = useCallback(async () => {
    if (!("serial" in navigator)) {
      setState("unsupported");
      return; // Section 6: continue pose-only, glove_connected=False
    }

    setState("connecting");
    try {
      const timeoutPromise = new Promise((_, reject) =>
        setTimeout(() => reject(new Error("timeout")), SERIAL_TIMEOUT_MS)
      );

      // @ts-ignore — Web Serial types are not in default TS lib
      const port: SerialPort = await Promise.race([navigator.serial.requestPort(), timeoutPromise]) as SerialPort;
      await Promise.race([port.open({ baudRate: BAUD_RATE }), timeoutPromise]);
      portRef.current = port;

      const textDecoder = new TextDecoderStream();
      port.readable.pipeTo(textDecoder.writable as unknown as WritableStream<Uint8Array>);
      const reader = textDecoder.readable.getReader();
      readerRef.current = reader;

      setState("calibrating");
      readLoop(reader);

      sendTimerRef.current = window.setInterval(() => {
        const avg = (arr: number[]) => (arr.length ? arr.reduce((a, b) => a + b, 0) / arr.length : 0);
        const b = rollingBuffers.current;
        if (b.composite.length === 0) return; // nothing real to send yet
        onTelemetry({
          hrv: avg(b.hrv),
          fidget: avg(b.fidget),
          clench: avg(b.clench),
          composite: avg(b.composite),
          bpm: lastBpm.current,
          sdnn: lastSdnn.current,
        });
      }, SEND_INTERVAL_MS);
    } catch (err: any) {
      console.warn("useGlove: connection failed, falling back to pose-only", err);
      setState(err?.message === "timeout" ? "timeout" : "denied");
      // Section 6: graceful degradation is mandatory — the caller reads
      // `state` and sets sessions.glove_connected = FALSE, continues
      // pose-only. No plausible-looking placeholder telemetry is ever
      // synthesized here.
    }
  }, [onTelemetry]);

  let lineBuffer = "";

  async function readLoop(reader: ReadableStreamDefaultReader<string>) {
    try {
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        lineBuffer += value;
        let newlineIdx: number;
        while ((newlineIdx = lineBuffer.indexOf("\n")) >= 0) {
          const line = lineBuffer.slice(0, newlineIdx).trim();
          lineBuffer = lineBuffer.slice(newlineIdx + 1);
          if (line) handleLine(line);
        }
      }
    } catch (err) {
      console.error("useGlove: serial read failed mid-session", err);
      setState("error");
      // Section 6: a malformed line / read failure never crashes the
      // session or coerces a plausible-looking value — it's just logged.
    }
  }

  function handleLine(line: string) {
    if (line.startsWith("CALIBRATE")) {
      const parts = line.split(",").slice(1).map(Number);
      if (parts.length === 4 && parts.every((n) => !Number.isNaN(n))) {
        setCalibration(parts);
        setState("connected");
      } else {
        console.warn("useGlove: malformed CALIBRATE line, discarding", line);
      }
      return; // discarded from the telemetry stream, per Section 6
    }

    const parts = line.split(",");
    if (parts.length !== 6 || parts[0] !== "HRV") {
      console.warn("useGlove: malformed CSV line, skipping", line);
      return;
    }
    const [, hrvStr, fidgetStr, clenchStr, compositeStr, bpmStr, sdnnStr] = parts;
    const hrv = Number(hrvStr), fidget = Number(fidgetStr), clench = Number(clenchStr), composite = Number(compositeStr);
    const bpm = Number(bpmStr), sdnn = Number(sdnnStr);
    if ([hrv, fidget, clench, composite, bpm, sdnn].some((n) => Number.isNaN(n))) {
      console.warn("useGlove: non-numeric field in telemetry line, skipping", line);
      return;
    }

    const pushRolling = (arr: number[], v: number) => {
      arr.push(v);
      if (arr.length > ROLLING_BUFFER_SIZE) arr.shift();
    };
    pushRolling(rollingBuffers.current.hrv, hrv);
    pushRolling(rollingBuffers.current.fidget, fidget);
    pushRolling(rollingBuffers.current.clench, clench);
    pushRolling(rollingBuffers.current.composite, composite);
    lastBpm.current = bpm;
    lastSdnn.current = sdnn;
  }

  const disconnect = useCallback(() => {
    if (sendTimerRef.current) window.clearInterval(sendTimerRef.current);
    readerRef.current?.cancel().catch(() => {});
    portRef.current?.close().catch(() => {});
    setState("idle");
  }, []);

  return { state, calibration, connect, disconnect, gloveConnected: state === "connected" };
}
