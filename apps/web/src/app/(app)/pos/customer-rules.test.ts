import { describe, expect, it } from 'vitest';

import {
  anonymousSaleSteps,
  looksLikePhone,
  newCustomerReady,
  onAccountAllowed,
  orderMatches,
  phoneDigits,
} from './customer-rules';

/**
 * THE RULES, IN THE SUITE, WITH THE SAME CASES THE STANDALONE PROOF RUNS.
 *
 * Each block was seen red with its own defect planted (the plants and their output are recorded
 * in apps/web/scripts/prove-pos-customer-rules.mjs, which runs the identical assertions on a
 * tree with no node_modules). A test that has never been red is a comment.
 */
const customer = (over: Partial<{ phone: string | null; credit_limit: string | null }> = {}) => ({
  id: 'c',
  name: 'n',
  phone: null as string | null,
  loyalty_points: 0,
  balance: '0.00',
  credit_limit: null as string | null,
  ...over,
});

describe('the on-account control exists only with terms and the grant', () => {
  it('draws nothing without a customer', () => {
    expect(onAccountAllowed(null, true)).toBe(false);
  });
  it('draws nothing with terms but no grant', () => {
    expect(onAccountAllowed(customer({ credit_limit: '500.00' }), false)).toBe(false);
  });
  it('draws nothing with the grant but no terms', () => {
    expect(onAccountAllowed(customer({ credit_limit: null }), true)).toBe(false);
  });
  it('draws the control when both hold', () => {
    expect(onAccountAllowed(customer({ credit_limit: '500.00' }), true)).toBe(true);
  });
});

describe('the search puts the phone match first', () => {
  const rows = [
    customer({ phone: '0223456789' }),
    customer({ phone: '01001234567' }),
  ];
  it('orders a phone term by the phone, not by the name order the API returned', () => {
    expect(orderMatches(rows, '0100').map((row) => row.phone)).toEqual([
      '01001234567',
      '0223456789',
    ]);
  });
  it('leaves a name term in the order it arrived', () => {
    expect(orderMatches(rows, 'أحمد')).toBe(rows);
  });
});

describe('creation needs a name and a real number', () => {
  it('refuses a name with no number', () => {
    expect(newCustomerReady('أحمد', '')).toBe(false);
  });
  it('refuses a single digit', () => {
    expect(newCustomerReady('أحمد', '0')).toBe(false);
  });
  it('refuses a number with no name', () => {
    expect(newCustomerReady(' ', '01001234567')).toBe(false);
  });
  it('accepts a name and a mobile number however it was typed', () => {
    expect(newCustomerReady('أحمد سمير', '0100 123 4567')).toBe(true);
  });
});

describe('a walk-in sale pays nothing for the customer surface', () => {
  it('is zero steps when the drawer is closed and nothing is required', () => {
    expect(anonymousSaleSteps({ drawerOpen: false, requiredControls: 0 })).toBe(0);
  });
  it('counts an open drawer', () => {
    expect(anonymousSaleSteps({ drawerOpen: true, requiredControls: 0 })).toBe(1);
  });
  it('counts every required control', () => {
    expect(anonymousSaleSteps({ drawerOpen: false, requiredControls: 2 })).toBe(2);
  });
});

describe('a name that carries a digit is not a phone number', () => {
  it('rejects a name with digits in it', () => {
    expect(looksLikePhone('أحمد 0100')).toBe(false);
  });
  it('accepts a number typed with spaces', () => {
    expect(looksLikePhone('0100 123 4567')).toBe(true);
  });
  it('keeps only the digits', () => {
    expect(phoneDigits('0100-123 4567')).toBe('01001234567');
  });
});
