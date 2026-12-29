import { cookies } from 'next/headers';

import {
  CHALLENGE_COOKIE,
  redirectToLogin,
  redirectWithSession,
  submitCode,
} from '@/lib/login-submit';

/**
 * POST /login/submit/code — the second step of a no-JavaScript sign-in.
 *
 * The challenge is read from its httpOnly cookie rather than from a hidden
 * field, so a page that has been open a while cannot be replayed with a
 * challenge someone else supplied.
 */
export async function POST(request: Request): Promise<Response> {
  const jar = await cookies();
  const challenge = jar.get(CHALLENGE_COOKIE)?.value ?? '';
  const form = await request.formData();
  const code = String(form.get('code') ?? '').trim();
  if (!challenge) {
    return redirectToLogin(request.url, 'E-AUTH-002');
  }
  if (!code) {
    return redirectToLogin(request.url, 'E-AUTH-002', 'code');
  }

  const outcome = await submitCode(decodeURIComponent(challenge), code);
  if (outcome.kind === 'error') {
    return redirectToLogin(request.url, outcome.code, 'code');
  }
  if (outcome.kind === 'challenge') {
    // The API asked for a second factor twice: nothing here can satisfy that.
    return redirectToLogin(request.url, 'E-AUTH-002');
  }
  return redirectWithSession('/', request.url, outcome.response);
}
