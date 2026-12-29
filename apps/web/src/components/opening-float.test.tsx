// @vitest-environment jsdom
/**
 * The opening float has exactly one kind of content: a figure it can source. Every other state is
 * a sentence in Arabic.
 *
 * The assertion that matters is the negative one: no state renders "0.00". A blank-looking zero in
 * this slot is read as "the drawer started empty", and a cashier reconciles the drawer against it.
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

// THE ACT ENVIRONMENT IS NOT OPTIONAL, AND ITS ABSENCE IS A WARNING ON EVERY STATE UPDATE. React 19 prints
// "The current testing environment is not configured to support act(...)" for each update made outside it,
// which buries the one warning that matters in a wall of the one that does not. Set per file, because vitest
// gives each file its own module registry.
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

import { OpeningFloat } from '@/components/opening-float';
import { getCurrentCashSession } from '@/lib/api';
import { t, setI18nLocale } from '@/lib/i18n';

vi.mock('@/lib/api', () => ({ getCurrentCashSession: vi.fn() }));
const mockSession = vi.mocked(getCurrentCashSession);

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  setI18nLocale('ar');
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  vi.resetAllMocks();
});

const render = async (branchId = 'b1') => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  await act(async () => {
    root.render(
      <QueryClientProvider client={client}>
        <OpeningFloat branchId={branchId} currency="EGP" name="mostafa" />
      </QueryClientProvider>,
    );
  });
  // Let the query settle: two macrotask flushes, because a rejected query needs a second
  // pass to reach isError after the retry decision.
  for (let i = 0; i < 2; i += 1) {
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
  }
};

describe('OpeningFloat', () => {
  it('shows the open shift\u2019s own opening float', async () => {
    mockSession.mockResolvedValue({
      session: {
        id: 's1',
        branch_id: 'b1',
        cashier_id: 'c1',
        till_id: 't1',
        status: 'open',
        opening_float: '250.00',
        opened_at: '2026-12-17T08:00:00Z',
        closed_at: null,
        closed_by: null,
        closed_by_name: null,
        expected_cash: null,
        counted_cash: null,
        discrepancy: null,
        closing_notes: null,
      },
      summary: null,
    });
    await render();
    expect(container.textContent).toContain(t('home.opening_float.label'));
    const value = container.querySelector('[data-opening-float-value]');
    expect(value?.textContent).toContain('250');
  });

  it('says there is no open shift instead of showing a zero', async () => {
    mockSession.mockResolvedValue({ session: null, summary: null });
    await render();
    expect(container.textContent).toContain(t('home.opening_float.no_shift'));
    // The name rides the same line but is not the shift: its own node, after a separator.
    expect(container.querySelector('[data-opening-float-user]')?.textContent).toBe('mostafa');
    // The label explains a number; with no number it must not sit in front of the sentence.
    expect(container.textContent).not.toContain(t('home.opening_float.label'));
    expect(container.textContent).not.toContain('0.00');
    expect(container.querySelector('[data-opening-float-value]')).toBeNull();
  });

  it('says the figure could not be fetched when the request fails', async () => {
    mockSession.mockRejectedValue(new Error('boom'));
    await render();
    expect(container.textContent).toContain(t('home.opening_float.error'));
    expect(container.textContent).not.toContain('0.00');
    expect(container.querySelector('[data-opening-float-value]')).toBeNull();
  });

  it('does not ask about a branch it does not have yet', async () => {
    await render('');
    expect(mockSession).not.toHaveBeenCalled();
    expect(container.textContent).toContain(t('home.opening_float.loading'));
  });
});
