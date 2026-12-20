/**
 * The counter read (plan item 18). What matters here is the boundary: a
 * missing endpoint or a body without a count must REJECT. If either resolved
 * to 0, the badge would print a confident zero over a broken read.
 */

import { afterEach, describe, expect, it, vi } from 'vitest';

import { ApiRequestError, getCounterCount } from './api';

const reply = (status: number, body: unknown) =>
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => new Response(JSON.stringify(body), { status })),
  );

describe('getCounterCount', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('home.counter-read-returns-the-number: a good answer is the count', async () => {
    reply(200, { success: true, data: { count: 7 } });
    await expect(getCounterCount('/api/v1/sales/counters/pending')).resolves.toBe(7);
  });

  it('home.counter-read-404-rejects: a missing endpoint is an error, never a zero', async () => {
    reply(404, { success: false, error: { code: 'E-SYS-404', message: 'Not Found' } });
    await expect(getCounterCount('/api/v1/sales/counters/pending')).rejects.toBeInstanceOf(
      ApiRequestError,
    );
  });

  it('home.counter-read-without-a-count-rejects: a 200 with no count is not a zero either', async () => {
    reply(200, { success: true, data: {} });
    await expect(getCounterCount('/api/v1/inventory/counters/expired')).rejects.toBeInstanceOf(
      ApiRequestError,
    );
  });
});
