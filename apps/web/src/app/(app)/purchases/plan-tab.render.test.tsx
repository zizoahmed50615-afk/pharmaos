// @vitest-environment jsdom
/**
 * The live plan's two honesty claims, rendered.
 *
 * The screen says two things about itself that a reader has to be able to check: which pack a
 * product is bought in and whether that pack was assumed rather than recorded, and that a product
 * with no pack offers no quantity at all instead of a default. Both are claims about provenance,
 * and provenance that is not on the screen is provenance the reader cannot see.
 *
 * It also pins the population sentence, because "12 need action" without "of 840" reads as a count
 * of the pharmacy - and 0 of 0 (an untracked catalogue) must not read as a good morning.
 */
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setI18nLocale } from '@/lib/i18n';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

function liveRow(overrides: Record<string, unknown> = {}) {
  return {
    medication_id: 'med-1',
    trade_name: 'Loratadine',
    trade_name_ar: 'لوراتادين',
    shelf_location: 'A1',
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
    ...overrides,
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
      rows: [
        liveRow(),
        liveRow({
          medication_id: 'med-2',
          trade_name_ar: 'ميترونيدازول',
          purchase_packaging_id: null,
          purchase_pack_name: null,
          pack_factor: null,
          purchase_pack_source: 'none',
        }),
      ],
      meta: {
        page: 1,
        total: 2,
        per_page: 50,
        population: 840,
        as_of_day: '2026-12-24',
        window_days: 30,
        expiry_days: 90,
        rule_name: 'replenishment',
        rule_version: '1',
      },
    })),
    getBuyingPlan: vi.fn(async () => ({ run: null, lines: [], count: 0 })),
  };
});

vi.mock('@/lib/toast-store', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const { PlanTab } = await import('@/app/(app)/purchases/plan-tab');

let container: HTMLDivElement;
let root: Root;

beforeEach(async () => {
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
  for (let i = 0; i < 3; i += 1) {
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 20));
    });
  }
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

describe('the live plan says what it is and where its numbers came from', () => {
  it('plan.count-carries-its-population', () => {
    expect(container.textContent).toContain('2 من 840');
  });

  it('plan.assumed-pack-is-named-as-assumed', () => {
    expect(container.textContent).toContain('(أكبر عبوة مسجَّلة)');
  });

  it('plan.a-product-with-no-pack-offers-no-quantity', () => {
    // One input for the product that has a pack, none for the product that has not.
    const inputs = [...container.querySelectorAll('input')].filter((input) =>
      (input.getAttribute('aria-label') ?? '').includes('الكمية'),
    );
    expect(inputs).toHaveLength(1);
    expect(container.textContent).toContain('لا توجد عبوة مسجَّلة');
  });
});
