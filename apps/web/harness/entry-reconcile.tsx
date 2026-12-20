import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createRoot } from 'react-dom/client';

import '@/app/globals.css';

import Page from '@/app/(app)/catalog/reconciliation/[jobId]/page';
import { useAuth } from '@/lib/auth-store';

import { fixtures } from './fixtures';

const params = new URLSearchParams(window.location.search);
const theme = params.get('theme') === 'dark' ? 'dark' : 'light';
// States for the screenshot rehearsal, no real pharmacy data.
const state = params.get('state') ?? 'gap';
document.documentElement.setAttribute('data-theme', theme);
document.documentElement.setAttribute('dir', 'rtl');
document.documentElement.setAttribute('lang', 'ar');

function reconciliation() {
  const hasOpening = state !== 'no-opening';
  const lines = [
    {
      key: 'stock_at_cost',
      label: 'stock at cost',
      ours: state === 'race-refusal' ? '49950.00' : '50000.00',
      theirs: state === 'gap' || state === 'race-refusal' ? '49950.00' : '50000.00',
      required: true,
    },
    { key: 'customer_debt', label: 'customer debt', ours: '0.00', theirs: '0.00', required: true },
    { key: 'supplier_debt', label: 'supplier debt', ours: '0.00', theirs: '0.00', required: false },
    { key: 'item_count', label: 'items', ours: '90', theirs: '90', required: false },
    {
      key: 'expired_stock_at_cost',
      label: 'expired stock at cost',
      ours: '400.00',
      theirs: '400.00',
      required: false,
    },
  ].map((line) => {
    const unreadable = state === 'unreadable' && line.key === 'customer_debt';
    const missing = state === 'blocked' && line.key === 'stock_at_cost';
    const ours = hasOpening ? line.ours : null;
    const theirs = unreadable || missing || !hasOpening ? null : line.theirs;
    const difference =
      ours !== null && theirs !== null
        ? line.key === 'stock_at_cost' && state === 'gap'
          ? '50.00'
          : '0.00'
        : null;
    return {
      ...line,
      ours,
      theirs,
      difference,
      supplied: ours !== null && theirs !== null,
      unreadable,
      balanced: difference === null ? null : difference === '0.00',
      declaration_status: unreadable
        ? 'unreadable'
        : theirs === null
          ? 'missing_from_export'
          : 'provided',
    };
  });
  return {
    job_id: 'j1',
    lines,
    unanswered: lines.filter((line) => !line.supplied).map((line) => line.key),
    acknowledged_unanswered: [],
    snapshot_revision: hasOpening ? 'qa-opening-snapshot' : null,
    opening_figures_missing: hasOpening ? [] : ['stock_at_cost', 'customer_debt'],
    signed_off_at: null,
    signed_off_by: null,
    totals: {},
  };
}

window.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
  const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
  const path = url.split('?')[0] ?? url;
  if (path.endsWith('/reconciliation') && init?.method === 'POST' && state === 'race-refusal') {
    const body = JSON.parse(String(init.body));
    if (!body.preview) {
      return Response.json(
        {
          success: false,
          error: {
            code: 'E-VAL-001',
            details: {
              reason: 'required_figures_mismatch',
              categories: ['stock_at_cost'],
              lines: [
                {
                  ...reconciliation().lines[0],
                  ours: '50000.00',
                  theirs: '49950.00',
                  difference: '50.00',
                  balanced: false,
                },
              ],
            },
          },
        },
        { status: 409 },
      );
    }
  }
  const body = path.endsWith('/reconciliation')
    ? { success: true, data: reconciliation() }
    : (fixtures[path] ?? { success: true, data: null });
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  });
}) as typeof window.fetch;

useAuth.setState({
  user: {
    id: 'u1',
    username: 'mostafa',
    full_name: 'مصطفى',
    role: 'super_admin',
    branch_ids: ['b1'],
  } as never,
});

const client = new QueryClient({
  defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } },
});

createRoot(document.getElementById('root') as HTMLElement).render(
  <QueryClientProvider client={client}>
    <Page />
  </QueryClientProvider>,
);
