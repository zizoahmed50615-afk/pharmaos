/**
 * THE AUDIT LOG OPENS COMPLETE, IT IS A GRID, AND IT RENDERS THE ROWS THE ROUTE SENDS.
 *
 * Written against the defect: the screen defaulted to the remembered branch, and on a real stack
 * that hid four of seven entries, because user, role and licence rows carry no branch. The trail
 * then read as complete while it was a sample, on the one screen whose whole value is that the
 * answer is complete. It also had no columns to sort and no export.
 *
 * Why it exists now: todo-01MA7Z8PZFMMEGEKS03G7TS977 was closed on a code read (the branch
 * default, the server-side sort, the CSV). This holds those true by rendering the screen.
 *
 * WHAT THE FIRST VERSION OF THIS FILE GOT WRONG, because it is the reason the file now carries a
 * row fixture at all. Its mocks answered `{ entries: [], next_cursor: null }` - a shape the route
 * never sends and the screen cannot read. The screen maps `pages.flatMap((p) => p.rows)`, and
 * `flatMap` over a callback that returns `undefined` does not throw: it appends the `undefined`
 * as an element. So the mock's wrong key did not produce an empty page, it produced one phantom
 * row, and the render died inside the row on a property read. A fixture that answers a shape the
 * screen cannot receive does not prove the screen works; it proves the screen does not survive
 * its own fixture. The page was right and the mock was wrong, and the fix is the page's real
 * `AuditPage`, not a guard for a row the route cannot produce.
 *
 * What it asserts:
 *   1. the first log query carries NO branch - the screen opens unfiltered;
 *   2. the default order is the ledger's own, descending, asked for as a server parameter;
 *   3. the grid's header row carries the seven columns a person reads across;
 *   4. both branches of the row's broken mark: a row with no chain position (written before the
 *      chain) renders unmarked, and the row the chain card names renders marked. The screen is
 *      the one place rows written by older versions land, and `chain_seq: null` is how they
 *      arrive - not as a missing row.
 */

import { renderToStaticMarkup } from 'react-dom/server';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { AuditIntegrity, AuditPage, AuditRow } from '@/lib/api';

const captured = vi.hoisted(() => ({
  infinite: [] as { queryKey?: readonly unknown[]; queryFn?: (ctx: unknown) => unknown }[],
  logArgs: [] as Record<string, unknown>[],
}));

// The row the chain card names, and the row that predates the chain. Both are shapes the route
// produces: `chain_seq` is `int | None` and a null one is a row written before the chain existed.
const beforeChain: AuditRow = {
  id: '11111111-1111-4111-8111-111111111111',
  chain_seq: null,
  created_at: '2026-12-18T09:12:00Z',
  action: 'invoice.price_overridden',
  family: 'sales',
  actor_username: 'amira',
  actor_full_name: 'أميرة',
  branch_id: null,
  branch_name: null,
  entity_type: 'invoice',
  entity_id: '22222222-2222-4222-8222-222222222222',
  entity_reference: 'INV-1042',
  amount: '48.00',
  currency_code: 'EGP',
  metadata: { reason: 'العميل اعترض على السعر' },
  ip_address: '10.0.0.4',
};

const namedByChain: AuditRow = {
  id: '33333333-3333-4333-8333-333333333333',
  chain_seq: 42,
  created_at: '2026-12-19T10:00:00Z',
  action: 'discount.approval_issued',
  family: 'sales',
  actor_username: 'owner',
  actor_full_name: 'صاحب الصيدلية',
  branch_id: 'b1',
  branch_name: 'الفرع الرئيسي',
  entity_type: 'invoice',
  entity_id: '44444444-4444-4444-8444-444444444444',
  entity_reference: 'INV-1051',
  amount: '12.50',
  currency_code: 'EGP',
  metadata: {},
  ip_address: '10.0.0.4',
};

const page: AuditPage = {
  rows: [beforeChain, namedByChain],
  window: { date_from: '2026-12-01', date_to: '2026-12-19' },
  total: 2,
  next_cursor: null,
  summary: {
    entries: 2,
    window_entries: 7,
    actors: 2,
    first_at: '2026-12-18T09:12:00Z',
    last_at: '2026-12-19T10:00:00Z',
    head_seq: 42,
    families: [{ family: 'sales', count: 2 }],
  },
};

// The chain walk names 42, so exactly one of the two rows is marked. It has to be the complete
// shape: the resting card reads `chain`, `anchors`, `anchor_log` and `gap` off the same object.
const integrity: AuditIntegrity = {
  chain: [{ chain_seq: 42, id: namedByChain.id, problem: 'hash_mismatch' }],
  anchors: [],
  anchor_log: [],
  gap: { sealed_seq: 40, head_seq: 42, rows_unsealed: 2, seal_age_minutes: 30 },
  intact: false,
};

vi.mock('@tanstack/react-query', () => ({
  useInfiniteQuery: (options: {
    queryKey?: readonly unknown[];
    queryFn?: (ctx: unknown) => unknown;
  }) => {
    captured.infinite.push(options);
    return {
      data: { pages: [page], pageParams: [undefined] },
      isLoading: false,
      isError: false,
      hasNextPage: false,
      isFetchingNextPage: false,
      fetchNextPage: async () => {},
      refetch: async () => {},
    };
  },
  useQuery: () => ({ data: [], isLoading: false, isError: false, isSuccess: true }),
  useMutation: () => ({
    data: integrity,
    mutate: () => {},
    mutateAsync: async () => integrity,
    isPending: false,
  }),
}));

// Every name the page imports from '@/lib/api'. The log answers the route's own `AuditPage`.
vi.mock('@/lib/api', () => ({
  listAuditLog: vi.fn(async (args: Record<string, unknown>) => {
    captured.logArgs.push(args);
    return page;
  }),
  listAuditActors: vi.fn(async () => []),
  checkAuditIntegrity: vi.fn(async () => integrity),
  auditEntryPosition: vi.fn(async () => ({})),
  recordAuditExport: vi.fn(async () => ({})),
  listInventoryBranches: vi.fn(async () => []),
}));

vi.mock('@/lib/auth-store', () => ({
  useAuth: (selector: (state: { hasPermission: () => boolean }) => unknown) =>
    selector({ hasPermission: () => true }),
}));

vi.mock('@/lib/use-selected-branch', () => ({
  useSelectedBranch: () => ({ branchId: 'b1', selectBranch: () => {} }),
}));

import { setI18nLocale, t } from '@/lib/i18n';

import AuditLogPage from './page';

describe('the audit log opens unfiltered, sorts on the server, and reads as a grid', () => {
  beforeEach(() => {
    captured.infinite.length = 0;
    captured.logArgs.length = 0;
    setI18nLocale('ar');
  });

  it('asks for the whole trail, with no branch filter, on the first read', async () => {
    renderToStaticMarkup(<AuditLogPage />);

    const log = captured.infinite.find((options) => options.queryKey?.[0] === 'audit-log');
    expect(log).toBeDefined();

    // The page's own query function, run once as the screen runs it on first paint.
    await log?.queryFn?.({ pageParam: undefined });

    expect(captured.logArgs.length).toBeGreaterThan(0);
    const first = captured.logArgs[0];
    if (!first) throw new Error('the page never called the log route');
    // Unfiltered: a branch here is what hid the four branch-less entries.
    expect(first.branchId).toBeUndefined();
    // The ledger's own order, descending, asked for as a parameter rather than sorted in the browser.
    expect(first.sort).toBe('-seq');
  });

  it('renders the seven columns of the grid', () => {
    const html = renderToStaticMarkup(<AuditLogPage />);
    for (const key of [
      'audit.col_time',
      'audit.col_action',
      'audit.col_reference',
      'audit.actor',
      'audit.branch',
      'audit.col_amount',
      'audit.details_show',
    ]) {
      expect(html).toContain(t(key));
    }
  });

  it('draws both rows, and marks only the one the chain walk names', () => {
    const html = renderToStaticMarkup(<AuditLogPage />);

    // Split on the row's own opening tag: the order is the fixture's order, because `rows.map`
    // preserves it. A phantom row would show up here as an extra chunk or a missing one.
    const rows = html.split('<tr data-audit-row').slice(1);
    expect(rows).toHaveLength(2);

    // Row 0 predates the chain: it is a row, not a missing row, and it carries no broken mark.
    expect(rows[0]).toContain('INV-1042');
    expect(rows[0]).not.toContain('data-audit-chain-broken');

    // Row 1 is the one the chain card names, so the reader sees the mark on it and not on the other.
    expect(rows[1]).toContain('INV-1051');
    expect(rows[1]).toContain('data-audit-chain-broken');
  });
});
