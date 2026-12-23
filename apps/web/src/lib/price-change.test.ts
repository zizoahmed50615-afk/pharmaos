/**
 * Re-pricing after a refusal: the cart takes the server's figures, the cashier sees which line
 * moved, and nothing is charged.
 */
import { describe, expect, it } from 'vitest';

import type { CartLine } from './pos-cart-store';
import { applyPriceChange, priceChangeFromError, type PriceChange } from './price-change';

function line(over: Partial<CartLine> = {}): CartLine {
  return {
    medicationId: 'med-1',
    name: 'باراسيتامول 500',
    shelfLocation: 'A-12',
    levels: [],
    packagingId: 'pack-1',
    unitName: 'علبة',
    unitPrice: '10.00',
    qty: '2',
    requiresPrescription: false,
    controlled: false,
    prescriptionItemId: null,
    prescriptionRemainingHint: null,
    expiryWarning: null,
    ...over,
  };
}

const change = (over: Partial<PriceChange> = {}): PriceChange => ({
  expectedTotal: '20.00',
  serverTotal: '24.00',
  currencyCode: 'EGP',
  lines: [
    {
      medication_id: 'med-1',
      packaging_id: 'pack-1',
      quantity: '2',
      unit_price: '12.00',
      line_total: '24.00',
    },
  ],
  ...over,
});

describe('priceChangeFromError', () => {
  it('reads the re-pricing evidence out of the refusal details', () => {
    const parsed = priceChangeFromError({
      code: 'E-PRC-001',
      details: [
        {
          expected_total: '20.00',
          server_total: '24.00',
          currency_code: 'EGP',
          lines: [
            {
              medication_id: 'med-1',
              packaging_id: 'pack-1',
              quantity: '2',
              unit_price: '12.00',
              line_total: '24.00',
            },
          ],
        },
      ],
    });
    expect(parsed?.serverTotal).toBe('24.00');
    expect(parsed?.expectedTotal).toBe('20.00');
    expect(parsed?.lines).toHaveLength(1);
  });

  it('is null for a refusal that carries no total, so no dialog asks for a figure it does not have', () => {
    // E-SYN-001 is also an invoice-number conflict. Opening the re-price dialog on that would ask
    // the cashier to confirm a number the server never sent.
    expect(priceChangeFromError({ code: 'E-SYN-001', details: [] })).toBeNull();
    expect(priceChangeFromError({ code: 'E-STK-001' })).toBeNull();
    expect(priceChangeFromError(new Error('offline'))).toBeNull();
    expect(priceChangeFromError(null)).toBeNull();
  });
});

describe('applyPriceChange', () => {
  it('re-prices by position and names the line that moved', () => {
    const cart = [line(), line({ medicationId: 'med-2', packagingId: 'pack-2', unitPrice: '5.00' })];
    const applied = applyPriceChange(cart, change({ lines: [] }));
    // No lines in the refusal: nothing is guessed at.
    expect(applied.moved).toHaveLength(0);
    expect(applied.lines[0]).toBe(cart[0]);

    const withLines = applyPriceChange(cart, {
      ...change(),
      lines: [
        { medication_id: 'med-1', packaging_id: 'pack-1', quantity: '2', unit_price: '12.00', line_total: '24.00' },
        { medication_id: 'med-2', packaging_id: 'pack-2', quantity: '2', unit_price: '5.00', line_total: '10.00' },
      ],
    });
    expect(withLines.moved).toEqual([
      { index: 0, name: 'باراسيتامول 500', oldPrice: '10.00', newPrice: '12.00' },
    ]);
    expect(withLines.lines[0]?.unitPrice).toBe('12.00');
    // An unchanged line keeps its identity, so only the moved row re-renders.
    expect(withLines.lines[1]).toBe(cart[1]);
  });

  it('does not re-price a line the refusal priced for a different pack', () => {
    // Position is the match, and the pack is the check on it: a stale cart that gained or lost a
    // line between the request and the answer must not take another line's price.
    const cart = [line({ packagingId: 'pack-9' })];
    const applied = applyPriceChange(cart, change());
    expect(applied.moved).toHaveLength(0);
    expect(applied.lines[0]?.unitPrice).toBe('10.00');
    expect(applied.totalsOnly).toBe(true);
  });

  it('says the total moved without a line price when that is what happened', () => {
    const cart = [line({ unitPrice: '12.00' })];
    const applied = applyPriceChange(cart, change());
    expect(applied.moved).toHaveLength(0);
    expect(applied.totalsOnly).toBe(true);
  });
});
