// @vitest-environment jsdom
/**
 * THE DASHBOARD WHEN ITS READS FAIL, in a real DOM so the rejections actually settle.
 *
 * The scorer's verdict sentence, 19 Dec: "a calm, well-ordered dashboard that tells the truth when
 * it has data and goes silent when it does not - a failed alerts read looks exactly like a pharmacy
 * with nothing urgent." Two surfaces carried that:
 *
 *  - the alerts strip vanished entirely on a failed read (500,517 pixels of pure removal, and the
 *    page lost exactly its 57px height), which is the one reading that is certainly false because
 *    the same shoot carried 18 alerts;
 *  - the three counters rendered with no pill at all - not a zero, not a dash, not a mark - and
 *    "nothing" is exactly what the two uncounted buttons in the same card look like by design.
 *
 * These tests are the two states the screen was missing. They assert the mark exists and is named;
 * whether it is visible is the frames' question, not jsdom's.
 */
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setI18nLocale, t } from '@/lib/i18n';

// THE PAGE CALLS useRouter() NOW, AND A FILE THAT DOES NOT MOCK IT DIES BEFORE ITS FIRST ASSERTION.
// Nine tests in three files failed with `invariant expected app router to be mounted` - a setup death
// that reads exactly like a defect in the screen, and the only difference is where it happens. A test
// file that cannot mount the app router is a file that has not run, so the mock is here rather than in
// whichever lane happens to touch the page next.
vi.mock('next/navigation', () => ({
  useRouter: () => ({
    push: vi.fn(),
    replace: vi.fn(),
    refresh: vi.fn(),
    back: vi.fn(),
    forward: vi.fn(),
    prefetch: vi.fn(),
  }),
  usePathname: () => '/',
  useSearchParams: () => new URLSearchParams(),
  useParams: () => ({}),
}));

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const mocks = vi.hoisted(() => ({ alertsFail: false, countersFail: false }));


// THE PAGE ROUTES ON ENTER (the tile prints its shortcut, so the key has to work). That makes
// next/navigation's router part of the page's render path, and a jsdom test without it throws
// «invariant expected app router to be mounted» before a single assertion runs.
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn() }),
  usePathname: () => '/',
}));

vi.mock('@/lib/api', async () => {
  const actual = await vi.importActual<typeof import('@/lib/api')>('@/lib/api');
  return {
    ...actual,
    listBranches: vi.fn(async () => [{ id: 'b1', name: 'العاشر من رمضان', currency_code: 'EGP' }]),
    getSettings: vi.fn(async () => ({ pharmacy_name: 'صيدلية النور' })),
    getAlertsSummary: vi.fn(async () => {
      if (mocks.alertsFail) throw new actual.ApiRequestError('E-SYS-001', 'boom');
      return { critical: 18, danger: 0, warning: 0, info: 0 };
    }),
    listAlerts: vi.fn(async () => ({ alerts: [] })),
    getCounterCount: vi.fn(async () => {
      if (mocks.countersFail) throw new actual.ApiRequestError('E-SYS-001', 'boom');
      return 7;
    }),
  };
});

vi.mock('@/lib/auth-store', () => ({
  useAuth: (selector: (state: unknown) => unknown) =>
    selector({
      user: { full_name: 'مصطفى', role: 'pharmacist' },
      hasPermission: () => true,
    }),
}));

vi.mock('@/lib/toast-store', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const Home = (await import('@/app/(app)/page')).default;

let container: HTMLDivElement;
let root: Root;

async function renderSettled(): Promise<void> {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  await act(async () => {
    root.render(
      <QueryClientProvider client={client}>
        <Home />
      </QueryClientProvider>,
    );
  });
  // The counter queries carry retry: 1, and react-query's default backoff waits about a second
  // before the retry - so a 150ms settle loop would end while the query is still 'pending' and a
  // test written against it would assert the loading state and call it the failure state.
  for (let turn = 0; turn < 40; turn += 1) {
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 50));
    });
  }
}

beforeEach(() => {
  setI18nLocale('ar');
  mocks.alertsFail = false;
  mocks.countersFail = false;
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

describe('the dashboard when a read fails', () => {
  it('home.failed-alerts-keep-their-row: the strip says it could not read, and offers the way back', async () => {
    mocks.alertsFail = true;
    await renderSettled();
    const row = container.querySelector('[data-home-alert-strip-failed]');
    expect(row).not.toBeNull();
    // Same shape as the healthy row: it lives inside the same alerts region, so nothing below it
    // moves when the read fails.
    expect(container.querySelector('[data-home-alerts]')?.contains(row!)).toBe(true);
    expect(row?.textContent).toContain(t('home.alerts_unreadable'));
    // The count slot is an unknown mark, not a zero and not a blank.
    expect(row?.textContent).toContain('؟');
    const retry = [...(row?.querySelectorAll('button') ?? [])];
    expect(retry).toHaveLength(1);
    expect(retry[0]?.textContent).toBe(t('shell.retry'));
  });

  it('home.failed-counters-are-marked-and-retried-once: one line, one retry, a «؟» per counter', async () => {
    mocks.countersFail = true;
    await renderSettled();
    const notice = container.querySelector('[data-home-counters-failed]');
    expect(notice).not.toBeNull();
    expect(notice?.textContent).toContain(t('home.counters_unreadable'));
    // ONE retry for the card, not one per counter: three buttons would make the reader work out
    // whether they are the same failure.
    expect(notice?.querySelectorAll('button')).toHaveLength(1);
    const unknown = [...container.querySelectorAll('[data-counter-state="unknown"]')];
    expect(unknown.length).toBeGreaterThan(0);
    expect(unknown.every((mark) => mark.getAttribute('aria-label') === t('home.counter_unreadable'))).toBe(
      true,
    );
    // And no badge claims a value while its read failed.
    expect(container.querySelectorAll('[data-counter-state="value"]')).toHaveLength(0);
  });

  it('home.a-good-read-is-unchanged: the failure surfaces are not drawn when nothing failed', async () => {
    await renderSettled();
    expect(container.querySelector('[data-home-alert-strip-failed]')).toBeNull();
    expect(container.querySelector('[data-home-counters-failed]')).toBeNull();
    expect(container.querySelectorAll('[data-counter-state="value"]').length).toBeGreaterThan(0);
  });
});
