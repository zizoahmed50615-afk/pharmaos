/**
 * WHAT A BUSY SERVER SAYS AT THE COUNTER, AND WHAT THE SCREEN DOES ABOUT IT.
 *
 * THE DEFECT THIS ANSWERS. A 503 mid-sale reached the cashier as the same generic sentence every
 * other failure gets ("something went wrong"), from a toast that was gone three seconds later. Two
 * facts were lost on the way: the server had said WHEN it would answer (`Retry-After`), and the
 * sale itself was safe - the basket is screen state and `POST /pos/sale` carries an idempotency key,
 * so the attempt can be repeated without selling the box twice. A cashier who is told "something
 * went wrong" beside a full cart has to decide, at the counter, whether the money was taken, whether
 * to start over, and whether the queue behind them is their fault.
 *
 * WHAT THIS MODULE DECIDES, and nothing else: whether a failure is the busy case at all, how long the
 * screen waits before its one automatic retry, and what figure the sentence may print. The words live
 * in the dictionary; the screen that draws them is `components/server-busy-notice.tsx`.
 *
 * WHAT IT REFUSES TO DO. It does not treat every 503 as busy. A 503 with no `Retry-After` is the
 * database answering after it died - the API has no idea when it will be back, and inventing a wait
 * would make the screen promise something nobody measured. That status keeps the existing path.
 */

/** The status the maintenance gate and a dead database answer with. */
export const BUSY_STATUS = 503;

/**
 * The longest wait the sentence prints.
 *
 * A figure is useful when the cashier can decide whether to wait or to ask the customer to come
 * back; "بعد 12 دقيقة" beside a pay button is neither. Past a minute the sentence drops the number
 * and says the server is busy without pretending to know when.
 */
export const BUSY_SHOWN_MAX_SECONDS = 60;

/**
 * The longest wait the screen will hold itself for before retrying.
 *
 * The retry is a courtesy that has to finish inside the sale: a cashier waiting 40 seconds on a
 * spinner has lost the sale anyway. Above this the screen says the server is busy and leaves the
 * next attempt to the person at the counter, who can see the queue.
 */
export const BUSY_RETRY_MAX_SECONDS = 30;

export interface ServerBusy {
  /** What the server asked for, in whole seconds. */
  retryAfterSeconds: number;
  /** How long to wait before the one automatic retry; null when the wait is too long to hold. */
  retryDelayMs: number | null;
  /** The figure the sentence may print; null when the wait is too long to be useful. */
  shownSeconds: number | null;
}

/** What the screen needs in order to say the state: the figure, and whether a retry is still coming. */
export interface BusyNoticeState {
  seconds: number | null;
  retryArmed: boolean;
}

/**
 * The busy case, or null.
 *
 * `status` and `retryAfterSeconds` are carried by ApiRequestError (lib/api.ts). Everything else -
 * 401, 403, 409, 500, and a 503 the server did not date - returns null, which is the instruction to
 * keep the existing path: the generic sentence, the existing toasts, no retry.
 */
export function serverBusy(e: unknown): ServerBusy | null {
  const error = (typeof e === 'object' && e !== null ? e : {}) as {
    status?: unknown;
    retryAfterSeconds?: unknown;
  };
  if (error.status !== BUSY_STATUS) return null;
  const raw = error.retryAfterSeconds;
  if (typeof raw !== 'number' || !Number.isFinite(raw) || raw < 0) return null;
  const seconds = Math.round(raw);
  return {
    retryAfterSeconds: seconds,
    retryDelayMs: seconds <= BUSY_RETRY_MAX_SECONDS ? seconds * 1000 : null,
    shownSeconds: seconds >= 1 && seconds <= BUSY_SHOWN_MAX_SECONDS ? seconds : null,
  };
}

const sleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

/**
 * Send the sale once; if the server is busy, say so and send the SAME request once more.
 *
 * THE SAME REQUEST IS THE WHOLE SAFETY. `send` closes over one body, and apiFetch mints the
 * Idempotency-Key from that body's content (lib/idempotency.ts) and keeps it on failure - so the
 * second attempt carries the first one's key, and a server that had already committed the invoice
 * answers with that invoice instead of creating a second one. Nothing here mints, stores or
 * forwards a key: a retry with a key of its own would be the double sale this exists to prevent.
 *
 * `onBusy` is called with the state to show (and with null when the state ends), never with a
 * sentence: the screen owns the words.
 */
export async function submitSaleWithOneRetry<T>(
  send: () => Promise<T>,
  {
    onBusy,
    wait = sleep,
  }: {
    onBusy: (state: BusyNoticeState | null) => void;
    /** Injected by the tests so a two-second wait is not two seconds of suite. */
    wait?: (ms: number) => Promise<void>;
  },
): Promise<T> {
  try {
    const result = await send();
    onBusy(null);
    return result;
  } catch (first) {
    const busy = serverBusy(first);
    // Not the busy case: the caller's existing error path owns it.
    if (busy === null) throw first;
    onBusy({ seconds: busy.shownSeconds, retryArmed: busy.retryDelayMs !== null });
    if (busy.retryDelayMs === null) throw first;
    await wait(busy.retryDelayMs);
    try {
      const result = await send();
      onBusy(null);
      return result;
    } catch (second) {
      // The retry is spent either way. Still busy keeps the notice (with no promise of another
      // attempt); a different failure clears it, because its own sentence is about to be shown.
      const again = serverBusy(second);
      onBusy(again === null ? null : { seconds: again.shownSeconds, retryArmed: false });
      throw second;
    }
  }
}
