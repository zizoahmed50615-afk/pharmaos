/**
 * Restoring a draft: what the server says changed, and what the cart becomes.
 *
 * The rule this module exists to hold: A RESTORED DRAFT RE-PRICES. If a price
 * moved or a line went out of stock while the cart sat, the restore shows the
 * new price and says what changed, per line. A cart silently restored at
 * yesterday's price is a wrong sale with a confident total, and the cashier will
 * not catch it because the number looks plausible.
 *
 * Two more rules, both visible in the tests:
 *
 * - A DRAFT NEVER MERGES into a cart that already has lines. If a new sale has
 *   started on the till, the draft is an explicit choice, never an automatic
 *   union - a union produces a cart nobody built.
 * - THE SERVER WINS where the device copy and the server disagree. The device
 *   copy is the fast one; it is not the true one. The one exception is a server
 *   that cannot answer at all: then the device copy is all there is, and the
 *   screen says so instead of pretending the cart is saved.
 */

import type { PosDraftLineDiff, PosDraftRestore } from './api';
import { fromParkedLines } from './parked-cart';
import type { CartLine } from './pos-cart-store';

/** Twelve hours from the last modification, the same clock the server runs. */
export const DRAFT_TTL_MS = 12 * 60 * 60 * 1000;

export interface DraftPriceChange {
  index: number;
  name: string;
  oldPrice: string;
  newPrice: string;
}

export interface DraftStockProblem {
  index: number;
  name: string;
  requested: string;
  available: string | null;
  reason: string;
}

export interface DraftChanges {
  priceChanges: DraftPriceChange[];
  outOfStock: DraftStockProblem[];
  /** Lines the catalogue no longer sells at all (level gone, product retired). */
  unavailable: DraftStockProblem[];
}

const EMPTY_CHANGES: DraftChanges = { priceChanges: [], outOfStock: [], unavailable: [] };

/** What changed since the cart was saved, split into the three things a cashier
 *  has to act on differently: a new price (accept or re-pick), a line the shelf
 *  cannot cover (re-pick), and a line that is not sold any more (remove). */
export function describeDraftChanges(diff: PosDraftLineDiff[] | undefined): DraftChanges {
  if (!diff || diff.length === 0) return EMPTY_CHANGES;
  const changes: DraftChanges = { priceChanges: [], outOfStock: [], unavailable: [] };
  for (const entry of diff) {
    const name = entry.name || '';
    if (entry.unavailable) {
      changes.unavailable.push({
        index: entry.index,
        name,
        requested: entry.requested_qty,
        available: null,
        reason: entry.reason ?? 'unavailable',
      });
      continue;
    }
    if (entry.price_changed && entry.old_price !== null && entry.new_price !== null) {
      changes.priceChanges.push({
        index: entry.index,
        name,
        oldPrice: entry.old_price,
        newPrice: entry.new_price,
      });
    }
    if (entry.out_of_stock) {
      changes.outOfStock.push({
        index: entry.index,
        name,
        requested: entry.requested_qty,
        available: entry.available_units,
        reason: entry.reason ?? 'insufficient_stock',
      });
    }
  }
  return changes;
}

/** True when the restore has something to tell the cashier beyond "it is back". */
export function hasDraftChanges(changes: DraftChanges): boolean {
  return (
    changes.priceChanges.length > 0 ||
    changes.outOfStock.length > 0 ||
    changes.unavailable.length > 0
  );
}

/**
 * The cart the till holds after a restore: the saved lines, at the price the
 * server charges NOW.
 *
 * The quantity, the unit, the prescription link and the shelf slot are the
 * cashier's - they are carried over untouched. The price is the server's, because
 * it is the one the sale will charge. A line the server could not price keeps the
 * stored price and stays visible; it is never dropped, because a line that
 * disappears from a total is a line nobody misses.
 */
export function restoreDraftLines(
  lines: PosDraftRestore['lines'] | undefined,
  diff: PosDraftLineDiff[] | undefined,
): CartLine[] {
  // fromParkedLines leaves the shelf-life snapshot out (a stored cart has none),
  // and CartLine wants an explicit null there rather than a missing key.
  const restored: CartLine[] = fromParkedLines(lines).map((line) => ({
    ...line,
    expiryWarning: line.expiryWarning ?? null,
  }));
  if (!diff || diff.length === 0) return restored;
  const byIndex = new Map(diff.map((entry) => [entry.index, entry]));
  return restored.map((line, index) => {
    const entry = byIndex.get(index);
    if (!entry || entry.new_price === null) return line;
    if (entry.new_price === line.unitPrice) return line;
    return { ...line, unitPrice: entry.new_price };
  });
}

/**
 * Whether the restore may take the till's cart, and what the screen should say.
 *
 * - `restore`: the till holds nothing, or it holds the copy this same draft left
 *   on the device (`fromDevice`), which the server is allowed to replace.
 * - `offer`: the till holds a sale the cashier built here. Never a merge.
 * - `none`: nothing to restore.
 */
export type DraftDecision = 'restore' | 'offer' | 'none';

export function decideDraftRestore(input: {
  hasServerDraft: boolean;
  liveLineCount: number;
  fromDevice: boolean;
}): DraftDecision {
  if (!input.hasServerDraft) return 'none';
  if (input.liveLineCount === 0) return 'restore';
  // The lines came from the device copy of THIS draft, so the server is not
  // overwriting a sale - it is correcting the same cart with today's prices.
  if (input.fromDevice) return 'restore';
  return 'offer';
}

/** "draft from Mostafa, 14:20" - the words the banner needs, from the data. */
export function draftOwnerLine(
  cashierName: string,
  lastModifiedAt: string,
  formatTime: (iso: string) => string,
): string {
  const name = cashierName.trim();
  const when = formatTime(lastModifiedAt);
  return name ? `${name}، ${when}` : when;
}

/** A device copy is only usable inside the same twelve hours the server allows. */
export function isDraftFresh(lastModifiedAt: string, now: number = Date.now()): boolean {
  const saved = Date.parse(lastModifiedAt);
  if (!Number.isFinite(saved)) return false;
  return now - saved <= DRAFT_TTL_MS;
}
