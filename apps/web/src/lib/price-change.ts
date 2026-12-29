/**
 * WHAT A 409 MEANS AT THE COUNTER, AND WHAT THE CART BECOMES.
 *
 * The server prices a sale from the catalogue at submit; the cart carries the price each line was
 * added at. A medicine's price can move between the two, and `expected_total` (lib/api.ts) makes
 * that a refusal instead of a sale posted at an amount the customer was never told.
 *
 * THE REFUSAL IS NOT THE RECOVERY. Two things must not happen here, and both are the obvious ones:
 *
 * 1. RE-SENDING WITH THE NEW TOTAL. The cashier has already taken the cash and said the figure
 *    out loud. A retry that quietly charges 5.00 more is the defect the guard exists to prevent,
 *    wearing the costume of a fix.
 * 2. RE-PRICING SILENTLY. A cart that changes its own prices between two looks is a till the
 *    cashier cannot trust; the difference has to be on the screen, next to the line that moved,
 *    before anything is charged.
 *
 * So the cart is re-priced from the numbers the REFUSAL carried - not from a second catalogue
 * read, which would be a second pricing source and could disagree with the first - and the
 * cashier is shown old and new, per line and in total, and has to start the sale again on the new
 * figure. The pay press that follows is the fresh confirmation.
 */

import type { CartLine } from '@/lib/pos-cart-store';

/** One line as the server priced it, in the request's order. */
export interface PricedLine {
  medication_id: string;
  packaging_id: string;
  quantity: string;
  unit_price: string;
  line_total: string;
}

export interface PriceChange {
  /** What the customer was told, as the till sent it. */
  expectedTotal: string;
  /** What the server would charge now. */
  serverTotal: string;
  currencyCode: string | null;
  lines: PricedLine[];
}

export interface LineMove {
  index: number;
  name: string;
  oldPrice: string;
  newPrice: string;
}

export interface AppliedPriceChange {
  lines: CartLine[];
  /** Only the lines whose unit price moved, in cart order - what the dialog prints. */
  moved: LineMove[];
  /** True when the totals disagree but no line's price does: a discount, tax or tender change. */
  totalsOnly: boolean;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function pricedLine(value: unknown): PricedLine | null {
  if (!isRecord(value)) return null;
  const { medication_id, packaging_id, quantity, unit_price, line_total } = value;
  if (
    typeof medication_id !== 'string' ||
    typeof packaging_id !== 'string' ||
    typeof quantity !== 'string' ||
    typeof unit_price !== 'string' ||
    typeof line_total !== 'string'
  ) {
    return null;
  }
  return { medication_id, packaging_id, quantity, unit_price, line_total };
}

/**
 * The re-pricing evidence in a refusal, or null when this refusal is something else.
 *
 * Read from `details`, not from the code alone: E-PRC-001 is this refusal today, but a payload
 * without `server_total` cannot re-price anything, and a till that opened the dialog on it would
 * ask the cashier to confirm a figure it does not have.
 */
export function priceChangeFromError(error: unknown): PriceChange | null {
  if (!isRecord(error)) return null;
  const details = error.details;
  if (!Array.isArray(details) || details.length === 0) return null;
  const first = details[0];
  if (!isRecord(first)) return null;
  const serverTotal = first.server_total;
  const expectedTotal = first.expected_total;
  if (typeof serverTotal !== 'string' || typeof expectedTotal !== 'string') return null;
  const lines: PricedLine[] = [];
  if (Array.isArray(first.lines)) {
    for (const raw of first.lines) {
      const line = pricedLine(raw);
      if (line) lines.push(line);
    }
  }
  return {
    expectedTotal,
    serverTotal,
    currencyCode: typeof first.currency_code === 'string' ? first.currency_code : null,
    lines,
  };
}

/**
 * The cart at the prices the server just refused it at.
 *
 * Matched by POSITION, not by product: the refusal carries the lines in the order the request
 * carried them, and a cart may hold the same packaging twice (two packs rung separately). Matching
 * by product would re-price both from one line's figure and hide a change in the other.
 *
 * A line whose price is unchanged keeps its object identity, so React re-renders only the rows
 * that moved.
 */
export function applyPriceChange(cart: CartLine[], change: PriceChange): AppliedPriceChange {
  const moved: LineMove[] = [];
  const lines = cart.map((line, index) => {
    const priced = change.lines[index];
    if (!priced) return line;
    if (priced.packaging_id !== line.packagingId) return line;
    if (priced.unit_price === line.unitPrice) return line;
    moved.push({
      index,
      name: line.name,
      oldPrice: line.unitPrice,
      newPrice: priced.unit_price,
    });
    return { ...line, unitPrice: priced.unit_price };
  });
  return { lines, moved, totalsOnly: moved.length === 0 };
}
