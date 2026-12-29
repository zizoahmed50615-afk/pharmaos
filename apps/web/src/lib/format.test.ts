import { describe, expect, it } from 'vitest';

import { formatDeduction, toInputAmount } from './format';

describe('formatDeduction', () => {
  it('gives a positive amount its own minus sign', () => {
    expect(formatDeduction('4.50')).toBe('\u22124.50');
    expect(formatDeduction('1,240.00')).toBe('\u22121,240.00');
  });

  it('leaves zero and an already-signed amount alone', () => {
    expect(formatDeduction('0.00')).toBe('0.00');
    expect(formatDeduction('-4.50')).toBe('-4.50');
    expect(formatDeduction('\u22124.50')).toBe('\u22124.50');
  });

  it('never turns an empty string into a bare minus', () => {
    expect(formatDeduction('')).toBe('');
  });
});

describe('toInputAmount', () => {
  it('is the shape an input can hold, not the shape a reader reads', () => {
    // The two are not interchangeable: this one has no grouping and no currency, so a field holding it
    // parses back. formatAmount of the same value groups, and formatMoney adds a symbol.
    expect(toInputAmount(49950)).toBe('49950.00');
    expect(toInputAmount('1234.5')).toBe('1234.50');
    expect(toInputAmount(0)).toBe('0.00');
    // A value that cannot be a number is an EMPTY FIELD rather than "NaN" in it.
    expect(toInputAmount('')).toBe('');
    expect(toInputAmount(null)).toBe('');
    expect(toInputAmount(undefined)).toBe('');
    expect(toInputAmount('abc')).toBe('');
    expect(toInputAmount(Number.NaN)).toBe('');
  });
});
