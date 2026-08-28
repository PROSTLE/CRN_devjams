/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_CRN_API_URL?: string;
  readonly VITE_CRN_WS_URL?: string;
}
interface ImportMeta {
  readonly env: ImportMetaEnv;
}

// Minimal Web Serial API surface used by hooks/useGlove.ts — TypeScript's
// bundled DOM lib does not yet include the Serial API types.
interface SerialPort {
  open(options: { baudRate: number }): Promise<void>;
  close(): Promise<void>;
  readable: ReadableStream<Uint8Array>;
  writable: WritableStream<Uint8Array>;
}
interface Serial {
  requestPort(): Promise<SerialPort>;
}
interface Navigator {
  serial: Serial;
}
