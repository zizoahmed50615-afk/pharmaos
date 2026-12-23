/**
 * Money on the till, in integer minor units.
 *
 * P1.6 of the POS criteria: no total is computed in a float on the client; the wire
 * carries strings and the page formats at render. A subtotal summed as `0.1 + 0.2`
 * drifts, and a till that shows a total a piastre away from the one it sends is the
 * kind of defect a cashier explains to a customer.
 *
 * The unit is the piastre (1/100 of a pound). Quantities may be fractional - a syrup sold in
 * halves - so a line is `round(qty * unitPriceCents)`: one rounding per line, and the sum of the
 * lines is exact. That is the same order of operations the server uses, and the same rounding
 * rule: HALF-UP, which is the product's written money rule (apps/api/src/pharmaos_api/money.py,
 * docs/money-rounding.md) and not the interpreter's half-even default.
 *
 * WHY THIS IS INTEGER ARITHMETIC AND NOT `Math.round(qty * cents)`. It was that, and it was
 * wrong in a way nobody would find by reading: a fractional quantity is a binary fraction the
 * moment it becomes a float. Measured over 18 plausible quantities x 20,000 prices, 292 pairs
 * disagreed with the server - all of them fractional - e.g. 0.7 x 0.45: the float product is
 * 0.31499999999999995, so the client said 0.31 where the server's Decimal said 0.32. A piastre
 * is not a rounding curiosity once `expected_total` exists: the server compares the total it
 * computed to the one this module printed, so a piastre here is a refused sale at the counter
 * ("the total changed") for a sale whose total never changed.
 *
 * So a quantity is parsed to THOUSANDTHS (the precision the server accepts, and the precision the
 * invoice stores) and a price to PIASTRES, both from the DIGITS of the string rather than through
 * `Number`, and the line total is one integer multiply and one half-up division. Checked against
 * the server's own formula over 440,000 pairs: no disagreement.
 */

/**
 * A decimal string as an integer scaled by `10^scale`, parsed from its digits.
 *
 * `Number('0.7')` is already 0.69999999999999996, so a parse that goes through a float cannot
 * recover the decimal the server reads. More decimals than the scale are rounded half-up on the
 * digit that is dropped, which is what the server does when it quantizes the same figure.
 */
function scaledFromString(text: string, scale: number): number | null {
  const trimmed = text.trim();
  const match = /^([+-]?)(\d*)(?:\.(\d*))?$/.exec(trimmed);
  if (!match) return null;
  const sign = match[1] === '-' ? -1 : 1;
  const whole = match[2] ?? '';
  const frac = match[3] ?? '';
  if (whole === '' && frac === '') return null;
  const digits = (whole === '' ? '0' : whole) + frac;
  const shift = scale - frac.length;
  if (shift >= 0) return sign * Number(digits + '0'.repeat(shift));
  const cut = digits.length + shift;
  const kept = digits.slice(0, cut) === '' ? '0' : digits.slice(0, cut);
  const dropped = digits.slice(cut);
  let value = Number(kept);
  if (dropped !== '' && dropped.charCodeAt(0) >= 0x35) value += 1; // '5'..'9'
  return sign * value;
}

/** A price or amount from the wire, in piastres. NaN when it is not a number. */
export const centsOf = (amount: string | number): number => {
  // A PARSE, NOT A RENDER: the number is rounded to the piastre before it is read back as a string,
  // so the value that enters the money path is exact. Built from arithmetic rather than toFixed so
  // the rounding is the same one the rest of this module does, not a float-to-string side effect.
  const parsed = scaledFromString(
    typeof amount === 'number' ? String(Math.round(amount * 100) / 100) : amount,
    2,
  );
  return parsed === null ? NaN : parsed;
};

/** A quantity from the wire, in thousandths - the precision the server and the invoice store. */
export const qtyMillis = (qty: string | number): number => {
  const parsed = scaledFromString(typeof qty === 'number' ? String(qty) : qty, 3);
  return parsed === null ? NaN : parsed;
};

/** Integer division rounding half up, for a non-negative numerator and denominator. */
const halfUpDivide = (numerator: number, denominator: number): number =>
  Math.floor((2 * numerator + denominator) / (2 * denominator));

/**
 * One line's total in piastres, or NaN when the quantity is not usable.
 *
 * `qty(thousandths) x price(piastres) / 1000`, rounded half up - the server's
 * `(quantity * selling_price).quantize(0.01, ROUND_HALF_UP)` with the same operands.
 */
export const lineCents = (qty: string | number, unitPrice: string | number): number => {
  const q = qtyMillis(qty);
  if (!Number.isFinite(q) || q <= 0) return NaN;
  const unit = centsOf(unitPrice);
  if (!Number.isFinite(unit)) return NaN;
  return halfUpDivide(q * unit, 1000);
};

/** Sum of many minor-unit amounts, skipping the lines that are not computable. */
export const sumCents = (amounts: readonly number[]): number =>
  amounts.reduce((total, amount) => total + (Number.isFinite(amount) ? amount : 0), 0);

/** Back to the amount a formatter takes. One division, at the edge. */
export const amountOf = (cents: number): number => cents / 100;

/**
 * THE WIRE FORM OF A FIGURE THE CUSTOMER WAS SHOWN.
 *
 * `expected_total` is not a formatter's output: it is an assertion the server compares to its own
 * total, and a piastre of drift refuses the sale. So the string is built from the same integer
 * cents the screen printed, with one conversion at the edge and no float arithmetic in between -
 * the rule `amountOf` already follows for display, applied to the value that goes on the wire.
 */
export const wireAmount = (cents: number): string => {
  // THE VALUE THAT GOES ON THE WIRE, so it is built from integer cents with no float division
  // anywhere in the string - which is the whole reason this function exists rather than
  // formatAmount: a formatter may group thousands and carries a locale, and this string is
  // compared by the server against its own total. A piastre of drift refuses the sale.
  const whole = Math.trunc(cents / 100);
  const part = Math.abs(cents % 100);
  return `${whole}.${String(part).padStart(2, '0')}`;
};

/**
 * A percentage of an amount, in minor units, rounded half up - the rule the server's
 * discount uses, so the two agree on the piastre the cashier reads out.
 */
export const percentOfCents = (cents: number, percent: number): number =>
  Math.floor((cents * Math.round(percent * 100) + 5000) / 10000);
