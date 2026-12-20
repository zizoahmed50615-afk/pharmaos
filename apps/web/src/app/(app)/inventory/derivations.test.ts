import { describe, expect, it } from 'vitest';

import { deepestLevel, visibleAlertBuckets, windowAlertCount } from './derivations';

describe('the expiry window count', () => {
  const buckets = {
    expired: { count: 0 },
    within_30: { count: 4 },
    within_60: { count: 2 },
    within_90: { count: 1 },
  };

  it('counts only the buckets the selected window shows', () => {
    // The bug: the empty state tested the branch total (7) instead of the window's own count (0),
    // so «منتهي» on a day with nothing expired drew nothing at all instead of saying so.
    expect(windowAlertCount(buckets, 'expired')).toBe(0);
    expect(windowAlertCount(buckets, 'expiring')).toBe(7);
    expect(windowAlertCount(buckets, null)).toBe(7);
  });

  it('names the buckets for each window', () => {
    expect(visibleAlertBuckets('expired')).toEqual(['expired']);
    expect(visibleAlertBuckets('expiring')).toEqual(['within_30', 'within_60', 'within_90']);
    expect(visibleAlertBuckets(null)).toHaveLength(4);
  });

  it('treats a bucket the API did not send as zero rather than NaN', () => {
    expect(windowAlertCount({ within_30: { count: 3 } }, 'expiring')).toBe(3);
  });
});

describe('the deepest packaging level', () => {
  it('is the highest level, not the last element', () => {
    const levels = [
      { id: 'box', level: 3 },
      { id: 'strip', level: 1 },
      { id: 'tablet', level: 2 },
    ];
    expect(deepestLevel(levels)?.id).toBe('box');
  });

  it('is null for no levels, so the caller cannot record a receipt against nothing', () => {
    expect(deepestLevel([])).toBeNull();
  });

  it('is stable when two levels tie', () => {
    const levels = [
      { id: 'a', level: 2 },
      { id: 'b', level: 2 },
    ];
    expect(deepestLevel(levels)?.id).toBe('a');
  });
});
