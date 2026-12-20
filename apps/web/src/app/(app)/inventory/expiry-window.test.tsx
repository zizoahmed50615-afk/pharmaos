// @vitest-environment jsdom
/**
 * The expiry tab arrives in the state the tile promised.
 *
 * "Expired" and "expiring within three months" are two different jobs with two
 * different actions behind them, and the home screen has a tile for each. A tile
 * is only wired when its destination arrives in the state the tile promises - an
 * href that resolves to a tab showing everything has not delivered what it said.
 * So this pins the window, not the link.
 */
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setI18nLocale, t } from '@/lib/i18n';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

vi.mock('@/lib/api', async () => {
  const actual = await vi.importActual<typeof import('@/lib/api')>('@/lib/api');
  const bucket = (count: number) => ({
    count,
    severity: 'warning',
    total_value: '0.00',
    batches: [
      {
        batch_id: 'b1',
        medication_id: 'm1',
        trade_name: 'Panadol',
        trade_name_ar: 'باراسيتامول',
        batch_number: 'BT-1',
        expiry_date: '2026-11-30',
        days_left: -16,
        quantity: '3',
        value: '0.00',
      },
    ],
  });
  return {
    ...actual,
    listInventoryBranches: vi.fn(async () => [{ id: 'b1', name: 'صيدلية النور' }]),
    getExpiryAlerts: vi.fn(async () => ({
      as_of: '2026-12-16',
      windows: { critical_days: 30, mid_days: 60, warning_days: 90 },
      buckets: {
        expired: bucket(2),
        within_30: bucket(5),
        within_60: bucket(1),
        within_90: bucket(4),
      },
      totals: { count: 12 },
    })),
  };
});

vi.mock('@/lib/auth-store', () => ({
  useAuth: (selector: (state: unknown) => unknown) =>
    selector({ user: { full_name: 'مصطفى', role: 'pharmacist' }, hasPermission: () => false }),
}));

vi.mock('@/lib/toast-store', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const Inventory = (await import('@/app/(app)/inventory/page')).default;

let container: HTMLDivElement;
let root: Root;

async function render() {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  await act(async () => {
    root.render(
      <QueryClientProvider client={client}>
        <Inventory />
      </QueryClientProvider>,
    );
  });
  for (let i = 0; i < 6; i += 1) {
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
  }
}

function bucketHeadings(): string[] {
  return [...container.querySelectorAll('h2')].map((h) => h.textContent?.trim() ?? '');
}

beforeEach(() => {
  setI18nLocale('ar');
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  window.history.pushState({}, '', '/inventory');
});

describe('expiry tab: the window the tile asked for', () => {
  it('inventory.window=expired shows only what has already expired', async () => {
    window.history.pushState({}, '', '/inventory?tab=expiry&window=expired');
    await render();
    const headings = bucketHeadings();
    expect(headings).toContain(t('inventory.bucket_expired'));
    expect(headings).not.toContain(t('inventory.bucket_within_30'));
    expect(headings).not.toContain(t('inventory.bucket_within_90'));
  });

  it('inventory.window=expiring shows every bucket that has not expired yet', async () => {
    window.history.pushState({}, '', '/inventory?tab=expiry&window=expiring');
    await render();
    const headings = bucketHeadings();
    expect(headings).toContain(t('inventory.bucket_within_30'));
    expect(headings).toContain(t('inventory.bucket_within_60'));
    expect(headings).toContain(t('inventory.bucket_within_90'));
    expect(headings).not.toContain(t('inventory.bucket_expired'));
  });

  it('inventory.no-window-shows-every-bucket', async () => {
    window.history.pushState({}, '', '/inventory?tab=expiry');
    await render();
    const headings = bucketHeadings();
    expect(headings).toContain(t('inventory.bucket_expired'));
    expect(headings).toContain(t('inventory.bucket_within_30'));
  });
});
