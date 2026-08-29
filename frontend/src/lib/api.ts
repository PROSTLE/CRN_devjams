/**
 * lib/api.ts — the authenticated fetch every call to a protected backend
 * route goes through.
 *
 * WHY THIS EXISTS
 * ---------------
 * Every authenticated endpoint in the backend depends on `get_current_user`
 * and reads a bearer token from the Authorization header. No call site in
 * this app sent one. Pressing "Begin check-in" therefore produced
 * `Could not start a session: HTTP 401`, and the journal, the trajectory
 * chart, the clinician dashboard and the PDF export would each have failed
 * the same way for the same reason.
 *
 * Attaching the header at each call site is how that happened once and
 * would happen again, so there is one helper and the pages use it.
 *
 * TOKEN FRESHNESS
 * ---------------
 * `supabase.auth.getSession()` refreshes an access token that is expired or
 * close to it before returning, so this is read per request rather than
 * captured once at mount. A long check-in outlives the one-hour token it
 * started with.
 */

import { supabase } from "./supabase";
import { API_BASE } from "./signals";

/** A failed HTTP call, carrying the status the caller may want to branch on. */
export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

/** Raised when there is no signed-in user at all — the caller should route to /login. */
export class NotAuthenticatedError extends ApiError {
  constructor() {
    super(401, "You are not signed in.");
    this.name = "NotAuthenticatedError";
  }
}

/**
 * The current access token, or null when nobody is signed in.
 *
 * Exported because the WebSocket handshake cannot set a header and has to
 * put the token in its query string instead.
 */
export async function accessToken(): Promise<string | null> {
  const { data, error } = await supabase.auth.getSession();
  if (error) {
    console.error("Could not read the Supabase session", error);
    return null;
  }
  return data.session?.access_token ?? null;
}

/**
 * `fetch` against the CRN backend with the caller's bearer token attached.
 *
 * @param path a route path such as `/session/start`, not a full URL.
 */
export async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const token = await accessToken();
  if (!token) throw new NotAuthenticatedError();

  const headers = new Headers(init.headers);
  headers.set("Authorization", `Bearer ${token}`);
  if (init.body !== undefined && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  return fetch(`${API_BASE}${path}`, { ...init, headers });
}

/**
 * `apiFetch` plus response handling: JSON on success, `ApiError` otherwise.
 *
 * The backend's `detail` string is surfaced rather than a bare status code.
 * "Session has already ended." tells a patient something; "HTTP 409" does
 * not, and debugging the original 401 was slow precisely because the screen
 * showed only the number.
 */
export async function apiJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const resp = await apiFetch(path, init);
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const body = await resp.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch {
      /* a non-JSON error body (a proxy or gateway) leaves the status as the message */
    }
    throw new ApiError(resp.status, detail);
  }
  return resp.json() as Promise<T>;
}
