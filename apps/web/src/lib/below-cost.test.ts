/**
 * Two refusals that look alike and are not: one is a decision, one is a policy.
 */
import { describe, expect, it } from 'vitest';

import { acknowledgementFor, belowCostFromError } from './below-cost';

const LINE = {
  medication_id: 'med-1',
  trade_name: 'أموكسيسيلين 500',
  quantity_smallest: '20.000',
  price: '40.00',
  acknowledged: 'false',
  unit_cost: '2.50',
  cost: '50.00',
  loss: '10.00',
};

describe('belowCostFromError', () => {
  it('reads E-POS-002 as the refusal an acknowledgement clears', () => {
    const refusal = belowCostFromError({ code: 'E-POS-002', details: [LINE] });
    expect(refusal?.kind).toBe('ack_required');
    expect(refusal?.lines).toHaveLength(1);
    expect(refusal?.lines[0]?.name).toBe('أموكسيسيلين 500');
    expect(refusal?.lines[0]?.loss).toBe('10.00');
  });

  it('reads E-POS-003 as the branch refusing, which no acknowledgement clears', () => {
    const refusal = belowCostFromError({ code: 'E-POS-003', details: [LINE] });
    expect(refusal?.kind).toBe('refused_by_branch');
  });

  it('leaves the cost null when the caller may not see it, rather than reading it as zero', () => {
    // reports.financial decides who sees cost; a cashier gets the price alone. A screen that
    // printed a missing cost as 0.00 would say the shop is losing the entire price.
    const { unit_cost: _unit_cost, cost: _cost, loss: _loss, ...redacted } = LINE;
    const refusal = belowCostFromError({ code: 'E-POS-002', details: [redacted] });
    expect(refusal?.lines[0]?.unitCost).toBeNull();
    expect(refusal?.lines[0]?.loss).toBeNull();
    expect(refusal?.lines[0]?.price).toBe('40.00');
  });

  it('is null for every other refusal, so no dialog opens on the wrong one', () => {
    expect(belowCostFromError({ code: 'E-STK-001' })).toBeNull();
    expect(belowCostFromError({ code: 'E-PRC-001', details: [LINE] })).toBeNull();
    expect(belowCostFromError(new Error('offline'))).toBeNull();
    expect(belowCostFromError(null)).toBeNull();
  });

  it('keeps the refusal even when the details are unusable: the sentence is the first need', () => {
    const refusal = belowCostFromError({ code: 'E-POS-002', details: [{ nope: 1 }] });
    expect(refusal?.kind).toBe('ack_required');
    expect(refusal?.lines).toHaveLength(0);
  });
});

describe('acknowledgementFor', () => {
  it('keys the acknowledgement by medication, which is what the refusal names', () => {
    const refusal = belowCostFromError({
      code: 'E-POS-002',
      details: [LINE, { ...LINE, medication_id: 'med-2' }],
    });
    expect(refusal).not.toBeNull();
    if (!refusal) return;
    expect(acknowledgementFor(refusal.lines)).toEqual({ 'med-1': true, 'med-2': true });
  });
});
