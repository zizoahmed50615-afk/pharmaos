// @vitest-environment jsdom
/**
 * The catalog list names every product, with or without an Arabic name.
 *
 * trade_name_ar is nullable in the model, and the catalogue this product ships
 * carries no Arabic names at all, so a row can have only its trade name. The
 * list used to print "—" in that case: the one column a cashier reads to
 * identify a product was empty, and on a phone it was the only name column
 * left. These two cases pin the fallback.
 */
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setI18nLocale } from '@/lib/i18n';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

vi.mock('@/lib/api', async () => {
  const actual = await vi.importActual<typeof import('@/lib/api')>('@/lib/api');
  return {
    ...actual,
    apiFetch: vi.fn(async () => [
      // The shape the shipped catalogue produces: no Arabic name at all.
      { id: 'm1', trade_name: 'Panadol 500mg', scientific_name: 'Paracetamol' },
      // A hand-entered row that has both.
      {
        id: 'm2',
        trade_name: 'Augmentin 1g',
        trade_name_ar: 'أوجمنتين 1 جم',
        scientific_name: 'Amoxicillin + Clavulanic acid',
      },
    ]),
    // The envelope, because the Arabic-name counts are read from the same
    // response the rows come from.
    apiFetchWithMeta: vi.fn(async () => ({
      data: [
        // The shape the shipped catalogue produces: no Arabic name at all.
        { id: 'm1', trade_name: 'Panadol 500mg', scientific_name: 'Paracetamol' },
        // A hand-entered row that has both.
        {
          id: 'm2',
          trade_name: 'Augmentin 1g',
          trade_name_ar: 'أوجمنتين 1 جم',
          scientific_name: 'Amoxicillin + Clavulanic acid',
        },
      ],
      meta: { page: 1, total: 2, per_page: 50, arabic: { with_name: 1, without_name: 1 } },
    })),
    listInventoryBranches: vi.fn(async () => []),
    catalogExportUrl: () => '',
  };
});

vi.mock('@/lib/auth-store', () => ({
  useAuth: (selector: (state: unknown) => unknown) =>
    selector({ user: { full_name: 'مصطفى', role: 'pharmacist' }, hasPermission: () => false }),
}));

vi.mock('@/lib/toast-store', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const Catalog = (await import('@/app/(app)/catalog/page')).default;

/**
 * Read a row by the column it is in, not by its position.
 *
 * These tests used to index `cells[1]`, which pinned the layout as much as the
 * behaviour: the day the columns were reallocated by what each one is for (the
 * manufacturer moved up to second, the English trade name to last), two tests
 * that had nothing to do with widths started failing. A test about "the trade
 * name is not lost beside the Arabic name" should find the trade-name column and
 * read it.
 */
function cellByHeader(
  container: HTMLElement,
  rowIndex: number,
  headerText: string,
  part?: 'primary' | 'trade',
): string {
  const headers = [...container.querySelectorAll('thead th')].map(
    (th) => th.textContent?.trim() ?? '',
  );
  const column = headers.indexOf(headerText);
  if (column < 0) throw new Error(`no column headed ${headerText}; saw ${headers.join(' | ')}`);
  const row = container.querySelectorAll('tbody tr')[rowIndex];
  const cell = row?.querySelectorAll('td')[column];
  // THE NAME CELL HAS TWO LINES NOW: the name the column leads with, and - when the row carries a
  // second one - the trade name printed on the box. A caller that means one of them says which.
  if (part) {
    const line = cell?.querySelector(`[data-catalog-name="${part}"]`);
    return (line?.textContent ?? '').replace(/\u00A0/g, ' ').trim();
  }
  // THE VISIBLE RUN, not the cell's whole text. A clipped name is two spans now -
  // the one line on screen and a screen-reader-only copy of the full string - so
  // reading the first span's textContent returns the name twice. These tests are
  // about what the row shows.
  const visible = cell?.querySelector('span[aria-hidden]');
  const text =
    visible?.textContent ?? cell?.querySelector('span')?.textContent ?? cell?.textContent ?? '';
  // THE STRENGTH IS GLUED WITH A NO-BREAK SPACE on purpose: a name that wraps must
  // not break "500" from "مجم", because that reads as two things exactly the way a
  // cut strength does. The character is invisible, so these tests compare the text a
  // reader sees.
  return text.replace(/\u00A0/g, ' ').trim();
}

let container: HTMLDivElement;
let root: Root;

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
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

describe('catalog list: the name column', () => {
  it('catalog.row-with-both-names-shows-the-arabic-one-first', () => {
    // The Arabic name is the one the column leads with.
    expect(cellByHeader(container, 1, 'الدواء', 'primary')).toBe('أوجمنتين 1 جم');
    // And the trade name is not lost beside it. It rides as the row's second line rather than in a
    // column of its own, because the words printed on the box are what a pharmacist matches against
    // the pack in their hand - a row that showed only the Arabic name hid them.
    expect(cellByHeader(container, 1, 'الدواء', 'trade')).toBe('Augmentin 1g');
    const cell = container.querySelectorAll('tbody tr')[1]?.querySelectorAll('td')[0];
    const text = cell?.textContent ?? '';
    expect(text.indexOf('أوجمنتين 1 جم')).toBeLessThan(text.indexOf('Augmentin 1g'));
  });

  it('catalog.a-row-without-arabic-name-does-not-print-it-twice', () => {
    // A row whose only name is the Latin one prints it once, as the name the column leads with:
    // the second line exists for rows that have two names, not for one name said twice.
    expect(cellByHeader(container, 0, 'الدواء', 'primary')).toBe('Panadol 500mg');
    expect(cellByHeader(container, 0, 'الدواء', 'trade')).toBe('');
    const rowText = container.querySelectorAll('tbody tr')[0]?.textContent ?? '';
    expect(rowText.split('Panadol 500mg').length - 1).toBe(1);
  });
});

describe('catalog list: the Arabic-name coverage line', () => {
  it('catalog.the-footer-reports-how-many-rows-carry-an-arabic-name', () => {
    // The mocked response is one row with an Arabic name and one without, and
    // its meta says the same. The footer must print those numbers, not its own.
    //
    // THIS TEST USED TO ASSERT A LINE THE PRODUCT NO LONGER HAS. It pinned the
    // two-number shape ("1 باسم عربي · 1 بلا اسم عربي") for a round after the page
    // had replaced it with one sentence, because the copy changed and the test
    // did not - so the assertion failed against a correct screen and would have
    // passed against nothing at all if the numbers had moved. It reads the
    // element the page actually renders now.
    const line = container.querySelector('[data-catalog-coverage]');
    expect(line).not.toBeNull();
    expect(line?.textContent ?? '').toContain('1');
    // THE TOTAL IS A COUNTED NOUN NOW, so the digit is not always there: two items
    // read «صنفين» and the dual carries the number itself. Asserting the digit
    // pinned the hand-written form this line was fixed to stop using.
    expect(line?.textContent ?? '').toContain('صنفين');
  });

  it('catalog.the-footer-is-not-rendered-when-the-response-carries-no-counts', async () => {
    // "Not supplied" and "zero" are different facts: an older API that sends no
    // counts must leave the line out rather than print 0 / 0.
    const api = await import('@/lib/api');
    const spy = api.apiFetchWithMeta as unknown as {
      mockImplementation: (fn: () => Promise<unknown>) => void;
      mockRestore?: () => void;
    };
    spy.mockImplementation(async () => ({
      data: [{ id: 'm1', trade_name: 'Panadol 500mg' }],
      meta: { page: 1, total: 1, per_page: 50 },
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
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(host.querySelector('[data-catalog-coverage]')).toBeNull();
    act(() => r.unmount());
    host.remove();
  });
});

describe('catalog list: a row with no name at all', () => {
  it('catalog.a-row-with-no-name-at-all-says-so-in-words', async () => {
    // THE PLACEHOLDER IS FOR A ROW WITH NEITHER NAME. The sheet leads with the Arabic name when the
    // row has one, otherwise with the Latin trade name, and says «بلا اسم عربي» only when there is
    // no name at all - the one case where a reader would otherwise meet an empty cell. This test
    // used to assert the placeholder for a row that DID carry a Latin name; that rule moved twice
    // and this is the case the sentence was always meant to cover.
    const api = await import('@/lib/api');
    const spy = api.apiFetchWithMeta as unknown as {
      mockImplementation: (fn: () => Promise<unknown>) => void;
    };
    spy.mockImplementation(async () => ({
      data: [{ id: 'm3', trade_name: null, trade_name_ar: null, scientific_name: 'Paracetamol' }],
      meta: { page: 1, total: 1, per_page: 50, arabic: { with_name: 0, without_name: 1 } },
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
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(host.querySelectorAll('tbody tr')).toHaveLength(1);
    expect(cellByHeader(host, 0, 'الدواء', 'primary')).toBe('بلا اسم عربي');
    act(() => r.unmount());
    host.remove();
  });
});
