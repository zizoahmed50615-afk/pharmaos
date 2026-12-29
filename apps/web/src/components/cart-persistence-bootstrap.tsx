'use client';

import { useEffect } from 'react';

import { attachCartPersistence, hydrateCarts } from '@/lib/cart-restore';

/**
 * Restore the stored sale when the shell opens, and keep it saved (plan item 4,
 * round 4).
 *
 * It sits in the shell rather than on the POS screen on purpose: the cashier
 * who reloads lands on whatever screen the tab remembered, and the sale must be
 * back in the store before the POS screen is opened again. Mounted once, it
 * hydrates and then subscribes; unmounting the shell stops the writes.
 *
 * Renders nothing. It is a lifecycle, not a control.
 */
export function CartPersistenceBootstrap() {
  useEffect(() => {
    const storage = typeof window === 'undefined' ? null : window.localStorage;
    hydrateCarts(storage);
    return attachCartPersistence(storage);
  }, []);
  return null;
}
