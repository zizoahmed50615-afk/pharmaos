/**
 * The retry key after a reload, for the four mutations that could post twice.
 *
 * WHAT THESE TESTS ARE FOR. The defect is a lifecycle, not a value: the key lived in module state
 * only, so a reload lost it and the retry of an unanswered request went out under a fresh key -
 * a second credit note, a second exchange, a second debt collection, a second cash movement. So
 * the assertions are about surviving a reload, and each of the four routes is exercised through
 * its real client function, because the gap was per-route: the sale carried its key on a
 * persisted attempt and these four carried it nowhere.
 *
 * The lost response is modelled the only way a client can see one: the request leaves and the
 * promise rejects, so the client cannot tell whether the server recorded it. That is the case
 * where reusing the key is the only safe move.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { StorageLike } from '@/lib/cart-persistence';
import {
  collectDebt,
  createExchange,
  createReturn,
  recordCashMovement,
} from '@/lib/api';
import {
  __useStorageForTests,
  clearAllIdempotencyKeys,
  clearIdempotencyKey,
  idempotencyKeyFor,
  IDEMPOTENCY_STORAGE_KEY,
} from '@/lib/idempotency';

function memory(): StorageLike & { data: Record<string, string> } {
  const data: Record<string, string> = {};
  return {
    data,
    getItem: (k) => (k in data ? data[k]! : null),
    setItem: (k, v) => {
      data[k] = v;
    },
    removeItem: (k) => {
      delete data[k];
    },
  };
}

const throwing: StorageLike = {
  getItem: () => {
    throw new Error('storage disabled');
  },
  setItem: () => {
    throw new Error('quota exceeded');
  },
  removeItem: () => {
    throw new Error('storage disabled');
  },
};

/** A reload, as the browser does it: the session's copy dies, the device's storage does not. */
function reload(store: StorageLike): void {
  __useStorageForTests(store);
}

interface Seen {
  url: string;
  key: string | null;
}

function stubFetch(respond: () => Response): Seen[] {
  const seen: Seen[] = [];
  const mock = vi.fn(async (url: string, init: RequestInit) => {
    seen.push({ url: String(url), key: new Headers(init.headers).get('Idempotency-Key') });
    return respond();
  });
  vi.stubGlobal('fetch', mock);
  return seen;
}

function ok(data: unknown = { id: 'doc-1' }): Response {
  return new Response(JSON.stringify({ success: true, data }), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  });
}

/** The response never arrives: the server may or may not have recorded the request. */
function lost(): Response {
  throw new Error('socket hang up');
}

let seq = 0;
const newId = () => `key-${String(++seq).padStart(8, '0')}`;

beforeEach(() => {
  __useStorageForTests(null);
  clearAllIdempotencyKeys();
  seq = 0;
});

afterEach(() => {
  vi.unstubAllGlobals();
  __useStorageForTests(null);
  clearAllIdempotencyKeys();
});

describe('the key on the device', () => {
  it('is the same key for the same request after a reload', () => {
    const store = memory();
    __useStorageForTests(store);
    const first = idempotencyKeyFor('POST /api/v1/returns', '{"a":1}', newId);
    expect(store.data[IDEMPOTENCY_STORAGE_KEY]).toContain(first);
    reload(store);
    expect(idempotencyKeyFor('POST /api/v1/returns', '{"a":1}', newId)).toBe(first);
  });

  it('is a new key after a reload when the request content changed', () => {
    const store = memory();
    __useStorageForTests(store);
    const first = idempotencyKeyFor('POST /api/v1/returns', '{"a":1}', newId);
    reload(store);
    expect(idempotencyKeyFor('POST /api/v1/returns', '{"a":2}', newId)).not.toBe(first);
  });

  it('is not replayed after a reload once the request landed', () => {
    const store = memory();
    __useStorageForTests(store);
    const first = idempotencyKeyFor('POST /api/v1/returns', '{"a":1}', newId);
    clearIdempotencyKey('POST /api/v1/returns');
    expect(store.data[IDEMPOTENCY_STORAGE_KEY] ?? '').not.toContain(first);
    reload(store);
    expect(idempotencyKeyFor('POST /api/v1/returns', '{"a":1}', newId)).not.toBe(first);
  });

  it('still mints keys when the device refuses to store anything', () => {
    __useStorageForTests(throwing);
    const first = idempotencyKeyFor('POST /api/v1/returns', '{"a":1}', newId);
    expect(first).toBeTruthy();
    // The session still holds it, so a double click in one page life is still one attempt.
    expect(idempotencyKeyFor('POST /api/v1/returns', '{"a":1}', newId)).toBe(first);
  });
});

const cases: Array<{ name: string; call: () => Promise<unknown> }> = [
  {
    name: 'createReturn',
    call: () =>
      createReturn({
        original_invoice_id: 'inv-1',
        lines: [{ invoice_item_id: 'line-1', quantity: '1', condition: 'sound' }],
        refund_method: 'cash',
      }),
  },
  {
    name: 'createExchange',
    call: () =>
      createExchange({
        branch_id: 'b1',
        original_invoice_id: 'inv-1',
        return_lines: [{ invoice_item_id: 'line-1', quantity: '1', condition: 'sound' }],
        new_lines: [],
        payments: [{ method: 'cash', amount: null }],
        refund_method: 'cash',
      }),
  },
  {
    name: 'collectDebt',
    call: () => collectDebt('cust-1', { branch_id: 'b1', amount: '50.00', method: 'cash' }),
  },
  {
    name: 'recordCashMovement',
    call: () =>
      recordCashMovement('sess-1', { direction: 'in', amount: '50.00', reason_code: 'float' }),
  },
];

describe.each(cases)('$name after a lost response', ({ call }) => {
  it('retries under the same key once the tab has reloaded', async () => {
    const store = memory();
    __useStorageForTests(store);
    const before = stubFetch(lost);
    await expect(call()).rejects.toBeTruthy();
    expect(before).toHaveLength(1);
    // The key is on the DEVICE, not just in the module: the reload below drops the module's copy.
    expect(store.data[IDEMPOTENCY_STORAGE_KEY] ?? '').toContain(before[0]?.key ?? 'no-key');
    reload(store);
    const after = stubFetch(ok);
    await call();
    expect(after).toHaveLength(1);
    expect(after[0]?.key).toBeTruthy();
    // The retry is the SAME request: one document on the server, not two.
    expect(after[0]?.key).toBe(before[0]?.key);
  });

  it('mints a new key once the request has landed', async () => {
    const store = memory();
    __useStorageForTests(store);
    const first = stubFetch(ok);
    await call();
    reload(store);
    const second = stubFetch(ok);
    await call();
    expect(first[0]?.key).toBeTruthy();
    expect(second[0]?.key).not.toBe(first[0]?.key);
  });
});
