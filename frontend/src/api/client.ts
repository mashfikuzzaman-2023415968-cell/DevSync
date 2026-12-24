/**
 * Fetch wrapper for the DevSync API (spec §13.7):
 * - same-origin credentials (session cookie), JSON only;
 * - CSRF: unsafe requests carry `X-CSRF-Token` from the `__Host-ds_csrf` cookie,
 *   fetched from `/auth/csrf` first if missing;
 * - 15-second timeout; GET requests retry twice on network errors with backoff;
 * - errors become `ApiError` with the server's code, message, field errors and
 *   `Retry-After` (callers decide how to show them; 401 redirects are handled by
 *   the route guards so auth screens can show their own messages; 403/429 toasts come
 *   from the query client in app/queryClient.ts);
 * - network failures raise a `ds:network` event so the offline banner can appear;
 * - a 401 saying the session ended (SESSION_EXPIRED) is noted for the sign-in page
 *   (`lib/sessionNotice`), a 403 ACCOUNT_SUSPENDED tells the app to read the account again, and a 503 raises `ds:maintenance` so the app shows the
 *   maintenance page (spec §13.4, §13.5 #8).
 */
import { readCookie } from "@/lib/cookies";
import { askForAcceptance, POLICY_REQUIRED } from "@/lib/policyGate";
import { noteSignedOut, reasonForCode, RESTRICTED_EVENT } from "@/lib/sessionNotice";

export const API_BASE = "/api/v1";
const CSRF_COOKIE = "__Host-ds_csrf";
const TIMEOUT_MS = 15_000;
const UNSAFE = new Set(["POST", "PUT", "PATCH", "DELETE"]);
/** Fired on window after every request: detail.online is false when the network failed. */
export const NETWORK_EVENT = "ds:network";
/** Fired on window when the API answers 503 (being updated, or a dependency is down). */
export const MAINTENANCE_EVENT = "ds:maintenance";
// The sign-in form shows its own answer; it isn't a session that ended.
const OWN_AUTH_ANSWERS = /^\/auth\/(login|login\/totp)$/;

/** What an error answer means for the whole app, beyond the caller's own handling. */
function announce(path: string, error: ApiError): void {
  if (error.status === 401 && !OWN_AUTH_ANSWERS.test(path)) {
    const reason = reasonForCode(error.code);
    if (reason) noteSignedOut(reason);
  } else if (error.code === "ACCOUNT_SUSPENDED") {
    window.dispatchEvent(new CustomEvent(RESTRICTED_EVENT));
  } else if (error.status === 503) {
    window.dispatchEvent(new CustomEvent(MAINTENANCE_EVENT));
  }
}

export interface ErrorBody {
  error?: {
    code?: string;
    message?: string;
    fields?: Record<string, string>;
    request_id?: string | null;
    [key: string]: unknown;
  };
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly fields: Record<string, string>;
  readonly requestId: string | null;
  readonly retryAfter: number | null;
  readonly details: Record<string, unknown>;

  constructor(status: number, body: ErrorBody | null, retryAfter: number | null) {
    const err = body?.error ?? {};
    super(err.message ?? defaultMessage(status));
    this.name = "ApiError";
    this.status = status;
    this.code = err.code ?? (status === 0 ? "NETWORK_ERROR" : "UNKNOWN");
    this.fields = err.fields ?? {};
    this.requestId = err.request_id ?? null;
    this.retryAfter = retryAfter;
    this.details = err;
  }
}

function defaultMessage(status: number): string {
  if (status === 0) return "You appear to be offline. Check your connection and try again.";
  if (status === 429) return "Too many requests. Please wait and try again.";
  if (status >= 500) return "Something went wrong on our side. Please try again.";
  return "The request could not be completed.";
}

let csrfFetch: Promise<string> | null = null;

/** The CSRF token: the cookie when present, otherwise one fetch of `/auth/csrf` shared by
 * concurrent callers. The token comes from the response header, because WebKit may expose the
 * new cookie to `document.cookie` only a moment later (the cookie itself is still sent and
 * must match, D53). */
async function ensureCsrf(fresh = false): Promise<string> {
  const existing = fresh ? null : readCookie(CSRF_COOKIE);
  if (existing) return existing;
  csrfFetch ??= fetch(`${API_BASE}/auth/csrf`, { credentials: "same-origin" })
    .then((r) => r.headers.get("X-CSRF-Token") ?? readCookie(CSRF_COOKIE) ?? "")
    .finally(() => {
      csrfFetch = null;
    });
  return csrfFetch;
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  signal?: AbortSignal;
  /** Extra request headers (e.g. `If-Match` for optimistic concurrency). */
  headers?: Record<string, string>;
  /** Sees the response headers of a successful request (e.g. a plan replace's `X-Version`). */
  onHeaders?: (headers: Headers) => void;
  /** Let the request outlive the page (a role assessment leave sent while the tab is hidden or
   * unloading, role assessment spec §7.4); unlike `sendBeacon` it carries our headers. */
  keepalive?: boolean;
}

/** The server refused a change because the resource changed since it was loaded (If-Match). */
export function isVersionConflict(error: unknown): boolean {
  return error instanceof ApiError && error.code === "VERSION_CONFLICT";
}

/** Run `task` after every earlier task of the same queue finished (success or not). Saves that
 * send If-Match must not overlap, or the second would carry the version the first replaces. */
export function serialized<T>(queue: { tail: Promise<unknown> }, task: () => Promise<T>) {
  const run = queue.tail.then(task, task);
  queue.tail = run.catch(() => undefined);
  return run;
}

const refusedForPolicy = (error: unknown) =>
  error instanceof ApiError && error.code === POLICY_REQUIRED;

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export async function api<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const method = options.method ?? "GET";
  try {
    return await withRetries<T>(path, method, options, false);
  } catch (error) {
    // A CSRF cookie left from an ended session (or a server key change) no longer matches:
    // fetch a fresh token once and retry, instead of telling the person to reload.
    if (error instanceof ApiError && error.code === "CSRF_FAILED" && UNSAFE.has(method)) {
      return withRetries<T>(path, method, options, true);
    }
    // The current policies aren't accepted: ask in a sheet, then do what was asked, once.
    if (refusedForPolicy(error) && (await askForAcceptance()))
      return withRetries<T>(path, method, options, false);
    throw error;
  }
}

async function withRetries<T>(
  path: string,
  method: string,
  options: RequestOptions,
  freshCsrf: boolean,
): Promise<T> {
  const attempts = method === "GET" ? 3 : 1;
  let lastError: ApiError | null = null;
  for (let attempt = 0; attempt < attempts; attempt += 1) {
    try {
      return await send<T>(path, method, options, freshCsrf);
    } catch (error) {
      if (!(error instanceof ApiError) || error.status !== 0) throw error;
      lastError = error;
      await sleep(400 * 2 ** attempt);
    }
  }
  throw lastError ?? new ApiError(0, null, null);
}

async function send<T>(
  path: string,
  method: string,
  options: RequestOptions,
  freshCsrf = false,
): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (UNSAFE.has(method)) headers["X-CSRF-Token"] = await ensureCsrf(freshCsrf);
  if (options.headers) Object.assign(headers, options.headers);

  const controller = new AbortController();
  const timer = setTimeout(() => {
    controller.abort();
  }, TIMEOUT_MS);
  const abortFromCaller = () => {
    controller.abort();
  };
  options.signal?.addEventListener("abort", abortFromCaller);

  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      method,
      headers,
      credentials: "same-origin",
      body: options.body === undefined ? null : JSON.stringify(options.body),
      signal: controller.signal,
      keepalive: options.keepalive ?? false,
    });
  } catch {
    window.dispatchEvent(new CustomEvent(NETWORK_EVENT, { detail: { online: false } }));
    throw new ApiError(0, null, null);
  } finally {
    clearTimeout(timer);
    options.signal?.removeEventListener("abort", abortFromCaller);
  }

  window.dispatchEvent(new CustomEvent(NETWORK_EVENT, { detail: { online: true } }));
  if (response.ok) options.onHeaders?.(response.headers);
  if (response.status === 204) return undefined as T;
  const text = await response.text();
  let parsed: unknown = null;
  try {
    parsed = text ? JSON.parse(text) : null;
  } catch (error) {
    // An error page from the proxy (e.g. a 502/503 HTML page) still becomes an ApiError.
    if (response.ok) throw error;
  }
  if (!response.ok) {
    const retry = Number(response.headers.get("Retry-After"));
    const error = new ApiError(
      response.status,
      parsed as ErrorBody | null,
      retry > 0 ? retry : null,
    );
    announce(path, error);
    throw error;
  }
  return parsed as T;
}

/** Multipart upload with progress (0–1). XMLHttpRequest because fetch can't report upload
 * progress; same CSRF, credentials and error envelope as `api`. */
export async function upload<T>(
  path: string,
  form: FormData,
  onProgress?: (fraction: number) => void,
  signal?: AbortSignal,
): Promise<T> {
  try {
    return await sendForm<T>(path, form, onProgress, signal);
  } catch (error) {
    if (refusedForPolicy(error) && (await askForAcceptance()))
      return sendForm<T>(path, form, onProgress, signal);
    throw error;
  }
}

async function sendForm<T>(
  path: string,
  form: FormData,
  onProgress?: (fraction: number) => void,
  signal?: AbortSignal,
): Promise<T> {
  const token = await ensureCsrf();
  return new Promise<T>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_BASE}${path}`);
    xhr.withCredentials = true;
    xhr.setRequestHeader("Accept", "application/json");
    xhr.setRequestHeader("X-CSRF-Token", token);
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && onProgress) onProgress(e.loaded / e.total);
    };
    xhr.onerror = () => {
      window.dispatchEvent(new CustomEvent(NETWORK_EVENT, { detail: { online: false } }));
      reject(new ApiError(0, null, null));
    };
    xhr.onabort = () => {
      reject(new ApiError(0, null, null));
    };
    xhr.onload = () => {
      let parsed: unknown = null;
      try {
        parsed = xhr.responseText ? JSON.parse(xhr.responseText) : null;
      } catch {
        parsed = null;
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(parsed as T);
        return;
      }
      const retry = Number(xhr.getResponseHeader("Retry-After"));
      const error = new ApiError(xhr.status, parsed as ErrorBody | null, retry > 0 ? retry : null);
      announce(path, error);
      reject(error);
    };
    signal?.addEventListener("abort", () => {
      xhr.abort();
    });
    xhr.send(form);
  });
}

/** Where an image or document is fetched from (the API redirects to a short-lived link). */
export function fileUrl(fileId: string): string {
  return `${API_BASE}/files/${fileId}/download`;
}
