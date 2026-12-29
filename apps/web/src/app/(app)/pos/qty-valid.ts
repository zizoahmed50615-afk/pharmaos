/**
 * A quantity the screen can charge for.
 *
 * `hasInvalidQty` used to ask only whether the arithmetic produced a finite number, so a quantity of
 * -2 passed: it lowered the displayed total and reached the server after the cashier had opened the
 * pay dialog. A quantity of 0 rendered as «0» and was refused at the same point. Both are money
 * defects on the control that takes money, and both are decided here rather than inline, so the rule
 * can be tested without rendering the screen.
 */
export function qtyIsInvalid(qty: unknown): boolean {
  const value = Number(qty);
  return !Number.isFinite(value) || value <= 0;
}

/** True when any line cannot be sold as entered, or any money figure failed to compute. */
export function hasInvalidQuantity(
  lines: readonly { qty: unknown }[],
  totalsCents: readonly number[],
): boolean {
  return (
    totalsCents.some((cents) => !Number.isFinite(cents)) ||
    lines.some((line) => qtyIsInvalid(line.qty))
  );
}
