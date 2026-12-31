/**
 * A FETCH THAT CANNOT WAIT FOR EVER.
 *
 * On 31 Dec 2026 the contrast stability job hung for 45 minutes and was killed by the workflow's own
 * `timeout-minutes: 45` - 3.3x its 13m28s precedent. The log said where: sweep 1 of 5 printed all 36
 * page-state-width rows and finished in about two and a half minutes, then the first line of sweep 2
 * (`contrast rendered: measured on HEAD at ...`) printed at 15:52:48 and nothing followed until the
 * kill at 16:34:58.
 *
 * The wait was one `fetch`. `attach()` spawns Chrome and then polls
 * `http://127.0.0.1:<port>/json/list`; the poll loop's budget bounds HOW MANY polls it makes, not how
 * long a single one takes, and `fetch` has no default timeout. A port that accepts the TCP connection
 * and never answers - a browser still shutting down, a half-open socket - leaves that await pending
 * for ever, so the loop never reaches its next poll, its next attempt, or any ceiling of its own.
 *
 * THE ARITHMETIC, because a ceiling that is a hope is not a ceiling. A DevTools endpoint on the
 * loopback answers in single-digit milliseconds when it answers at all, so ATTACH_FETCH_TIMEOUT_MS is
 * 500: two and a half polls' worth at the usual 200ms interval, and roughly fifty times the slowest
 * honest answer measured. The worst case for a gate is then its own iteration count times
 * (500ms + its sleep), and every gate's iteration count is a literal in its file - 90 polls is 54
 * seconds, 150 polls is 105 seconds - instead of unbounded.
 *
 * THIS IS NOT A SHORTER BUDGET. A gate that attaches successfully is unaffected: the timeout never
 * fires on a port that answers. It only changes what a port that never answers costs.
 */
export const ATTACH_FETCH_TIMEOUT_MS = 500;

/** `fetch`, bounded: a stalled DevTools port costs one poll rather than the whole job. */
export const attachFetch = (url, init = {}) =>
  fetch(url, { ...init, signal: globalThis.AbortSignal.timeout(ATTACH_FETCH_TIMEOUT_MS) });
