import { describe, expect, it } from 'vitest';

import { amountOf, centsOf, lineCents, percentOfCents, qtyMillis, sumCents, wireAmount } from './money';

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

describe('wireAmount', () => {
  it('pos.money-the-figure-on-the-wire-is-the-figure-on-the-screen', () => {
    // `expected_total` is compared by the server to its own total, so it is built from the same
    // integer cents the screen printed - never from a second float computation.
    expect(wireAmount(12850)).toBe('128.50');
    expect(wireAmount(0)).toBe('0.00');
    expect(wireAmount(5)).toBe('0.05');
    // Cents in, a two-decimal string out - the integer never becomes a fraction on the way.
    expect(wireAmount(Math.round(amountOf(3) * 100))).toBe('0.03');
    expect(wireAmount(2445)).toBe('24.45');
  });
});

describe('the client agrees with the server on the piastre', () => {
  it('pos.money-a-fractional-quantity-follows-the-server-decimal-rule', () => {
    // THE BUG THIS REPLACES. The line total was `Math.round(Number(qty) * cents)`, and a
    // fractional quantity is a binary fraction: 0.7 * 45 is 31.499999999999996 in a float, so the
    // till said 0.31 where the server's Decimal half-up says 0.32. Measured over 18 plausible
    // quantities x 20,000 prices: 292 pairs disagreed, every one of them fractional. With
    // `expected_total` on the wire that is a refused sale for a total that never changed.
    expect(lineCents('0.7', '0.45')).toBe(32);
    expect(lineCents('0.7', '1.65')).toBe(116);
    expect(lineCents('0.7', '3.35')).toBe(235);
    // Exact operands still round half up, once, per line.
    expect(lineCents('2.345', '10.00')).toBe(2345);
    expect(lineCents('0.125', '8.00')).toBe(100);
  });

  it('pos.money-a-quantity-is-parsed-from-its-digits-not-through-a-float', () => {
    expect(qtyMillis('0.7')).toBe(700);
    expect(qtyMillis('1')).toBe(1000);
    expect(qtyMillis('2.345')).toBe(2345);
    expect(qtyMillis(4)).toBe(4000);
    expect(Number.isNaN(qtyMillis('abc'))).toBe(true);
    expect(Number.isNaN(qtyMillis(''))).toBe(true);
    // A price is piastres, from the digits: 1.005 is not a price the API can send (NUMERIC(12,2)),
    // but a rounded one is better than a binary one if it ever does.
    expect(centsOf('0.29')).toBe(29);
    expect(centsOf('128.50')).toBe(12850);
  });
});
