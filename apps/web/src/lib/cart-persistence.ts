/**
 * The sale outlives the page, the tab and the machine (plan item 4).
 *
 * What the store already does: the lines live outside the page component, so
 * opening another screen or switching tabs no longer throws the sale away.
 * What it cannot do: survive a reload or a browser close. On a pharmacy counter
 * that is the ordinary case, not the exotic one - a power cut, a Windows
 * update, a crash, or the cashier closing the window by reflex. The plan's
 * acceptance criteria for item 4 name it directly: reload mid-sale returns
 * every line with the same quantities and total, and closing the browser and
 * opening it again returns the cart.
 *
 * This module is the format, and nothing else: it turns the store's carts into
 * one JSON payload and back. It is pure so the rules can be proven without a
 * browser, and strict so a payload written by an older build, an older week or
 * a corrupted disk cannot put a half-line into a live sale.
 *
 * Decisions that are visible in the tests:
 * - A bad LINE is dropped; a bad PAYLOAD is ignored whole. One malformed line
 *   must not cost the cashier the other nine.
 * - A payload older than a week is ignored. Restoring a cart from last month
 *   would put prices from last month in front of a cashier who would trust them.
 * - A version this build does not know is ignored, not migrated. There is no
 *   migration to write yet, and guessing one is how a shape bug becomes data loss.
 */

import type { CartLine } from './pos-cart-store';

/** One key for the whole device: the carts of every tab, side by side. */
export const CART_STORAGE_KEY = 'pharmaos.pos.carts';

/** Bumped whenever the stored shape changes in a way this build cannot read. */
export const CART_STORAGE_VERSION = 1;

/**
 * Twelve hours from the last write - the same clock the server draft runs
 * (services/pos_draft_service.py, TTL). A device copy that outlives the server's
 * draft would restore a cart the till no longer has, at prices nothing has
 * re-checked; a shorter one would drop a sale the server still holds. One number,
 * two places, because the local copy has to answer while the server cannot.
 */
export const CART_MAX_AGE_MS = 12 * 60 * 60 * 1000;

export interface StoredCarts {
  version: number;
  savedAt: number;
  carts: Record<string, CartLine[]>;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isString(value: unknown): value is string {
  return typeof value === 'string';
}

function isNullableString(value: unknown): value is string | null {
  return value === null || typeof value === 'string';
}

function isBoolean(value: unknown): value is boolean {
  return typeof value === 'boolean';
}

/**
 * A line is only restorable if every field the POS reads to ring it is there.
 * Deliberately a whitelist of the fields that decide money and stock: a line
 * missing its packaging or its price is not a line a cashier can be shown.
 */
export function isCartLine(value: unknown): value is CartLine {
  if (!isRecord(value)) return false;
  if (!isString(value.medicationId) || value.medicationId === '') return false;
  if (!isString(value.name)) return false;
  if (!isString(value.packagingId) || value.packagingId === '') return false;
  if (!isString(value.unitName)) return false;
  if (!isString(value.unitPrice)) return false;
  if (!isString(value.qty)) return false;
  if (!Array.isArray(value.levels)) return false;
  if (!isBoolean(value.requiresPrescription) || !isBoolean(value.controlled)) return false;
  if (!isNullableString(value.shelfLocation)) return false;
  if (!isNullableString(value.prescriptionItemId)) return false;
  if (!isNullableString(value.prescriptionRemainingHint)) return false;
  if (value.expiryWarning !== null && !isRecord(value.expiryWarning)) return false;
  return true;
}

/** Serialise every tab's carts into the one payload the device keeps. */
export function encodeCarts(carts: Record<string, CartLine[]>, now: number = Date.now()): string {
  const kept: Record<string, CartLine[]> = {};
  for (const [key, lines] of Object.entries(carts)) {
    // An empty cart is a completed sale, not a sale to restore: writing it would
    // keep a stale payload alive and restore nothing.
    if (Array.isArray(lines) && lines.length > 0) kept[key] = lines;
  }
  const payload: StoredCarts = { version: CART_STORAGE_VERSION, savedAt: now, carts: kept };
  return JSON.stringify(payload);
}

/**
 * Read the payload back, keeping only what this build can trust.
 *
 * Returns `{}` for anything unusable (no payload, unparsable, another version,
 * too old) and drops individual bad lines from a payload that is otherwise
 * fine. Never throws: a corrupted disk must not stop the POS from opening.
 */
export function decodeCarts(
  raw: string | null,
  now: number = Date.now(),
): Record<string, CartLine[]> {
  if (!raw) return {};
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return {};
  }
  if (!isRecord(parsed)) return {};
  if (parsed.version !== CART_STORAGE_VERSION) return {};
  const savedAt = parsed.savedAt;
  if (typeof savedAt !== 'number' || !Number.isFinite(savedAt)) return {};
  if (now - savedAt > CART_MAX_AGE_MS) return {};
  if (!isRecord(parsed.carts)) return {};

  const out: Record<string, CartLine[]> = {};
  for (const [key, lines] of Object.entries(parsed.carts)) {
    if (!Array.isArray(lines)) continue;
    const good = lines.filter(isCartLine);
    if (good.length > 0) out[key] = good;
  }
  return out;
}

/** The slice of Storage this module needs, so a stub can stand in for it. */
export interface StorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

/**
 * Read the device's stored sale.
 *
 * `null` storage is the server render, where there is no window; a storage that
 * throws is a browser with it switched off (private mode), a full disk, or a
 * profile policy. None of those is a reason for the POS not to open, so every
 * failure is an empty sale.
 */
export function readStoredCarts(
  storage: StorageLike | null,
  now: number = Date.now(),
): Record<string, CartLine[]> {
  // No guard on a missing storage: reading a property of null throws, and the
  // catch below already answers that with an empty sale. A mutation removing
  // the guard proved it was a second path to the same result, so it is gone.
  try {
    return decodeCarts(storage!.getItem(CART_STORAGE_KEY), now);
  } catch {
    return {};
  }
}

/**
 * Write the device's stored sale. Returns whether it landed.
 *
 * A full disk or a refused write must not throw inside a cart update: the
 * cashier keeps selling in memory, and the only thing lost is the restore.
 */
export function writeStoredCarts(
  storage: StorageLike | null,
  carts: Record<string, CartLine[]>,
  now: number = Date.now(),
): boolean {
  try {
    storage!.setItem(CART_STORAGE_KEY, encodeCarts(carts, now));
    return true;
  } catch {
    return false;
  }
}

/** Forget the stored sale entirely (used when a sale completes or is abandoned). */
export function clearStoredCarts(storage: StorageLike | null): boolean {
  try {
    storage!.removeItem(CART_STORAGE_KEY);
    return true;
  } catch {
    return false;
  }
}
