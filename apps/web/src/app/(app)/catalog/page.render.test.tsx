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
function cellByHeader(container: HTMLElement, rowIndex: number, headerText: string): string {
  const headers = [...container.querySelectorAll('thead th')].map(
    (th) => th.textContent?.trim() ?? '',
  );
  const column = headers.indexOf(headerText);
  if (column < 0) throw new Error(`no column headed ${headerText}; saw ${headers.join(' | ')}`);
  const row = container.querySelectorAll('tbody tr')[rowIndex];
  const cell = row?.querySelectorAll('td')[column];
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
  it('catalog.a-row-without-an-arabic-name-says-so-in-words', () => {
    // THE PLACEHOLDER IS THE RULE, AND THIS TEST USED TO ASSERT THE OPPOSITE. It pinned the old
    // fallback - the Arabic cell borrowing the Latin trade name - for a round after the page
    // replaced it, so it failed against a correct screen. A row with no Arabic trade name says
    // «بلا اسم عربي» in the Arabic cell: the Latin name has its own column under its own header,
    // and a cell that fills its gap with another column's value reads as a name that exists.
    const rows = [...container.querySelectorAll('tbody tr')];
    expect(rows).toHaveLength(2);
    expect(cellByHeader(container, 0, 'الاسم العربي')).toBe('بلا اسم عربي');
    expect(cellByHeader(container, 0, 'الاسم العربي')).not.toBe('Panadol 500mg');
    expect(cellByHeader(container, 0, 'الاسم العربي')).not.toBe('—');
  });

  it('catalog.row-with-both-names-shows-the-arabic-one-first', () => {
    expect(cellByHeader(container, 1, 'الاسم العربي')).toBe('أوجمنتين 1 جم');
    // And the trade name is not lost beside it.
    expect(cellByHeader(container, 1, 'الاسم التجاري (EN)')).toBe('Augmentin 1g');
  });

  it('catalog.a-row-without-arabic-name-does-not-print-it-twice', () => {
    // The trade name appears once on the row, in «الاسم التجاري (EN)» where its header says it
    // belongs. The Arabic cell states the absence in words, so no value is printed twice and no
    // column silently speaks for another.
    expect(cellByHeader(container, 0, 'الاسم التجاري (EN)')).toBe('Panadol 500mg');
    // AND NOT IN THE CELL IT WAS BORROWED FROM BEFORE. The row also carries the trade name as the
    // second line of the name cell below xl, which is the same fact at a width where the EN column
    // is not drawn - that is one value in two places, never the same cell twice. What must not
    // happen is the Arabic cell speaking for another column, so that is what is asserted.
    expect(cellByHeader(container, 0, 'الاسم العربي')).not.toContain('Panadol 500mg');
    const enCell = [
      ...(container.querySelectorAll('tbody tr')[0]?.querySelectorAll('td') ?? []),
    ].find((td) => (td.textContent ?? '').split('Panadol 500mg').length - 1 === 1);
    expect(enCell).not.toBeUndefined();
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
