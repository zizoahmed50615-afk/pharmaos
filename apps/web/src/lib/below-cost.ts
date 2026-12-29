/**
 * SELLING A LINE BELOW WHAT THE BATCH COST: TWO REFUSALS, TWO SITUATIONS.
 *
 * The server checks every slice of a sale against the cost that slice carried, and answers one of
 * two codes (sales_service._refuse_below_cost):
 *
 *   E-POS-002  the line is below cost and nobody has said so. `acknowledge_below_cost` on the line
 *              clears it, and the variance is recorded under the cashier's name. This is a
 *              DECISION, so the till asks for it.
 *   E-POS-003  the branch refuses below-cost sales outright (settings.refuse_sales_below_cost).
 *              No acknowledgement clears it: "the owner said no" is not a prompt. The till must
 *              say so and stop, not offer a button that cannot work.
 *
 * WHY THIS EXISTS AT ALL. The till sent `acknowledge_oversell` and nothing else, and referenced
 * neither code, so on a branch where a batch's landed cost had risen above its shelf price the
 * sale stopped at the pay press with a refusal whose only offered action the client could not
 * send. The cashier was left mid-sale with a customer at the counter: a wrong price is a number, a
 * stuck till is a queue.
 *
 * The refusal carries the lines (services/sales_service._below_cost_details): the price always,
 * and the cost only for a caller holding reports.financial. So this module reads what it is given
 * and never assumes the cost is there - a screen that printed a redacted figure as zero would tell
 * a cashier the shop is losing the whole price.
 */

export interface BelowCostLine {
  medicationId: string;
  name: string;
  /** What the customer is charged for the slice, as the server priced it. */
  price: string;
  /** Smallest units, which is the unit the comparison was made in. */
  quantitySmallest: string;
  /** Present only when the caller may see cost (reports.financial). */
  unitCost: string | null;
  loss: string | null;
}

export type BelowCostRefusal =
  | { kind: 'ack_required'; lines: BelowCostLine[] }
  | { kind: 'refused_by_branch'; lines: BelowCostLine[] };

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function readLine(value: unknown): BelowCostLine | null {
  if (!isRecord(value)) return null;
  const medicationId = value.medication_id;
  const name = value.trade_name;
  if (typeof medicationId !== 'string' || typeof name !== 'string') return null;
  return {
    medicationId,
    name,
    price: typeof value.price === 'string' ? value.price : '',
    quantitySmallest: typeof value.quantity_smallest === 'string' ? value.quantity_smallest : '',
    unitCost: typeof value.unit_cost === 'string' ? value.unit_cost : null,
    loss: typeof value.loss === 'string' ? value.loss : null,
  };
}

/**
 * The refusal, or null when this error is something else.
 *
 * The CODE decides which situation it is, and the two are never merged: one has a way through and
 * the other does not. A details list without a usable line still returns the refusal, because the
 * sentence (not the list) is what the cashier needs first.
 */
export function belowCostFromError(error: unknown): BelowCostRefusal | null {
  if (!isRecord(error)) return null;
  const code = error.code;
  if (code !== 'E-POS-002' && code !== 'E-POS-003') return null;
  const lines: BelowCostLine[] = [];
  if (Array.isArray(error.details)) {
    for (const raw of error.details) {
      const line = readLine(raw);
      if (line) lines.push(line);
    }
  }
  return code === 'E-POS-003'
    ? { kind: 'refused_by_branch', lines }
    : { kind: 'ack_required', lines };
}

/**
 * The acknowledgement map the sale lines are built from: one entry per medication the cashier has
 * cleared. Keyed by medication because that is what the refusal names; a packaging is not in the
 * payload, and the flag on a line that is not below cost does nothing server-side.
 */
export function acknowledgementFor(lines: BelowCostLine[]): Record<string, true> {
  const out: Record<string, true> = {};
  for (const line of lines) out[line.medicationId] = true;
  return out;
}
