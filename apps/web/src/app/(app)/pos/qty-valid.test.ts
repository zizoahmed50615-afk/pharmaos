import { describe, expect, it } from 'vitest';
import { hasInvalidQuantity, qtyIsInvalid } from './qty-valid';

describe('a quantity that can be charged for', () => {
  it('refuses zero and negative quantities', () => {
    // -2 was accepted by the old rule: it lowered the total and the server refused it after the
    // cashier had opened the pay dialog.
    expect(qtyIsInvalid(0)).toBe(true);
    expect(qtyIsInvalid(-2)).toBe(true);
    expect(qtyIsInvalid('-2')).toBe(true);
    expect(qtyIsInvalid('0')).toBe(true);
  });

  it('refuses a quantity that is not a number at all', () => {
    expect(qtyIsInvalid('')).toBe(true);
    expect(qtyIsInvalid('abc')).toBe(true);
    expect(qtyIsInvalid(Number.NaN)).toBe(true);
    expect(qtyIsInvalid(undefined)).toBe(true);
    expect(qtyIsInvalid(null)).toBe(true);
  });

  it('accepts a real quantity, including a fractional one', () => {
    expect(qtyIsInvalid(1)).toBe(false);
    expect(qtyIsInvalid('3')).toBe(false);
    expect(qtyIsInvalid(2.5)).toBe(false);
  });

  it('blocks the cart when any line is invalid', () => {
    expect(hasInvalidQuantity([{ qty: '2' }, { qty: '-1' }], [200, -100])).toBe(true);
    expect(hasInvalidQuantity([{ qty: '2' }], [200])).toBe(false);
  });

  it('blocks the cart when a money figure failed to compute', () => {
    expect(hasInvalidQuantity([{ qty: '2' }], [Number.NaN])).toBe(true);
  });
});
