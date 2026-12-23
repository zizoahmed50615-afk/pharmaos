/**
 * The retry key for a mutating request, minted in one place.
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
 * only a result, or a reconciliation with the server, is. (A sale carries its key on the
 * persisted attempt instead - lib/sale-attempt.ts - because a reload loses module state too.)
 */

interface Held {
  signature: string;
  key: string;
  /** When it was minted. Read by nothing today; kept so a screen could say how old an attempt is. */
  at: number;
}

/**
 * One held key per scope, where a scope is "METHOD /path". Module state on purpose:
 * the key has to outlive the React component that started the request, or a remount
 * mid-flight would mint a second key for the same attempt.
 */
const held = new Map<string, Held>();

export function idempotencyKeyFor(
  scope: string,
  signature: string,
  newId: () => string = () => crypto.randomUUID(),
  now: number = Date.now(),
): string {
  const previous = held.get(scope);
  // THE SAME REQUEST IS THE SAME ATTEMPT, however long ago it was sent. A server that already
  // created the document answers with it; one that never saw the request creates it once.
  if (previous !== undefined && previous.signature === signature) {
    return previous.key;
  }
  const key = newId();
  held.set(scope, { signature, key, at: now });
  return key;
}

/** Forget the key for one scope: called when the request succeeded. */
export function clearIdempotencyKey(scope: string): void {
  held.delete(scope);
}

/** Forget every held key. For tests, and for a sign-out that must not leak a key. */
export function clearAllIdempotencyKeys(): void {
  held.clear();
}
