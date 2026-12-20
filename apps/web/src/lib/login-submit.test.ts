import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  CHALLENGE_COOKIE,
  challengeCookie,
  redirectToLogin,
  redirectWithSession,
  submitCode,
  submitPassword,
} from './login-submit';

/**
 * The server half of the sign-in form.
 *
 * The property under test is not "it calls the API": it is that the credentials
 * travel in a POST body, that the session cookies the API issues are the ones
 * the browser ends up with, and that a failure comes back as a code in a
 * redirect - never as a message and never as a credential in a URL.
 */

const jsonResponse = (status: number, body: unknown, cookies: string[] = []) => {
  const headers = new Headers({ 'content-type': 'application/json' });
  // One header per cookie, the way the API answers: a single comma-joined value is
  // not the same thing and `getSetCookie` reads it as one cookie.
  for (const cookie of cookies) headers.append('set-cookie', cookie);
  return new Response(JSON.stringify(body), { status, headers });
};

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('submitPassword', () => {
  it('posts the two fields as JSON and keeps the API session cookies', async () => {
    const fetchMock = vi.fn(async () =>
      jsonResponse(200, { success: true, data: { user: { id: 'u1' }, csrf_token: 'c' } }, [
        'pharmaos_access=a; Path=/; HttpOnly',
        'pharmaos_refresh=r; Path=/; HttpOnly',
        'pharmaos_csrf=c; Path=/',
      ]),
    );
    vi.stubGlobal('fetch', fetchMock);

    const outcome = await submitPassword('owner', 'secret');
    expect(outcome.kind).toBe('session');

    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toContain('/api/v1/auth/login');
    expect(init.method).toBe('POST');
    // THE BODY, NOT THE URL. This is the defect the form's method="post" exists for.
    expect(String(init.body)).toContain('"password":"secret"');
    expect(url).not.toContain('secret');

    if (outcome.kind !== 'session') throw new Error('unreachable');
    const forwarded = outcome.response.headers.getSetCookie();
    expect(forwarded).toHaveLength(3);
    expect(forwarded.join('\n')).toContain('pharmaos_access=a');
  });

  it('answers a second factor with a challenge, not a session', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        jsonResponse(200, { success: true, data: { totp_required: true, challenge: 'ch-1' } }),
      ),
    );
    const outcome = await submitPassword('owner', 'secret');
    expect(outcome).toEqual({ kind: 'challenge', challenge: 'ch-1' });
  });

  it('carries the API error code through, and an unreachable API is a service error', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => jsonResponse(401, { success: false, error: { code: 'E-AUTH-001' } })),
    );
    expect(await submitPassword('owner', 'wrong')).toEqual({ kind: 'error', code: 'E-AUTH-001' });

    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new Error('ECONNREFUSED');
      }),
    );
    expect(await submitPassword('owner', 'secret')).toEqual({ kind: 'error', code: 'E-SYS-001' });
  });
});

describe('submitCode', () => {
  it('verifies the code against the challenge it was given', async () => {
    const fetchMock = vi.fn(async () => jsonResponse(200, { success: true, data: { user: {} } }));
    vi.stubGlobal('fetch', fetchMock);
    const outcome = await submitCode('ch-1', '123456');
    expect(outcome.kind).toBe('session');
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toContain('/api/v1/auth/totp/verify');
    expect(String(init.body)).toContain('"challenge":"ch-1"');
  });
});

describe('redirects', () => {
  it('sends a failed sign-in back to the form with a code, never with the credentials', () => {
    const response = redirectToLogin('http://till.local:3100/login/submit', 'E-AUTH-001');
    expect(response.status).toBe(303);
    const location = response.headers.get('location') ?? '';
    // Relative on purpose: an absolute Location built from the request named the
    // wrong host and dropped the cookies just set.
    expect(location).toBe('/login?error=E-AUTH-001');
  });

  it('keeps the challenge out of the URL and in an httpOnly cookie', () => {
    const cookie = challengeCookie('ch-1');
    expect(cookie.startsWith(`${CHALLENGE_COOKIE}=ch-1`)).toBe(true);
    expect(cookie).toContain('HttpOnly');
    expect(cookie).toContain('Path=/login');
  });

  it('moves the API cookies onto the redirect that follows a successful sign-in', () => {
    const apiResponse = new Response(null, {
      status: 200,
      headers: { 'set-cookie': 'pharmaos_access=a; Path=/; HttpOnly' },
    });
    const response = redirectWithSession('/', 'http://till.local:3100/login/submit', apiResponse);
    expect(response.status).toBe(303);
    expect(response.headers.get('location')).toBe('/');
    expect(response.headers.getSetCookie()).toEqual(['pharmaos_access=a; Path=/; HttpOnly']);
  });
});
