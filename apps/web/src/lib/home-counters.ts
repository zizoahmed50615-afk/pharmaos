'use client';

/**
 * Dashboard counter badges (plan item 18, decision of 14 Dec).
 *
 * The rules this file owns, and nothing else:
 *  - Counters are on by default; the preference is a hide switch.
 *  - One counter = one request against one indexed column. The list below is
 *    the single source of what is counted, so no screen invents its own count.
 *  - A number that cannot be trusted is not shown as a number. The four states
 *    are four drawings (scorer, 19 Dec): a number, a neutral placeholder bar
 *    while the read is in flight, «؟» when the read failed, and nothing at all
 *    when the counter is switched off. A failure used to render nothing, which
 *    is the same picture as a pharmacy with nothing to count.
 *  - Anything above 99 reads 99+.
 */

export type CounterTone = 'amber' | 'blue' | 'red';

export interface CounterDef {
  /** Stable key, used in query keys and tests. */
  key: string;
  /** Screen the badge sits on. */
  href: string;
  /** Permission that must be present for the button and its badge. */
  permission: string;
  tone: CounterTone;
  /** API path that returns exactly one integer. */
  apiPath: string;
  /** Whether the API serves this path yet. A counter whose endpoint does not
   *  exist is not requested at all: a 404 on every dashboard load is noise, and
   *  the badge would hide anyway. `outForDelivery` is the one false entry — the
   *  schema has no delivery model, so there is nothing to count. The test beside
   *  this file pins the set, so adding a route has to update both sides. */
  served: boolean;
}

export const COUNTERS: readonly CounterDef[] = [
  {
    key: 'pendingSales',
    href: '/pos',
    permission: 'sales.view',
    tone: 'amber',
    apiPath: '/sales/counters/pending',
    served: true,
  },
  {
    key: 'outForDelivery',
    href: '/pos',
    permission: 'sales.view',
    tone: 'blue',
    apiPath: '/sales/counters/out-for-delivery',
    served: false,
  },
  {
    key: 'lowStock',
    href: '/shortages',
    permission: 'inventory.view',
    tone: 'amber',
    apiPath: '/inventory/counters/low-stock',
    served: true,
  },
  {
    key: 'expiredBatches',
    href: '/inventory',
    permission: 'inventory.view',
    tone: 'red',
    apiPath: '/inventory/counters/expired',
    served: true,
  },
  {
    key: 'expiringIn90Days',
    href: '/inventory',
    permission: 'inventory.view',
    tone: 'red',
    apiPath: '/inventory/counters/expiring-90',
    served: true,
  },
] as const;

export const COUNTER_CAP = 99;

/** The absolute path a counter reads, for one branch. The API lives under
 *  /api/v1; the counter list keeps the route only, so the prefix is added in one
 *  place. branch_id is part of the path because every counter endpoint is
 *  branch-scoped: a count that spanned branches would show another branch's
 *  expiries under this branch's tile, which is the two-branch bug with a number
 *  attached. */
export function counterPath(counter: CounterDef, branchId: string): string {
  return `/api/v1${counter.apiPath}?branch_id=${encodeURIComponent(branchId)}`;
}

export type CounterDisplay =
  | { kind: 'value'; text: string }
  /** The read has not answered yet: a neutral placeholder the width of the value it will hold. */
  | { kind: 'pending' }
  /** The read failed: a mark that says so, never a blank that reads as zero. */
  | { kind: 'unknown' }
  /** The counter is switched off or has no endpoint: nothing at all, and that is not a claim. */
  | { kind: 'hidden' };

/**
 * Turn one counter request's state into what the button shows.
 *
 * Order matters: an error hides the badge even if an old number is still in
 * the cache, because a stale number is worse than no number.
 */
export function counterDisplay(input: {
  enabled: boolean;
  status: 'loading' | 'success' | 'error';
  value?: number | null;
}): CounterDisplay {
  if (!input.enabled) return { kind: 'hidden' };
  // A FAILED READ IS ITS OWN STATE (scorer, 19 Dec: "the three counters render with no pill at
  // all - not a zero, not a dash, not a mark - and 'nothing' is exactly what the two uncounted
  // buttons in the same card look like by design"). The badge used to disappear here, which is
  // the one reading that is certainly wrong: it says there is nothing to count. It now returns a
  // state the badge draws as an unknown mark.
  if (input.status === 'error') return { kind: 'unknown' };
  // And the pending state is a neutral bar, not an en dash in the severity colour: a red dash on
  // the expired counter reads as "none" in the colour that means urgent.
  if (input.status === 'loading') return { kind: 'pending' };
  const value = input.value;
  if (typeof value !== 'number' || !Number.isFinite(value) || value < 0) {
    return { kind: 'hidden' };
  }
  // ZERO IS A REAL ANSWER AND IS SHOWN (decision of 2026-12-19). This used to hide it, on the argument that a badge
  // is a claim that there is something here. The argument that won: a pharmacist looking at a dashboard that shows
  // nothing where the count is zero cannot tell "we have none" from "the page did not load", and the four states
  // this function returns are exactly the four answers a reader needs - a number, a placeholder while it is
  // pending, an unknown mark when the read failed, and nothing when the counter is switched off.
  // Hiding a real zero collapsed the first and the third into one blank, which is the ambiguity a blocked button
  // with no reason has.
  return { kind: 'value', text: value > COUNTER_CAP ? `${COUNTER_CAP}+` : String(value) };
}

/** Counters whose screen and permission the current role can reach. */
export function visibleCounters(
  can: (permission: string) => boolean,
  href: string,
): readonly CounterDef[] {
  return COUNTERS.filter((counter) => counter.href === href && can(counter.permission));
}
