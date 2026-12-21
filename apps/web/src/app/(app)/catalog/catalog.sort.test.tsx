// @vitest-environment jsdom
/**
 * The order of the catalogue list.
 *
 * The list was ordered by the ENGLISH trade name while the first column a
 * pharmacist reads is the Arabic one, so the order was of something the screen
 * does not show: the rows looked shuffled, and every search abandoned because
 * "it isn't there" was this. These tests pin the four things that make the fix a
 * fix rather than a parameter:
 *
 * - the order is requested, and it is the Arabic name by default;
 * - the heading states the order and is the control that changes it;
 * - a search turns the order off and the screen says so, because a search is
 *   ordered by how well each row matched;
 * - a new order starts at the first page, because rows 101-150 of an order the
 *   reader has not seen the start of is not a page of anything.
 */
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setI18nLocale } from '@/lib/i18n';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const ROWS = [
  {
    id: 'm1',
    trade_name: 'Clexane 4000 IU',
    trade_name_ar: 'كليكسين 4000 وحدة دولية',
    scientific_name: 'Enoxaparin sodium',
    manufacturer: 'سانوفي',
    on_hand: '6',
    selling_price: '1250.00',
  },
  {
    id: 'm2',
    trade_name: 'Panadol 500mg',
    trade_name_ar: 'بانادول 500 مجم',
    scientific_name: 'Paracetamol',
    manufacturer: 'جلاكسو سميث كلاين',
    on_hand: '120',
    selling_price: '27.50',
  },
];

vi.mock('@/lib/api', async () => {
  const actual = await vi.importActual<typeof import('@/lib/api')>('@/lib/api');
  return {
    ...actual,
    apiFetch: vi.fn(async () => ROWS),
    apiFetchWithMeta: vi.fn(async () => ({
      data: ROWS,
      meta: {
        page: 1,
        total: 2,
        per_page: 50,
        arabic: { with_name: 2, without_name: 0 },
        sort: 'name',
        direction: 'asc',
        sort_applied: true,
      },
    })),
    listInventoryBranches: vi.fn(async () => [
      { id: 'b1', name: 'صيدلية النور', currency_code: 'EGP' },
    ]),
    catalogExportUrl: () => '',
  };
});

vi.mock('@/lib/auth-store', () => ({
  useAuth: (selector: (state: unknown) => unknown) =>
    selector({
      user: { full_name: 'مصطفى', role: 'pharmacist' },
      hasPermission: () => false,
    }),
}));

vi.mock('@/lib/toast-store', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const Catalog = (await import('@/app/(app)/catalog/page')).default;
const api = await import('@/lib/api');

let container: HTMLDivElement;
let root: Root;

const lastUrl = (): string => {
  const calls = (api.apiFetchWithMeta as unknown as { mock: { calls: unknown[][] } }).mock.calls;
  return String(calls[calls.length - 1]?.[0] ?? '');
};

const restoreList = () => {
  (
    api.apiFetchWithMeta as unknown as { mockImplementation: (fn: () => Promise<unknown>) => void }
  ).mockImplementation(async () => ({
    data: ROWS,
    meta: {
      page: 1,
      total: ROWS.length,
      per_page: 50,
      arabic: { with_name: 2, without_name: 0 },
      sort: 'name',
      direction: 'asc',
      sort_applied: true,
    },
  }));
};

const sortControl = (): HTMLSelectElement => {
  const found = container.querySelector('select[aria-label="الترتيب"]');
  if (!found) throw new Error('no sort control below sm');
  return found as HTMLSelectElement;
};

const header = (label: string): HTMLElement => {
  const found = [...container.querySelectorAll('thead th')].find((th) =>
    (th.textContent ?? '').includes(label),
  );
  if (!found) throw new Error(`no heading containing ${label}`);
  return found as HTMLElement;
};

async function settle() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

/**
 * Wait for the table, not for a tick.
 *
 * The page reads two queries in sequence (branches, then the list), so "one
 * macrotask" is not the same as "the rows are on screen" - and a test that
 * measures the frame before the data arrives reports a missing column as a
 * missing feature.
 */
async function waitForTable() {
  for (let i = 0; i < 40; i += 1) {
    if (container.querySelector('thead th')) return;
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 25));
    });
  }
  throw new Error('the table never rendered');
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
        <Catalog />
      </QueryClientProvider>,
    );
  });
  await settle();
  await waitForTable();
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

describe('catalog list: the order is a column on the screen', () => {
  it('catalog.asks-for-the-arabic-name-order-by-default', () => {
    // The order is requested, not assumed: the API's default could change, and a
    // screen whose order is nobody's decision is how the list looked shuffled.
    expect(lastUrl()).toContain('sort=name');
    expect(lastUrl()).toContain('direction=asc');
    // And the heading states it, in the place a screen reader reads it.
    expect(header('الدواء').getAttribute('aria-sort')).toBe('ascending');
    expect(header('الشركة').getAttribute('aria-sort')).toBe('none');
  });

  it('catalog.clicking-a-heading-reorders-from-the-first-page', async () => {
    const price = header('سعر البيع');
    const button = price.querySelector('button');
    expect(button).not.toBeNull();
    await act(async () => {
      button?.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    });
    await settle();
    expect(lastUrl()).toContain('sort=selling_price');
    expect(lastUrl()).toContain('direction=asc');
    expect(lastUrl()).toContain('skip=0');
    expect(header('سعر البيع').getAttribute('aria-sort')).toBe('ascending');
    expect(header('الدواء').getAttribute('aria-sort')).toBe('none');

    // The same heading again reverses it, rather than re-selecting the column.
    await act(async () => {
      header('سعر البيع')
        .querySelector('button')
        ?.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    });
    await settle();
    expect(lastUrl()).toContain('direction=desc');
    expect(header('سعر البيع').getAttribute('aria-sort')).toBe('descending');
  });

  it('catalog.a-search-turns-the-order-off-and-the-screen-says-why', async () => {
    const input = container.querySelector('input[type="search"]') as HTMLInputElement;
    const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
    await act(async () => {
      setValue?.call(input, 'بانادول');
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
    await act(async () => {
      input.closest('form')?.requestSubmit();
    });
    await settle();

    // A search is ordered by how well each row matched. Asking for an order the
    // API will ignore describes a screen that is not the one being shown.
    expect(lastUrl()).toContain('search=');
    expect(lastUrl()).not.toContain('sort=');
    // No heading is drawn as a control that does nothing.
    expect(container.querySelectorAll('[data-catalog-sort]')).toHaveLength(0);
    expect(container.querySelectorAll('thead th[aria-sort="none"]').length).toBeGreaterThan(0);
    // And the screen states the reason instead of leaving it to be guessed.
    const note = container.querySelector('[data-catalog-sort-note]');
    expect(note?.textContent ?? '').toContain('الترتيب معطّل');
  });

  it('catalog.the-price-cell-is-formatted-like-every-other-figure', () => {
    // One value in two notations is worse than one notation the reader did not
    // expect: 1250.00 in the column and 1,250.00 ج.م in the phone line under it
    // reads as two different prices. The header carries the currency, the cell
    // carries the grouped number.
    const cell = container.querySelector('[data-catalog-cell="price"]');
    expect(cell?.textContent?.trim()).toBe('1,250.00');
    expect(header('سعر البيع').textContent ?? '').toContain('ج.م');
  });

  it('catalog.the-order-note-is-not-printed-over-an-empty-result', async () => {
    // A search that matches nothing has no order to explain: the sentence that says
    // why sorting is off would be the second sentence on a screen whose only content
    // is "nothing matched". Measured on the round-two frame, where it was printed.
    const api = await import('@/lib/api');
    const spy = api.apiFetchWithMeta as unknown as {
      mockImplementation: (fn: () => Promise<unknown>) => void;
    };
    spy.mockImplementation(async () => ({
      data: [],
      meta: { page: 1, total: 0, per_page: 50, arabic: { with_name: 0, without_name: 0 } },
    }));
    const host = document.createElement('div');
    document.body.appendChild(host);
    const r = createRoot(host);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    await act(async () => {
      r.render(
        <QueryClientProvider client={client}>
          <Catalog />
        </QueryClientProvider>,
      );
    });
    await settle();
    const input = host.querySelector('input[type="search"]') as HTMLInputElement;
    const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
    await act(async () => {
      setValue?.call(input, 'zzzz');
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
    await act(async () => {
      input.closest('form')?.requestSubmit();
    });
    await settle();
    expect(host.querySelector('[data-catalog-sort-note]')).toBeNull();
    act(() => r.unmount());
    host.remove();
    // Put the list back. This test replaces the module mock's implementation, and
    // a mock left answering "no rows" makes every later mount in this file render
    // the empty state - measured: the next test failed with "the table never
    // rendered" until this line existed.
    restoreList();
  });
});

describe('catalog sort: the keys exist at every width', () => {
  it('catalog.the-headings-are-the-sort-control-on-a-phone', async () => {
    // The page used to carry a <select> for the heading-only keys below sm. The sheet replaced it:
    // every column keeps its heading at every width and the sheet scrolls sideways rather than
    // hiding columns, so the heading's own button is the control a phone user taps. The subject is
    // unchanged - can somebody on a phone order this sheet - only the instrument is.
    const price = header('سعر البيع');
    const button = price.querySelector('button');
    expect(button).not.toBeNull();
    expect(price.getAttribute('aria-sort')).toBe('none');
    await act(async () => {
      button?.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    });
    await settle();
    expect(lastUrl()).toContain('sort=selling_price');
    // A new key starts at the top of that column, the same rule the headings use everywhere.
    expect(lastUrl()).toContain('direction=asc');
    expect(lastUrl()).toContain('skip=0');
    expect(header('سعر البيع').getAttribute('aria-sort')).toBe('ascending');
    // AND EVERY SORTABLE COLUMN KEEPS ITS KEY AT THIS WIDTH. No heading is dropped by a breakpoint,
    // because the sheet scrolls instead of hiding: all four are buttons carrying aria-sort.
    for (const label of ['الدواء', 'الشركة', 'المتوفر', 'سعر البيع']) {
      const th = header(label);
      expect(th.querySelector('button')).not.toBeNull();
      expect(th.getAttribute('aria-sort')).not.toBeNull();
    }
  });
});
