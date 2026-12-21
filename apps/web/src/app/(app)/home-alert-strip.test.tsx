// @vitest-environment jsdom
/**
 * The critical strip: what a phone reader is told, and what the tag looks like.
 *
 * Three judges read the severity tag as a dismiss control because it was drawn
 * as a bordered pill in the row's action language, and a phone reader saw a drug
 * name and a count with no statement of what was wrong with it - the reason was
 * in the DOM, in a branch the phone never rendered. Both are drawing defects
 * that no type checker catches, so they are asserted here.
 *
 * The dose-unit assertion is the one that needs care: the unit was being cut at
 * 320 into «250 م», which is neither mg nor ml. A clamp can end before the unit;
 * it must never end inside it, which is what the no-break space buys.
 */

import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setI18nLocale } from '@/lib/i18n';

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

const NAME = 'ديموفلكساريل 250 مجم/مل';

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
    getAlertsSummary: vi.fn(async () => ({ critical: 1, danger: 0, warning: 0, info: 0 })),
    listAlerts: vi.fn(async () => ({
      branch_id: 'b1',
      alerts: [
        {
          id: 'a1',
          rule_key: 'low_stock',
          severity: 'critical' as const,
          entity_type: 'product',
          entity_id: 'p1',
          message_key: 'alerts.msg.low_stock',
          params: { name: NAME, quantity: '2', reorder_point: '10' },
          status: 'active' as const,
          first_seen: '2026-12-19T09:00:00Z',
          last_seen: '2026-12-19T09:00:00Z',
          acknowledged_by: null,
          acknowledged_at: null,
        },
      ],
      pagination: { skip: 0, limit: 10, total: 1 },
    })),
    getCounterCount: vi.fn(async () => 3),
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
  for (
    let turn = 0;
    turn < 40 && container.querySelector('[data-home-top-alert]') === null;
    turn += 1
  ) {
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 5));
    });
  }
}

describe('dashboard: the critical strip', () => {
  beforeEach(() => {
    setI18nLocale('ar');
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  it('strip.phone-carries-the-reason: the narrow form says what is wrong, not only which drug', async () => {
    await renderSettled();
    const strip = container.querySelector('[data-home-alert-strip]');
    expect(strip, 'the strip did not render').not.toBeNull();
    const narrow = strip!.querySelector('[data-home-top-alert]');
    expect(narrow, 'the narrow form is missing').not.toBeNull();
    const text = narrow!.textContent ?? '';
    // The noun and the reason, not just the name. «المتوفر» is the "on hand" the
    // reason sentence starts with; it used to live only in the md branch.
    expect(text).toContain('المتوفر');
    expect(text).toContain('250');
  });

  it('strip.dose-unit-is-not-breakable: no space a clamp can break inside the unit', async () => {
    await renderSettled();
    const narrow = container.querySelector('[data-home-top-alert]');
    expect(narrow).not.toBeNull();
    const text = narrow!.textContent ?? '';
    expect(text).toContain('250\u00A0مجم/مل');
    // And nowhere does the raw breakable form survive.
    expect(text).not.toContain('250 مجم/مل');
  });

  it('strip.severity-is-a-label: plain text with a dot, not a bordered shape', async () => {
    await renderSettled();
    const tag = container.querySelector('[data-alert-severity]');
    expect(tag, 'the severity tag lost its anchor').not.toBeNull();
    expect(tag!.tagName).toBe('SPAN');
    // A border on a thing that does not press is what three judges read as a
    // dismiss button. The row's border is on the row.
    expect(tag!.className).not.toMatch(/\bborder(-|\b)/);
    expect(tag!.querySelector('button')).toBeNull();
    expect(tag!.textContent?.trim()).not.toBe('');
  });
});
