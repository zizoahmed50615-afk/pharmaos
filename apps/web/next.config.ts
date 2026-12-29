import { execSync } from 'node:child_process';

import type { NextConfig } from 'next';

import { behindTlsFromEnv, staticHeaders } from './src/lib/security-headers';

// THE BUILD ID ANSWERS "WHICH SOURCE IS THIS?", AND NEXT'S DEFAULT CANNOT.
//
// Next generates `.next/BUILD_ID` at random when `generateBuildId` is absent, so the same commit built twice
// produced two different ids (`_TU8JCgJDM8u3yXaX8InW` and `6tLAurOHJIBjdprydd1m6` on 2026-12-19). Every pack
// and every manifest that quoted that id quoted a value that would have been different anyway - so a reader
// could not check "this frame came from this tree", only trust it.
//
// The id is now the commit, which makes it an anchor: two builds of one tree agree, two trees never do, and a
// build from a modified working copy says so rather than pretending to be the commit it sits on. Untracked
// files are ignored on purpose - build output is not source, and a `.next/` directory must not turn a clean
// tree into a dirty one.
function buildId(): string {
  try {
    const sha = execSync('git rev-parse HEAD', {
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'ignore'],
    }).trim();
    const dirty = execSync('git status --porcelain --untracked-files=no', {
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'ignore'],
    }).trim();
    return sha.slice(0, 12) + (dirty ? '-dirty' : '');
  } catch {
    // A tree with no git (a tarball, a packaged source drop) cannot name a commit, and inventing a random
    // id here would be the defect this function exists to remove. It says so instead.
    return 'nogit';
  }
}

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // THE BUILD ID AS A VALUE A SCREEN CAN PRINT. `generateBuildId` names the artefact; this inlines the
  // same string into the bundle, so /about can show the number a support call starts with without a
  // request, a permission or a network - a cashier on a till that cannot reach anything is exactly who
  // reads it out. `env` is inlined by Next at build time; nothing here is read at runtime.
  env: { NEXT_PUBLIC_BUILD_ID: buildId() },
  generateBuildId: async () => buildId(),
  // The device installer ships the standalone server with a bundled node.exe
  // (no Node on the pharmacy machine - installer M3): server.js + .next/static
  // + public, proxied API below. No effect on dev.
  output: 'standalone',
  // The local API listens on 127.0.0.1 only (CLAUDE.md security rule);
  // the browser/Electron renderer reaches it through this same-origin proxy,
  // keeping cookies first-party.
  async rewrites() {
    const apiBase = process.env.PHARMAOS_API_INTERNAL_URL ?? 'http://127.0.0.1:8000';
    return [{ source: '/api/v1/:path*', destination: `${apiBase}/api/v1/:path*` }];
  },
  // The headers that never change, on every route. The CSP needs a per-request
  // nonce and is set in middleware.ts instead; HSTS is only sent when the
  // deployment declares it terminates TLS (PHARMAOS_BEHIND_TLS=1), because
  // sending it over plain HTTP locks the till out of its own app for a year.
  async headers() {
    return [
      {
        source: '/:path*',
        headers: staticHeaders({
          behindTls: behindTlsFromEnv(process.env.PHARMAOS_BEHIND_TLS),
        }),
      },
    ];
  },
};

export default nextConfig;
