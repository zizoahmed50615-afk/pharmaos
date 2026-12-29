/**
 * What the close screen needs to know about a drawer's count, in one place.
 *
 * The rule (accepted by the owner 2026-12-14 23:50): a shift close needs a written
 * reason for any cash difference. The server enforces it and refuses with E-CSH-007,
 * but a cashier should never learn a rule by being blocked at the last button, so
 * the screen asks as soon as the figures differ. Both sides read the same
 * definition of "differ" from here: the count and the expected figure are money at
 * two decimals, so a difference smaller than half a piaster is not a difference.
 *
 * The direction is part of the answer because "short 10.00" and "over 10.00" are
 * different facts: a reconciliation that says only "difference of 10.00" leaves the
 * person to work out which one they are explaining.
 */

export type CloseDiscrepancyDirection = 'short' | 'over' | 'none';

export interface CloseDiscrepancy {
  direction: CloseDiscrepancyDirection;
  /** Absolute difference, at two decimals. 0 when the drawer matches. */
  amount: number;
  needsReason: boolean;
}

export function closeDiscrepancy(expected: number, counted: number | null): CloseDiscrepancy {
  if (counted === null || !Number.isFinite(counted) || !Number.isFinite(expected)) {
    return { direction: 'none', amount: 0, needsReason: false };
  }
  const cents = Math.round((counted - expected) * 100);
  if (cents === 0) return { direction: 'none', amount: 0, needsReason: false };
  return {
    direction: cents < 0 ? 'short' : 'over',
    amount: Math.abs(cents) / 100,
    needsReason: true,
  };
}
