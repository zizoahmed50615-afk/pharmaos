// @vitest-environment jsdom
/**
 * The catalogue asks for one branch's stock.
 *
 * The columns only render when the response carries on_hand / selling_price /
 * primary_barcode, and the route only sends them when the request names a
 * branch. So "the column is wired" means: with a branch resolved, the list
 * request carries branch_id. Without this test the screen could show a branch
 * selector and still ask for the whole catalogue, and every capture would look
 * correct with the columns simply absent.
 */
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setI18nLocale } from '@/lib/i18n';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const urls: string[] = [];

vi.mock('@/lib/api', async () => {
  const actual = await vi.importActual<typeof import('@/lib/api')>('@/lib/api');
  return {
    ...actual,
    apiFetch: vi.fn(async (url: string) => {
      urls.push(url);
      return [{ id: 'm1', trade_name: 'Panadol', on_hand: '4', selling_price: '12.50' }];
    }),
    // The list now arrives with its envelope: the footer's Arabic-name counts
    // come from the same response as the rows.
    apiFetchWithMeta: vi.fn(async (url: string) => {
      urls.push(url);
      return {
        data: [{ id: 'm1', trade_name: 'Panadol', on_hand: '4', selling_price: '12.50' }],
        meta: { page: 1, total: 1, per_page: 50, arabic: { with_name: 0, without_name: 1 } },
      };
    }),
    // A valid BranchInfo: id, name, country_code, currency_code, is_active are all required
    // (lib/api.ts:357-363), and the endpoint really sends all five (services/inventory_service.py
    // list_branches_min selects id, name, currency_code). A mock missing a required field can only
    // prove the page works without it - which is how the price heading lost its currency for a round.
    listInventoryBranches: vi.fn(async () => [
      {
        id: 'b-1',
        name: 'صيدلية النور',
        country_code: 'EG',
        currency_code: 'EGP',
        is_active: true,
      },
    ]),
    catalogExportUrl: () => '',
  };
});

vi.mock('@/lib/auth-store', () => ({
  useAuth: (selector: (state: unknown) => unknown) =>
    selector({ user: { full_name: 'مصطفى', role: 'pharmacist' }, hasPermission: () => false }),
}));

vi.mock('@/lib/toast-store', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const Catalog = (await import('@/app/(app)/catalog/page')).default;

let container: HTMLDivElement;
let root: Root;

beforeEach(async () => {
  setI18nLocale('ar');
  urls.length = 0;
  window.localStorage.clear();
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  await act(async () => {
    root.render(
      <QueryClientProvider client={client}>
        <Catalog />
      </QueryClientProvider>,
    );
  });
  // Two query layers settle here (branches, then the list keyed on the branch),
  // so one tick is not enough: flush until the table exists.
  for (let i = 0; i < 6; i += 1) {
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
  }
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

describe('catalog list: which branch it asks about', () => {
  it('catalog.the-list-request-names-the-resolved-branch', () => {
    const listCalls = urls.filter((u) => u.startsWith('/api/v1/medications?'));
    expect(listCalls.length).toBeGreaterThan(0);
    // The last list call is the one whose response the table renders.
    expect(listCalls[listCalls.length - 1]).toContain('branch_id=b-1');
  });

  it('catalog.the-stock-and-price-columns-render-when-the-response-carries-them', () => {
    const headers = [...container.querySelectorAll('thead th')].map((th) => th.textContent?.trim());
    // The heading carries the unit, because 120 with nothing saying what is counted is the
    // defect the score found: money announces its currency in the heading and the count did not.
    expect(headers.some((h) => (h ?? '').includes('المتوفر') && (h ?? '').includes('عبوة'))).toBe(
      true,
    );
    // The heading names the currency: nobody should have to infer it. It is the branch that
    // supplies one, so the assertion is the condition rather than one fixed string: this fixture
    // returns a branch with currency_code EGP, so the price heading must carry its symbol.
    const priceHeading = headers.find((h) => (h ?? '').startsWith('سعر البيع'));
    expect(priceHeading).toBeDefined();
    expect(priceHeading).toContain('ج.م');
  });
});
