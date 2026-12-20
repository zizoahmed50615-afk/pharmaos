// @vitest-environment node
/**
 * The draft's rules, on pure functions.
 *
 * The one that matters most: A RESTORED DRAFT RE-PRICES. A cart restored at
 * yesterday's price is a wrong sale with a confident total, and the cashier will
 * not catch it because the number looks plausible. So the restore takes the
 * server's price, and every line whose price moved or whose shelf cannot cover it
 * is reported by name.
 */
import { describe, expect, it } from 'vitest';

import type { PosDraftLineDiff } from './api';
import { fromParkedLines, toParkedLines } from './parked-cart';
import {
  DRAFT_TTL_MS,
  decideDraftRestore,
  describeDraftChanges,
  hasDraftChanges,
  restoreDraftLines,
} from './pos-draft';
import {
  DRAFT_STORAGE_KEY,
  clearStoredDraft,
  readStoredDraft,
  writeStoredDraft,
  type StoredDraft,
} from './pos-draft-cache';

const NOW = Date.parse('2026-12-17T12:00:00.000Z');

function line(over: Partial<ReturnType<typeof base>> = {}) {
  return { ...base(), ...over };
}

function base() {
  return {
    medicationId: 'med-1',
    packagingId: 'pack-1',
    quantity: '2',
    name: 'باراسيتامول 500',
    unitName: 'شريط',
    unitPrice: '30.00',
    shelfLocation: 'A1',
    levels: [],
    requiresPrescription: false,
    controlled: false,
    prescriptionItemId: null,
    prescriptionRemainingHint: null,
  };
}

function diff(over: Partial<PosDraftLineDiff> = {}): PosDraftLineDiff {
  return {
    index: 0,
    medication_id: 'med-1',
    packaging_id: 'pack-1',
    name: 'باراسيتامول 500',
    old_price: '30.00',
    new_price: '30.00',
    price_changed: false,
    available_units: '50',
    requested_qty: '2',
    out_of_stock: false,
    unavailable: false,
    reason: null,
    ...over,
  };
}

describe('restoring a draft', () => {
  it('restore.takes-the-server-price: the line comes back at what the till charges now', () => {
    const restored = restoreDraftLines(
      [line()],
      [diff({ price_changed: true, new_price: '35.00' })],
    );
    expect(restored).toHaveLength(1);
    expect(restored[0]?.unitPrice).toBe('35.00');
    // The cashier's own fields are untouched: quantity, unit, shelf slot, links.
    expect(restored[0]?.qty).toBe('2');
    expect(restored[0]?.unitName).toBe('شريط');
    expect(restored[0]?.shelfLocation).toBe('A1');
    expect(restored[0]?.expiryWarning).toBeNull();
  });

  it('restore.keeps-the-stored-price-when-the-server-could-not-price-it', () => {
    const restored = restoreDraftLines([line()], [diff({ new_price: null, unavailable: true })]);
    expect(restored[0]?.unitPrice).toBe('30.00');
  });

  it('restore.drops-nothing: a line with no diff entry is still restored', () => {
    const restored = restoreDraftLines([line(), line({ medicationId: 'med-2' })], [diff()]);
    expect(restored).toHaveLength(2);
  });

  it('restore.reports-a-price-change-per-line-with-both-prices', () => {
    const changes = describeDraftChanges([
      diff({ price_changed: true, old_price: '30.00', new_price: '35.00' }),
      diff({ index: 1, name: 'أموكسيسيلين', price_changed: false }),
    ]);
    expect(changes.priceChanges).toEqual([
      { index: 0, name: 'باراسيتامول 500', oldPrice: '30.00', newPrice: '35.00' },
    ]);
    expect(changes.outOfStock).toEqual([]);
  });

  it('restore.flags-a-line-the-shelf-cannot-cover', () => {
    const changes = describeDraftChanges([
      diff({
        out_of_stock: true,
        available_units: '0',
        requested_qty: '2',
        reason: 'insufficient_stock',
      }),
    ]);
    expect(changes.outOfStock).toEqual([
      {
        index: 0,
        name: 'باراسيتامول 500',
        requested: '2',
        available: '0',
        reason: 'insufficient_stock',
      },
    ]);
    expect(hasDraftChanges(changes)).toBe(true);
  });

  it('restore.separates-a-line-that-is-no-longer-sold', () => {
    const changes = describeDraftChanges([
      diff({ unavailable: true, reason: 'packaging_gone', new_price: null }),
    ]);
    expect(changes.unavailable).toHaveLength(1);
    expect(changes.priceChanges).toHaveLength(0);
  });

  it('restore.says-nothing-when-nothing-changed', () => {
    expect(hasDraftChanges(describeDraftChanges([diff()]))).toBe(false);
  });
});

describe('whether the restore may take the cart', () => {
  it('decision.empty-till-restores', () => {
    expect(decideDraftRestore({ hasServerDraft: true, liveLineCount: 0, fromDevice: false })).toBe(
      'restore',
    );
  });

  it('decision.never-merges-into-a-sale-the-cashier-built', () => {
    expect(decideDraftRestore({ hasServerDraft: true, liveLineCount: 3, fromDevice: false })).toBe(
      'offer',
    );
  });

  it('decision.the-device-copy-is-the-same-draft-and-may-be-replaced', () => {
    expect(decideDraftRestore({ hasServerDraft: true, liveLineCount: 3, fromDevice: true })).toBe(
      'restore',
    );
  });

  it('decision.no-server-draft-means-nothing-to-restore', () => {
    expect(decideDraftRestore({ hasServerDraft: false, liveLineCount: 0, fromDevice: true })).toBe(
      'none',
    );
  });
});

describe('the device copy of the draft', () => {
  function storage() {
    const map = new Map<string, string>();
    return {
      getItem: (k: string) => map.get(k) ?? null,
      setItem: (k: string, v: string) => void map.set(k, v),
      removeItem: (k: string) => void map.delete(k),
    };
  }

  const draft: Omit<StoredDraft, 'version'> = {
    draftId: 'draft-1',
    cashierName: 'مصطفى',
    lastModifiedAt: new Date(NOW - 60_000).toISOString(),
    lines: [base()],
  };

  it('cache.round-trips-the-draft-and-its-owner', () => {
    const store = storage();
    expect(writeStoredDraft(store, draft)).toBe(true);
    const back = readStoredDraft(store, NOW);
    expect(back?.draftId).toBe('draft-1');
    expect(back?.cashierName).toBe('مصطفى');
    expect(back?.lines).toHaveLength(1);
  });

  it('cache.expires-at-twelve-hours-like-the-server', () => {
    const store = storage();
    writeStoredDraft(store, draft);
    expect(readStoredDraft(store, NOW + DRAFT_TTL_MS + 1)).toBeNull();
  });

  it('cache.a-corrupt-payload-is-no-draft-rather-than-a-half-cart', () => {
    const store = storage();
    store.setItem(DRAFT_STORAGE_KEY, '{"version":1,"draftId":');
    expect(readStoredDraft(store, NOW)).toBeNull();
    store.setItem(DRAFT_STORAGE_KEY, JSON.stringify({ version: 99, draftId: 'x' }));
    expect(readStoredDraft(store, NOW)).toBeNull();
  });

  it('cache.clear-leaves-nothing-behind', () => {
    const store = storage();
    writeStoredDraft(store, draft);
    expect(clearStoredDraft(store)).toBe(true);
    expect(readStoredDraft(store, NOW)).toBeNull();
  });
});

describe('the parked-cart mapper the draft reuses', () => {
  it('mapper.a-cart-line-survives-the-round-trip', () => {
    const cart = [
      {
        medicationId: 'med-1',
        packagingId: 'pack-1',
        name: 'باراسيتامول 500',
        shelfLocation: 'A1',
        levels: [],
        unitName: 'شريط',
        unitPrice: '30.00',
        qty: '2',
        requiresPrescription: false,
        controlled: false,
        prescriptionItemId: null,
        prescriptionRemainingHint: null,
      },
    ];
    const back = fromParkedLines(toParkedLines(cart));
    expect(back[0]?.medicationId).toBe('med-1');
    expect(back[0]?.qty).toBe('2');
    expect(back[0]?.unitPrice).toBe('30.00');
  });
});
