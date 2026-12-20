/**
 * The handover between the stored sale and the live one (plan item 4, round 3).
 */
import { beforeEach, describe, expect, it } from 'vitest';

import { CART_STORAGE_KEY, encodeCarts, type StorageLike } from './cart-persistence';
import { attachCartPersistence, hydrateCarts, persistCarts } from './cart-restore';
import type { CartLine } from './pos-cart-store';
import { usePosCarts } from './pos-cart-store';

const NOW = 1_800_000_000_000;

function line(id = 'med-1', qty = '2'): CartLine {
  return {
    medicationId: id,
    name: 'باراسيتامول 500',
    shelfLocation: null,
    levels: [],
    packagingId: 'pack-1',
    unitName: 'علبة',
    unitPrice: '12.50',
    qty,
    requiresPrescription: false,
    controlled: false,
    prescriptionItemId: null,
    prescriptionRemainingHint: null,
    expiryWarning: null,
  };
}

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

function stored(carts: Record<string, CartLine[]>, at = NOW) {
  return { [CART_STORAGE_KEY]: encodeCarts(carts, at) };
}

beforeEach(() => {
  usePosCarts.getState().reset();
});

describe('cart restore: coming back', () => {
  it('restore.hydrate-fills-the-store: a reload brings the sale back into its own tab', () => {
    const storage = memory(stored({ tabA: [line('med-1'), line('med-2', '3')] }));
    expect(hydrateCarts(storage, NOW)).toBe(1);
    const lines = usePosCarts.getState().carts.tabA ?? [];
    expect(lines.map((l) => l.medicationId)).toEqual(['med-1', 'med-2']);
    expect(lines[1]?.qty).toBe('3');
  });

  it('restore.a-live-sale-is-never-overwritten: a scan before the restore survives it', () => {
    usePosCarts.getState().setLines('tabA', [line('live-1')]);
    const storage = memory(stored({ tabA: [line('stored-1')] }));
    expect(hydrateCarts(storage, NOW)).toBe(0);
    expect(usePosCarts.getState().carts.tabA?.[0]?.medicationId).toBe('live-1');
  });

  it('restore.other-tabs-still-restore: a live tab does not block the rest', () => {
    usePosCarts.getState().setLines('tabA', [line('live-1')]);
    const storage = memory(stored({ tabA: [line('stored-1')], tabB: [line('stored-2')] }));
    expect(hydrateCarts(storage, NOW)).toBe(1);
    expect(usePosCarts.getState().carts.tabB?.[0]?.medicationId).toBe('stored-2');
  });

  it('restore.nothing-stored-is-zero: a first run restores nothing and says so', () => {
    expect(hydrateCarts(memory(), NOW)).toBe(0);
  });
});

describe('cart restore: staying saved', () => {
  it('restore.persist-writes-what-the-store-holds: the device matches the sale', () => {
    usePosCarts.getState().setLines('tabA', [line('med-7', '5')]);
    const storage = memory();
    expect(persistCarts(storage, NOW)).toBe(true);
    expect(JSON.parse(storage.data[CART_STORAGE_KEY] ?? '{}').carts.tabA[0].qty).toBe('5');
  });

  it('restore.attach-saves-every-change: a line added after the attach is on the device', () => {
    const storage = memory();
    const stop = attachCartPersistence(storage, () => NOW);
    usePosCarts.getState().setLines('tabA', [line('med-9')]);
    expect(JSON.parse(storage.data[CART_STORAGE_KEY] ?? '{}').carts.tabA[0].medicationId).toBe(
      'med-9',
    );
    stop();
  });

  it('restore.a-completed-sale-leaves-nothing-to-restore: the payload drops the tab', () => {
    const storage = memory();
    const stop = attachCartPersistence(storage, () => NOW);
    usePosCarts.getState().setLines('tabA', [line('med-1')]);
    usePosCarts.getState().clear('tabA');
    const payload = JSON.parse(storage.data[CART_STORAGE_KEY] ?? '{}');
    expect(payload.carts.tabA).toBeUndefined();
    expect(hydrateCarts(storage, NOW)).toBe(0);
    stop();
  });

  it('restore.detaching-stops-the-writes: an unmounted shell does not keep saving', () => {
    const storage = memory();
    const stop = attachCartPersistence(storage, () => NOW);
    stop();
    usePosCarts.getState().setLines('tabA', [line('med-1')]);
    expect(storage.data[CART_STORAGE_KEY]).toBeUndefined();
  });

  it('restore.an-unrelated-store-change-does-not-rewrite: the undo slot costs no write', () => {
    const storage = memory();
    const stop = attachCartPersistence(storage, () => NOW);
    usePosCarts.getState().setDeleted('tabA', { line: line('med-1'), index: 0 });
    expect(storage.data[CART_STORAGE_KEY]).toBeUndefined();
    stop();
  });
});
