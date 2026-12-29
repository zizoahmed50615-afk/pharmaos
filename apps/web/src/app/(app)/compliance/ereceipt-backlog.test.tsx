/**
 * The record of sales issued before the branch enrolled.
 *
 * The defect this holds: the banner's red number deliberately excludes an unenrolled branch
 * ("no document is owed until you enrol"), which is correct - and leaves the pharmacy with no
 * way to answer "how much did we issue before we were on the system, and since when" on the day
 * it enrols. This card is the record, and it must not turn into a defect count.
 */

import { renderToStaticMarkup } from 'react-dom/server';
import { beforeEach, describe, expect, it, vi } from 'vitest';

type QueryResult = { data: unknown; isPending?: boolean; isError?: boolean };

const queryResults = vi.hoisted(() => ({ missing: undefined as QueryResult | undefined }));

vi.mock('@tanstack/react-query', () => ({
  useQuery: () => queryResults.missing,
  useMutation: () => ({ mutate: () => {}, mutateAsync: async () => {}, isPending: false }),
  useQueryClient: () => ({ invalidateQueries: async () => {} }),
}));

vi.mock('@/lib/auth-store', () => ({ useAuth: () => true }));

import { setI18nLocale } from '@/lib/i18n';

import { EreceiptBacklog } from './page';

const report = (backlog: unknown) => ({
  data: {
    owed_no_row: 0,
    not_landed: 0,
    total: 0,
    branch_id: 'b1',
    since: null,
    window_from: null,
    window_source: 'none',
    excluded: { unenrolled_branch: 'x', issued_outside_the_product: 'y' },
    unenrolled_backlog: backlog,
  },
});

const render = () => renderToStaticMarkup(<EreceiptBacklog branchId="b1" />);

describe('the pre-enrolment backlog record', () => {
  beforeEach(() => {
    setI18nLocale('ar');
    queryResults.missing = undefined;
  });

  it('says how many sales and since when', () => {
    queryResults.missing = report({
      count: 2,
      since: '2026-12-05',
      invoices: [
        {
          invoice_number: 'INV-1',
          created_at: '2026-12-06T10:00:00Z',
          total: '50.00',
          currency_code: 'EGP',
        },
        {
          invoice_number: 'INV-2',
          created_at: '2026-12-05T09:00:00Z',
          total: '75.00',
          currency_code: 'EGP',
        },
      ],
      list_truncated: false,
    });
    const html = render();
    expect(html).toContain('2026-12-05');
    // A record, not a red: the wording says no document was owed before enrolment.
    expect(html).toContain('قبل التسجيل');
    // THE DATE CANNOT BREAK: its own ltr, nowrap span, because at 390 it used to split into
    // «منذ 2026-» / «12-16» inside the interpolated sentence.
    expect(html).toMatch(/dir="ltr"[^>]*whitespace-nowrap[^>]*>2026-12-05/);
  });

  it('opens with a real control that has a 44px box, not a summary', () => {
    // A <summary> is 19px tall and no control walk measures it, which is how it stayed 19px.
    queryResults.missing = report({
      count: 1,
      since: '2026-12-05',
      invoices: [{ invoice_number: 'INV-1', created_at: '2026-12-05T10:00:00Z', total: '50.00' }],
      list_truncated: false,
    });
    const html = render();
    expect(html).not.toContain('<summary');
    expect(html).toMatch(/<button[^>]*data-ereceipt-backlog-toggle/);
    expect(html).toMatch(/<button[^>]*min-h-11/);
    expect(html).toContain('aria-expanded="false"');
  });

  it('renders nothing when there is no backlog', () => {
    queryResults.missing = report({
      count: 0,
      since: null,
      invoices: [],
      list_truncated: false,
    });
    expect(render()).toBe('');
  });

  it('renders nothing for an enrolled branch, where the server sends null', () => {
    queryResults.missing = report(null);
    expect(render()).toBe('');
  });

  it('says the list is cut when the count is larger than it', () => {
    queryResults.missing = report({
      count: 60,
      since: '2026-12-01',
      invoices: [{ invoice_number: 'INV-9', created_at: '2026-12-02T10:00:00Z', total: '10.00' }],
      list_truncated: true,
    });
    expect(render()).toContain('60');
  });
});
