// @vitest-environment jsdom
/**
 * The orders row answers one question: what do I owe this distributor, and when
 * did I order it.
 *
 * The payment state is not a column anyone maintains — the API derives it from
 * the supplier ledger, and these tests pin what the ROW prints for each state it
 * can receive: paid, part-paid, unpaid, and an order that has not been billed yet
 * (nothing owed, which must not print as "unpaid"). They also pin that the row's
 * action is still the word فتح: an icon-only action was judged and rejected
 * because it makes the row's one affordance a guess.
 *
 * Each test reads the row by its order number, not by cell position, so moving
 * a column cannot make a payment-state test fail for a reason it does not cover.
 */
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { formatDate } from '@/lib/format';
import { setI18nLocale } from '@/lib/i18n';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const ORDERS = [
  {
    id: 'po1',
    branch_id: 'b1',
    supplier_id: 's1',
    po_number: 'PO-2026-0007',
    status: 'received',
    order_date: '2026-12-14',
    expected_date: '2026-12-18',
    currency_code: 'EGP',
    subtotal: '4200.00',
    tax_amount: '630.00',
    total: '4830.00',
    notes: null,
    approved_by: null,
    approved_at: null,
    created_at: '2026-12-14T09:12:00',
    settlement: { state: 'paid', invoiced: '4830.00', settled: '4830.00', outstanding: '0.00' },
  },
  {
    id: 'po2',
    branch_id: 'b1',
    supplier_id: 's1',
    po_number: 'PO-2026-0006',
    status: 'received',
    order_date: '2026-12-09',
    expected_date: null,
    currency_code: 'EGP',
    subtotal: '1850.00',
    tax_amount: '277.50',
    total: '2127.50',
    notes: null,
    approved_by: null,
    approved_at: null,
    created_at: '2026-12-09T10:05:00',
    settlement: {
      state: 'part_paid',
      invoiced: '2127.50',
      settled: '1000.00',
      outstanding: '1127.50',
    },
  },
  {
    id: 'po3',
    branch_id: 'b1',
    supplier_id: 's2',
    po_number: 'PO-2026-0005',
    status: 'received',
    order_date: '2026-12-02',
    expected_date: null,
    currency_code: 'EGP',
    subtotal: '900.00',
    tax_amount: '0.00',
    total: '900.00',
    notes: null,
    approved_by: null,
    approved_at: null,
    created_at: '2026-12-02T08:00:00',
    settlement: { state: 'unpaid', invoiced: '900.00', settled: '0.00', outstanding: '900.00' },
  },
  {
    id: 'po4',
    branch_id: 'b1',
    supplier_id: 's2',
    po_number: 'PO-2026-0004',
    status: 'draft',
    order_date: '2026-11-28',
    expected_date: null,
    currency_code: 'EGP',
    subtotal: '300.00',
    tax_amount: '0.00',
    total: '300.00',
    notes: null,
    approved_by: null,
    approved_at: null,
    created_at: '2026-11-28T08:00:00',
    settlement: {
      state: 'uninvoiced',
      invoiced: '0.00',
      settled: '0.00',
      outstanding: '0.00',
    },
  },
  {
    id: 'po5',
    branch_id: 'b1',
    supplier_id: 's2',
    po_number: 'PO-2026-0003',
    status: 'approved',
    order_date: '2026-11-20',
    expected_date: null,
    currency_code: 'EGP',
    subtotal: '120.00',
    tax_amount: '0.00',
    total: '120.00',
    notes: null,
    approved_by: null,
    approved_at: null,
    created_at: '2026-11-20T08:00:00',
    // No settlement at all: an older API response, or a caller without the
    // financial permission, which gets the block nulled.
  },
];

vi.mock('@/lib/api', async () => {
  const actual = await vi.importActual<typeof import('@/lib/api')>('@/lib/api');
  return {
    ...actual,
    listInventoryBranches: vi.fn(async () => [
      { id: 'b1', name: 'الفرع الرئيسي', currency_code: 'EGP' },
    ]),
    listPurchaseSuppliers: vi.fn(async () => [
      { id: 's1', name: 'شركة النيل للأدوية' },
      { id: 's2', name: 'مخازن الشفاء' },
    ]),
    listPurchaseOrders: vi.fn(async () => ORDERS),
  };
});

vi.mock('@/lib/auth-store', () => ({
  useAuth: (selector: (state: unknown) => unknown) =>
    selector({
      user: { full_name: 'مصطفى', role: 'super_admin', branch_ids: ['b1'] },
      hasPermission: () => true,
    }),
}));

vi.mock('@/lib/toast-store', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const PurchasesPage = (await import('@/app/(app)/purchases/page')).default;

function dmy(iso: string): string {
  const [y, m, d] = iso.split('-');
  return `${d}/${m}/${y}`;
}

let container: HTMLDivElement;
let root: Root;

function rowFor(poNumber: string): HTMLTableRowElement {
  const row = [...container.querySelectorAll('tbody tr')].find((tr) =>
    (tr.textContent ?? '').includes(poNumber),
  );
  if (!row) throw new Error(`no row for ${poNumber}`);
  return row as HTMLTableRowElement;
}

beforeEach(async () => {
  setI18nLocale('ar');
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  await act(async () => {
    root.render(
      <QueryClientProvider client={client}>
        <PurchasesPage />
      </QueryClientProvider>,
    );
  });
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  // The branch list resolves first and the orders query only starts once a
  // branch is selected, so settling takes more than one turn of the loop.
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

describe('orders row: the payment state the ledger produces', () => {
  it('purchases.paid-order-says-paid', () => {
    expect(rowFor('PO-2026-0007').textContent).toContain('مدفوع');
    expect(rowFor('PO-2026-0007').textContent).not.toContain('غير مدفوع');
  });

  it('purchases.part-paid-order-says-so-and-is-not-read-as-paid', () => {
    const text = rowFor('PO-2026-0006').textContent ?? '';
    expect(text).toContain('مدفوع جزئياً');
    // The badge is the whole phrase; "مدفوع" alone would say the debt is gone.
    expect(text.replace('مدفوع جزئياً', '')).not.toContain('مدفوع');
  });

  it('purchases.unpaid-order-says-unpaid', () => {
    expect(rowFor('PO-2026-0005').textContent).toContain('غير مدفوع');
  });

  it('purchases.an-unbilled-order-carries-no-payment-state', () => {
    // A draft has nothing billed against it, so nothing is owed: it must not
    // wear a "غير مدفوع" badge that invents a debt.
    const text = rowFor('PO-2026-0004').textContent ?? '';
    expect(text).not.toContain('مدفوع');
    // Its life status is still there.
    expect(text).toContain('مسودة');
    // The column is never blank: a dash says "nothing owed, deliberately".
    expect(text).toContain('—');
  });

  it('purchases.an-order-without-a-settlement-block-does-not-crash-the-row', () => {
    // Older API responses carry no settlement at all (and a caller without the
    // financial permission gets null). The row must still render, with its
    // status and date, and without inventing a payment state.
    const text = rowFor('PO-2026-0003').textContent ?? '';
    expect(text).toContain(dmy('2026-11-20'));
    expect(text).toContain('معتمد');
    expect(text).not.toContain('مدفوع');
    expect(container.querySelectorAll('tbody tr')).toHaveLength(5);
  });
});

describe('orders row: the order date', () => {
  it('purchases.the-row-shows-when-the-order-was-placed', () => {
    const text = rowFor('PO-2026-0007').textContent ?? '';
    expect(text).toContain(dmy('2026-12-14'));
    // Not the expected-delivery date, and not the creation timestamp.
    expect(text).not.toContain(dmy('2026-12-18'));
  });

  it('purchases.each-row-carries-its-own-date', () => {
    expect(rowFor('PO-2026-0006').textContent).toContain(dmy('2026-12-09'));
    expect(rowFor('PO-2026-0005').textContent).toContain(dmy('2026-12-02'));
  });

  it('purchases.the-date-is-named-for-a-screen-reader', () => {
    const labelled = rowFor('PO-2026-0007').querySelector('[aria-label^="تاريخ الطلب"]');
    expect(labelled?.getAttribute('aria-label')).toBe(`تاريخ الطلب: ${formatDate('2026-12-14')}`);
  });

  it('purchases.the-card-and-the-table-show-the-same-facts', () => {
    // One list of facts drives both presentations. This asserts the two carry the
    // same set for the same order, so a fact added to the table cannot go missing
    // from the card.
    const row = rowFor('PO-2026-0007').textContent ?? '';
    const card = [...container.querySelectorAll('ul > li')].find((li) =>
      (li.textContent ?? '').includes('PO-2026-0007'),
    );
    expect(card).toBeDefined();
    const cardText = card?.textContent ?? '';
    for (const fact of [
      'PO-2026-0007',
      '14/12/2026',
      'شركة النيل للأدوية',
      'مستلَم',
      // No-break space: a money figure never breaks from its unit, and this literal predates that
      // rule, so it was asserting a space the screen must not draw.
      '4,830.00\u00A0ج.م',
      'فتح',
    ]) {
      expect(row).toContain(fact);
      expect(cardText).toContain(fact);
    }
    // And the card labels the facts it shows in the body.
    expect(cardText).toContain('الإجمالي');
  });
});

describe('orders row: the action', () => {
  it('purchases.the-row-action-is-the-word-open', () => {
    const actions = [...rowFor('PO-2026-0007').querySelectorAll('button')];
    const last = actions[actions.length - 1];
    expect((last?.textContent ?? '').trim()).toBe('فتح');
    // An icon-only action was judged and rejected: the row's one affordance is
    // a word, not a glyph to guess at.
    expect(last?.querySelector('svg')).toBeNull();
  });
});
