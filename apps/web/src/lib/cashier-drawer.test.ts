import { describe, expect, it } from 'vitest';

import { drawerDiscrepancy, drawerIdentity } from './cashier-drawer';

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

// THE DIFFERENCE ON THE SCREEN A PHARMACIST CLOSES THE DAY WITH. On 2026-12-20 the till card
// printed «عجز 10.50» beside expected 4,145.50 and counted 3,600.00 - a drawer short 545.50. The
// harness fixture typed '-10.50' against the expected it carried before the drawer identity moved
// that figure from 3,610.50 to 4,145.50, and 3,610.50 - 3,600.00 is exactly 10.50. The close
// freezes `counted - expected` (cashier_service.py:645), so that is what these pin.
describe('drawerDiscrepancy', () => {
  it('is counted minus expected, the way a close freezes it', () => {
    expect(drawerDiscrepancy('4145.50', '3600.00')).toBe('-545.50');
  });

  // THE WRONG ANSWER, PINNED. 10.50 is what the row said, and it is what the OLD expected
  // produces against the same counted cash - which is how a typed difference drifts from its
  // own terms and still looks like a plausible number.
  it('does not produce the figure the fixture typed against its old expected', () => {
    expect(drawerDiscrepancy('3610.50', '3600.00')).toBe('-10.50');
    expect(drawerDiscrepancy('4145.50', '3600.00')).not.toBe('-10.50');
  });

  it('is 0.00 when the drawer counts what its own terms expect', () => {
    expect(drawerDiscrepancy('4145.50', '4145.50')).toBe('0.00');
  });

  it('carries the drawer sign: positive is over, negative is short', () => {
    expect(drawerDiscrepancy('3600.00', '3700.00')).toBe('100.00');
    expect(drawerDiscrepancy('3700.00', '3600.00')).toBe('-100.00');
  });

  // A grouped string reaches this only from a fixture, and it must not become NaN on the way.
  it('reads a grouped string as the amount it is', () => {
    expect(drawerDiscrepancy('4,145.50', '3,600.00')).toBe('-545.50');
  });
});
