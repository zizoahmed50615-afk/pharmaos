import { describe, expect, it } from 'vitest';

import { drawerIdentity } from './cashier-drawer';

// The fixture the scorer read on 2026-12-19. These are the numbers on the frame.
const SHIFT = {
  openingFloat: '500.00',
  cashNet: '1240.00',
  cashExpenses: '180.00',
  cashIn: '100.00',
  cashOut: '50.00',
  expected: '1610.00',
};

describe('drawerIdentity', () => {
  it('the headline equals the sum of the terms drawn beside it', () => {
    const d = drawerIdentity(SHIFT);
    expect(d.computed).toBe('1610.00');
    expect(d.agrees).toBe(true);
  });

  it('does not double count the refund and the collection, which are inside the net figure', () => {
    // The naive reading of the card - float + sales - refund + collection - expenses + in - out -
    // gives 1,670.00. If the identity ever produced that, the card would be telling a cashier
    // they are 60.00 over at close.
    const d = drawerIdentity(SHIFT);
    expect(d.computed).not.toBe('1670.00');
  });

  it('says so when the payload disagrees with its own terms', () => {
    const d = drawerIdentity({ ...SHIFT, expected: '1670.00' });
    expect(d.agrees).toBe(false);
    expect(d.computed).toBe('1610.00');
    expect(d.expected).toBe('1670.00');
  });

  it('is exact in piasters, not in floats', () => {
    const d = drawerIdentity({
      openingFloat: '0.10',
      cashNet: '0.20',
      cashExpenses: '0.00',
      cashIn: '0.00',
      cashOut: '0.00',
      expected: '0.30',
    });
    expect(d.computedCents).toBe(30);
    expect(d.agrees).toBe(true);
  });
});

// THE TILL CARD'S OWN IDENTITY, and the reason it exists: `till_day_report` sums each session's
// `expected_cash`, and the till fixture asserted 3,610.50 beside five terms that reach 4,145.50 -
// a 535.00 gap no figure on the card explained. The card prints what this returns, so it cannot
// show a total its terms do not produce.
describe('the till card drawer identity', () => {
  const till = {
    openingFloat: '500.00',
    cashNet: '2845.50',
    cashExpenses: '150.00',
    cashIn: '1100.00',
    cashOut: '150.00',
  };

  it('adds the five terms the till card prints', () => {
    const identity = drawerIdentity({ ...till, expected: '4145.50' });
    expect(identity.computed).toBe('4145.50');
    expect(identity.agrees).toBe(true);
  });

  // THE WRONG ANSWER, PINNED. 3,610.50 is what the fixture asserted, and a card that prints its
  // payload instead of its terms reproduces it exactly - which is how a 535.00 gap shipped to a
  // scorer and was read as a product defect.
  it('does not reproduce the fixture total that its own terms do not reach', () => {
    const identity = drawerIdentity({ ...till, expected: '3610.50' });
    expect(identity.computed).toBe('4145.50');
    expect(identity.computed).not.toBe('3610.50');
    expect(identity.agrees).toBe(false);
  });
});
