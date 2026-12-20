/**
 * Money on the till, in integer minor units.
 *
 * P1.6 of the POS criteria: no total is computed in a float on the client; the wire
 * carries strings and the page formats at render. A subtotal summed as `0.1 + 0.2`
 * drifts, and a till that shows a total a piastre away from the one it sends is the
 * kind of defect a cashier explains to a customer.
 *
 * The unit is the piastre (1/100 of a pound), which is what `Math.round(x * 100)`
 * produces. Quantities may be fractional - a syrup sold in halves - so a line is
 * `round(qty * unitPriceCents)`: one rounding per line, and the sum of the lines is
 * exact. That is the same order of operations the server uses (`amount_for`).
 */

/** A price or amount string from the wire, in minor units. NaN stays NaN. */
export const centsOf = (amount: string | number): number => Math.round(Number(amount) * 100);

/** One line's total in minor units, or NaN when the quantity is not usable. */
export const lineCents = (qty: string | number, unitPrice: string | number): number => {
  const q = Number(qty);
  if (!Number.isFinite(q) || q <= 0) return NaN;
  const unit = centsOf(unitPrice);
  return Number.isFinite(unit) ? Math.round(q * unit) : NaN;
};

/** Sum of many minor-unit amounts, skipping the lines that are not computable. */
export const sumCents = (amounts: readonly number[]): number =>
  amounts.reduce((total, amount) => total + (Number.isFinite(amount) ? amount : 0), 0);

/** Back to the amount a formatter takes. One division, at the edge. */
export const amountOf = (cents: number): number => cents / 100;

/**
 * A percentage of an amount, in minor units, rounded half up - the rule the server's
 * discount uses, so the two agree on the piastre the cashier reads out.
 */
export const percentOfCents = (cents: number, percent: number): number =>
  Math.floor((cents * Math.round(percent * 100) + 5000) / 10000);
