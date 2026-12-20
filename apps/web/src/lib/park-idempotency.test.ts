import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { createPosSale, parkSale } from '@/lib/api';
import { clearAllIdempotencyKeys } from '@/lib/idempotency';

// F-12: parking failed with a 400 E-IDM-001 on every attempt because the request carried no
// Idempotency-Key, and the screen closed as if it had worked. The key now comes from apiFetch
// for every mutating request, and its scope is the route - so what these tests pin down is
// that the header goes on the wire, that a retry after a failed attempt replays instead of
// minting a second key, that a landed park is not replayed, and that a park and a sale can
// never share a key even when their payloads are identical.
const parkInput = {
  branch_id: 'b1',
  cart: { lines: [], customer: null },
  label: null,
  customer_id: null,
  expected_total: '0.00',
  currency_code: 'EGP',
};

const saleInput = {
  branch_id: 'b1',
  lines: [],
  payment_method: 'cash' as const,
  tendered: '0.00',
};

interface Seen {
  url: string;
  headers: Headers;
  body: string;
}

function stubFetch(respond: () => Response): Seen[] {
  const seen: Seen[] = [];
  const mock = vi.fn(async (url: string, init: RequestInit) => {
    seen.push({
      url: String(url),
      headers: new Headers(init.headers),
      body: typeof init.body === 'string' ? init.body : '',
    });
    return respond();
  });
  vi.stubGlobal('fetch', mock);
  return seen;
}

function ok(data: unknown = { id: 'p1' }): Response {
  return new Response(JSON.stringify({ success: true, data }), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  });
}

function refused(): Response {
  return new Response(
    JSON.stringify({ success: false, error: { code: 'E-IDM-001', message: 'no key' } }),
    {
      status: 400,
      headers: { 'Content-Type': 'application/json' },
    },
  );
}

beforeEach(() => {
  clearAllIdempotencyKeys();
});

afterEach(() => {
  vi.unstubAllGlobals();
  clearAllIdempotencyKeys();
});

describe('parkSale', () => {
  it('sends an Idempotency-Key header', async () => {
    const seen = stubFetch(ok);
    await parkSale(parkInput);
    expect(seen).toHaveLength(1);
    const key = seen[0]?.headers.get('Idempotency-Key');
    expect(key).toBeTruthy();
    expect((key ?? '').length).toBeGreaterThan(8);
  });

  it('does not also put idempotency_key in the body, because the server takes the body over the header', async () => {
    const seen = stubFetch(ok);
    await parkSale(parkInput);
    const body = JSON.parse(seen[0]?.body ?? '{}') as Record<string, unknown>;
    expect(body).not.toHaveProperty('idempotency_key');
    expect(seen[0]?.headers.get('Idempotency-Key')).toBeTruthy();
  });

  it('sends the same key when the attempt did not land, so the retry replays', async () => {
    const seen = stubFetch(refused);
    await expect(parkSale(parkInput)).rejects.toThrow();
    await expect(parkSale(parkInput)).rejects.toThrow();
    expect(seen).toHaveLength(2);
    const first = seen[0]?.headers.get('Idempotency-Key');
    expect(first).toBeTruthy();
    expect(seen[1]?.headers.get('Idempotency-Key')).toBe(first);
  });

  it('mints a new key for the next identical park once one has landed', async () => {
    const seen = stubFetch(ok);
    await parkSale(parkInput);
    await parkSale(parkInput);
    const first = seen[0]?.headers.get('Idempotency-Key');
    const second = seen[1]?.headers.get('Idempotency-Key');
    expect(first).toBeTruthy();
    expect(second).toBeTruthy();
    expect(second).not.toBe(first);
  });

  it('never shares a key with a sale, because the scope is the route', async () => {
    const seen = stubFetch(ok);
    await parkSale(parkInput);
    await createPosSale(saleInput);
    const parkKey = seen[0]?.headers.get('Idempotency-Key');
    const saleKey = seen[1]?.headers.get('Idempotency-Key');
    expect(parkKey).toBeTruthy();
    expect(saleKey).toBeTruthy();
    expect(parkKey).not.toBe(saleKey);
  });
});
