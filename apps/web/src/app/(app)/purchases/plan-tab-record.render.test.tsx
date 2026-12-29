// @vitest-environment jsdom
/**
 * Recording a plan makes it the plan: the history below must show the run that was just written.
 *
 * The failure this pins: the tab records a plan, the POST succeeds, the toast fires - and the table
 * underneath still shows the PREVIOUS run, because nothing re-read GET /purchases/plan. A person
 * then approves lines from a plan they did not just save. The screen would look completely normal,
 * which is the worst way for it to be wrong.
 *
 * The mock answers an empty plan until recordPlanRun resolves, so the assertion can only pass if the
 * history actually refetched.
 */
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setI18nLocale } from '@/lib/i18n';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let recorded = false;

function liveRow() {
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
    on_order_quantity: '0.000',
    awaiting_approval_quantity: '0.000',
    open_order_count: 0,
    next_expected_date: null,
    reorder_point: '20.000',
    min_stock_level: null,
    max_stock_level: null,
    reorder_threshold: '20.000',
    position_quantity: '2.000',
    units_to_reorder_point: '18.000',
    sold_units: '10.000',
    returned_units: '0.000',
    demand_units: '10.000',
    demand_days: 30,
    demand_window_days: 30,
    days_of_cover: '6.00',
    days_of_cover_basis: 'sales_history',
    reasons: ['below_reorder'],
    severity: 2,
    purchase_packaging_id: 'pack-1',
    purchase_pack_name: 'علبة',
    pack_factor: '30',
    purchase_pack_source: 'assumed_largest',
  };
}

function recordedLine() {
  return {
    id: 'line-1',
    branch_id: 'b1',
    medication_id: 'med-1',
    medication_name_ar: 'لوراتادين',
    medication_name: 'Loratadine',
    packaging_id: 'pack-1',
    packaging_name_ar: 'علبة',
    packaging_level: 1,
    supplier_id: null,
    supplier_name: null,
    run_id: 'run-1',
    as_of: '2026-12-24',
    rule_name: 'replenishment',
    rule_version: '1',
    on_hand_qty: '2.000',
    on_order_qty: '0.000',
    sold_qty_window: '10.000',
    demand_window_days: 30,
    avg_daily_demand: null,
    days_of_cover: '6.00',
    target_days_cover: null,
    reorder_point: '20.000',
    min_stock_level: null,
    lead_time_days: null,
    units_per_pack: '30',
    suggested_qty: '3',
    unit_cost: null,
    value: null,
    reason_code: 'below_reorder',
    review_horizon_days: 30,
    decision: null,
    outcome: {
      window_start: '2026-12-24',
      window_end: '2027-01-23',
      state: 'open',
      recommended_qty: '3',
      purchased_qty: null,
      sold_qty: null,
    },
  };
}

vi.mock('@/lib/api', async () => {
  const actual = await vi.importActual<typeof import('@/lib/api')>('@/lib/api');
  return {
    ...actual,
    listInventoryBranches: vi.fn(async () => [
      { id: 'b1', name: 'الفرع الرئيسي', currency_code: 'EGP' },
    ]),
    getReplenishmentPlan: vi.fn(async () => ({
      rows: [liveRow()],
      meta: {
        page: 1,
        total: 1,
        per_page: 50,
        population: 840,
        as_of_day: '2026-12-24',
        window_days: 30,
        expiry_days: 90,
        rule_name: 'replenishment',
        rule_version: '1',
      },
    })),
    // The plan is empty until something is recorded, so the only way the history can show a line
    // is a refetch after the write.
    getBuyingPlan: vi.fn(async () =>
      recorded
        ? {
            run: { run_id: 'run-1', as_of: '2026-12-24', rule_name: 'replenishment', rule_version: '1' },
            lines: [recordedLine()],
            count: 1,
          }
        : { run: null, lines: [], count: 0 },
    ),
    recordPlanRun: vi.fn(async () => {
      recorded = true;
      return {
        run_id: 'run-1',
        as_of: '2026-12-24',
        rule_name: 'replenishment',
        rule_version: '1',
        lines: 1,
      };
    }),
  };
});

vi.mock('@/lib/toast-store', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const { PlanTab } = await import('@/app/(app)/purchases/plan-tab');

let container: HTMLDivElement;
let root: Root;

async function settle(turns = 4) {
  for (let i = 0; i < turns; i += 1) {
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 20));
    });
  }
}

beforeEach(async () => {
  recorded = false;
  setI18nLocale('ar');
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  await act(async () => {
    root.render(
      <QueryClientProvider client={client}>
        <PlanTab />
      </QueryClientProvider>,
    );
  });
  await settle();
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

describe('a recorded plan becomes the plan the screen shows', () => {
  it('plan.the-history-shows-the-run-that-was-just-recorded', async () => {
    // Nothing recorded yet, so nothing proposed in the history.
    expect(container.textContent).not.toContain('مقترح');

    const input = [...container.querySelectorAll('input')].find((el) =>
      (el.getAttribute('aria-label') ?? '').includes('الكمية'),
    ) as HTMLInputElement | undefined;
    if (!input) throw new Error('no quantity input for the product that has a pack');
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
    await act(async () => {
      setter?.call(input, '3');
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });

    const button = [...container.querySelectorAll('button')].find((el) =>
      (el.textContent ?? '').includes('تسجيل الخطة'),
    );
    if (!button) throw new Error('the record action is missing');
    expect(button.hasAttribute('disabled')).toBe(false);
    await act(async () => {
      button.click();
    });
    await settle(6);

    // The line that was just recorded is now the history, and it is proposed - the state a person
    // approves from.
    expect(container.textContent).toContain('مقترح');
    expect(container.textContent).toContain('replenishment');
  });
});
