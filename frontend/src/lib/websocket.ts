/**
 * lib/websocket.ts — WS /session/stream client wrapper. Message shapes
 * are field-for-field with backend/models/pydantic_schemas.py and
 * Section 9 of the spec — do not add message types here that the
 * backend doesn't also define.
 */

import { accessToken, ApiError, NotAuthenticatedError } from "./api";

export type ClientMessage =
  | { type: "tension_pose"; values: number[] }
  | { type: "tension_glove"; hrv: number; fidget: number; clench: number; composite: number; bpm: number; sdnn: number }
  // Derived facial scalars only. No landmark array and no image data is ever
  // put on this socket — the same rule pose and glove already follow.
  | {
      type: "face_landmarks";
      face_detected: boolean;
      facial_tension: number | null;
      gaze_on_camera: number | null;
      smile: number | null;
      eye_openness: number | null;
    };

export type ServerMessage =
  // The bot's spoken turns — the opening greeting and every Socratic
  // question — all arrive as `question`, distinguished by `kind`.
  //
  // `audio_b64` is nullable: TTS degrades to text rather than dropping the
  // turn, so the client must read `audio_available` instead of assuming a
  // clip is there. `audio_mime_type` is the real container (WAV from the
  // local engines, MP3 from ElevenLabs) — it used to be hard-coded to
  // audio/mpeg at the call site, which silently failed to play WAV.
  | {
      type: "question";
      kind: "greeting" | "socratic";
      text: string;
      audio_b64: string | null;
      audio_available: boolean;
      audio_mime_type: string | null;
    }
  | { type: "distortion"; primary: string; severity: number }
  | { type: "suppression_event"; suppression_index: number; clench: number; hrv: number; fidget: number }
  | {
      type: "CRISIS_OVERRIDE";
      trigger: "lexical" | "trajectory" | "both" | "lexical_with_suppression";
      suppression_active: boolean;
      suppression_index: number | null;
    }
  | { type: "CRISIS_OVERRIDE_ROUTE"; route: string }
  | { type: "cfc_update"; resilience_score: number; delta_R: number | null; delta2_R: number | null; suppression_index: number | null }
  // `transcript` is null when the chunk could not be transcribed at all —
  // a decode fault or a missing speech model. That is NOT the same as a
  // quiet patient, and the tick is dropped server-side rather than entered
  // into the record as silence.
  | {
      type: "transcript_ack";
      transcript: string | null;
      transcript_available: boolean;
      error?: string;
    };

type Listener = (msg: ServerMessage) => void;

export class CRNSocket {
  private ws: WebSocket | null = null;
  private listeners: Set<Listener> = new Set();
  private url: string;

  constructor(sessionId: string, gloveConnected: boolean) {
    const base = import.meta.env.VITE_CRN_WS_URL || "ws://localhost:8000";
    this.url = `${base}/session/stream?session_id=${encodeURIComponent(sessionId)}&glove_connected=${gloveConnected}`;
  }

  /**
   * Open the socket.
   *
   * The token goes in the query string because the browser's WebSocket
   * constructor cannot set request headers — there is no way to send an
   * Authorization header on a handshake. The backend reads it there
   * (`routers/websocket.py`) and refuses the handshake with close code
   * 4401 when it is missing or invalid, 4403 when the session belongs to
   * someone else.
   */
  async connect(): Promise<void> {
    const token = await accessToken();
    if (!token) throw new NotAuthenticatedError();
    const url = `${this.url}&token=${encodeURIComponent(token)}`;

    return new Promise((resolve, reject) => {
      this.ws = new WebSocket(url);
      this.ws.onopen = () => resolve();
      this.ws.onerror = (e) => reject(e);
      this.ws.onclose = (e) => {
        // A refused handshake surfaces as a close, not an error event, so
        // without this the caller would wait on a promise that never
        // settles. Rejecting after the socket has opened is a no-op.
        if (e.code === 4401) reject(new NotAuthenticatedError());
        if (e.code === 4403) reject(new ApiError(403, "This session belongs to another account."));
        if (e.code === 4404) reject(new ApiError(404, "That session no longer exists."));
      };
      this.ws.onmessage = (evt) => {
        try {
          const msg = JSON.parse(evt.data) as ServerMessage;
          this.listeners.forEach((l) => l(msg));
        } catch (err) {
          console.error("CRNSocket: failed to parse server message", err, evt.data);
        }
      };
    });
  }

  onMessage(listener: Listener): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  sendJson(msg: ClientMessage) {
    if (this.ws?.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify(msg));
    }
  }

  sendAudioChunk(bytes: ArrayBuffer) {
    if (this.ws?.readyState === WebSocket.OPEN) {
      this.ws.send(bytes);
    }
  }

  sendCrisisCancel() {
    if (this.ws?.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ type: "crisis_cancel" }));
    }
  }

  close() {
    this.ws?.close();
  }
}
