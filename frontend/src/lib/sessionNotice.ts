/**
 * Why the person was signed out (spec §13.4): the API answers SESSION_EXPIRED (401) to the first
 * request after a session ended. The fetch wrapper notes it here and fires `SIGNED_OUT_EVENT`; the
 * route guard sends the person to /login with `reason=…`, and the login page explains what
 * happened. A suspended person signs in to restricted mode, whose page says why (D386).
 */

export type SignedOutReason = "session_expired";

/** 403 ACCOUNT_SUSPENDED: the account was suspended while the app was open. */
export const RESTRICTED_EVENT = "ds:restricted";
export const SIGNED_OUT_EVENT = "ds:signed-out";

const REASON_BY_CODE: Record<string, SignedOutReason> = {
  SESSION_EXPIRED: "session_expired",
};

let pending: SignedOutReason | null = null;

/** The reason for an API error code, if it means "your session ended". */
export function reasonForCode(code: string): SignedOutReason | null {
  return REASON_BY_CODE[code] ?? null;
}

/** Remember why the session ended and tell the app (the guard then redirects). */
export function noteSignedOut(reason: SignedOutReason): void {
  pending = reason;
  window.dispatchEvent(new CustomEvent(SIGNED_OUT_EVENT, { detail: { reason } }));
}

/** The reason waiting to be shown, if any (the guard reads it when redirecting). */
export function signedOutReason(): SignedOutReason | null {
  return pending;
}

/** Forget it once the sign-in page has shown it (or the person signed in again). */
export function clearSignedOutReason(): void {
  pending = null;
}

/** Only this value is accepted from the address bar; anything else shows nothing. */
export function parseReason(value: string | null): SignedOutReason | null {
  return value === "session_expired" ? value : null;
}

export const SIGNED_OUT_MESSAGES: Record<SignedOutReason, { title: string; body: string }> = {
  // The server only knows the session no longer works: it may have timed out, or been ended
  // from another device ("Sign out of every device"), so the wording holds for both.
  session_expired: {
    title: "You’ve been signed out",
    body: "Your session ended: it timed out, or you signed out on another device. Sign in again to pick up where you left off.",
  },
};
