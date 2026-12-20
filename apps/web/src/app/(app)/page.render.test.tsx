// @vitest-environment jsdom
/**
 * The dashboard when its branch read fails.
 *
 * The tiles carry counter badges, and every badge needs a branch. When the
 * branch list fails, the badges simply never render — the dashboard looks calm
 * and is quietly missing every number on it. Nothing else on the page notices,
 * because the alerts banner has its own read.
 *
 * Rendered into a real DOM so the rejected query actually settles; a static
 * render only ever sees the loading state.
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

const mocks = vi.hoisted(() => ({ branchesFail: false }));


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
    listBranches: vi.fn(async () => {
      if (mocks.branchesFail) throw new actual.ApiRequestError('E-SYS-001', 'boom');
      return [{ id: 'b1', name: 'العاشر من رمضان', currency_code: 'EGP' }];
    }),
    getAlertsSummary: vi.fn(async () => ({ critical: 0, danger: 0, warning: 0, info: 0 })),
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
  for (let turn = 0; turn < 20 && container.querySelector('[role="alert"]') === null; turn += 1) {
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 5));
    });
  }
}

describe('dashboard: a failed branch read is announced', () => {
  beforeEach(() => {
    setI18nLocale('en');
    mocks.branchesFail = false;
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  it('dashboard.branch-error-is-announced: the page says the read failed', async () => {
    mocks.branchesFail = true;
    await renderSettled();
    const alert = container.querySelector('[role="alert"]');
    expect(alert, 'no alert rendered for a failed branch read').not.toBeNull();
    // It is the API error sentence, not a translation key leaking through.
    expect(alert!.textContent ?? '').not.toContain('errors.');
    expect(alert!.textContent ?? '').not.toBe('');
  });

  it('dashboard.healthy-read-is-quiet: a successful read renders no alert', async () => {
    await renderSettled();
    expect(container.querySelector('[role="alert"]')).toBeNull();
    // His mock-up of 16 Dec replaced the greeting with a centred hero - the
    // pharmacy's name, the search field, then the six blocks. A quiet read still
    // has to render the page, so the assertion is the hero itself.
    expect(container.querySelector('[data-home-pharmacy]')).not.toBeNull();
    expect(container.querySelectorAll('[data-home-block]')).toHaveLength(6);
  });
});

describe('dashboard: the search field is the palette', () => {
  beforeEach(() => {
    setI18nLocale('en');
    mocks.branchesFail = false;
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  it('dashboard.search-reaches-the-palette: the field and ctrl-K hit one listener', async () => {
    // His drawing puts the field in the page body, not the top bar, and the
    // palette listens for ctrl/meta+K on document (components/command-palette.tsx).
    // So the field has to dispatch exactly that event. If it ever stops, a
    // pharmacist who taps the field gets nothing while the shortcut still
    // works, and nothing else on the page would notice.
    const seen: KeyboardEvent[] = [];
    const onKey = (event: Event) => {
      if (event instanceof KeyboardEvent) seen.push(event);
    };
    document.addEventListener('keydown', onKey);
    try {
      await renderSettled();
      // The field is the shared primitive now; it names its mode, which is a
      // better anchor than a screen-private data attribute was.
      const field = container.querySelector<HTMLButtonElement>(
        '[data-search-field="palette"] input',
      );
      expect(field, 'the hero search field is missing').not.toBeNull();
      act(() => field?.click());
    } finally {
      document.removeEventListener('keydown', onKey);
    }
    expect(seen).toHaveLength(1);
    expect(seen[0]?.key).toBe('k');
    expect(seen[0]?.ctrlKey).toBe(true);
  });
});
