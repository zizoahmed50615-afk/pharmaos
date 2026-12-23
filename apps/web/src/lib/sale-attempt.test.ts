/**
 * The sale attempt: one key per attempt, kept on the device, retired by a result.
 *
 * WHAT THESE TESTS ARE FOR. The defect was a lifecycle, not a value: the key lived in module state
 * and expired after two minutes, so a reload or a slow server sent the same basket under a new key
 * and the server made a second invoice. So the assertions are about surviving things - a reload, a
 * wait, a storage that throws - rather than about the shape of the record.
 */
import { beforeEach, describe, expect, it } from 'vitest';

import type { StorageLike } from './cart-persistence';
import {
  beginSaleAttempt,
  isDefiniteRefusal,
  markSaleAttemptUnknown,
  readSaleAttempt,
  SALE_ATTEMPT_STORAGE_KEY,
  SaleAttemptUnresolved,
  settleSaleAttempt,
} from './sale-attempt';

let seq = 0;
const newId = () => `key-${String(++seq).padStart(8, '0')}`;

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

const SALE = '{"lines":[{"medication_id":"m1"}],"expected_total":"10.00"}';

beforeEach(() => {
  seq = 0;
});

describe('beginSaleAttempt', () => {
  it('mints a key and writes the attempt before the request can leave', () => {
    const storage = memory();
    const begun = beginSaleAttempt(
      storage,
      { cartKey: 'pos', branchId: 'b1', signature: SALE, now: 1_000 },
      newId,
    );
    expect(begun.ok).toBe(true);
    if (!begun.ok) return;
    expect(begun.isRetry).toBe(false);
    expect(begun.attempt.key).toBe('key-00000001');
    // Persisted, not merely returned: the point is that the next tick of the world can find it.
    expect(storage.data[SALE_ATTEMPT_STORAGE_KEY]).toContain('key-00000001');
    expect(readSaleAttempt(storage, 'pos')?.state).toBe('sending');
  });

  it('returns the SAME key for the same payload - a retry, a double click, a re-render', () => {
    const storage = memory();
    const first = beginSaleAttempt(storage, { cartKey: 'pos', branchId: 'b1', signature: SALE }, newId);
    const again = beginSaleAttempt(storage, { cartKey: 'pos', branchId: 'b1', signature: SALE }, newId);
    expect(first.ok && again.ok).toBe(true);
    if (!first.ok || !again.ok) return;
    expect(again.attempt.key).toBe(first.attempt.key);
    expect(again.isRetry).toBe(true);
  });

  it('finds the same attempt after a reload, because the key is on the device and not in memory', () => {
    // A reload is exactly this: nothing in this module survives it, so every call reads storage.
    const storage = memory();
    const first = beginSaleAttempt(storage, { cartKey: 'pos', branchId: 'b1', signature: SALE }, newId);
    if (!first.ok) throw new Error('expected an attempt');
    // A day later, from a module that has never run before.
    const afterReload = beginSaleAttempt(
      storage,
      { cartKey: 'pos', branchId: 'b1', signature: SALE, now: 86_400_000 },
      newId,
    );
    expect(afterReload.ok).toBe(true);
    if (!afterReload.ok) return;
    expect(afterReload.attempt.key).toBe(first.attempt.key);
  });

  it('does NOT rotate the key with age: time is not a result', () => {
    // The old rule retired a key after two minutes, which is how a lost response became a second
    // invoice. Same payload, any amount of time, one key.
    const storage = memory();
    const first = beginSaleAttempt(storage, { cartKey: 'pos', branchId: 'b1', signature: SALE }, newId);
    if (!first.ok) throw new Error('expected an attempt');
    for (const at of [120_000, 121_000, 3_600_000, 30 * 86_400_000]) {
      const later = beginSaleAttempt(
        storage,
        { cartKey: 'pos', branchId: 'b1', signature: SALE, now: at },
        newId,
      );
      expect(later.ok).toBe(true);
      if (later.ok) expect(later.attempt.key).toBe(first.attempt.key);
    }
  });

  it('refuses a DIFFERENT sale while an attempt is unresolved', () => {
    // The dangerous case: the first attempt may have posted, so a second sale on top of it is a
    // second invoice. The screen asks the server before anything else is sent.
    const storage = memory();
    const first = beginSaleAttempt(storage, { cartKey: 'pos', branchId: 'b1', signature: SALE }, newId);
    if (!first.ok) throw new Error('expected an attempt');
    const other = beginSaleAttempt(
      storage,
      { cartKey: 'pos', branchId: 'b1', signature: '{"lines":[],"expected_total":"12.00"}' },
      newId,
    );
    expect(other.ok).toBe(false);
    if (other.ok) return;
    expect(other.unresolved.key).toBe(first.attempt.key);
  });

  it('mints a new key once the previous attempt is settled', () => {
    const storage = memory();
    const first = beginSaleAttempt(storage, { cartKey: 'pos', branchId: 'b1', signature: SALE }, newId);
    if (!first.ok) throw new Error('expected an attempt');
    settleSaleAttempt(storage, 'pos');
    const second = beginSaleAttempt(storage, { cartKey: 'pos', branchId: 'b1', signature: SALE }, newId);
    expect(second.ok).toBe(true);
    if (!second.ok) return;
    expect(second.attempt.key).not.toBe(first.attempt.key);
  });

  it('keeps each tab\'s attempt apart', () => {
    const storage = memory();
    const a = beginSaleAttempt(storage, { cartKey: 'tab-a', branchId: 'b1', signature: SALE }, newId);
    const b = beginSaleAttempt(storage, { cartKey: 'tab-b', branchId: 'b1', signature: SALE }, newId);
    expect(a.ok && b.ok).toBe(true);
    if (!a.ok || !b.ok) return;
    expect(a.attempt.key).not.toBe(b.attempt.key);
    settleSaleAttempt(storage, 'tab-a');
    expect(readSaleAttempt(storage, 'tab-a')).toBeNull();
    expect(readSaleAttempt(storage, 'tab-b')?.key).toBe(b.attempt.key);
  });
});

describe('markSaleAttemptUnknown', () => {
  it('keeps the key and records that the outcome is unknown', () => {
    const storage = memory();
    const first = beginSaleAttempt(storage, { cartKey: 'pos', branchId: 'b1', signature: SALE }, newId);
    if (!first.ok) throw new Error('expected an attempt');
    markSaleAttemptUnknown(storage, 'pos');
    const stored = readSaleAttempt(storage, 'pos');
    expect(stored?.state).toBe('unknown');
    expect(stored?.key).toBe(first.attempt.key);
    // And it is still the attempt a retry would send.
    const retry = beginSaleAttempt(storage, { cartKey: 'pos', branchId: 'b1', signature: SALE }, newId);
    expect(retry.ok).toBe(true);
    if (retry.ok) expect(retry.attempt.key).toBe(first.attempt.key);
  });

  it('does nothing when there is no attempt to mark', () => {
    const storage = memory();
    expect(() => markSaleAttemptUnknown(storage, 'pos')).not.toThrow();
    expect(readSaleAttempt(storage, 'pos')).toBeNull();
  });
});

describe('a storage that cannot be used', () => {
  it('reads as no attempt instead of throwing, so the till still opens', () => {
    expect(readSaleAttempt(throwing, 'pos')).toBeNull();
  });

  it('still mints an attempt in memory when the write fails', () => {
    // The cost is the old behaviour for that one sale; the alternative is a POS that will not sell.
    const begun = beginSaleAttempt(throwing, { cartKey: 'pos', branchId: 'b1', signature: SALE }, newId);
    expect(begun.ok).toBe(true);
    if (begun.ok) expect(begun.attempt.key).toBe('key-00000001');
  });

  it('ignores a payload it cannot read rather than trusting half of it', () => {
    const storage = memory();
    storage.data[SALE_ATTEMPT_STORAGE_KEY] = '{"version":1,"attempts":{"pos":{"key":"short"}}}';
    expect(readSaleAttempt(storage, 'pos')).toBeNull();
  });

  it('ignores a payload written by a version this build does not know', () => {
    const storage = memory();
    storage.data[SALE_ATTEMPT_STORAGE_KEY] = JSON.stringify({
      version: 99,
      attempts: { pos: { version: 99, cartKey: 'pos', branchId: 'b1', signature: SALE, key: 'key-00000009', startedAt: '2026-01-01T00:00:00.000Z', state: 'unknown' } },
    });
    expect(readSaleAttempt(storage, 'pos')).toBeNull();
  });
});

describe('isDefiniteRefusal', () => {
  it('treats a 4xx as a refusal: nothing was posted, so the attempt is over', () => {
    for (const status of [400, 401, 403, 404, 409, 422, 429]) {
      expect(isDefiniteRefusal({ status })).toBe(true);
    }
  });

  it('treats no status and a 5xx as unknown, so the key survives for the retry', () => {
    // No status is the local service being unreachable, or a body that could not be read - the
    // two cases where the server may already hold the invoice.
    expect(isDefiniteRefusal({})).toBe(false);
    expect(isDefiniteRefusal({ status: 500 })).toBe(false);
    expect(isDefiniteRefusal({ status: 503 })).toBe(false);
    expect(isDefiniteRefusal(new Error('offline'))).toBe(false);
    expect(isDefiniteRefusal(null)).toBe(false);
  });
});

describe('SaleAttemptUnresolved', () => {
  it('carries the attempt, so the screen can open the reconciliation from it', () => {
    const storage = memory();
    const first = beginSaleAttempt(storage, { cartKey: 'pos', branchId: 'b1', signature: SALE }, newId);
    if (!first.ok) throw new Error('expected an attempt');
    const error = new SaleAttemptUnresolved(first.attempt);
    expect(error.attempt.key).toBe(first.attempt.key);
    expect(error).toBeInstanceOf(Error);
  });
});
