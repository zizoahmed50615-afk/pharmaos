/**
 * The ceiling on a DevTools port, proved against a port that never answers.
 *
 * On 31 Dec 2026 the contrast sweep hung for 45 minutes and was killed by the workflow's own
 * ceiling: sweep 1 of 5 finished normally, then the first line of sweep 2 printed and nothing
 * followed. The wait was one `fetch` on `http://127.0.0.1:<port>/json/list` inside `attach()` -
 * `fetch` has no default timeout, so a port that accepted the connection and never answered left
 * the await pending for ever and the poll loop never reached its next poll, its next attempt, or
 * any ceiling of its own.
 *
 * `harness/net.mjs` bounds that fetch. This file is the proof that does not depend on anyone
 * remembering to run a stalled port by hand: a real server accepts and never answers, and the
 * bounded fetch rejects inside about one poll while a plain fetch on the same port is still
 * pending. The second half matters as much as the first - a test that only asserted "it rejects"
 * would pass against a port that was simply closed.
 */
import { createServer, type Server, type Socket } from 'node:net';

import { afterAll, beforeAll, describe, expect, it } from 'vitest';

import { ATTACH_FETCH_TIMEOUT_MS, attachFetch } from '../../harness/net.mjs';

/** A port that accepts every connection and answers none of them. */
const blackHole = (): Promise<{ server: Server; port: number }> =>
  new Promise((resolve) => {
    const sockets: Socket[] = [];
    const server = createServer((socket) => {
      sockets.push(socket); // accepted, never written to, never ended
    });
    server.on('close', () => sockets.forEach((socket) => socket.destroy()));
    server.listen(0, '127.0.0.1', () => {
      const address = server.address();
      if (address === null || typeof address === 'string') throw new Error('no port');
      resolve({ server, port: address.port });
    });
  });

describe('a DevTools port that never answers', () => {
  let server: Server;
  let port: number;

  beforeAll(async () => {
    ({ server, port } = await blackHole());
  });

  afterAll(() => {
    server.close();
  });

  it('is not answered by a plain fetch inside a second - the reason the timeout exists', async () => {
    const settled = await Promise.race([
      fetch(`http://127.0.0.1:${port}/json/list`).then(() => 'settled'),
      new Promise((resolve) => setTimeout(() => resolve('still pending'), 1000)),
    ]);
    expect(settled).toBe('still pending');
  });

  // AN EXPLICIT BUDGET, so a slow machine fails on this test's own assertion rather than on
  // vitest's 5000ms default: a red for the wrong cause is a red nobody can read. The bound that
  // matters is the elapsed check inside, which is measured against ATTACH_FETCH_TIMEOUT_MS.
  it('is abandoned by attachFetch in about one poll, and says so by rejecting', { timeout: 20000 }, async () => {
    const startedAt = Date.now();
    await expect(attachFetch(`http://127.0.0.1:${port}/json/list`)).rejects.toThrow();
    const elapsed = Date.now() - startedAt;
    expect(elapsed).toBeGreaterThanOrEqual(ATTACH_FETCH_TIMEOUT_MS - 100);
    expect(elapsed).toBeLessThan(ATTACH_FETCH_TIMEOUT_MS + 1000);
  });

  it('lets a gate finish its poll loop instead of hanging it', { timeout: 20000 }, async () => {
    // The shape every harness gate uses: poll a few times, sleep between polls, give up and print
    // its own line. Before the timeout this loop never advanced past its first await.
    const POLLS = 5;
    const POLL_MS = 20;
    const startedAt = Date.now();
    let attached = false;
    for (let i = 0; i < POLLS && !attached; i += 1) {
      try {
        const list = (await attachFetch(`http://127.0.0.1:${port}/json/list`)) as Response;
        attached = list.ok;
      } catch {
        // not listening yet - exactly what a gate treats as "try again"
      }
      await new Promise((resolve) => setTimeout(resolve, POLL_MS));
    }
    const elapsed = Date.now() - startedAt;
    expect(attached).toBe(false);
    // Five polls against a port that never answers cost five timeouts, not forever.
    expect(elapsed).toBeLessThan(POLLS * (ATTACH_FETCH_TIMEOUT_MS + POLL_MS) + 2000);
  });
});
