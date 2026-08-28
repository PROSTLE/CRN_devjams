/**
 * lib/websocket.ts — WS /session/stream client wrapper. Message shapes
 * are field-for-field with backend/models/pydantic_schemas.py and
 * Section 9 of the spec — do not add message types here that the
 * backend doesn't also define.
 */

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
  | { type: "question"; text: string; audio_b64: string }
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
  | { type: "transcript_ack"; transcript: string };

type Listener = (msg: ServerMessage) => void;

export class CRNSocket {
  private ws: WebSocket | null = null;
  private listeners: Set<Listener> = new Set();
  private url: string;

  constructor(sessionId: string, gloveConnected: boolean) {
    const base = import.meta.env.VITE_CRN_WS_URL || "ws://localhost:8000";
    this.url = `${base}/session/stream?session_id=${encodeURIComponent(sessionId)}&glove_connected=${gloveConnected}`;
  }

  connect(): Promise<void> {
    return new Promise((resolve, reject) => {
      this.ws = new WebSocket(this.url);
      this.ws.onopen = () => resolve();
      this.ws.onerror = (e) => reject(e);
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
