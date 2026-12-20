import { describe, expect, it } from 'vitest';

import { amountOf, centsOf, lineCents, percentOfCents, sumCents } from './money';

describe('pos money in minor units', () => {
  it('pos.money-a-subtotal-of-awkward-prices-is-exact', () => {
    // The float sum of these is 0.30000000000000004; the minor-unit sum is 30.
    const lines = [lineCents('1', '0.10'), lineCents('1', '0.20')];
    expect(sumCents(lines)).toBe(30);
    expect(amountOf(sumCents(lines))).toBe(0.3);
  });

  it('pos.money-a-fractional-quantity-rounds-once-per-line', () => {
    // Half a bottle at 3.33 is 1.665: one rounding, half up, to 1.67.
    expect(lineCents('0.5', '3.33')).toBe(167);
    // Three at 0.335 does not exist on the wire (prices carry two places), but the
    // rule is stated: the unit price is converted first, then multiplied.
    expect(lineCents('3', '0.34')).toBe(102);
  });

  it('pos.money-an-unusable-quantity-is-nan-not-zero', () => {
    // Zero would silently drop a line from the total; NaN is skipped by sumCents and
    // rendered as a dash, which is what the cart row does.
    expect(Number.isNaN(lineCents('0', '5.00'))).toBe(true);
    expect(Number.isNaN(lineCents('abc', '5.00'))).toBe(true);
    expect(sumCents([lineCents('2', '5.00'), lineCents('abc', '5.00')])).toBe(1000);
  });

  it('pos.money-a-percentage-rounds-half-up-like-the-server', () => {
    // 10% of 12.35 = 1.235 -> 1.24, not 1.23.
    expect(percentOfCents(1235, 10)).toBe(124);
    // 33.33% of 1.00 = 0.3333 -> 0.33.
    expect(percentOfCents(100, 33.33)).toBe(33);
  });

  it('pos.money-a-string-from-the-wire-is-read-once', () => {
    expect(centsOf('12.50')).toBe(1250);
    expect(centsOf(12.5)).toBe(1250);
    expect(Number.isNaN(centsOf('—'))).toBe(true);
  });
});
