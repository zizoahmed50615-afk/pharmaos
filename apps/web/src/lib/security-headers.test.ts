import { describe, expect, it } from 'vitest';

import {
  HSTS_VALUE,
  behindTlsFromEnv,
  contentSecurityPolicy,
  makeNonce,
  staticHeaders,
} from './security-headers';

const value = (headers: { key: string; value: string }[], key: string) =>
  headers.find((h) => h.key === key)?.value;

describe('static security headers', () => {
  it('sends nosniff, a referrer policy, the permissions policy and no framing', () => {
    const headers = staticHeaders({ behindTls: false });
    expect(value(headers, 'X-Content-Type-Options')).toBe('nosniff');
    expect(value(headers, 'Referrer-Policy')).toBe('strict-origin-when-cross-origin');
    expect(value(headers, 'Permissions-Policy')).toBe('camera=(), microphone=(), geolocation=()');
    expect(value(headers, 'X-Frame-Options')).toBe('DENY');
  });

  it('does not pin HSTS unless the deployment terminates TLS', () => {
    expect(value(staticHeaders({ behindTls: false }), 'Strict-Transport-Security')).toBeUndefined();
    expect(value(staticHeaders({ behindTls: true }), 'Strict-Transport-Security')).toBe(HSTS_VALUE);
  });

  it('reads the TLS declaration only from an explicit opt-in', () => {
    expect(behindTlsFromEnv('1')).toBe(true);
    expect(behindTlsFromEnv('true')).toBe(true);
    expect(behindTlsFromEnv(undefined)).toBe(false);
    expect(behindTlsFromEnv('0')).toBe(false);
    expect(behindTlsFromEnv('yes')).toBe(false);
  });
});

describe('content security policy', () => {
  it('pins scripts to the request nonce with strict-dynamic', () => {
    const csp = contentSecurityPolicy('abc123', { dev: false });
    expect(csp).toContain("script-src 'self' 'nonce-abc123' 'strict-dynamic'");
    expect(csp).not.toContain('unsafe-eval');
    expect(csp).not.toContain("script-src 'unsafe-inline'");
  });

  it('refuses framing, objects, form posts elsewhere and a rewritten base', () => {
    const csp = contentSecurityPolicy('n', { dev: false });
    expect(csp).toContain("frame-ancestors 'none'");
    expect(csp).toContain("object-src 'none'");
    expect(csp).toContain("form-action 'self'");
    expect(csp).toContain("base-uri 'self'");
  });

  it('allows inline styles (the till and the print sheet use style attributes)', () => {
    expect(contentSecurityPolicy('n', { dev: false })).toContain(
      "style-src 'self' 'unsafe-inline'",
    );
  });

  it('keeps the dev server usable and production tight', () => {
    expect(contentSecurityPolicy('n', { dev: true })).toContain("'unsafe-eval'");
    expect(contentSecurityPolicy('n', { dev: true })).toContain('http://127.0.0.1:8000');
    expect(contentSecurityPolicy('n', { dev: false })).toContain("connect-src 'self'");
  });

  it('produces a nonce from 16 bytes and a different one each time', () => {
    const a = makeNonce(new Uint8Array(16).fill(1));
    const b = makeNonce(new Uint8Array(16).fill(2));
    expect(a).not.toBe(b);
    expect(a).toMatch(/^[A-Za-z0-9+/]+=*$/);
    expect(a.length).toBeGreaterThanOrEqual(22);
  });
});
