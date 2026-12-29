/**
 * THE SMALL DERIVATIONS THE INVENTORY SCREEN KEEPS GETTING WRONG, in one testable place.
 *
 * Each of these was a defect found by reading the screen rather than by a test:
 *
 * - the expiry tab's empty state tested the BRANCH's total alert count instead of the count in the
 *   window the person had selected, so choosing «منتهي» on a day when nothing had expired but
 *   something expires in thirty days drew an empty tab;
 * - the receive dialog took "the deepest packaging level" two different ways: sorted by `level` for
 *   the label it prints, and "the last element of the array" for the level it actually records the
 *   receipt against. Two criteria for one fact is how a receipt ends up on a level the screen never
 *   named.
 */

export type AlertBucketKey = 'expired' | 'within_30' | 'within_60' | 'within_90';

export const ALL_ALERT_BUCKETS: readonly AlertBucketKey[] = [
  'expired',
  'within_30',
  'within_60',
  'within_90',
];

/** The buckets a window shows. «expired» and «expiring» are filters over the same four. */
export function visibleAlertBuckets(windowKey: string | null): readonly AlertBucketKey[] {
  if (windowKey === 'expired') return ['expired'];
  if (windowKey === 'expiring') return ['within_30', 'within_60', 'within_90'];
  return ALL_ALERT_BUCKETS;
}

/** The number the selected window actually holds - the only count an empty state may test. */
export function windowAlertCount(
  buckets: Partial<Record<AlertBucketKey, { count: number }>>,
  windowKey: string | null,
): number {
  return visibleAlertBuckets(windowKey).reduce((sum, key) => sum + (buckets[key]?.count ?? 0), 0);
}

export interface PackagingLevelLike {
  id: string;
  level: number;
}

/**
 * The deepest packaging level - the smallest sellable unit - by ONE criterion: `level`.
 *
 * The order of the array the API returns is not part of the contract, so anything that reads
 * `levels[levels.length - 1]` is relying on a fact nobody promised. Both the label the dialog
 * prints and the level the receipt is recorded against come from here.
 */
export function deepestLevel<T extends PackagingLevelLike>(levels: readonly T[]): T | null {
  let deepest: T | null = null;
  for (const level of levels) {
    if (deepest === null || level.level > deepest.level) deepest = level;
  }
  return deepest;
}
