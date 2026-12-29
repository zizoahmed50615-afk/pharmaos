import {
  challengeCookie,
  redirectToLogin,
  redirectWithSession,
  submitPassword,
} from '@/lib/login-submit';

/**
 * POST /login/submit — the sign-in form's own target.
 *
 * This is what makes the form work with no JavaScript: the browser posts the
 * two fields here, this handler asks the API, and the answer is either a 303 to
 * the app carrying the session cookies or a 303 back to the form carrying a
 * code. A code is a code, never a message and never a credential: the screen
 * translates it, and nothing secret goes in the URL.
 */
export async function POST(request: Request): Promise<Response> {
  const form = await request.formData();
  const username = String(form.get('username') ?? '').trim();
  const password = String(form.get('password') ?? '');
  if (!username || !password) {
    return redirectToLogin(request.url, 'E-AUTH-001');
  }

  const outcome = await submitPassword(username, password);
  if (outcome.kind === 'error') {
    return redirectToLogin(request.url, outcome.code);
  }
  if (outcome.kind === 'challenge') {
    // Two steps, because the second factor is a real one. The challenge travels
    // in an httpOnly cookie and the code page reads it server-side, so it never
    // appears in a URL a log would keep.
    const url = new URL('/login/code', request.url);
    return new Response(null, {
      status: 303,
      headers: {
        location: url.toString(),
        'set-cookie': challengeCookie(outcome.challenge),
      },
    });
  }
  return redirectWithSession('/', request.url, outcome.response);
}
