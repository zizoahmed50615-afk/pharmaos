import { NextResponse, type NextRequest } from 'next/server';

import {
  CSP_HEADER,
  behindTlsFromEnv,
  contentSecurityPolicy,
  makeNonce,
  staticHeaders,
} from './src/lib/security-headers';

/**
 * Per-request CSP.
 *
 * A nonce has to be different for every document, so it cannot live in
 * next.config.ts. Next reads the nonce out of this header and stamps it onto its
 * own script tags, which is what makes `strict-dynamic` work without loosening
 * script-src. The static headers are added here too, so a response that passes
 * through the middleware carries the whole set in one place.
 */
export function middleware(request: NextRequest): NextResponse {
  const nonce = makeNonce(crypto.getRandomValues(new Uint8Array(16)));
  const csp = contentSecurityPolicy(nonce, { dev: process.env.NODE_ENV !== 'production' });

  const requestHeaders = new Headers(request.headers);
  requestHeaders.set('x-nonce', nonce);
  requestHeaders.set(CSP_HEADER, csp);

  const response = NextResponse.next({ request: { headers: requestHeaders } });
  response.headers.set(CSP_HEADER, csp);
  for (const header of staticHeaders({
    behindTls: behindTlsFromEnv(process.env.PHARMAOS_BEHIND_TLS),
  })) {
    response.headers.set(header.key, header.value);
  }
  return response;
}

export const config = {
  // Documents only. API proxying, static chunks and images are not HTML and do
  // not need a nonce; next.config.ts still sends the static set on them.
  matcher: ['/((?!api/v1|_next/static|_next/image|brand|favicon.ico).*)'],
};
