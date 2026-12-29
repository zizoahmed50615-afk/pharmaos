import { describe, expect, it } from 'vitest';

import type { ReplenishmentRow } from '@/lib/api';
import { planLinesFrom } from '@/lib/plan-lines';

function row(overrides: Partial<ReplenishmentRow> = {}): ReplenishmentRow {
  return {
    medication_id: 'med-1',
    trade_name: 'Loratadine',
    trade_name_ar: 'لوراتادين',
    shelf_location: null,
    sellable_quantity: '2.000',
    expired_quantity: '0.000',
    expiring_quantity: '0.000',
    next_expiry_date: null,
    days_to_expiry: null,
    on_order_quantity: '5.000',
    awaiting_approval_quantity: '0.000',
    open_order_count: 1,
    next_expected_date: null,
    reorder_point: '20.000',
    min_stock_level: null,
    max_stock_level: null,
    reorder_threshold: '20.000',
    position_quantity: '7.000',
    units_to_reorder_point: '13.000',
    sold_units: '10.000',
    returned_units: '0.000',
    demand_units: '10.000',
    demand_days: 30,
    demand_window_days: 30,
    days_of_cover: '21.00',
    days_of_cover_basis: 'sales_history',
    reasons: ['below_reorder'],
    severity: 2,
    purchase_packaging_id: 'pack-1',
    purchase_pack_name: 'علبة',
    pack_factor: '30',
    purchase_pack_source: 'assumed_largest',
    ...overrides,
  };
}

describe('the plan a person decided', () => {
  it('carries the buyer’s number AND the engine’s figures on the same line', () => {
    const lines = planLinesFrom([row()], { 'med-1': '3' });
    expect(lines).toHaveLength(1);
    const line = lines[0];
    if (!line) throw new Error('the line a person quantified was not recorded');
    expect(line.suggested_qty).toBe('3');
    // the engine's own arithmetic, so the comparison later has both halves
    expect(line.on_hand_qty).toBe('2.000');
    expect(line.on_order_qty).toBe('5.000');
    expect(line.sold_qty_window).toBe('10.000');
    expect(line.packaging_id).toBe('pack-1');
    expect(line.reason_code).toBe('below_reorder');
    // the whole row travels as evidence
    expect((line.inputs as Record<string, unknown>).position_quantity).toBe('7.000');
  });

  it('does not record a line nobody quantified', () => {
    expect(planLinesFrom([row()], {})).toEqual([]);
    expect(planLinesFrom([row()], { 'med-1': '' })).toEqual([]);
    expect(planLinesFrom([row()], { 'med-1': '0' })).toEqual([]);
  });

  it('does not record a product that has no pack to buy in', () => {
    const noPack = row({
      medication_id: 'med-2',
      purchase_packaging_id: null,
      purchase_pack_name: null,
      pack_factor: null,
      purchase_pack_source: 'none',
    });
    expect(planLinesFrom([noPack], { 'med-2': '3' })).toEqual([]);
  });
});
