/**
 * The exchange screen's arithmetic, in one module so a test can hold it to its fixture.
 *
 * The screen prices both sides before money moves: the returned lines become a credit note,
 * the replacement is sold, and the difference settles. The server re-prices the replacement
 * at submit, so these are estimates - which is exactly why they are derived here rather than
 * typed into a fixture. A figure that merely "looks plausible" beside another one is how a
 * fixture with tendered 100 and change 240 survived a frame, a review and a reading.
 */

export interface PricedLine {
  qty: number;
  unitPrice: number;
}

/** Money in this app is two decimal places; round once, where the answer is produced. */
export const round2 = (value: number): number => Math.round(value * 100) / 100;

/** A difference smaller than this is the difference between nothing and nothing. */
export const SETTLEMENT_EPSILON = 0.005;

const usable = (row: PricedLine): boolean =>
  Number.isFinite(row.qty) && row.qty > 0 && Number.isFinite(row.unitPrice);

/**
 * What comes back: quantity x price x the fraction of the price actually paid.
 *
 * paid_ratio is 1 unless the original sale carried a loyalty discount, in which case the
 * customer gets back what they paid rather than the list price. Dropping the ratio over-
 * refunds by the discount on every exchange of a discounted sale.
 */
export function creditEstimate(rows: PricedLine[], paidRatio: number): number {
  const ratio = Number.isFinite(paidRatio) && paidRatio > 0 ? paidRatio : 1;
  return round2(
    rows.reduce((sum, row) => (usable(row) ? sum + row.qty * row.unitPrice * ratio : sum), 0),
  );
}

/** What goes out: the replacement lines at the prices the screen fetched for them. */
export function replacementEstimate(rows: PricedLine[]): number {
  return round2(rows.reduce((sum, row) => (usable(row) ? sum + row.qty * row.unitPrice : sum), 0));
}

/**
 * The one number that moves money: replacement minus credit.
 *
 * Positive is owed by the customer, negative is owed back to them. The credit is subtracted
 * once, because it is a trade-in applied to the new sale and not a payment towards it.
 * Adding it a second time is the double-count this function exists to make impossible.
 */
export function exchangeDifference(replacement: number, credit: number): number {
  return round2(replacement - credit);
}

/** Which way the money moves, or neither. */
export function settlementOf(difference: number): { pays: boolean; getsBack: boolean } {
  return { pays: difference > SETTLEMENT_EPSILON, getsBack: difference < -SETTLEMENT_EPSILON };
}

/**
 * Change, or null when there is no change to give: the customer is owed money, or the
 * tendered amount does not cover the difference yet. A negative change on a screen is a
 * cashier handing back money they were never given.
 */
export function changeEstimate(tendered: string, difference: number): number | null {
  const amount = Number(tendered);
  if (tendered === '' || !Number.isFinite(amount)) return null;
  if (!settlementOf(difference).pays) return null;
  if (amount < difference) return null;
  return round2(amount - difference);
}
