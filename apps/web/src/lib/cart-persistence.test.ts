/**
 * The stored sale: what comes back, and what is refused (plan item 4, round 1).
 */
import { describe, expect, it } from 'vitest';

import type { CartLine } from './pos-cart-store';
import {
  CART_MAX_AGE_MS,
  CART_STORAGE_VERSION,
  clearStoredCarts,
  decodeCarts,
  encodeCarts,
  isCartLine,
  readStoredCarts,
  writeStoredCarts,
  type StorageLike,
} from './cart-persistence';

const NOW = 1_800_000_000_000;

function line(over: Partial<CartLine> = {}): CartLine {
  return {
    medicationId: 'med-1',
    name: 'باراسيتامول 500',
    shelfLocation: 'A-12',
    levels: [],
    packagingId: 'pack-1',
    unitName: 'علبة',
    unitPrice: '12.50',
    qty: '2',
    requiresPrescription: false,
    controlled: false,
    prescriptionItemId: null,
    prescriptionRemainingHint: null,
    expiryWarning: null,
    ...over,
  };
}

describe('cart persistence: the round trip', () => {
  it('persist.round-trip-keeps-every-field: a restored line is the line that was sold', () => {
    const carts = { tabA: [line(), line({ medicationId: 'med-2', qty: '3' })] };
    const back = decodeCarts(encodeCarts(carts, NOW), NOW);
    expect(back).toEqual(carts);
  });

  it('persist.quantities-and-total-survive: the numbers a cashier reads come back unchanged', () => {
    const carts = {
      tabA: [line({ qty: '4' }), line({ medicationId: 'm2', unitPrice: '7.25', qty: '1' })],
    };
    const back = decodeCarts(encodeCarts(carts, NOW), NOW);
    const total = (back.tabA ?? []).reduce((s, l) => s + Number(l.qty) * Number(l.unitPrice), 0);
    expect(total).toBeCloseTo(4 * 12.5 + 7.25, 2);
  });

  it('persist.tabs-stay-apart: two tabs restore as two carts, not one merged sale', () => {
    const carts = { tabA: [line()], tabB: [line({ medicationId: 'med-9' })] };
    const back = decodeCarts(encodeCarts(carts, NOW), NOW);
    expect(Object.keys(back).sort()).toEqual(['tabA', 'tabB']);
    expect(back.tabA?.[0]?.medicationId).toBe('med-1');
    expect(back.tabB?.[0]?.medicationId).toBe('med-9');
  });

  it('persist.empty-carts-are-not-written: a completed sale leaves no payload behind', () => {
    const encoded = encodeCarts({ tabA: [] }, NOW);
    expect(JSON.parse(encoded).carts).toEqual({});
    expect(decodeCarts(encoded, NOW)).toEqual({});
  });

  it('persist.version-and-time-are-recorded: the payload says what wrote it and when', () => {
    const parsed = JSON.parse(encodeCarts({ tabA: [line()] }, NOW));
    expect(parsed.version).toBe(CART_STORAGE_VERSION);
    expect(parsed.savedAt).toBe(NOW);
  });
});

describe('cart persistence: what is refused', () => {
  it('persist.one-bad-line-does-not-cost-the-others: nine good lines survive a tenth broken one', () => {
    const good = Array.from({ length: 9 }, (_, i) => line({ medicationId: `med-${i}` }));
    const broken = { medicationId: 'med-x', name: 'ناقص' };
    const raw = JSON.stringify({
      version: CART_STORAGE_VERSION,
      savedAt: NOW,
      carts: { tabA: [...good, broken] },
    });
    const back = decodeCarts(raw, NOW);
    expect(back.tabA).toHaveLength(9);
  });

  it('persist.a-line-without-a-price-is-not-a-line: nothing unpriceable reaches the sale', () => {
    expect(isCartLine(line({ unitPrice: undefined as unknown as string }))).toBe(false);
    expect(isCartLine(line({ packagingId: '' }))).toBe(false);
    expect(isCartLine(line({ qty: 2 as unknown as string }))).toBe(false);
    expect(isCartLine(line())).toBe(true);
  });

  it('persist.an-old-cart-is-not-restored: a week-old sale does not put stale prices on screen', () => {
    const raw = encodeCarts({ tabA: [line()] }, NOW - CART_MAX_AGE_MS - 1);
    expect(decodeCarts(raw, NOW)).toEqual({});
    const fresh = encodeCarts({ tabA: [line()] }, NOW - CART_MAX_AGE_MS + 1);
    expect(decodeCarts(fresh, NOW).tabA).toHaveLength(1);
  });

  it('persist.another-version-is-not-guessed: an unknown shape is ignored, not migrated', () => {
    const raw = JSON.stringify({
      version: CART_STORAGE_VERSION + 1,
      savedAt: NOW,
      carts: { tabA: [line()] },
    });
    expect(decodeCarts(raw, NOW)).toEqual({});
  });

  it('persist.corrupt-payload-opens-the-pos-anyway: garbage is an empty cart, never a throw', () => {
    for (const raw of [
      '',
      null,
      'not json',
      '[]',
      '{"version":1}',
      '{"version":1,"savedAt":"x","carts":{}}',
    ]) {
      expect(decodeCarts(raw, NOW)).toEqual({});
    }
  });
});

describe('cart persistence: the device can refuse (round 2)', () => {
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

  function memory(initial: Record<string, string> = {}) {
    const data = { ...initial };
    return {
      data,
      getItem: (k: string) => data[k] ?? null,
      setItem: (k: string, v: string) => {
        data[k] = v;
      },
      removeItem: (k: string) => {
        delete data[k];
      },
    } satisfies StorageLike & { data: Record<string, string> };
  }

  it('persist.writes-then-reads-the-same-sale: the device keeps what the store holds', () => {
    const storage = memory();
    expect(writeStoredCarts(storage, { tabA: [line()] }, NOW)).toBe(true);
    expect(readStoredCarts(storage, NOW).tabA?.[0]?.qty).toBe('2');
  });

  it('persist.a-refused-write-is-false-not-a-throw: a full disk does not stop the sale', () => {
    expect(() => writeStoredCarts(throwing, { tabA: [line()] }, NOW)).not.toThrow();
    expect(writeStoredCarts(throwing, { tabA: [line()] }, NOW)).toBe(false);
  });

  it('persist.a-refused-read-is-an-empty-sale: a blocked profile still opens the POS', () => {
    expect(readStoredCarts(throwing, NOW)).toEqual({});
  });

  it('persist.no-storage-is-the-server-render: nothing is read or written without a window', () => {
    expect(readStoredCarts(null, NOW)).toEqual({});
    expect(writeStoredCarts(null, { tabA: [line()] }, NOW)).toBe(false);
    expect(clearStoredCarts(null)).toBe(false);
  });

  it('persist.clearing-removes-the-payload: nothing left to restore', () => {
    const storage = memory();
    writeStoredCarts(storage, { tabA: [line()] }, NOW);
    expect(clearStoredCarts(storage)).toBe(true);
    expect(readStoredCarts(storage, NOW)).toEqual({});
  });
});
