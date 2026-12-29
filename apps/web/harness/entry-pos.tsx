/** The point of sale, for capture: representative data behind its own API. */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createRoot } from 'react-dom/client';

import '@/app/globals.css';

import Page from '@/app/(app)/pos/page';
import { useAuth } from '@/lib/auth-store';

const params = new URLSearchParams(window.location.search);
document.documentElement.setAttribute(
  'data-theme',
  params.get('theme') === 'dark' ? 'dark' : 'light',
);
document.documentElement.setAttribute('dir', 'rtl');
document.documentElement.setAttribute('lang', 'ar');

const BRANCH = { id: 'b1', name: 'صيدلية النور' };

// Names, strengths and pack sizes are the shapes the real catalogue produces -
// Arabic name, Latin trade name, a strength and a pack count in the same string -
// so a round reviewing "does this read like a pharmacy screen" is looking at the
// strings it will actually meet.
const results = [
  {
    medication_id: 'm1',
    trade_name: 'PANADOL 500MG 20 TABS',
    trade_name_ar: 'بانادول 500 مجم 20 قرص',
    cached_quantity: '18',
    available_quantity: '18',
    // The three tiers the API now sends, one per row, so a capture shows all three
    // treatments at once: exact carries no badge, substring and fuzzy do.
    match: 'exact',
    shelf_location: 'A1',
  },
  {
    medication_id: 'm2',
    trade_name: 'AUGMENTIN 1G 14 TABS',
    trade_name_ar: 'أوجمنتين 1 جم 14 قرص',
    cached_quantity: '6',
    available_quantity: '6',
    match: 'substring',
    shelf_location: 'B4',
  },
  {
    medication_id: 'm3',
    trade_name: 'CONCOR 5MG 30 F.C. TABS',
    trade_name_ar: 'كونكور 5 مجم 30 قرص مغلف',
    cached_quantity: '0',
    available_quantity: '0',
    match: 'fuzzy',
    shelf_location: null,
  },
  // The line the ledger can say something specific about: the shelf holds packs and none of
  // them may be sold. Without a result here a capture can only ever show the empty shelf, and
  // the sentence this screen exists to get right would never be in a frame.
  {
    medication_id: 'm4',
    trade_name: 'ZITHROMAX 500MG 3 TABS',
    trade_name_ar: 'زيثروماكس 500 مجم 3 أقراص',
    cached_quantity: '12',
    available_quantity: '0',
    match: 'substring',
    shelf_location: 'C2',
  },
];

window.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
  const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
  const path = url.split('?')[0] ?? url;
  const query = url.split('?')[1] ?? '';
  let body: unknown = { success: true, data: null };
  // THE SALE IS THE ONE REQUEST THIS SCREEN MAKES THAT CAN BE REFUSED, AND THIS STUB HAD NO OPINION ABOUT IT.
  // It answered `{success:true,data:null}` for every sale at every discount, so the approval dialog could
  // never appear and a state that exists to photograph a refusal was reported "never reached" against a
  // screen behaving correctly for a cashier under the limit. The service refuses a discount above what the
  // caller may give alone; so does this, with the same code, and it records the body it judged so a frame can
  // say what was sent rather than what was concluded.
  if (path === '/api/v1/pos/sale') {
    const raw =
      typeof init?.body === 'string'
        ? init.body
        : input instanceof Request
          ? await input.clone().text()
          : '{}';
    let payload: { discount_percent?: string; discount_approval_token?: string } = {};
    try {
      payload = JSON.parse(raw);
    } catch {
      /* a body that will not parse carries no discount fields, which is the same as absent */
    }
    const percent = Number(payload.discount_percent ?? 0);
    (window as unknown as { __saleBody: unknown[] }).__saleBody ??= [];
    (window as unknown as { __saleBody: unknown[] }).__saleBody.push({
      discount_percent: payload.discount_percent ?? null,
      has_token: Boolean(payload.discount_approval_token),
    });
    if (Number.isFinite(percent) && percent >= 15 && !payload.discount_approval_token) {
      (window as unknown as { __requests: unknown[] }).__requests ??= [];
      (window as unknown as { __requests: unknown[] }).__requests.push({
        path,
        status: 409,
        code: 'E-DSC-001',
        discount_percent: payload.discount_percent,
      });
      return new Response(
        JSON.stringify({
          success: false,
          error: { code: 'E-DSC-001', message: 'خصم بهذه النسبة يحتاج موافقة مدير' },
        }),
        { status: 409, headers: { 'Content-Type': 'application/json' } },
      );
    }
  }
  if (path === '/api/v1/inventory/branches' || path === '/api/v1/branches') {
    body = { success: true, data: [BRANCH] };
  } else if (path === '/api/v1/cashier/sessions/current') {
    // ?drawer=open is the state a cashier is in when they take money; without it the
    // screen is permanently blocked on opening a shift and the Pay control is not in
    // the picture (?drawer=open, see render.mjs).
    body = {
      success: true,
      data: {
        session:
          new URLSearchParams(query).get('drawer') === 'open'
            ? { id: 's1', branch_id: BRANCH.id, status: 'open', opening_float: '200.00' }
            : null,
        summary: null,
      },
    };
  } else if (path === '/api/v1/pos/parked') {
    body = { success: true, data: [] };
  } else if (path === '/api/v1/pos/search') {
    const term = new URLSearchParams(query).get('search') ?? '';
    body = { success: true, data: term ? results : [] };
  } else if (path === '/api/v1/pos/stock') {
    // The same three states the fixture map carries, so the captured page renders every
    // sentence the cart can say and not only the one with a number in it.
    body = {
      success: true,
      data: {
        m1: { state: 'counted', quantity: '18', counted_at: '2026-12-01T09:30:00+00:00' },
        m2: { state: 'counted', quantity: '6', counted_at: null },
        m3: { state: 'never_counted' },
        m4: {
          state: 'unsellable',
          quantity: '0',
          counted_at: null,
          unusable: { reason: 'expired', batch_number: 'EXP-2291', expiry_date: '2026-11-09' },
        },
      },
    };
  } else if (path === '/api/v1/pos/ddi-override-reasons') {
    body = { success: true, data: { reasons: [] } };
  } else if (path === '/api/v1/auth/me') {
    body = {
      success: true,
      data: {
        id: 'u1',
        username: 'mostafa',
        full_name: 'مصطفى',
        role: 'pharmacist',
        branch_ids: ['b1'],
      },
    };
  }
  // THE POS STUB'S OWN DEFAULT, RECORDED THE SAME WAY. Every branch above is a request somebody modelled; a
  // path that reaches this line is one nobody did, and it answered `{success:true,data:null}` - which is how a
  // sale at a discount the server would refuse came back 200 for three runs.
  (window as unknown as { __unhandled: unknown[] }).__unhandled ??= [];
  (window as unknown as { __unhandled: unknown[] }).__unhandled.push(path);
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
    role: 'pharmacist',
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
