/**
 * The retry key for a mutating request, minted in one place and KEPT ON THE DEVICE.
 *
 * WHY THIS EXISTS. Three routes, two conventions, and the two that wanted the key in
 * a HEADER were both dead from this client: createReturn() and parkSale() posted a
 * JSON body and nothing else, so the server answered 400 E-IDM-001 ("An
 * Idempotency-Key header is required") and the cashier was told the credit note or
 * the parked cart had happened. Refunds and parking were unreachable from the
 * interface while every gate was green, because a per-route fix leaves the seventh
 * route to be written wrong next month.
 *
 * The server accepts the key in the `idempotency_key` body field or the
 * `Idempotency-Key` header and the body wins (apps/api/.../services/idempotency.py),
 * so the client's only job is to send ONE, always, without every call site
 * remembering to. apiFetch does that for every mutating request; this module decides
 * what the key is.
 *
 * The key follows the request CONTENT, not the button click:
 *   - same content re-submitted (double click, timeout, retry) -> same key, and the
 *     server answers with the document it already created;
 *   - content changed (another payment method, an edited cart) -> new key;
 *   - the request succeeded -> cleared, so a genuinely new identical request is a
 *     new request and never a replay.
 *
 * THERE IS NO TIME LIMIT, AND THE ONE THAT WAS HERE WAS A DEFECT. The key used to expire after
 * two minutes, "so an abandoned ambiguous attempt cannot swallow a later real one". It cannot: a
 * key is only reused for the SAME request content, and a request that succeeded is cleared. What
 * the clock actually did was retire the key of an attempt whose outcome was still unknown - a
 * slow server, a lost response - so the retry went out under a new key, the server saw a
 * different request, and the movement posted twice. Age is not evidence that an attempt is over;
 * only a result, or a reconciliation with the server, is.
 *
 * AND THE KEY NOW SURVIVES A RELOAD, which module state did not. This Map was the last place the
 * key lived only in memory: a reload (a Windows update, a crash, a cashier closing the tab) lost
 * it, and the retry of a request whose answer never arrived went out under a fresh key - the
 * second credit note, the second debt collection, the second cash movement. The sale carried its
 * key on the persisted attempt (lib/sale-attempt.ts) and every other mutation did not, so the
 * gap was exactly the routes nobody had looked at. The store is localStorage, not
 * sessionStorage, for the same reason the sale attempt is: the tab is not the unit that fails.
 *
 * WHAT IS STORED IS THE UNRESOLVED ATTEMPT AND NOTHING ELSE. A landed request clears its entry in
 * the same call that returns its data, so what accumulates is failed or unanswered mutations -
 * a handful on a working day. The store is capped so a device with a storage fault cannot write
 * forever, and the cap is far above any real day: see MAX_ENTRIES.
 */

import type { StorageLike } from './cart-persistence';

/** Where the device keeps unresolved attempts, one record per scope. */
export const IDEMPOTENCY_STORAGE_KEY = 'pharmaos.idempotency-attempts';

/** Bumped when the stored shape changes in a way this build cannot read. */
export const IDEMPOTENCY_VERSION = 1;

/**
 * The most attempts one device keeps. Evicting an unresolved attempt is a real cost - it is the
 * old behaviour for that one request - so the number is set where reaching it already means the
 * device is not landing requests at all, not where a busy till might brush it.
 */
export const MAX_ENTRIES = 200;

interface Held {
  signature: string;
  key: string;
  /** When it was minted. Read by nothing today; kept so a screen could say how old an attempt is. */
  at: number;
}

interface StoredShape {
  version: number;
  held: Record<string, Held>;
}

/**
 * One held key per scope, where a scope is "METHOD /path". The Map is the session's copy: it
 * holds a key whose write to storage failed, and it is what the node-side tests read. Storage is
 * what survives the reload.
 */
const held = new Map<string, Held>();

let storage: StorageLike | null = null;
let storageResolved = false;

/**
 * The device's storage, resolved once and never thrown from. A browser with storage disabled, a
 * quota, a corrupted value - every one of those is "no storage", never a reason for a refund
 * screen to fail to open.
 */
function activeStorage(): StorageLike | null {
  if (storageResolved) return storage;
  storageResolved = true;
  try {
    if (typeof window !== 'undefined' && window.localStorage) {
      storage = window.localStorage as StorageLike;
    }
  } catch {
    storage = null;
  }
  return storage;
}

function isHeld(value: unknown): value is Held {
  if (typeof value !== 'object' || value === null) return false;
  const h = value as Partial<Held>;
  return (
    typeof h.signature === 'string' &&
    typeof h.key === 'string' &&
    h.key.length >= 8 &&
    h.key.length <= 80 &&
    typeof h.at === 'number'
  );
}

function readStored(): Record<string, Held> {
  const store = activeStorage();
  if (store === null) return {};
  try {
    const raw = store.getItem(IDEMPOTENCY_STORAGE_KEY);
    if (!raw) return {};
    const parsed: unknown = JSON.parse(raw);
    if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) return {};
    const record = parsed as Partial<StoredShape>;
    if (record.version !== IDEMPOTENCY_VERSION) return {};
    if (typeof record.held !== 'object' || record.held === null) return {};
    const out: Record<string, Held> = {};
    for (const [scope, value] of Object.entries(record.held)) {
      if (isHeld(value)) out[scope] = value;
    }
    return out;
  } catch {
    return {};
  }
}

/**
 * The session's copy wins over the stored one: a key minted a moment ago is the attempt in
 * flight, and a write that failed must not make this session mint a second key for it.
 */
function readAll(): Record<string, Held> {
  return { ...readStored(), ...Object.fromEntries(held) };
}

function writeAll(all: Record<string, Held>): void {
  const store = activeStorage();
  if (store === null) return;
  const scopes = Object.keys(all);
  let kept = all;
  if (scopes.length > MAX_ENTRIES) {
    const oldest = scopes
      .sort((a, b) => (all[a]?.at ?? 0) - (all[b]?.at ?? 0))
      .slice(0, scopes.length - MAX_ENTRIES);
    kept = { ...all };
    for (const scope of oldest) delete kept[scope];
  }
  try {
    const payload: StoredShape = { version: IDEMPOTENCY_VERSION, held: kept };
    store.setItem(IDEMPOTENCY_STORAGE_KEY, JSON.stringify(payload));
  } catch {
    // A write that cannot land leaves the key in memory only - the pre-existing behaviour, and
    // still the same key for the rest of this session. Refusing the request would be worse.
  }
}

export function idempotencyKeyFor(
  scope: string,
  signature: string,
  newId: () => string = () => crypto.randomUUID(),
  now: number = Date.now(),
): string {
  const previous = readAll()[scope];
  // THE SAME REQUEST IS THE SAME ATTEMPT, however long ago it was sent and whatever happened to
  // the tab. A server that already created the document answers with it; one that never saw the
  // request creates it once.
  if (previous !== undefined && previous.signature === signature) {
    held.set(scope, previous);
    return previous.key;
  }
  const record: Held = { signature, key: newId(), at: now };
  held.set(scope, record);
  writeAll({ ...readAll(), [scope]: record });
  return record.key;
}

/** Forget the key for one scope: called when the request succeeded, or was definitely refused. */
export function clearIdempotencyKey(scope: string): void {
  held.delete(scope);
  const all = readStored();
  if (!(scope in all)) return;
  const next = { ...all };
  delete next[scope];
  writeAll(next);
}

/** Forget every held key. For tests, and for a sign-out that must not leak a key. */
export function clearAllIdempotencyKeys(): void {
  held.clear();
  const store = activeStorage();
  if (store === null) return;
  try {
    store.removeItem(IDEMPOTENCY_STORAGE_KEY);
  } catch {
    // Nothing to do: the entries are unreachable if storage will not delete them either.
  }
}

/**
 * TEST ONLY. Point the module at a storage and drop the session's copy - which is what a reload
 * does to a browser: the Map dies, the device's storage does not. Called twice with the same
 * storage, it is a reload; called with a fresh one, it is a fresh device.
 */
export function __useStorageForTests(store: StorageLike | null): void {
  held.clear();
  storage = store;
  storageResolved = true;
}
