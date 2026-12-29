/**
 * Security headers for the dashboard (ASVS 14.x).
 *
 * The API sets its own headers, but they only ever appear on API responses: the
 * HTML page is served by Next, so the page itself shipped with none. This module
 * is the single source for what the page sends, so the middleware, the config and
 * the tests all read the same rule.
 *
 * Two halves, because one of them needs a per-request value:
 *
 * - `staticHeaders()` is what never changes: nosniff, referrer policy, the
 *   permissions policy, frame-ancestors. next.config.ts sends it on every route,
 *   including the ones the middleware never sees (static assets).
 * - `contentSecurityPolicy(nonce)` needs a fresh nonce per document, so only the
 *   middleware can build it.
 *
 * HSTS is deliberately conditional. Sent over plain HTTP (a bare LAN install
 * before TLS is set up) it pins the browser to HTTPS for a year and locks the
 * pharmacy out of its own till, so it is only sent when the deployment declares
 * it terminates TLS in front of the app.
 */

export type Header = { key: string; value: string };

/** Set only when the deployment is genuinely behind TLS. */
export const HSTS_VALUE = 'max-age=31536000; includeSubDomains';

export const CSP_HEADER = 'Content-Security-Policy';

export function staticHeaders(options: { behindTls: boolean }): Header[] {
  const headers: Header[] = [
    // The page must not be sniffed into a type it did not declare.
    { key: 'X-Content-Type-Options', value: 'nosniff' },
    { key: 'Referrer-Policy', value: 'strict-origin-when-cross-origin' },
    // Nothing in a pharmacy till needs a camera, a microphone or a location fix.
    { key: 'Permissions-Policy', value: 'camera=(), microphone=(), geolocation=()' },
    // The dashboard is not embeddable: clickjacking a till is a cash-drawer bug.
    { key: 'X-Frame-Options', value: 'DENY' },
    { key: 'Cross-Origin-Opener-Policy', value: 'same-origin' },
  ];
  if (options.behindTls) {
    headers.push({ key: 'Strict-Transport-Security', value: HSTS_VALUE });
  }
  return headers;
}

/**
 * CSP for one document.
 *
 * `strict-dynamic` with a nonce means only the nonce-carrying script (and what it
 * loads) runs: a stray inline handler or an injected tag cannot execute even if it
 * reaches the HTML. `style-src` keeps 'unsafe-inline' because the app's styling
 * arrives as inline style attributes (React `style={{...}}` on the till screen and
 * the print sheet); scripts get no such exemption.
 *
 * connect-src allows the same-origin API proxy only, plus the local API origin in
 * development where the page is served from the dev server.
 */
export function contentSecurityPolicy(nonce: string, options: { dev: boolean }): string {
  const scriptSrc = options.dev
    ? `'self' 'nonce-${nonce}' 'strict-dynamic' 'unsafe-eval'`
    : `'self' 'nonce-${nonce}' 'strict-dynamic'`;
  const connectSrc = options.dev ? "'self' http://127.0.0.1:8000 ws: " : "'self'";
  return [
    "default-src 'self'",
    `script-src ${scriptSrc}`,
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self' data:",
    `connect-src ${connectSrc.trim()}`,
    "frame-ancestors 'none'",
    "form-action 'self'",
    "base-uri 'self'",
    "object-src 'none'",
  ].join('; ');
}

/** 16 random bytes, base64: the value a CSP nonce carries. */
export function makeNonce(bytes: Uint8Array): string {
  let binary = '';
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary);
}

/** True when the deployment says it terminates TLS in front of the app. */
export function behindTlsFromEnv(value: string | undefined): boolean {
  return value === '1' || value === 'true';
}
