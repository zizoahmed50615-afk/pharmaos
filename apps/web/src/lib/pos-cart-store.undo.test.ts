/**
 * The undo slot beside the sale (plan item 15).
 *
 * The pure rule is proven in pos-undo.test.ts. This file proves the part that
 * decides whether the feature exists at all in the app: the slot is per tab,
 * it survives the page unmounting, and a completed sale drops it so a closed
 * sale cannot be reopened by an undo.
 */
import { beforeEach, describe, expect, it } from 'vitest';

import type { CartLine } from './pos-cart-store';
import { selectDeletedLine, selectUndoSpent, usePosCarts } from './pos-cart-store';

function line(name: string): CartLine {
  return {
    medicationId: `med-${name}`,
    name,
    shelfLocation: null,
    levels: [],
    packagingId: `pack-${name}`,
    unitName: 'علبة',
    unitPrice: '10.00',
    qty: '1',
    requiresPrescription: false,
    controlled: false,
    prescriptionItemId: null,
    prescriptionRemainingHint: null,
    expiryWarning: null,
  };
}

beforeEach(() => {
  usePosCarts.getState().reset();
});

describe('pos cart store: the undo slot', () => {
  it('undo.store-keeps-the-slot-per-tab: one tab deleting cannot enable undo in another', () => {
    usePosCarts.getState().setDeleted('tab-a', { line: line('A'), index: 0 });
    expect(usePosCarts.getState().deleted['tab-a']).not.toBeNull();
    expect(usePosCarts.getState().deleted['tab-b'] ?? null).toBeNull();
  });

  it('undo.store-completed-sale-drops-the-slot: a closed sale cannot be reopened', () => {
    usePosCarts.getState().setLines('tab-a', [line('A')]);
    usePosCarts.getState().setDeleted('tab-a', { line: line('B'), index: 1 });
    usePosCarts.getState().clear('tab-a');
    expect(usePosCarts.getState().deleted['tab-a']).toBeNull();
    expect(usePosCarts.getState().carts['tab-a']).toEqual([]);
  });

  it('undo.store-reset-clears-every-slot: a fresh store has nothing to restore', () => {
    usePosCarts.getState().setDeleted('tab-a', { line: line('A'), index: 0 });
    usePosCarts.getState().reset();
    expect(usePosCarts.getState().deleted).toEqual({});
  });

  it('undo.notice-dies-with-the-cart: a notice about an older cart is not read', () => {
    // The defect this closes: delete a line, ring something else, and the bar
    // still offered «تراجع» on a sale the deletion no longer described.
    usePosCarts.getState().setLines('tab-a', [line('A'), line('B')]);
    usePosCarts.getState().setDeleted('tab-a', { line: line('B'), index: 1 });
    expect(selectDeletedLine(usePosCarts.getState(), 'tab-a')?.line.name).toBe('B');
    usePosCarts.getState().setLines('tab-a', [line('A'), line('B'), line('C')]);
    expect(selectDeletedLine(usePosCarts.getState(), 'tab-a')).toBeNull();
  });

  it('undo.notice-is-written-at-the-cart-it-describes: the deletion itself does not expire it', () => {
    // The trap: the delete goes through the same setter as every other mutation,
    // so a stamp taken before the change would kill the notice at birth.
    usePosCarts.getState().setLines('tab-a', [line('A'), line('B')]);
    usePosCarts.getState().setLines('tab-a', [line('A')]);
    usePosCarts.getState().setDeleted('tab-a', { line: line('B'), index: 1 });
    expect(selectDeletedLine(usePosCarts.getState(), 'tab-a')?.line.name).toBe('B');
  });

  it('undo.spent-is-also-a-statement-about-a-cart: it stops being read when the cart moves', () => {
    usePosCarts.getState().setLines('tab-a', [line('A')]);
    usePosCarts.getState().setDeleted('tab-a', null);
    usePosCarts.getState().setUndoSpent('tab-a', true);
    expect(selectUndoSpent(usePosCarts.getState(), 'tab-a')).toBe(true);
    usePosCarts.getState().setLines('tab-a', [line('A'), line('B')]);
    expect(selectUndoSpent(usePosCarts.getState(), 'tab-a')).toBe(false);
  });

  it('undo.store-keeps-the-line-untouched: restoring gives back the same object, not a copy', () => {
    const original = line('A');
    usePosCarts.getState().setDeleted('tab-a', { line: original, index: 0 });
    expect(usePosCarts.getState().deleted['tab-a']?.line).toBe(original);
  });
});
