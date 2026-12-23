/**
 * The four ways this banner used to reassure a pharmacist about something it could not see.
 *
 * Every test here is written against the defect, not the fix: each one fails on the tree before
 * `fix/compliance-no-false-green` and passes after it. They are the instrument the audit's four
 * findings needed, because a screen that prints a green all-clear while it knows nothing is
 * indistinguishable from a screen that checked and found nothing - unless something reads it.
 *
 * 1. A failed backlog query answered `total_pending: 0, available: false`, and the banner drew
 *    that zero as a success badge: a database failure rendered as "nothing waiting".
 * 2. `stalled` was computed by the API and shown nowhere, so a dead scheduled drain looked
 *    exactly like a queue that was draining.
 * 3. The simulator note printed on every device, so a device holding real credentials read
 *    "local simulator" and "Credentials configured" at once.
 * 4. The failure badge counted `total_failed` only, while "no e-receipt" counted failed,
 *    rejected, invalid, unconfirmed and abandoned - two red numbers over the same rows.
 */

import { renderToStaticMarkup } from 'react-dom/server';
import { beforeEach, describe, expect, it, vi } from 'vitest';

type QueryResult = { data: unknown; isPending?: boolean; isError?: boolean; error?: unknown };

const queryResults = vi.hoisted(() => ({
  state: undefined as QueryResult | undefined,
  missing: undefined as QueryResult | undefined,
}));

vi.mock('@tanstack/react-query', () => ({
  useQuery: (options: { queryKey?: readonly unknown[] }) => {
    const key = options.queryKey?.[0];
    if (key === 'compliance-services') return queryResults.state;
    if (key === 'compliance-missing-ereceipts') return queryResults.missing;
    return { data: undefined, isPending: false };
  },
  useMutation: () => ({ mutate: () => {}, mutateAsync: async () => {}, isPending: false }),
  useQueryClient: () => ({ invalidateQueries: async () => {} }),
}));

vi.mock('@/lib/auth-store', () => ({ useAuth: () => true }));

import { setI18nLocale, t } from '@/lib/i18n';
import { formatDate } from '@/lib/format';

import { ComplianceServiceBanner } from './page';

const servicesState = (queues: unknown) => ({
  eta: {
    mode: 'credentials_configured',
    state: 'ready',
    fail_closed_active: false,
    detail: '',
  },
  eda: { mode: 'configured', state: 'ready', fail_closed_active: false, detail: '' },
  queues,
});

const queue = (over: Record<string, unknown> = {}) => ({
  ereceipt: {
    pending: 0,
    failed: 0,
    accepted: 0,
    needs_attention: 0,
    stalled: false,
    oldest_pending_at: null,
    pending_age_seconds: null,
    ...over,
  },
  tt_events: { pending: 0, failed: 0, reported: 0, ...over },
});

const availableQueues = (ereceiptOver: Record<string, unknown> = {}, ttOver = {}) => {
  const ereceipt = { ...queue().ereceipt, ...ereceiptOver };
  const tt_events = { ...queue().tt_events, ...ttOver };
  return {
    ereceipt,
    tt_events,
    total_pending: (ereceipt.pending as number) + (tt_events.pending as number),
    total_failed: (ereceipt.failed as number) + (tt_events.failed as number),
    available: true,
  };
};

const missingReport = (over: Record<string, unknown> = {}) => ({
  owed_no_row: 0,
  not_landed: 0,
  total: 0,
  branch_id: 'b1',
  since: null,
  window_from: null,
  window_source: 'none' as const,
  excluded: { unenrolled_branch: '', issued_outside_the_product: '' },
  ...over,
});

const render = () => renderToStaticMarkup(<ComplianceServiceBanner branchId="b1" />);

beforeEach(() => {
  setI18nLocale('ar');
  queryResults.state = { data: servicesState(availableQueues()), isPending: false };
  queryResults.missing = { data: missingReport(), isPending: false };
});

describe('a failed backlog query is not a green all-clear', () => {
  it('prints no count at all when the queue section says it is unavailable', () => {
    // Exactly the document the API answers a failed backlog query with: available false, a zero
    // total, and no total_failed at all.
    queryResults.state = {
      data: servicesState({
        ereceipt: queue().ereceipt,
        tt_events: queue().tt_events,
        total_pending: 0,
        available: false,
        detail: 'external_operations_unavailable',
      }),
      isPending: false,
    };

    const markup = render();

    expect(markup).toContain(t('compliance.services_unavailable'));
    expect(markup).toContain(t('compliance.services_unavailable_detail'));
    // The defect: the zero was drawn as a success badge. A count of zero is a claim, and the
    // banner has no counts when the query did not run.
    expect(markup).not.toContain(t('compliance.services_pending', { count: 0 }));
  });
});

describe('a dead scheduled drain is visible', () => {
  it('says the drain is not running and names the oldest pending row', () => {
    queryResults.state = {
      data: servicesState(
        availableQueues({
          pending: 4,
          stalled: true,
          oldest_pending_at: '2026-12-16T08:05:00+02:00',
        }),
      ),
      isPending: false,
    };

    const markup = render();

    expect(markup).toContain(t('compliance.services_stalled_badge'));
    // The sentence is split around the date, which renders in its own ltr span: a bare date
    // inside an Arabic paragraph is ordered by it (design contract 9a).
    expect(markup).toContain(t('compliance.services_stalled_before'));
    expect(markup).toContain(t('compliance.services_stalled_after'));
    // THE DATE IS FORMATTED, NOT RAW. The span is the same one design contract 9a asks for; what
    // moved is the text inside it, because dates render through formatDate - long month, because
    // ICU medium renders Arabic as "09/12/2026" and a clerk reads that as either day or month.
    expect(markup).toMatch(
      new RegExp(`dir="ltr"[^>]*whitespace-nowrap[^>]*>${formatDate('2026-12-16T08:05:00+02:00')}`),
    );
    // The stalled sentence is the one the API computed and the product never showed.
    expect(markup).toContain('data-ereceipt-stalled');
  });
});

describe('the simulator note belongs to a simulator', () => {
  it('is absent on a device with real credentials', () => {
    queryResults.state = { data: servicesState(availableQueues()), isPending: false };

    const markup = render();

    expect(markup).toContain(t('health.mode_credentials_configured'));
    expect(markup).not.toContain(t('compliance.simulator_note'));
  });

  it('is present where the simulator is what would run', () => {
    const state = servicesState(availableQueues());
    state.eta.mode = 'simulator';
    state.eta.state = 'ready';
    queryResults.state = { data: state, isPending: false };

    expect(render()).toContain(t('compliance.simulator_note'));
  });
});

describe('the two red numbers are one population', () => {
  it('counts every row that stopped, not only the failed ones', () => {
    // Five rows that stopped: one failed, four abandoned. The server's `needs_attention` counts
    // all five; `total_failed` - which the badge used to read - counts one.
    queryResults.state = {
      data: servicesState(availableQueues({ failed: 1, needs_attention: 5 })),
      isPending: false,
    };

    const markup = render();

    expect(markup).toContain(t('compliance.services_attention', { count: 5 }));
    // The badge it replaced is gone with the key: if anyone draws it again, the key or its
    // restored copy shows up here.
    expect(markup).not.toContain('compliance.services_failed');
  });

  it('says the no-e-receipt count includes the rows that need attention', () => {
    queryResults.state = {
      data: servicesState(availableQueues({ failed: 5, needs_attention: 5 })),
      isPending: false,
    };
    queryResults.missing = {
      data: missingReport({ not_landed: 5, total: 5, window_from: '2026-12-16' }),
      isPending: false,
    };

    const markup = render();

    expect(markup).toContain(t('compliance.missing_ereceipts', { count: '5' }));
    expect(markup).toContain(t('compliance.missing_includes_attention'));
  });
});
