/**
 * A RETURNED SALE IS TWO ROWS UNDER ONE INVOICE NUMBER, AND THE SCREEN MUST SAY WHICH IS WHICH.
 *
 * Written against the defect, not the fix. Before this, `document_type` was not declared on the
 * client type, had no column and no filter, so a returned sale appeared twice with nothing saying
 * which row was the receipt and which was the credit note that reverses it - on the one screen that
 * answers "which sales did the authority not accept".
 *
 * Why it exists now: todo-01MA2SDJ1YMFZ1V5SGTSEPC2R7 was closed on a code read (a filter at
 * page.tsx:378/388 and a badge at :588) and nothing kept it true. This fails the day the badge, the
 * type column or the credit-note filter is dropped: the two rows would render identically again.
 *
 * What it asserts, in the order the reader meets them:
 *   1. the document filter offers «إشعار دائن» - the control that produces the credit-note rows;
 *   2. two rows sharing one invoice number render two DIFFERENT type labels;
 *   3. the credit note's label is the credit-note string, not a generic one.
 */

import { renderToStaticMarkup } from 'react-dom/server';
import { beforeEach, describe, expect, it, vi } from 'vitest';

/** The rows the mocked `ereceipts` query answers with. Set per test. */
const receiptRows = vi.hoisted(() => ({ data: [] as unknown[] }));

vi.mock('@tanstack/react-query', () => ({
  useQuery: (options: { queryKey?: readonly unknown[] }) => {
    const key = options.queryKey?.[0];
    if (key === 'ereceipts') {
      return {
        data: { data: receiptRows.data, meta: { total: receiptRows.data.length } },
        isLoading: false,
        isError: false,
        isSuccess: true,
      };
    }
    if (key === 'inv-branches') {
      return {
        data: [{ id: 'b1', name: 'الفرع الرئيسي' }],
        isLoading: false,
        isError: false,
        isSuccess: true,
      };
    }
    // branch-settings, branch-tax-profile, compliance-services, compliance-missing-ereceipts,
    // and anything added later: "no answer yet" is the state every one of them guards with `?.`.
    return { data: undefined, isLoading: false, isError: false, isSuccess: false };
  },
  useMutation: () => ({ mutate: () => {}, mutateAsync: async () => {}, isPending: false }),
  useQueryClient: () => ({ invalidateQueries: async () => {} }),
}));

// Every name the page imports from '@/lib/api', because a module mock replaces the module whole.
vi.mock('@/lib/api', () => ({
  listEreceipts: vi.fn(async () => ({ data: [], meta: { total: 0 } })),
  listInventoryBranches: vi.fn(async () => []),
  getComplianceServices: vi.fn(async () => ({})),
  getMissingEreceipts: vi.fn(async () => ({})),
  getSettings: vi.fn(async () => ({})),
  getTaxProfile: vi.fn(async () => ({})),
  listTtEvents: vi.fn(async () => ({ data: [], meta: { total: 0 } })),
  drainEreceipts: vi.fn(async () => ({})),
  drainTtEvents: vi.fn(async () => ({})),
}));

vi.mock('@/lib/auth-store', () => ({
  // permissionsLoaded is part of the store the page reads (auth-store.ts:18), and the page asks it before
  // it decides which tabs to draw (ffb4a2ed). The mock carried only hasPermission, so every render of this
  // page threw "s.permissionsLoaded is not a function" - a red the earlier CI steps had been hiding.
  useAuth: (selector: (state: { hasPermission: () => boolean; permissionsLoaded: () => boolean }) => unknown) =>
    selector({ hasPermission: () => true, permissionsLoaded: () => true }),
}));

vi.mock('@/lib/toast-store', () => ({
  toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
}));

// The branch is resolved in an effect, and effects do not run in a static render - so the branch is
// pinned here rather than left empty, which would render the no-branch state instead of the table.
vi.mock('@/lib/use-selected-branch', () => ({
  useSelectedBranch: () => ({ branchId: 'b1', selectBranch: () => {} }),
}));

vi.mock('@/components/ereceipt-reissue-modal', () => ({
  EreceiptReissueModal: () => null,
}));

vi.mock('@/components/oversell-variances', () => ({
  OversellVariances: () => null,
}));

import { setI18nLocale, t } from '@/lib/i18n';

import CompliancePage from './page';

/** One queue row; the two in the test differ only in `document_type`, as a returned sale does. */
const row = (over: Record<string, unknown>) => ({
  id: 'r1',
  invoice_id: 'inv-1',
  invoice_number: 'INV-0001',
  document_type: 'receipt',
  status: 'valid',
  eta_uuid: 'uuid-1',
  qr_data: null,
  submission_attempts: 1,
  last_error: null,
  submitted_at: null,
  validated_at: null,
  next_attempt_at: null,
  invalid_reasons: null,
  created_at: '2026-12-19T10:00:00Z',
  ...over,
});

describe('a credit note is distinguishable from the sale it reverses', () => {
  beforeEach(() => {
    setI18nLocale('ar');
    receiptRows.data = [];
  });

  it('offers the credit-note filter, because the filter is how those rows are found', () => {
    const html = renderToStaticMarkup(<CompliancePage />);
    expect(html).toContain(t('compliance.doc_returns'));
  });

  it('labels two rows under one invoice number with two different type labels', () => {
    receiptRows.data = [
      row({ id: 'r1', document_type: 'receipt' }),
      row({ id: 'r2', document_type: 'credit_note' }),
    ];

    const html = renderToStaticMarkup(<CompliancePage />);

    const receipt = t('compliance.doc_receipt');
    const creditNote = t('compliance.doc_credit_note');
    expect(receipt).not.toEqual(creditNote);

    // Both rows are on the screen under the same invoice number ...
    expect(html).toContain('INV-0001');
    // ... and each carries its own type, so the returned sale is not shown twice as a receipt.
    expect(html).toContain(receipt);
    expect(html).toContain(creditNote);
  });
});
