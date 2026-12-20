// The stock guard, in one place and testable. It reads a per-branch map of
// available smallest units that the POS fetches for the ids in the cart; it does
// not read the catalogue's on_hand, which is a different number from a different
// table. The comparison is in smallest units on both sides, because a line sold
// in strips of ten and a quantity in boxes compare wrongly at factor 1 thinking.
import type { PosStockEntry } from '@/lib/api';
import type { CartLine } from '@/lib/pos-cart-store';

export const toMilli = (val: number): number => Math.round(Number(val.toFixed(3)) * 1000);

export const lineFactor = (l: CartLine): number => {
  const lv = l.levels.find((x) => x.id === l.packagingId);
  const f = lv?.smallest_unit_factor ? Number(lv.smallest_unit_factor) : NaN;
  return Number.isFinite(f) && f > 0 ? f : 1;
};

/**
 * THE COUNTER'S AVAILABILITY FIGURE, and the name is a correction (2026-12-18).
 *
 * It clamps: anything at or below zero prints "0". That is a POLICY - a cashier cannot
 * sell from a shelf that is not there, so the till never shows a negative availability -
 * and it was called `formatQty`, a name about a type rather than about a decision. The
 * first place that used it for a figure which MAY legitimately be negative (the stored
 * count after an over-sale, -1) printed "0": a formatter named for its type will
 * eventually be used where its behaviour is wrong.
 *
 * Two rules, and the second is the one that bites:
 *   1. A shared formatter is named for what it DECIDES, not for what it formats.
 *   2. When a helper's behaviour is a policy rather than a format, the policy belongs at
 *      the call site. The ledger figure on the POS row is formatted by its own function
 *      for exactly this reason.
 */
export const formatQty = (val: number): string => {
  if (!Number.isFinite(val) || val <= 0) return '0';
  return String(Number(val.toFixed(3)));
};

export const stockKey = (branchId: string, medicationId: string) => `${branchId}:${medicationId}`;

/**
 * The sentence for a reason, and the action that follows it.
 *
 * A batch number on its own tells a pharmacist nothing they can DO: «غير قابل للبيع ·
 * EXP-2291» is a fact about the system, not about the shelf. The endpoint sends one of four
 * reasons, and each one has a different next step, so each one gets its own sentence:
 * expiry carries the date it ended (it is the only one with a deadline), and the other three
 * carry what to do with the pack. An unknown reason falls back to the bare sentence rather
 * than inventing an action - the client does not guess what a new reason means.
 */
export function unusableKeys(reason: string): { chip: string; sentence: string } {
  switch (reason) {
    case 'expired':
      return { chip: 'pos.stock_unusable_expired', sentence: 'pos.no_valid_stock_expired' };
    case 'recalled':
      return { chip: 'pos.stock_unusable_recalled', sentence: 'pos.no_valid_stock_recalled' };
    case 'quarantined':
      return { chip: 'pos.stock_unusable_quarantined', sentence: 'pos.no_valid_stock_quarantined' };
    case 'held':
      return { chip: 'pos.stock_unusable_held', sentence: 'pos.no_valid_stock_held' };
    default:
      return { chip: 'pos.stock_unusable_batch', sentence: 'pos.no_valid_stock_line' };
  }
}

/**
 * The record is stored WHOLE, and a number is derived where it is rendered.
 *
 * The previous version stored `Number(qty)` and threw away everything the answer said about
 * the figure. That is how a counted zero and a drug nobody had ever counted became the same
 * number - at a merge point, before any screen saw either - and no sentence downstream could
 * tell them apart, because the difference was already gone.
 */
export function mergeStockMap(
  prev: Record<string, PosStockEntry>,
  branchId: string,
  fresh: Record<string, PosStockEntry>,
): Record<string, PosStockEntry> {
  const next = { ...prev };
  for (const [id, entry] of Object.entries(fresh)) {
    next[stockKey(branchId, id)] = entry;
  }
  return next;
}

/**
 * There used to be a second map here - `Record<string, StockProvenance>` merged by its own
 * function and joined to the figures by the caller. It is gone on purpose: a number and its
 * provenance in two maps is the shape the API rejected, one layer down, and it can produce a
 * row that renders a figure whose provenance is undefined - indistinguishable from a row with
 * no answer at all. The record in `stockByMed` carries both, so they cannot come apart.
 */

export interface LineStockIssue {
  insufficient: boolean;
  /** Available in the line's own selling unit, e.g. 2.9 strips. Kept for callers
   *  that want the converted figure, but it is never the only figure shown: a
   *  pharmacist cannot dispense 2.9 of a strip. */
  availableFormatted: string;
  /** Available in the smallest dispensible unit, which is what the blocked message
   *  leads with, and the name of that unit. */
  availableSmallest: string;
  smallestUnit: string;
  /** There is stock, and none of it is valid: every batch is expired or blocked. The
   *  screen cannot see the reason (that arrives with the ledger call), so it must not
   *  claim one - but it also must not say "none", because the pharmacist can see the
   *  packs on their own shelf. This is the flag that keeps that sentence true. */
  noValidStock: boolean;
  /** The medication has no entry in the stock map at all, AFTER a response has
   *  resolved for it. Not the same as zero, and deliberately not treated as
   *  blocked: a medicine with no stock record may be sitting on the pharmacist's
   *  own shelf. It is surfaced instead. */
  unknown: boolean;
  /** No answer has resolved for this medication yet. "Not yet" is not "never": a
   *  line whose fate is undecided must not wear the unknown cue, because a dashed
   *  border on every row for the length of a slow request teaches a cashier to
   *  ignore the cue on the day it means something. */
  pending: boolean;
  /** The answer's own record for this medication: the figure AND what it is. Undefined
   *  means no answer has resolved for it yet, which is the only reason the row has nothing
   *  to say about provenance - not a merge that dropped it. */
  entry?: PosStockEntry;
}

export function computeStockIssues(
  cart: CartLine[],
  branchId: string,
  stockByMed: Record<string, PosStockEntry>,
  checkedIds?: ReadonlySet<string>,
): LineStockIssue[] {
  const neededMilliByMed: Record<string, number> = {};
  for (const l of cart) {
    const q = Number(l.qty);
    if (!Number.isFinite(q) || q <= 0) continue;
    const needed = toMilli(q * lineFactor(l));
    neededMilliByMed[l.medicationId] = (neededMilliByMed[l.medicationId] ?? 0) + needed;
  }
  return cart.map((l) => {
    const key = branchId ? stockKey(branchId, l.medicationId) : '';
    const entry = key ? stockByMed[key] : undefined;
    const noFigure = {
      insufficient: false,
      noValidStock: false,
      availableFormatted: '',
      availableSmallest: '',
      smallestUnit: '',
    };
    if (entry === undefined) {
      // THE MARK IS A FACT ABOUT A BRANCH AND A DRUG. Keyed by the drug alone it survived a
      // branch change, so a line the screen believed it had verified against this store's stock
      // had only ever been checked against another one. `key` is stockKey(branchId, medicationId).
      const resolved = checkedIds ? checkedIds.has(key) : true;
      return { ...noFigure, unknown: resolved, pending: !resolved };
    }
    if (entry.state === 'never_counted') {
      // An answer arrived and it says nobody has ever counted this drug. Not a zero, and not
      // "not yet": there is no figure to print, so the row prints none and says so.
      return { ...noFigure, unknown: false, pending: false, entry };
    }
    const availableSmallest = Number(entry.quantity);
    if (!Number.isFinite(availableSmallest)) {
      // A figure that is not a number is a broken answer, not an empty shelf. Surfaced as
      // unknown so the guard is visibly unchecked, never read as zero.
      // THE MARK IS A FACT ABOUT A BRANCH AND A DRUG. Keyed by the drug alone it survived a
      // branch change, so a line the screen believed it had verified against this store's stock
      // had only ever been checked against another one. `key` is stockKey(branchId, medicationId).
      const resolved = checkedIds ? checkedIds.has(key) : true;
      return { ...noFigure, unknown: resolved, pending: !resolved, entry };
    }
    const q = Number(l.qty);
    const factor = lineFactor(l);
    const neededMilli = neededMilliByMed[l.medicationId] ?? 0;
    const availableMilli = toMilli(availableSmallest);
    const insufficient =
      Number.isFinite(q) && q > 0 ? neededMilli > availableMilli : availableMilli <= 0;
    const availableInLineUnit =
      factor > 0 ? Math.max(0, availableSmallest) / factor : availableSmallest;
    // The smallest unit is the level whose factor is 1: the one thing a pharmacist
    // can actually hand over. A count of 2.9 strips is a rounding artifact to them.
    const smallestLevel = l.levels.find((x) => Number(x.smallest_unit_factor) === 1) ?? l.levels[0];
    return {
      insufficient,
      noValidStock: availableMilli <= 0,
      availableFormatted: formatQty(availableInLineUnit),
      availableSmallest: formatQty(availableSmallest),
      smallestUnit: smallestLevel?.name_ar ?? l.unitName,
      unknown: false,
      pending: false,
      entry,
    };
  });
}
