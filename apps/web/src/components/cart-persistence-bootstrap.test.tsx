// @vitest-environment jsdom
/**
 * The stored sale, restored by a real mount (plan item 4, round 5).
 *
 * Every rule so far is proven on pure functions. This is the claim that has
 * been missing since the tabs were built: mounting the shell with a payload
 * already on the device puts the lines back in the store, and a change made
 * afterwards lands on the device. It is jsdom, so it is still not a browser -
 * but it is a real mount, a real effect and real localStorage, not a source
 * assertion.
 */
import { act } from 'react';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { CART_STORAGE_KEY, encodeCarts } from '@/lib/cart-persistence';
import { usePosCarts, type CartLine } from '@/lib/pos-cart-store';

import { CartPersistenceBootstrap } from './cart-persistence-bootstrap';

function line(id: string, qty = '2'): CartLine {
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

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  usePosCarts.getState().reset();
  window.localStorage.clear();
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  window.localStorage.clear();
});

describe('cart persistence bootstrap', () => {
  it('restore.mount-brings-the-sale-back: a reload returns the lines, quantities and total', () => {
    window.localStorage.setItem(
      CART_STORAGE_KEY,
      encodeCarts({ tabA: [line('med-1'), line('med-2', '3')] }, Date.now()),
    );
    act(() => root.render(<CartPersistenceBootstrap />));
    const lines = usePosCarts.getState().carts.tabA ?? [];
    expect(lines).toHaveLength(2);
    const total = lines.reduce((s, l) => s + Number(l.qty) * Number(l.unitPrice), 0);
    expect(total).toBeCloseTo(2 * 12.5 + 3 * 12.5, 2);
  });

  it('restore.mount-then-changes-are-saved: the next reload has the new line', () => {
    act(() => root.render(<CartPersistenceBootstrap />));
    act(() => {
      usePosCarts.getState().setLines('tabA', [line('med-9', '4')]);
    });
    const raw = window.localStorage.getItem(CART_STORAGE_KEY) ?? '{}';
    expect(JSON.parse(raw).carts.tabA[0].medicationId).toBe('med-9');
  });

  it('restore.unmount-stops-saving: a closed shell leaves the device alone', () => {
    act(() => root.render(<CartPersistenceBootstrap />));
    act(() => root.unmount());
    act(() => {
      usePosCarts.getState().setLines('tabA', [line('med-after-unmount')]);
    });
    expect(window.localStorage.getItem(CART_STORAGE_KEY)).toBeNull();
    root = createRoot(container); // for the afterEach unmount
  });
});
