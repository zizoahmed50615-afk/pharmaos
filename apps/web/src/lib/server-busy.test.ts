/**
 * A busy server mid-sale: what the screen decides, and what it sends.
 *
 * THE DEFECT. `POST /pos/sale` answering 503 reached the cashier as the generic sentence, from a
 * toast that was gone in three seconds - no word about when the server would answer, no word about
 * the basket, no second attempt, although the API had sent `Retry-After` and the route carries an
 * idempotency key. The four things a cashier needs are asserted here, one at a time:
 *
 *   1. the busy case is recognised only for a 503 that dates itself (and never for 401/403/409/500);
 *   2. the sentence's figure comes from the header, and is dropped when it is too long to be useful;
 *   3. exactly one retry, after the delay, and it is the SAME request - the same Idempotency-Key on
 *      the wire, so a server that already committed the invoice answers with it instead of a second
 *      one;
 *   4. a 500 keeps the existing path: one call, no busy state, the error thrown unchanged.
 *
 * The key assertions run through the real `apiFetch` and a stubbed `fetch`, not a hand-made error,
 * because the fact under test is what the client puts on the wire - a test that constructs the
 * second request itself could not tell a shared key from a fresh one.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { ApiRequestError, apiFetch, createPosSale, retryAfterSeconds } from './api';
import { clearAllIdempotencyKeys } from './idempotency';
import { BUSY_RETRY_MAX_SECONDS, serverBusy, submitSaleWithOneRetry } from './server-busy';

const SALE = {
  branch_id: 'b1',
  lines: [{ medication_id: 'm1', packaging_id: 'p1', quantity: '1' }],
  payment_method: 'cash' as const,
  tendered: '50',
};

const envelope = (body: unknown) =>
  new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  });

const busyResponse = (seconds: number | null) =>
  new Response(
    JSON.stringify({
      success: false,
      error: {
        code: 'E-BKP-005',
        message: 'The system is temporarily unavailable for maintenance.',
      },
    }),
    {
      status: 503,
      headers: {
        'Content-Type': 'application/json',
        ...(seconds === null ? {} : { 'Retry-After': String(seconds) }),
      },
    },
  );

const invoice = (number: string) => ({
  success: true,
  data: {
    invoice_id: `inv-${number}`,
    invoice_number: number,
    currency_code: 'EGP',
    subtotal: '50.00',
    discount_amount: '0.00',
    tax_amount: '0.00',
    total: '50.00',
    points_redeemed: 0,
    payment_method: 'cash',
    tendered_amount: '50.00',
    change_amount: '0.00',
    cash_session_id: null,
    customer_id: null,
    points_earned: null,
    items: [],
  },
});

beforeEach(() => {
  clearAllIdempotencyKeys();
});

afterEach(() => {
  vi.unstubAllGlobals();
  clearAllIdempotencyKeys();
});

describe('retryAfterSeconds', () => {
  it('reads the delay the maintenance gate sends', () => {
    expect(retryAfterSeconds('2')).toBe(2);
    expect(retryAfterSeconds(' 5 ')).toBe(5);
  });

  it('reads the HTTP-date form the standard also allows', () => {
    const now = Date.parse('2026-12-21T10:00:00Z');
    expect(retryAfterSeconds('Mon, 21 Dec 2026 10:00:30 GMT', now)).toBe(30);
  });

  it('answers null for a header it cannot read, rather than inventing a wait', () => {
    expect(retryAfterSeconds(null)).toBeNull();
    expect(retryAfterSeconds('')).toBeNull();
    expect(retryAfterSeconds('soon')).toBeNull();
  });
});

describe('serverBusy', () => {
  const failure = (status: number, retryAfter: number | null) =>
    new ApiRequestError('E-BKP-005', 'unavailable', undefined, status, retryAfter);

  it('is the busy case for a 503 that dates itself, and carries the wait', () => {
    expect(serverBusy(failure(503, 2))).toEqual({
      retryAfterSeconds: 2,
      retryDelayMs: 2000,
      shownSeconds: 2,
    });
  });

  it('does not hold the cashier for a wait longer than a sale, but still names it', () => {
    // 45 seconds: past the point where the screen sits on a spinner (the retry is dropped), still
    // short enough that the figure is worth printing.
    const busy = serverBusy(failure(503, BUSY_RETRY_MAX_SECONDS + 15));
    expect(busy?.retryDelayMs).toBeNull();
    expect(busy?.shownSeconds).toBe(45);
  });

  it('drops the figure once it stops being useful, and keeps the state', () => {
    const busy = serverBusy(failure(503, 12 * 60));
    expect(busy?.shownSeconds).toBeNull();
    expect(busy?.retryAfterSeconds).toBe(720);
  });

  it('leaves a 503 with no Retry-After to the existing path', () => {
    // The database answering after it died: the API has no idea when it will be back.
    expect(serverBusy(failure(503, null))).toBeNull();
  });

  it('leaves every other status alone', () => {
    for (const status of [400, 401, 403, 409, 422, 500]) {
      expect(serverBusy(failure(status, 2))).toBeNull();
    }
    expect(serverBusy(new ApiRequestError('E-SYS-001', 'Local service unreachable.'))).toBeNull();
    expect(serverBusy(new Error('boom'))).toBeNull();
  });
});

describe('submitSaleWithOneRetry', () => {
  it('retries once, after the delay the server asked for, with the same idempotency key', async () => {
    const calls: Array<{ url: string; init: RequestInit }> = [];
    let attempt = 0;
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init: RequestInit) => {
        calls.push({ url, init });
        attempt += 1;
        // The first attempt meets the maintenance gate; the second is the invoice the server
        // already had - the same document, because the key is the same.
        return attempt === 1 ? busyResponse(2) : envelope(invoice('INV-20261221-0007'));
      }),
    );

    const waits: number[] = [];
    const states: Array<{ seconds: number | null; retryArmed: boolean } | null> = [];
    const result = await submitSaleWithOneRetry(() => createPosSale(SALE), {
      onBusy: (state) => states.push(state),
      wait: async (ms) => {
        waits.push(ms);
      },
    });

    expect(result.invoice_number).toBe('INV-20261221-0007');
    expect(calls).toHaveLength(2);
    expect(calls.every((call) => call.url === '/api/v1/pos/sale')).toBe(true);
    // THE SAME KEY, NOT MERELY A KEY. Two requests with two keys are two sales, and the retry
    // exists precisely to be the first one again.
    const keys = calls.map((call) => new Headers(call.init.headers).get('Idempotency-Key'));
    expect(keys[0]).toMatch(/^[0-9a-f-]{36}$/);
    expect(keys[1]).toBe(keys[0]);
    // ...and the same body, so the key could not have been re-minted from different content.
    expect(calls[1]!.init.body).toBe(calls[0]!.init.body);
    expect(waits).toEqual([2000]);
    // The state says what to show while the retry is in flight, then that it has ended.
    expect(states).toEqual([{ seconds: 2, retryArmed: true }, null]);
  });

  it('reports the spent retry when the second attempt is busy too, and does not try a third time', async () => {
    const fetchStub = vi.fn(async () => busyResponse(3));
    vi.stubGlobal('fetch', fetchStub);

    const states: Array<{ seconds: number | null; retryArmed: boolean } | null> = [];
    await expect(
      submitSaleWithOneRetry(() => createPosSale(SALE), {
        onBusy: (state) => states.push(state),
        wait: async () => {},
      }),
    ).rejects.toMatchObject({ status: 503 });

    expect(fetchStub).toHaveBeenCalledTimes(2);
    expect(states).toEqual([
      { seconds: 3, retryArmed: true },
      { seconds: 3, retryArmed: false },
    ]);
  });

  it('a 500 keeps the existing path: one call, no busy state, the error unchanged', async () => {
    const fetchStub = vi.fn(
      async () =>
        new Response(
          JSON.stringify({ success: false, error: { code: 'E-SYS-999', message: 'Boom.' } }),
          { status: 500, headers: { 'Content-Type': 'application/json' } },
        ),
    );
    vi.stubGlobal('fetch', fetchStub);

    const states: Array<{ seconds: number | null; retryArmed: boolean } | null> = [];
    await expect(
      submitSaleWithOneRetry(() => createPosSale(SALE), {
        onBusy: (state) => states.push(state),
        wait: async () => {
          throw new Error('a 500 must not be retried');
        },
      }),
    ).rejects.toMatchObject({ code: 'E-SYS-999', status: 500 });

    expect(fetchStub).toHaveBeenCalledTimes(1);
    expect(states).toEqual([]);
  });

  it('a busy 503 with no Retry-After is not retried and is not shown as the busy state', async () => {
    const fetchStub = vi.fn(async () => busyResponse(null));
    vi.stubGlobal('fetch', fetchStub);

    const states: Array<{ seconds: number | null; retryArmed: boolean } | null> = [];
    await expect(
      submitSaleWithOneRetry(() => createPosSale(SALE), {
        onBusy: (state) => states.push(state),
        wait: async () => {
          throw new Error('an undated 503 must not be retried');
        },
      }),
    ).rejects.toMatchObject({ code: 'E-BKP-005', status: 503 });

    expect(fetchStub).toHaveBeenCalledTimes(1);
    expect(states).toEqual([]);
  });
});

describe('apiFetch carries the status and the header', () => {
  it('keeps both on the thrown error, so a screen can tell a busy server from a wrong request', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => busyResponse(7)),
    );
    await expect(
      apiFetch('/api/v1/pos/sale', { method: 'POST', body: '{}' }),
    ).rejects.toMatchObject({
      code: 'E-BKP-005',
      status: 503,
      retryAfterSeconds: 7,
    });
  });
});
