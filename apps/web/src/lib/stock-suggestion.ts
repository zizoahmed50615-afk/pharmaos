/**
 * The quantity to order for one item, from the numbers a pharmacist sets.
 *
 * THE SQL IS THE DEFINITION and this mirrors it: shortage_service.sync_auto computes
 *   GREATEST(COALESCE(NULLIF(reorder_point, 0), NULLIF(min_stock_level, 0), 0) - on_hand, 1)
 * The form shows the same number live while the thresholds are typed, and a form that says 39
 * while the shortage row asks for 25 is the defect this file exists to prevent. Both sides are
 * pinned to the same fixture numbers by tests; if either drifts, one of them fails.
 *
 * NO CEILING HERE. «سقف المخزون» was meant to cap this number, but a cap only changes it when the
 * ceiling sits BELOW the trigger - and that pair is refused at the write path (E-STK-006), because
 * the order would then never reach the trigger and the row would stay low forever. With a coherent
 * pair the two expressions are equal, so a cap is dead code that looks like behaviour.
 */
export function suggestedOrder(trigger: number, onHand: number): number {
  if (!Number.isFinite(trigger) || trigger <= 0) return 0;
  return Math.max(trigger - onHand, 1);
}
