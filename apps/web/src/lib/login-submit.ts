/**
 * The server half of the sign-in form.
 *
 * Why this exists: `login/page.tsx` is a client component, so before its bundle
 * has run there is no React submit handler at all. A pharmacy on a bad line
 * presses «دخول» on a page that looks finished and, until this file, got a
 * native form submit with nowhere to go. The form now posts here, so the press
 * is a real sign-in whether or not the JavaScript ever arrived - and, because a
 * POST carries the credentials in its body, the password never reaches a URL.
 *
 * The session lives in httpOnly cookies the API sets (`pharmaos_access`,
 * `pharmaos_refresh`) plus the readable `pharmaos_csrf` the client echoes in
 * `X-CSRF-Token`. This module's one job is to move those cookies from the API's
 * response onto ours, unchanged: a proxy that rewrites them is a second source
 * of truth for the session.
 */

/** The API the browser reaches through the same-origin `/api/v1` rewrite. */
export function apiBase(): string {
  return process.env.PHARMAOS_API_INTERNAL_URL ?? 'http://127.0.0.1:8000';
}

export type LoginOutcome =
  | { kind: 'session'; response: Response }
  | { kind: 'challenge'; challenge: string }
  | { kind: 'error'; code: string };

type ApiEnvelope = {
  success?: boolean;
  error?: { code?: string };
  data?: { challenge?: string; totp_required?: boolean };
};

async function postJson(path: string, body: unknown): Promise<{ response: Response; json: ApiEnvelope | null }> {
  const response = await fetch(`${apiBase()}${path}`, {
    method: 'POST',
    headers: { 'content-type': 'application/json', accept: 'application/json' },
    body: JSON.stringify(body),
    cache: 'no-store',
  });
  const json = (await response.json().catch(() => null)) as ApiEnvelope | null;
  return { response, json };
}

/** A code the login screen can translate. The API's own code when it gave one. */
function errorCode(json: ApiEnvelope | null): string {
  return json?.error?.code ?? 'E-SYS-001';
}

/** Sign in with a username and password. */
export async function submitPassword(
  username: string,
  password: string,
): Promise<LoginOutcome> {
  let result: { response: Response; json: ApiEnvelope | null };
  try {
    result = await postJson('/api/v1/auth/login', { username, password });
  } catch {
    // The local API is not answering: that is a service problem, not a wrong password.
    return { kind: 'error', code: 'E-SYS-001' };
  }
  const { response, json } = result;
  if (!response.ok || json?.success !== true) {
    return { kind: 'error', code: errorCode(json) };
  }
  if (json.data?.totp_required) {
    // F-08c: a password alone no longer opens a session for an account with a
    // second factor. The challenge goes in an httpOnly cookie, not a query
    // string: it is a credential the code is checked against.
    return { kind: 'challenge', challenge: json.data.challenge ?? '' };
  }
  return { kind: 'session', response };
}

/** Finish a challenged sign-in with the six-digit code (or a recovery code). */
export async function submitCode(challenge: string, code: string): Promise<LoginOutcome> {
  let result: { response: Response; json: ApiEnvelope | null };
  try {
    result = await postJson('/api/v1/auth/totp/verify', { challenge, code });
  } catch {
    return { kind: 'error', code: 'E-SYS-001' };
  }
  const { response, json } = result;
  if (!response.ok || json?.success !== true) {
    return { kind: 'error', code: errorCode(json) };
  }
  return { kind: 'session', response };
}

/** 303 to `location`, carrying the API's own Set-Cookie headers verbatim. */
export function redirectWithSession(
  location: string,
  _requestUrl: string,
  response?: Response,
): Response {
  // A RELATIVE Location, deliberately. `new URL(location, requestUrl)` produced
  // `http://localhost:3100/` for a browser that had loaded `127.0.0.1` - Next
  // normalises the request URL to the configured host - and a redirect to a
  // different origin does not carry the cookies just set, so the sign-in landed
  // back on the form. A path cannot name the wrong host.
  const out = new Response(null, {
    status: 303,
    headers: { location },
  });
  for (const cookie of response?.headers.getSetCookie() ?? []) {
    out.headers.append('set-cookie', cookie);
  }
  return out;
}

/** 303 back to the sign-in screen with a translatable code and no credentials. */
export function redirectToLogin(requestUrl: string, code: string, step?: 'code'): Response {
  // Relative, for the same reason as `redirectWithSession`: the origin in a
  // Location has to be the one the reader is already on.
  const params = new URLSearchParams({ error: code });
  if (step) params.set('step', step);
  return new Response(null, { status: 303, headers: { location: `/login?${params.toString()}` } });
}

/** The cookie that carries a pending second-factor challenge between the two steps. */
export const CHALLENGE_COOKIE = 'pharmaos_login_challenge';

export function challengeCookie(challenge: string): string {
  // HttpOnly and short-lived: it is only good for the code that follows, and the
  // page that reads it is a form, not a script.
  return `${CHALLENGE_COOKIE}=${encodeURIComponent(challenge)}; Path=/login; HttpOnly; SameSite=Strict; Max-Age=300`;
}

export function clearedChallengeCookie(): string {
  return `${CHALLENGE_COOKIE}=; Path=/login; HttpOnly; SameSite=Strict; Max-Age=0`;
}
