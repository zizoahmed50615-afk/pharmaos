import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createRoot } from 'react-dom/client';

import '@/app/globals.css';

import Page from '@/app/(app)/purchases/page';
import { useAuth } from '@/lib/auth-store';

import { fixtures } from './fixtures';

const params = new URLSearchParams(window.location.search);
const theme = params.get('theme') === 'dark' ? 'dark' : 'light';
// ?paid=1 flips the fixture to "one payment recorded", so the same build can be
// shot with the no-payments note and without it: the note is data, and a capture
// that only ever shows one state proves nothing about that.
const paid = params.get('paid') === '1';
document.documentElement.setAttribute('data-theme', theme);
document.documentElement.setAttribute('dir', 'rtl');
document.documentElement.setAttribute('lang', 'ar');

window.fetch = (async (input: RequestInfo | URL) => {
  const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
  const path = url.split('?')[0] ?? url;
  let body: unknown = fixtures[path] ?? { success: true, data: null };
  if (path.endsWith('/balance')) {
    body = {
      success: true,
      data: {
        supplier_id: 's1',
        balance: paid ? '41250.00' : '43875.50',
        payments_recorded: paid ? 1 : 0,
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
