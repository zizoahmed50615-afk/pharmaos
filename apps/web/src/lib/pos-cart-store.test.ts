import { beforeEach, describe, expect, it } from 'vitest';

import {
  DEFAULT_CART_KEY,
  cartKeyForTab,
  hasUnfinishedSale,
  syncTabDirty,
  usePosCarts,
} from './pos-cart-store';
import { POS_HREF, useTabs } from './tabs-store';
import type { CartLine } from './pos-cart-store';

const line = (medicationId: string, qty = '1'): CartLine => ({
  medicationId,
  name: `item ${medicationId}`,
  shelfLocation: null,
  levels: [],
  packagingId: 'p1',
  unitName: 'box',
  unitPrice: '10.00',
  qty,
  requiresPrescription: false,
  controlled: false,
  prescriptionItemId: null,
  prescriptionRemainingHint: null,
  expiryWarning: null,
});

const state = () => usePosCarts.getState();
const tabDirty = (id: string) => useTabs.getState().tabs.find((tab) => tab.id === id)?.dirty;
const lines = (key = DEFAULT_CART_KEY) => state().carts[key] ?? [];

describe('pos cart store', () => {
  beforeEach(() => state().reset());

  it('pos.cart-outlives-the-component: lines written by a page are still there after it goes', () => {
    state().setLines(DEFAULT_CART_KEY, [line('a')]);
    // The component that wrote them is gone. Nothing here holds a reference to
    // React state; reading again is what a remounted page does.
    expect(lines()).toHaveLength(1);
    expect(lines()[0]?.medicationId).toBe('a');
  });

  it('pos.cart-value-form: setting an array replaces the lines', () => {
    state().setLines(DEFAULT_CART_KEY, [line('a')]);
    state().setLines(DEFAULT_CART_KEY, [line('b'), line('c')]);
    expect(lines().map((l) => l.medicationId)).toEqual(['b', 'c']);
  });

  it('pos.cart-updater-form: the functional form receives the latest lines', () => {
    state().setLines(DEFAULT_CART_KEY, [line('a')]);
    state().setLines(DEFAULT_CART_KEY, (prev) => [...prev, line('b')]);
    state().setLines(DEFAULT_CART_KEY, (prev) =>
      prev.map((l) => (l.medicationId === 'a' ? { ...l, qty: '4' } : l)),
    );
    expect(lines().map((l) => `${l.medicationId}:${l.qty}`)).toEqual(['a:4', 'b:1']);
  });

  it('pos.cart-remove-line: filtering a line out leaves the rest untouched', () => {
    state().setLines(DEFAULT_CART_KEY, [line('a'), line('b'), line('c')]);
    state().setLines(DEFAULT_CART_KEY, (prev) => prev.filter((_, i) => i !== 1));
    expect(lines().map((l) => l.medicationId)).toEqual(['a', 'c']);
  });

  it('pos.cart-clear: clearing empties the sale for that tab only', () => {
    state().setLines(DEFAULT_CART_KEY, [line('a')]);
    state().setLines('second-tab', [line('z')]);
    state().clear(DEFAULT_CART_KEY);
    expect(lines()).toEqual([]);
    expect(lines('second-tab')).toHaveLength(1);
  });

  it('pos.cart-per-tab: two tabs never share a sale', () => {
    state().setLines('tab-1', [line('a')]);
    state().setLines('tab-2', [line('b')]);
    expect(lines('tab-1').map((l) => l.medicationId)).toEqual(['a']);
    expect(lines('tab-2').map((l) => l.medicationId)).toEqual(['b']);
  });

  it('pos.cart-dirty-flag: an unfinished sale is exactly a non-empty cart', () => {
    expect(hasUnfinishedSale([])).toBe(false);
    expect(hasUnfinishedSale([line('a')])).toBe(true);
  });

  it('pos.cart-key-is-the-tab: a tab keys its own cart, never the default', () => {
    expect(cartKeyForTab(POS_HREF)).toBe(POS_HREF);
    // Two different tabs must resolve to two different carts, or the second
    // sale lands in the first one.
    expect(cartKeyForTab('/prescriptions')).not.toBe(cartKeyForTab(POS_HREF));
    expect(cartKeyForTab('/prescriptions')).toBe('/prescriptions');
  });

  it('pos.unfinished-sale-marks-its-tab-dirty: the sale drives the tab flag both ways', () => {
    useTabs.getState().reset();
    useTabs.getState().openTab({ href: POS_HREF, titleKey: 'nav.pos' });
    useTabs.getState().openTab({ href: '/prescriptions', titleKey: 'nav.prescriptions' });
    expect(tabDirty(POS_HREF)).toBe(false);

    state().setLines(cartKeyForTab(POS_HREF), [line('a')]);
    syncTabDirty(POS_HREF, lines(cartKeyForTab(POS_HREF)));
    expect(tabDirty(POS_HREF)).toBe(true);
    // The other tab is untouched: dirty means THIS tab holds work.
    expect(tabDirty('/prescriptions')).toBe(false);

    state().setLines(cartKeyForTab(POS_HREF), []);
    syncTabDirty(POS_HREF, lines(cartKeyForTab(POS_HREF)));
    expect(tabDirty(POS_HREF)).toBe(false);
  });
});
