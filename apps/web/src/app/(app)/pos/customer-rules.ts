/**
 * THE CUSTOMER PANEL'S DECISIONS, WITH NO REACT AND NO IMPORTS.
 *
 * They live here for one reason: a rule that decides whether a control exists, or whether a
 * record may be written, has to be provable without mounting a screen. `node --experimental-strip-types`
 * runs this file as it is, so each rule can be shown failing with the defect planted and passing
 * without it - which is the only proof that a test is testing anything.
 *
 * The component imports these and does not re-implement them.
 */

/** The digits of a typed phone number, in whatever form the cashier typed it. */
export function phoneDigits(value: string): string {
  return value.replace(/[^0-9]/g, '');
}

/** A term a phone arm can answer: digits, and not a name that happens to contain one. */
export function looksLikePhone(term: string): boolean {
  return phoneDigits(term).length >= 3 && !/[\p{L}]/u.test(term);
}

/**
 * Phone matches first, then everything else.
 *
 * The counter's order is not the phone book's: a cashier reading a number off a prescription
 * wants the person with that number, and the API's order is a name order because that is what a
 * customers list is for. Ordering here, on the way to the list, keeps the server's search (the
 * same search the customers screen uses) and the counter's priority separate.
 */
export function orderMatches<T extends { phone: string | null }>(rows: T[], term: string): T[] {
  const digits = phoneDigits(term);
  if (digits.length < 3) return rows;
  const rank = (row: T) => (row.phone && phoneDigits(row.phone).includes(digits) ? 0 : 1);
  return [...rows].sort((a, b) => rank(a) - rank(b));
}

/**
 * Whether the on-account control may be drawn at all.
 *
 * Two conditions, and both are needed: credit terms on the account (a null limit means the
 * pharmacy does not lend to this person) and the grant to open a debt. A control drawn on one of
 * the two is a control that offers a refusal.
 */
export function onAccountAllowed(
  customer: { credit_limit: string | null } | null,
  canCredit: boolean,
): boolean {
  return Boolean(customer && customer.credit_limit !== null && canCredit);
}

/** The creation form's own gate: a name, and a number that could be a mobile. */
export function newCustomerReady(name: string, phone: string): boolean {
  return name.trim().length >= 2 && phoneDigits(phone).length >= 8;
}

/**
 * How many actions this surface adds to a walk-in sale.
 *
 * Counted, not asserted: every control the cashier MUST operate to finish a sale with no
 * customer, plus every overlay that is open before they touch anything. The drawer is closed at
 * sale start and nothing in the closed state is required, so the number is zero - and the DOM
 * test counts the same two things from the rendered screen, so this function cannot drift away
 * from the surface it describes.
 */
export function anonymousSaleSteps(surface: {
  drawerOpen: boolean;
  requiredControls: number;
}): number {
  return (surface.drawerOpen ? 1 : 0) + surface.requiredControls;
}
