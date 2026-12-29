/**
 * The drawer identity, as arithmetic the screen can print and a test can check.
 *
 * The scorer's finding of 2026-12-19: the shift card showed float 500.00, cash sales
 * 1,240.00, cash refund 60.00, collection 120.00, cash expenses 180.00, deposited 100.00
 * and withdrawn 50.00, and the headline said 1,610.00. Adding the tiles gives 1,670.00,
 * and a cashier who did that at close would report a 60.00 overage on the one screen where
 * being over is an accusation.
 *
 * The server is right and the card was unreadable. `cash_total` is the payments ledger's
 * NET cash for the session (cashier_service.py:293) - already net of refunds and already
 * containing collections - so those two tiles are a breakdown INSIDE the sales figure, and
 * adding them again double counts. The identity the server computes is:
 *
 *   expected = opening_float + net cash - cash expenses + paid in - paid out
 *
 * This module is that identity in one place, in integer piasters, so the card can show it
 * and a test can hold the fixture to it. A drawer total that is not derived from the tiles
 * beside it is a number nobody can check.
 */
export interface DrawerTerms {
  openingFloat: string;
  /** Net cash for the session: sales + collections - refunds. */
  cashNet: string;
  cashExpenses: string;
  cashIn: string;
  cashOut: string;
  /** The figure the payload carries, which is what a close freezes. */
  expected: string;
}

// The API sends plain decimal strings ('1240.00'). A grouped string ('1,240.00') reaches this
// only from a fixture, and on 2026-12-19 one did: Number('1,240.00') is NaN, so the identity
// printed «مجموع بنود الدرج NaN» over a card whose six tiles were all correct. A number the
// screen shows must never be NaN because of a separator, so the separators are stripped here
// and the fixture was corrected to the API's own format as well.
const cents = (value: string | null | undefined): number =>
  Math.round(Number(String(value ?? '0').replace(/[^0-9.+-]/g, '')) * 100);

export interface DrawerIdentity {
  computedCents: number;
  expectedCents: number;
  computed: string;
  expected: string;
  /** True when the headline is exactly the sum of the terms drawn beside it. */
  agrees: boolean;
}

/**
 * The drawer's difference, as the close computes it.
 *
 * `close_session` freezes `discrepancy = counted - expected` on the session row in the same
 * transaction as the close (cashier_service.py:645, written at :670), so the sign is the
 * drawer's: a negative figure is a shortage. The screen prints the frozen value rather than
 * recomputing it - the row is the record, and a report that recomputed would hide a row whose
 * halves disagree.
 *
 * Which is exactly what happened on 2026-12-20: the till card printed «عجز 10.50» beside
 * expected 4,145.50 and counted 3,600.00, a drawer short 545.50. The harness fixture typed
 * '-10.50' against the expected it had before the drawer identity moved that figure from
 * 3,610.50 to 4,145.50, and 3,610.50 - 3,600.00 is exactly 10.50. Derived here so a fixture
 * cannot drift from its own two halves, and pinned in a test so the wrong answer stays visible.
 */
export function drawerDiscrepancy(expected: string, counted: string): string {
  return ((cents(counted) - cents(expected)) / 100).toFixed(2);
}

export function drawerIdentity(terms: DrawerTerms): DrawerIdentity {
  const computedCents =
    cents(terms.openingFloat) +
    cents(terms.cashNet) -
    cents(terms.cashExpenses) +
    cents(terms.cashIn) -
    cents(terms.cashOut);
  const expectedCents = cents(terms.expected);
  return {
    computedCents,
    expectedCents,
    computed: (computedCents / 100).toFixed(2),
    expected: (expectedCents / 100).toFixed(2),
    agrees: computedCents === expectedCents,
  };
}
