'use client';

import { useEffect } from 'react';
import { create } from 'zustand';

import type { ExpiryWarning, PosLevel } from '@/lib/api';

import type { DeletedLine } from './pos-undo';

import { POS_HREF, useTabs } from './tabs-store';

/**
 * The live sale, held outside the page component (plan item 4, mechanical part).
 *
 * Why this exists: the cart used to be `useState<CartLine[]>([])` inside the POS
 * page, so it died with the component. Anything that unmounts the page, opening
 * another screen, a tab switch, or a re-render that remounts the route, threw
 * the sale away. The store keeps the lines per tab, so the component can come
 * and go and the sale is still there.
 *
 * What this does NOT do, and cannot: prove that the sale survives opening the
 * prescription screen. That is the plan's acceptance criterion for item 4 and
 * it is a behavioural test that needs the running app and a database. It is
 * deliberately left unmet here rather than claimed.
 */

export interface CartLine {
  medicationId: string;
  name: string;
  /** Branch-scoped shelf slot snapshot at pick time (guides hand to drawer). */
  shelfLocation: string | null;
  /**
   * The catalogue's GTIN for this drug, captured when the line is created. A serial is validated
   * against the drug the line was made from, not against a catalogue read at scan time - a line
   * that re-reads the catalogue can validate against a different one.
   */
  gtin?: string | null;
  levels: PosLevel[];
  packagingId: string;
  unitName: string;
  unitPrice: string;
  qty: string;
  requiresPrescription: boolean;
  controlled: boolean;
  /** Set once the cashier links a prescription item; required before checkout
   * when requiresPrescription is true. The remaining hint is a display-only
   * snapshot captured at pick time (the server stays authoritative). */
  prescriptionItemId: string | null;
  prescriptionRemainingHint: string | null;
  /** F-09: the batch's shelf life at pick time (null = nothing to warn about). */
  expiryWarning: ExpiryWarning | null;
}

/** The same shape useState gives, so the page swaps one line and nothing else. */
type Updater = CartLine[] | ((prev: CartLine[]) => CartLine[]);

/**
 * The key the sale is stored under when a caller names none. It is the POS
 * screen's own tab id, because a cart belongs to the tab that holds it.
 */
export const DEFAULT_CART_KEY = POS_HREF;

export interface CartStore {
  carts: Record<string, CartLine[]>;
  /**
   * The last line deleted from each tab's sale (plan item 15). It lives beside
   * the lines rather than inside the page for the same reason the lines do:
   * the page unmounts when a tab switches, and an undo that dies with a
   * re-render is worse than none, because the cashier believes it is there.
   */
  deleted: Record<string, DeletedLine<CartLine> | null>;
  /**
   * Keys whose lines came back from the device rather than from the cashier.
   *
   * The POS needs the difference: a cart hydrated at mount is the SAME draft the
   * server may re-price and replace, while a cart the cashier built here must
   * never have a draft merged into it. Any real edit clears the mark.
   */
  hydrated: Record<string, boolean>;
  /**
   * The revision of each tab's lines: bumped by every change to them.
   *
   * The undo notice is a statement about a cart, and it used to outlive the
   * cart it described: a cashier could delete a line, ring three more items,
   * and still be offered «تراجع» on a sale the deletion no longer referred to.
   * Restoring there could put back a line deleted before a discount or a
   * customer was attached. The fix is not a clear at every mutation - sixteen
   * call sites today and a seventeenth coming, each one a place to forget.
   * It is this counter: the cart knows it changed, and the notice carries the
   * revision it was written at, so a notice from an older cart is simply not
   * read.
   */
  revs: Record<string, number>;
  /** The revision each tab's undo notice was written at. */
  noticeRev: Record<string, number>;
  /** True once the undo has been used, at that same revision. */
  spent: Record<string, boolean>;
  setUndoSpent: (key: string, spent: boolean) => void;
  setLines: (key: string, next: Updater) => void;
  /** Put a stored cart back and mark where it came from. Only cart-restore calls this. */
  hydrate: (key: string, lines: CartLine[]) => void;
  setDeleted: (key: string, deleted: DeletedLine<CartLine> | null) => void;
  clear: (key: string) => void;
  reset: () => void;
}

const EMPTY: CartLine[] = [];

export const usePosCarts = create<CartStore>((set, get) => ({
  carts: {},
  deleted: {},
  hydrated: {},
  revs: {},
  noticeRev: {},
  spent: {},

  setLines: (key, next) => {
    const current = get().carts[key] ?? EMPTY;
    const lines = typeof next === 'function' ? next(current) : next;
    const hydrated = { ...get().hydrated };
    // A line the cashier typed is theirs: the cart is no longer a restored copy.
    delete hydrated[key];
    set({
      carts: { ...get().carts, [key]: lines },
      hydrated,
      revs: { ...get().revs, [key]: (get().revs[key] ?? 0) + 1 },
    });
  },

  hydrate: (key, lines) => {
    set({
      carts: { ...get().carts, [key]: lines },
      hydrated: { ...get().hydrated, [key]: true },
      revs: { ...get().revs, [key]: (get().revs[key] ?? 0) + 1 },
    });
  },

  // The notice is stamped with the revision the cart is at when it is written.
  // The delete path writes the lines first, so the stamp is the cart AFTER the
  // deletion - which is the cart the notice is a statement about.
  setDeleted: (key, deleted) => {
    set({
      deleted: { ...get().deleted, [key]: deleted },
      noticeRev: { ...get().noticeRev, [key]: get().revs[key] ?? 0 },
    });
  },

  setUndoSpent: (key, spent) => {
    set({
      spent: { ...get().spent, [key]: spent },
      noticeRev: { ...get().noticeRev, [key]: get().revs[key] ?? 0 },
    });
  },

  clear: (key) => {
    // A completed sale drops the undo slot with it: the line it remembered
    // belonged to a sale that is now closed, and restoring it would reopen it.
    const hydrated = { ...get().hydrated };
    delete hydrated[key];
    set({
      carts: { ...get().carts, [key]: [] },
      deleted: { ...get().deleted, [key]: null },
      hydrated,
      revs: { ...get().revs, [key]: (get().revs[key] ?? 0) + 1 },
      noticeRev: { ...get().noticeRev, [key]: get().revs[key] ?? 0 },
      spent: { ...get().spent, [key]: false },
    });
  },

  reset: () =>
    set({ carts: {}, deleted: {}, hydrated: {}, revs: {}, noticeRev: {}, spent: {} }),
}));

/** Read the lines for one tab. Returns a stable empty array before the first write. */
export function useCartLines(key: string = DEFAULT_CART_KEY): CartLine[] {
  return usePosCarts((state) => state.carts[key] ?? EMPTY);
}

/**
 * Drop-in replacement for `const [cart, setCart] = useState<CartLine[]>([])`.
 * Same tuple, same updater semantics, different lifetime.
 */
export function useCart(key: string = DEFAULT_CART_KEY): [CartLine[], (next: Updater) => void] {
  const lines = useCartLines(key);
  const setLines = usePosCarts((state) => state.setLines);
  return [lines, (next: Updater) => setLines(key, next)];
}

/**
 * The line this tab's sale can put back, or null.
 *
 * Null when the cart has moved since the deletion: the remembered line is a
 * statement about one cart, and once the lines change it is no longer true.
 * The check is here rather than at the call sites so a new mutation cannot
 * get it wrong by omission.
 */
export function selectDeletedLine(
  state: Pick<CartStore, 'deleted' | 'noticeRev' | 'revs'>,
  key: string = DEFAULT_CART_KEY,
): DeletedLine<CartLine> | null {
  const live = (state.noticeRev[key] ?? -1) === (state.revs[key] ?? 0);
  return live ? (state.deleted[key] ?? null) : null;
}

/** True while the last deletion was undone and the cart has not changed since. */
export function selectUndoSpent(
  state: Pick<CartStore, 'spent' | 'noticeRev' | 'revs'>,
  key: string = DEFAULT_CART_KEY,
): boolean {
  return state.spent[key] === true && (state.noticeRev[key] ?? -1) === (state.revs[key] ?? 0);
}

export function useDeletedLine(key: string = DEFAULT_CART_KEY): DeletedLine<CartLine> | null {
  return usePosCarts((state) => selectDeletedLine(state, key));
}

export function useUndoSpent(key: string = DEFAULT_CART_KEY): boolean {
  return usePosCarts((state) => selectUndoSpent(state, key));
}

/** True when this key's lines came back from the device, not from the cashier. */
export function useHydratedFromDevice(key: string = DEFAULT_CART_KEY): boolean {
  return usePosCarts((state) => state.hydrated[key] === true);
}

/** True while the sale holds anything, which is what marks the tab dirty. */
export function hasUnfinishedSale(lines: CartLine[]): boolean {
  return lines.length > 0;
}

/**
 * The cart key a tab uses. One tab, one sale: two tabs must never read or
 * write the same key, or a cashier's second sale lands in the first one.
 */
export function cartKeyForTab(tabId: string): string {
  return tabId;
}

/**
 * Make the tab's dirty flag follow its sale. Called on every cart change, so
 * the tab strip knows an unfinished sale is in it and refuses to close it to
 * make room.
 */
export function syncTabDirty(tabId: string, lines: CartLine[]): void {
  useTabs.getState().setDirty(tabId, hasUnfinishedSale(lines));
}

/**
 * The cart for one tab, wired end to end: its own key, and the dirty flag
 * kept in step with what is in it. This is what a screen calls.
 */
export function useTabCart(tabId: string): [CartLine[], (next: Updater) => void] {
  const [lines, setLines] = useCart(cartKeyForTab(tabId));
  useEffect(() => {
    syncTabDirty(tabId, lines);
  }, [tabId, lines]);
  return [lines, setLines];
}
