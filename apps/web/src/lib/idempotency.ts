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
 *     new request and never a replay;
 *   - older than TTL_MS -> new key, so an abandoned ambiguous attempt cannot swallow
 *     a later real one.
 */

export const IDEMPOTENCY_KEY_TTL_MS = 120_000;

interface Held {
  signature: string;
  key: string;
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
  now: number = Date.now(),
  newId: () => string = () => crypto.randomUUID(),
): string {
  const previous = held.get(scope);
  if (
    previous !== undefined &&
    previous.signature === signature &&
    now - previous.at < IDEMPOTENCY_KEY_TTL_MS
  ) {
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
