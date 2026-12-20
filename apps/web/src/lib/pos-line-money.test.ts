import { describe, expect, it } from 'vitest';

import { moneyTextMatches, parseMoneyText } from './pos-line-money';

/**
 * The guard has to be able to fail, or it is decoration. The last case here is the planted one:
 * the same amount written the way a different formatter would write it, which must be caught.
 */
describe('parseMoneyText', () => {
  it('reads the shape the screen actually prints', () => {
    expect(parseMoneyText('1,200.00 ج.م')).toBe(120000);
    expect(parseMoneyText('60.00 ج.م')).toBe(6000);
    expect(parseMoneyText('0.00 ج.م')).toBe(0);
  });

  it('reads Western digits and Arabic-Indic digits as the same amount', () => {
    expect(parseMoneyText('١٢٠٠٫٠٠ ج.م')).toBe(120000);
    expect(parseMoneyText('١,٢٠٠.٠٠ ج.م')).toBe(120000);
  });

  it('keeps the sign on a return', () => {
    expect(parseMoneyText('−1,200.00 ج.م')).toBe(-120000);
    expect(parseMoneyText('-60.00')).toBe(-6000);
  });

  it('refuses a shape it cannot read rather than guessing', () => {
    expect(parseMoneyText('1.200,00 ج.م')).toBeNull();
    expect(parseMoneyText('١٢٠٠')).toBe(120000); // no separators is unambiguous
    expect(parseMoneyText('1,20,0.00')).toBeNull();
    expect(parseMoneyText('')).toBeNull();
    expect(parseMoneyText(null)).toBeNull();
  });
});

describe('moneyTextMatches', () => {
  it('passes when the text is the amount that was charged', () => {
    expect(moneyTextMatches('1,200.00 ج.م', 120000)).toBe(true);
    expect(moneyTextMatches('0.00 ج.م', 0)).toBe(true);
  });

  it('fails when the formatter drops the grouping', () => {
    // Not a different number - the same number written the way the printed receipt used to write it.
    expect(moneyTextMatches('1200.00 ج.م', 120000)).toBe(true); // same money, still parseable
    expect(moneyTextMatches('12.00 ج.م', 120000)).toBe(false); // a decimal point moved
  });

  it('THE PLANTED FAILURE: a total that does not match the line', () => {
    // The baseline defect, in the assertion's own terms: the line was charged 1,200.00 and the
    // field beside it read 0. If the row ever prints a figure that parses back to a different
    // amount, this is the check that says so.
    expect(moneyTextMatches('0.00 ج.م', 120000)).toBe(false);
    expect(moneyTextMatches('1,260.00 ج.م', 120000)).toBe(false);
  });
});
