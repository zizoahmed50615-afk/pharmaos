/**
 * Wiring the stored sale to the live one (plan item 4, round 3).
 *
 * cart-persistence.ts owns the format; this owns the handover in both
 * directions, and the two rules that decide whether the feature helps or hurts:
 *
 * 1. A LIVE SALE WINS. Restoring runs when the shell mounts, which can be after
 *    the cashier has already scanned something (a slow disk, a second tab). If
 *    a tab's cart already holds lines, the stored copy for that tab is not
 *    written over it. Restoring over a live sale would delete a sale in
 *    progress, which is the exact failure this feature exists to prevent.
 *
 * 2. WRITE ON EVERY CHANGE, NO DEBOUNCE. The dangerous moment is a power cut,
 *    and a debounce widens exactly that window. The payload is a few kilobytes
 *    and localStorage is synchronous, so the simpler rule is also the safer one.
 */

import { readStoredCarts, writeStoredCarts, type StorageLike } from './cart-persistence';
import { usePosCarts, type CartLine } from './pos-cart-store';

/**
 * Fill the store from the device. Returns how many carts were restored.
 *
 * Keys are the tabs' own keys, so a sale comes back in the tab it was rung in
 * rather than in whichever tab happens to be open.
 */
export function hydrateCarts(storage: StorageLike | null, now: number = Date.now()): number {
  const stored = readStoredCarts(storage, now);
  const keys = Object.keys(stored);
  if (keys.length === 0) return 0;
  const state = usePosCarts.getState();
  let restored = 0;
  for (const key of keys) {
    const live = state.carts[key];
    if (live && live.length > 0) continue; // a live sale is never overwritten
    const lines = stored[key] as CartLine[];
    // hydrate(), not setLines(): the cart came from the device, and the POS has
    // to be able to tell that from a sale the cashier has started since.
    state.hydrate(key, lines);
    restored += 1;
  }
  return restored;
}

/** Write the store's carts to the device. True when the write landed. */
export function persistCarts(storage: StorageLike | null, now: number = Date.now()): boolean {
  return writeStoredCarts(storage, usePosCarts.getState().carts, now);
}

/**
 * Keep the device in step with the store from now on.
 *
 * Subscribing to the store rather than to the screen means a sale is saved even
 * if the screen that changed it unmounts in the same tick. The listener only
 * writes when the carts object itself changed, so unrelated store updates (an
 * undo slot, for instance) cost nothing.
 */
export function attachCartPersistence(
  storage: StorageLike | null,
  now: () => number = () => Date.now(),
): () => void {
  return usePosCarts.subscribe((state, previous) => {
    if (state.carts === previous.carts) return;
    writeStoredCarts(storage, state.carts, now());
  });
}
