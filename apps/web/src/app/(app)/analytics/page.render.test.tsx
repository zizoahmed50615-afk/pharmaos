// @vitest-environment jsdom
/**
 * /analytics — a figure opens into exactly the operations it counted.
 *
 * THE PROPERTY THIS EXISTS FOR, in one sentence: the drill panel sends the API's own `drill.params`
 * unchanged, so the rows that open are the rows the figure counted. The screen must not rebuild the
 * filter: the day someone adds a date picker or an employee selector to the panel "for convenience",
 * the panel starts opening a different set from the number above it, and every figure on the screen
 * quietly becomes unprovable.
 *
 * So the assertion is about the request, not the rendering: open the drill, and the call the browser
 * makes must carry exactly the params the figure carried - no more, no fewer.
 *
 * NOT YET EXECUTED: the web toolchain did not finish installing in the environment this was written
 * in. It is written to run with `vitest run src/app/(app)/analytics` once it does.
 */

import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setI18nLocale } from '@/lib/i18n';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

(globalThis as { ResizeObserver?: unknown }).ResizeObserver = class {
  observe() {}
  unobserve() {}
  disconnect() {}
};

/** The drill the executive figure carries: branch, range, and nothing else. */
const GROSS_DRILL = {
  kind: 'invoice',
  endpoint: '/api/v1/reports/analytics/operations/invoices',
  params: {
    branch_id: 'b1',
    date_from: '2026-12-01',
    date_to: '2026-12-22',
  },
};

const plan = vi.hoisted(() => ({
  operationCalls: [] as Array<Record<string, string>>,
}));

vi.mock('@/lib/api', async () => {
  const actual = await vi.importActual<typeof import('@/lib/api')>('@/lib/api');
  const figure = (value: string, drill = GROSS_DRILL) => ({ value, drill });
  return {
    ...actual,
    listInventoryBranches: vi.fn(async () => [
      { id: 'b1', name: 'صيدلية النور', currency_code: 'EGP' },
    ]),
    getAnalyticsExecutive: vi.fn(async () => ({
      branch_id: 'b1',
      date_from: '2026-12-01',
      date_to: '2026-12-22',
      basis: 'vat_inclusive',
      figures: {
        gross_sales: figure('1250.00'),
        net_sales: figure('1200.00'),
        invoice_count: figure('42'),
        average_invoice: figure('29.76'),
        discount_total: figure('0.00'),
        refunds_total: figure('50.00'),
        collections_total: figure('300.00'),
        outstanding_debt: figure('800.00'),
      },
      tender_mix: [{ method: 'cash', count: 30, total: '900.00' }],
      collections_by_method: [],
      employees: [],
      customers: { buying_customers: 0, average_ticket: '0.00' },
      inventory: { skus: 0, out_of_stock: 0, low_stock: 0 },
    })),
    getAnalyticsEmployees: vi.fn(async () => ({
      date_from: '2026-12-01',
      date_to: '2026-12-22',
      totals: { gross_sales: '0.00', returns_total: '0.00', collections_total: '0.00', invoice_count: 0 },
      employees: [],
    })),
    getAnalyticsReturns: vi.fn(async () => ({
      date_from: '2026-12-01',
      date_to: '2026-12-22',
      figures: { return_count: figure('1', { ...GROSS_DRILL, kind: 'return' }) },
      summary: {
        return_count: 1,
        return_value: '50.00',
        exchange_credit: '0.00',
        exchange_count: 0,
        exchange_return_value: '0.00',
        exchange_new_value: '0.00',
      },
      by_refund_method: [],
      by_executor: [],
      by_approver: [],
      self_authorized: { count: 1, total: '50.00', refund_paid: '50.00' },
      top_products_by_value: [],
      top_products_by_count: [],
      by_reason: [],
      by_condition: [],
      excluded: { voided_count: 0, voided_value: '0.00' },
    })),
    getAnalyticsDebts: vi.fn(async () => ({
      as_of: '2026-12-22',
      date_from: '2026-12-01',
      date_to: '2026-12-22',
      allocation: 'oldest-document-first',
      totals: {
        outstanding: '0.00',
        overdue: '0.00',
        buckets: {},
        debtor_count: 0,
        open_count: 0,
        partial_count: 0,
        settled_count: 0,
        collections_total: '0.00',
      },
      collections_by_method: [],
      customers: [],
    })),
    // The drill read records the params it was handed. This is the assertion's evidence.
    // One reader per kind, narrowed on `drill.kind` - the same discriminant the API sends.
    getInvoiceOperations: vi.fn(async (drill: { params: Record<string, string> }) => {
      plan.operationCalls.push({ ...drill.params });
      return {
        date_from: '2026-12-01',
        date_to: '2026-12-22',
        filters: {},
        totals: {
          invoice_count: 42,
          gross_sales: '1250.00',
          discount_total: '0.00',
          cancelled_count: 0,
          // The drill panel states the returns leg and the net beside the gross, because a net
          // figure opened here must not show gross under a net label. The API sends all three.
          refunds_total: '50.00',
          net_sales: '1200.00',
        },
        pagination: { skip: 0, limit: 50, total: 42 },
        operations: [
          {
            id: 'inv-1',
            invoice_number: 'INV-0001',
            business_day: '2026-12-20',
            created_at: '2026-12-20T10:00:00+02:00',
            total: '1250.00',
            discount_amount: '0.00',
            status: 'completed',
            payment_method: 'cash',
            customer_id: null,
            customer_name: null,
            employee_id: null,
            employee_name: 'م. سارة',
            cash_session_id: null,
            return_count: 0,
            returned_total: '0.00',
          },
        ],
      };
    }),
    getReturnOperations: vi.fn(async () => {
      throw new Error('the invoice figure must not read the returns operations');
    }),
    getLedgerOperations: vi.fn(async () => {
      throw new Error('the invoice figure must not read the ledger operations');
    }),
    getAnalyticsInvoiceDetail: vi.fn(),
    analyticsExportUrl: actual.analyticsExportUrl,
  };
});

vi.mock('@/lib/auth-store', () => ({
  useAuth: (
    selector: (state: { hasPermission: (p: string) => boolean; user: { role: string } }) => unknown,
  ) => selector({ hasPermission: () => true, user: { role: 'branch_manager' } }),
}));

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
  usePathname: () => '/analytics',
  useSearchParams: () => new URLSearchParams(),
}));

const AnalyticsPage = (await import('@/app/(app)/analytics/page')).default;

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  setI18nLocale('en');
  plan.operationCalls.length = 0;
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(async () => {
  await act(async () => {
    root.unmount();
  });
  container.remove();
});

async function renderPage(): Promise<void> {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  await act(async () => {
    root.render(
      <QueryClientProvider client={client}>
        <AnalyticsPage />
      </QueryClientProvider>,
    );
  });
  // Let the branch read and then the executive read settle.
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

describe('/analytics', () => {
  it('renders the executive figure', async () => {
    await renderPage();
    expect(container.textContent).toContain('1,250.00');
  });

  it('opens the drill with exactly the params the figure carried', async () => {
    await renderPage();
    const buttons = Array.from(container.querySelectorAll('button')).filter(
      (button) => button.textContent?.trim() === 'Show operations',
    );
    expect(buttons.length).toBeGreaterThan(0);
    // The first "show operations" belongs to the first figure, which is gross sales.
    const first = buttons[0];
    expect(first).toBeDefined();
    if (!first) throw new Error('no "show operations" button rendered');
    await act(async () => {
      first.click();
    });
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(plan.operationCalls).toHaveLength(1);
    expect(plan.operationCalls[0]).toEqual(GROSS_DRILL.params);
    // The panel states the totals the API computed for the whole filtered set.
    expect(container.textContent).toContain('INV-0001');
  });
});
