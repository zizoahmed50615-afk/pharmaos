/** The setup screen with an import that was interrupted in an earlier tab.
 *
 * Nothing here is a prop of the screen: the page asks the API for its readiness
 * and for the most recent import, and renders what comes back. So the fixture is
 * a set of API answers, and what the capture shows is the screen's own rendering
 * of them.
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createRoot } from 'react-dom/client';

import '@/app/globals.css';

import Page from '@/app/(app)/setup/page';
import { useAuth } from '@/lib/auth-store';

const params = new URLSearchParams(window.location.search);
document.documentElement.setAttribute(
  'data-theme',
  params.get('theme') === 'dark' ? 'dark' : 'light',
);
document.documentElement.setAttribute('dir', 'rtl');
document.documentElement.setAttribute('lang', 'ar');

const interruptedJob = {
  id: 'job-1',
  file_name: 'PharmaOS_catalog_Inventory_Import_pass5.xlsx',
  status: 'running',
  stage: 'items',
  counts: { rows_read: 12000, accepted: 11980 },
  batch_code: null,
  error_code: null,
  started_at: '2026-12-16T08:00:00Z',
  finished_at: null,
  created_at: '2026-12-16T08:00:00Z',
  retryable: false,
  interrupted: true,
  recoverable: true,
};

const readiness = {
  overall: 'not_ready',
  ready: false,
  setup_complete: false,
  schema_version: '119',
  checks: [
    { key: 'license', status: 'ok', label: 'ترخيص البرنامج' },
    { key: 'till', status: 'ok', label: 'اسم الكاشير' },
    { key: 'printer', status: 'ok', label: 'طابعة الفواتير' },
    { key: 'catalog', status: 'warning', label: 'ملف الأصناف' },
  ],
  open_blocking: [],
  warnings: [],
  next_action: 'import_catalog',
};

window.fetch = (async (input: RequestInfo | URL) => {
  const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
  const path = url.split('?')[0] ?? url;
  let body: unknown = { success: true, data: null };
  if (path === '/api/v1/setup/readiness') {
    body = { success: true, data: readiness };
  } else if (path === '/api/v1/printer') {
    body = { success: true, data: { target: { configured: false }, test: null } };
  } else if (path === '/api/v1/tills/current') {
    body = { success: true, data: { till: null, client_address: null } };
  } else if (path === '/api/v1/catalog/workbook-imports') {
    body = { success: true, data: [interruptedJob] };
  } else if (path === '/api/v1/auth/me') {
    body = {
      success: true,
      data: {
        id: 'u1',
        username: 'mostafa',
        full_name: 'مصطفى',
        role: 'super_admin',
        branch_ids: ['b1'],
      },
    };
  }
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
