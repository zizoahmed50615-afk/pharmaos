import type { PlanRecommendationInput, ReplenishmentRow } from '@/lib/api';

/**
 * The lines a person decided, ready to record: the engine's figures AND the buyer's number.
 *
 * WHY THIS IS A FUNCTION AND NOT INLINE IN THE SCREEN. The record is the only thing that answers
 * "we recommended 40, the buyer ordered 25" later, and it answers it only if BOTH numbers are in it.
 * A mapping written inside a component is a mapping nobody can test, and this one has three rules
 * that are easy to get wrong: a line with no quantity is not a line; a product with no pack cannot
 * be bought in one; and the engine's whole row travels as `inputs` so the figures behind the
 * recommendation survive beside the number that replaced it.
 */
export function planLinesFrom(
  rows: ReplenishmentRow[],
  quantities: Record<string, string>,
): PlanRecommendationInput[] {
  return rows
    .filter((row) => {
      const qty = quantities[row.medication_id];
      return row.purchase_packaging_id !== null && qty !== undefined && Number(qty) > 0;
    })
    .map((row) => ({
      medication_id: row.medication_id,
      packaging_id: row.purchase_packaging_id as string,
      on_hand_qty: row.sellable_quantity,
      on_order_qty: row.on_order_quantity,
      sold_qty_window: row.sold_units,
      demand_window_days: row.demand_window_days,
      suggested_qty: quantities[row.medication_id] as string,
      reason_code: row.reasons[0] ?? 'below_reorder',
      reorder_point: row.reorder_point,
      days_of_cover: row.days_of_cover,
      inputs: row as unknown as Record<string, unknown>,
    }));
}
