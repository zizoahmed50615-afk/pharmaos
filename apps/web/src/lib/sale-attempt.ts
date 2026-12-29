/**
 * THE SALE ATTEMPT, KEPT ON THE DEVICE UNTIL ITS OUTCOME IS KNOWN.
 *
 * THE DEFECT THIS ANSWERS. The key that makes a sale idempotent lived in module state
 * (lib/idempotency.ts) with a two-minute life. A module-level Map is gone the moment the tab
 * reloads, and a two-minute clock retires a key whose request may still be in flight - so a
 * cashier who reloads (a Windows update, a power cut, a crash) or simply waits out a slow
 * response sends the SAME basket under a NEW key. The server sees a different request and does
 * what it is told: a second invoice, the stock deducted twice, the money counted twice. The
 * server's own protection is sound - the key is written on the invoice in the same transaction
 * as the stock and the money - so the whole gap is the key's lifetime on the client.
 *
 * WHAT THIS MODULE DECIDES, and nothing else:
 *
 * - THE KEY FOLLOWS THE ATTEMPT, AND THE ATTEMPT IS PERSISTED. It is written to the device
 *   BEFORE the request leaves, so a reload in the middle of one finds it again. localStorage,
 *   not sessionStorage: the cart draft is already restored across a browser restart
 *   (cart-persistence.ts), and a key that dies with the tab while the cart survives is the
 *   mismatch that produces the second invoice.
 *
 * - IT IS NOT ROTATED BY TIME. The old two-minute TTL assumed an abandoned attempt could
 *   "swallow a later real sale". It cannot: a key is only reused for the SAME request content,
 *   and a sale that committed is settled (the key is dropped) the moment the response arrives.
 *   An attempt whose outcome is unknown is exactly the case where reusing the key is the only
 *   safe move - the server answers with the invoice it already made, or makes it once.
 *
 * - ONE UNRESOLVED ATTEMPT BLOCKS THE NEXT. If the outcome of an attempt is unknown, a new sale
 *   must not start on top of it. The cashier is shown the attempt and a way to ask the server
 *   what happened; until that answer, `beginSaleAttempt` refuses to begin.
 *
 * - CONTENT STILL DECIDES A NEW ATTEMPT. Edit the cart, change the tender, re-price after a
 *   refusal - the payload differs, so it is a different attempt with its own key. That is the
 *   server's rule too (same key + different request = 409), and it is why the signature is the
 *   payload the caller is about to send, not a hash this module invents.
 */

import type { StorageLike } from './cart-persistence';

/** One record for the device: every tab's attempt, side by side (the cart payload's own shape). */
export const SALE_ATTEMPT_STORAGE_KEY = 'pharmaos.pos.sale-attempt';

/** Bumped when the stored shape changes in a way this build cannot read. */
export const SALE_ATTEMPT_VERSION = 1;

/**
 * `sending`  - the request left this device and no answer has arrived.
 * `unknown`  - an answer arrived that does not say whether the sale posted (a timeout, a 5xx,
 *              an unreadable body), or the tab died mid-flight and this is what a reload finds.
 *
 * Both are unresolved. The distinction is kept because a screen may say "still sending" for one
 * and "we do not know" for the other, and because `sending` older than the tab's life is
 * evidence of a crash rather than of a slow server.
 */
export type SaleAttemptState = 'sending' | 'unknown';

export interface SaleAttempt {
  version: number;
  /** The cart the attempt belongs to, so a second tab's attempt is never read as this one's. */
  cartKey: string;
  /** The branch it was sent to. The reconciliation query needs it; a branch switch must not hide it. */
  branchId: string;
  /** The request body, verbatim. Same signature = same attempt. */
  signature: string;
  /** The idempotency key. Stable for the life of the attempt. */
  key: string;
  /** ISO instant the attempt was first written. Kept for the screen, never used to rotate. */
  startedAt: string;
  state: SaleAttemptState;
}

export interface BeginInput {
  cartKey: string;
  branchId: string;
  signature: string;
  /** Injected by the tests so a timestamp is readable; production passes nothing. */
  now?: number;
}

export type BeginResult =
  | { ok: true; attempt: SaleAttempt; isRetry: boolean }
  | { ok: false; unresolved: SaleAttempt };

/**
 * A submit that found an unresolved attempt. Thrown rather than returned so the mutation's own
 * error path cannot mistake it for a server refusal and settle the attempt it was told to keep.
 */
export class SaleAttemptUnresolved extends Error {
  readonly attempt: SaleAttempt;
  constructor(attempt: SaleAttempt) {
    super('A previous sale attempt has no known outcome.');
    this.name = 'SaleAttemptUnresolved';
    this.attempt = attempt;
  }
}

interface StoredAttempts {
  version: number;
  attempts: Record<string, SaleAttempt>;
}

function readAll(storage: StorageLike | null): Record<string, SaleAttempt> {
  if (storage === null) return {};
  try {
    const raw = storage.getItem(SALE_ATTEMPT_STORAGE_KEY);
    if (!raw) return {};
    const parsed: unknown = JSON.parse(raw);
    if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) return {};
    const record = parsed as Partial<StoredAttempts>;
    if (record.version !== SALE_ATTEMPT_VERSION) return {};
    if (typeof record.attempts !== 'object' || record.attempts === null) return {};
    const out: Record<string, SaleAttempt> = {};
    for (const [cartKey, value] of Object.entries(record.attempts)) {
      if (!isAttempt(value)) continue;
      out[cartKey] = value;
    }
    return out;
  } catch {
    // A refused read (storage disabled, quota, a corrupted value) is "no attempt", never a throw:
    // the till has to open and sell. The cost is the old behaviour for that one sale, and the
    // cost of throwing is a POS that will not open at all.
    return {};
  }
}

function isAttempt(value: unknown): value is SaleAttempt {
  if (typeof value !== 'object' || value === null) return false;
  const a = value as Partial<SaleAttempt>;
  return (
    a.version === SALE_ATTEMPT_VERSION &&
    typeof a.cartKey === 'string' &&
    a.cartKey !== '' &&
    typeof a.branchId === 'string' &&
    typeof a.signature === 'string' &&
    typeof a.key === 'string' &&
    a.key.length >= 8 &&
    a.key.length <= 80 &&
    typeof a.startedAt === 'string' &&
    (a.state === 'sending' || a.state === 'unknown')
  );
}

function writeAll(storage: StorageLike | null, attempts: Record<string, SaleAttempt>): void {
  if (storage === null) return;
  try {
    const payload: StoredAttempts = { version: SALE_ATTEMPT_VERSION, attempts };
    if (Object.keys(attempts).length === 0) {
      storage.removeItem(SALE_ATTEMPT_STORAGE_KEY);
      return;
    }
    storage.setItem(SALE_ATTEMPT_STORAGE_KEY, JSON.stringify(payload));
  } catch {
    // A write that cannot land leaves the attempt in memory only - the pre-existing behaviour.
    // Refusing to sell because the disk is full would be a worse failure than the one this
    // module exists to prevent, so it is not a reason to block.
  }
}

/** The attempt this cart is holding, whatever its state, or null. */
export function readSaleAttempt(
  storage: StorageLike | null,
  cartKey: string,
): SaleAttempt | null {
  return readAll(storage)[cartKey] ?? null;
}

/**
 * Start - or resume - the attempt for this cart and payload.
 *
 * Resuming is the point: the same payload returns the SAME key, including across a reload and
 * including after any amount of time. A different payload while an attempt is unresolved is
 * refused, because the previous attempt may already have posted and the new one would be a
 * second sale on top of it.
 */
export function beginSaleAttempt(
  storage: StorageLike | null,
  input: BeginInput,
  newId: () => string = () => crypto.randomUUID(),
): BeginResult {
  const all = readAll(storage);
  const prior = all[input.cartKey];
  if (prior && prior.signature === input.signature) {
    return { ok: true, attempt: prior, isRetry: true };
  }
  if (prior) {
    // Unresolved by definition: a resolved attempt is settled (removed) by its caller.
    return { ok: false, unresolved: prior };
  }
  const attempt: SaleAttempt = {
    version: SALE_ATTEMPT_VERSION,
    cartKey: input.cartKey,
    branchId: input.branchId,
    signature: input.signature,
    key: newId(),
    startedAt: new Date(input.now ?? Date.now()).toISOString(),
    state: 'sending',
  };
  writeAll(storage, { ...all, [input.cartKey]: attempt });
  return { ok: true, attempt, isRetry: false };
}

/** The answer did not say whether the sale posted. The key stays; the screen says so. */
export function markSaleAttemptUnknown(storage: StorageLike | null, cartKey: string): void {
  const all = readAll(storage);
  const prior = all[cartKey];
  if (!prior) return;
  writeAll(storage, { ...all, [cartKey]: { ...prior, state: 'unknown' } });
}

/**
 * The attempt is over: it succeeded, the server refused it, or a reconciliation found the answer.
 * The key is dropped so a genuinely new identical basket is a new sale, never a replay.
 */
export function settleSaleAttempt(storage: StorageLike | null, cartKey: string): void {
  const all = readAll(storage);
  if (!(cartKey in all)) return;
  const next = { ...all };
  delete next[cartKey];
  writeAll(storage, next);
}

/**
 * DID THE SERVER REFUSE THIS REQUEST, OR DID WE FAIL TO HEAR IT?
 *
 * A 4xx is the server saying no: nothing was posted, so the attempt is over and the cashier may
 * try again with a fresh key. Anything else - no status at all (the local service was
 * unreachable, the body could not be read), or a 5xx - leaves the outcome unknown, and the key
 * must survive so the retry can land on the invoice the server may already hold.
 *
 * 429 belongs with the refusals: the request was turned away before it was processed.
 */
export function isDefiniteRefusal(error: unknown): boolean {
  if (typeof error !== 'object' || error === null) return false;
  const status = (error as { status?: unknown }).status;
  return typeof status === 'number' && status >= 400 && status <= 499;
}
