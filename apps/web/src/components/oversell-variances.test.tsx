// @vitest-environment jsdom
/**
 * The oversold-stock reader (فروق الرصيد), rendered in a real DOM with a mocked API.
 *
 * The four states this screen owes a person are asserted here as behaviour rather than as pictures:
 * a read that has not answered, a read that failed and offers a way back, twenty-five rows with a
 * pager that names the twenty-sixth, and a negative figure that stays a negative in a right-to-left
 * line. A frame proves what the screen looked like on one machine; this proves what it does when the
 * answer is late, absent, long, or negative.
 */
import { act } from 'react';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setI18nLocale } from '@/lib/i18n';

import { OversellVariances } from './oversell-variances';

const getOversellVariances = vi.fn();

vi.mock('@/lib/api', () => ({
  getOversellVariances: (...args: unknown[]) => getOversellVariances(...args),
}));

/** One row, in the shape the API returns: every quantity is a string, never a number. */
const line = (n: number, over: Partial<Record<string, unknown>> = {}) => ({
  variance_id: `v${n}`,
  acknowledged_at: '2026-12-18T10:12:00+02:00',
  invoice_id: `inv-${n}`,
  invoice_number: `INV-20261218-${String(n).padStart(4, '0')}`,
  medication_id: `med-${n}`,
  trade_name: 'Panadol 500mg 20 tabs',
  trade_name_ar: 'باندول تجريبي 500 مجم 20 قرص',
  quantity_sold: '480',
  quantity_allocated: '479',
  shortfall: '1',
  shortfall_returned: '0',
  outstanding: '1',
  unit_cost_source: 'branch_last_batch' as const,
  acknowledged_by: 'مصطفى',
  unit_cost: '2.00',
  shortfall_value: '2.00',
  outstanding_value: '2.00',
  ...over,
});

const payload = (items: ReturnType<typeof line>[], count: number, skip = 0) => ({
  branch_id: 'b1',
  date_from: '2026-12-01',
  date_to: '2026-12-19',
  q: null,
  skip,
  limit: 25,
  line_count: count,
  shortfall_quantity: '99',
  returned_quantity: '9',
  outstanding_quantity: '90',
  value: '2800.00',
  outstanding_value: '2750.00',
  items,
});

let container: HTMLDivElement;
let root: Root;
let client: QueryClient;

const render = async (ui: React.ReactNode) => {
  await act(async () => {
    root.render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
  });
  // react-query settles on microtasks; one macrotask turn lets the first answer paint.
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
};

const text = () => container.textContent ?? '';

beforeEach(() => {
  setI18nLocale('ar');
  getOversellVariances.mockReset();
  client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  client.clear();
});

describe('oversold-stock reader', () => {
  it('shows a loading state while the read has not answered, and nothing that reads as a result', async () => {
    getOversellVariances.mockReturnValue(new Promise(() => {}));
    await render(<OversellVariances branchId="b1" currencyCode="EGP" />);

    expect(container.querySelector('[data-ov-loading]')).not.toBeNull();
    // OV-F3: the loading state says in words what is loading, not only that something is spinning.
    expect(container.querySelector('[data-ov-loading]')?.textContent).toContain('جارٍ تحميل');
    expect(container.querySelectorAll('tbody tr').length).toBe(0);
    expect(container.querySelectorAll('[data-ov-card]').length).toBe(0);
    expect(container.querySelector('[data-ov-error]')).toBeNull();
    expect(container.querySelector('[data-ov-empty]')).toBeNull();
  });

  it('says the read failed, offers retry, and the retry is what loads the rows', async () => {
    getOversellVariances.mockRejectedValueOnce(new Error('offline'));
    await render(<OversellVariances branchId="b1" currencyCode="EGP" />);

    const error = container.querySelector('[data-ov-error]');
    expect(error).not.toBeNull();
    expect(error?.textContent).toContain('تعذّر تحميل فروق الرصيد');

    const retry = Array.from(container.querySelectorAll('button')).find((b) =>
      (b.textContent ?? '').includes('إعادة المحاولة'),
    );
    expect(retry).toBeTruthy();

    // The second answer is a real one: the retry has to be the thing that produces the rows.
    getOversellVariances.mockResolvedValueOnce(payload([line(1)], 1));
    await act(async () => {
      retry?.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    });
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    expect(getOversellVariances).toHaveBeenCalledTimes(2);
    expect(container.querySelector('[data-ov-error]')).toBeNull();
    expect(container.querySelectorAll('tbody tr').length).toBe(1);
  });

  it('shows 25 rows and a pager that names the 26th, then loads the 26th alone', async () => {
    const rows = Array.from({ length: 25 }, (_, i) => line(i + 1));
    getOversellVariances.mockResolvedValueOnce(payload(rows, 26));
    await render(<OversellVariances branchId="b1" currencyCode="EGP" />);

    expect(container.querySelectorAll('tbody tr').length).toBe(25);
    const pager = container.querySelector('[data-ov-pager]');
    expect(pager?.textContent).toContain('26');
    expect(pager?.textContent).toContain('25');

    getOversellVariances.mockResolvedValueOnce(payload([line(26)], 26, 25));
    const next = Array.from(container.querySelectorAll('button')).find(
      (b) => (b.textContent ?? '').trim() === 'التالي',
    );
    expect(next).toBeTruthy();
    await act(async () => {
      next?.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    });
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    // The second call carries the offset, or the pager is a decoration.
    expect(getOversellVariances).toHaveBeenLastCalledWith(expect.objectContaining({ skip: 25 }));
    expect(container.querySelectorAll('tbody tr').length).toBe(1);
    const pager2 = container.querySelector('[data-ov-pager]');
    expect(pager2?.textContent).toContain('26');
    const next2 = Array.from(container.querySelectorAll('button')).find(
      (b) => (b.textContent ?? '').trim() === 'التالي',
    );
    expect(next2?.disabled).toBe(true);
  });

  it('draws a negative figure as a negative, isolated left-to-right, and says the negative is correct', async () => {
    getOversellVariances.mockResolvedValueOnce(
      payload(
        [
          line(4, {
            shortfall: '3',
            shortfall_returned: '4',
            outstanding: '-1',
            outstanding_value: '-7.25',
          }),
        ],
        1,
      ),
    );
    await render(<OversellVariances branchId="b1" currencyCode="EGP" />);

    const cells = Array.from(container.querySelectorAll('span[dir="ltr"]')).map(
      (s) => s.textContent ?? '',
    );
    expect(cells.some((t) => t.trim().startsWith('-1'))).toBe(true);
    expect(cells.some((t) => t.includes('-7.25'))).toBe(true);
    // No figure may end with its minus: that is the RTL reordering this isolation exists to stop.
    expect(cells.some((t) => /\d-$/.test(t.trim()))).toBe(false);
    // And the screen carries a sentence about the sign, so a negative is not left unexplained. What the
    // sentence actually says is that the stock never goes negative - see OV-F2 in the round log: the words
    // and this fixture row disagree, and the row is one the API refuses to produce (returned > shortfall is
    // a 409), which is why the frame carries that note inside its own PNG.
    expect(text()).toContain('ولا يصبح سالبًا');
    // OV-F2 (seat finding, r8): the balance sentence is about the stock row, not about this figure, so a
    // negative outstanding gets its own line saying what it means. Present when the figure is.
    expect(container.querySelector('[data-ov-negative-note]')).not.toBeNull();
    expect(text()).toContain('المُعاد تجاوز الفرق');
  });

  it('drops the money columns for a caller who may not see cost, instead of printing zeros', async () => {
    getOversellVariances.mockResolvedValueOnce({
      ...payload([line(1)], 1),
      value: null,
      outstanding_value: null,
      items: [line(1, { unit_cost: null, shortfall_value: null, outstanding_value: null })],
    });
    await render(<OversellVariances branchId="b1" currencyCode="EGP" />);

    expect(container.querySelector('[data-ov-money-hidden]')).not.toBeNull();
    // No negative row here, so the explanation must not appear: a sentence that is always on is a
    // sentence nobody reads.
    expect(container.querySelector('[data-ov-negative-note]')).toBeNull();
    expect(container.querySelectorAll('tbody tr').length).toBe(1);
    expect(text()).not.toContain('0.00');
  });
});
