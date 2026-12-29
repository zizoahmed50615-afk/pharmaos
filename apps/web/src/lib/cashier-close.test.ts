import { describe, expect, it } from 'vitest';

import { closeDiscrepancy } from './cashier-close';

describe('close discrepancy: the screen asks before the server refuses', () => {
  it('close.matches: an exact count needs no reason', () => {
    expect(closeDiscrepancy(100, 100)).toEqual({
      direction: 'none',
      amount: 0,
      needsReason: false,
    });
  });

  it('close.short: a short drawer names short and its size', () => {
    expect(closeDiscrepancy(100, 90)).toEqual({
      direction: 'short',
      amount: 10,
      needsReason: true,
    });
  });

  it('close.over: an overage names over, not just a size', () => {
    expect(closeDiscrepancy(100, 112.5)).toEqual({
      direction: 'over',
      amount: 12.5,
      needsReason: true,
    });
  });

  it('close.piaster: money is compared at two decimals, not as floats', () => {
    // 0.1 + 0.2 arithmetic must not manufacture a difference that needs a reason.
    expect(closeDiscrepancy(0.1 + 0.2, 0.3).needsReason).toBe(false);
    // A real piaster is a real difference.
    expect(closeDiscrepancy(100, 100.01)).toEqual({
      direction: 'over',
      amount: 0.01,
      needsReason: true,
    });
    // Less than half a piaster cannot exist in a count and is not a difference.
    expect(closeDiscrepancy(100, 100.004).needsReason).toBe(false);
  });

  it('close.empty: nothing counted yet asks nothing', () => {
    expect(closeDiscrepancy(100, null).needsReason).toBe(false);
    expect(closeDiscrepancy(100, Number.NaN).needsReason).toBe(false);
  });
});
